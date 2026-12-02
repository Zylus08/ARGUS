from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from argus.config import AppConfig
from argus.settings import save_settings, projection_status, recompute_technical
from argus.storage import Store
from argus.technical_service import query


def test_changed_technical_policy_stales_projection_and_preserves_history(tmp_path):
    path = tmp_path / 'settings.sqlite'
    now = datetime.now(timezone.utc).isoformat()
    with Store(path) as db:
        with db.transaction():
            db.put_record('technical_state', 'a', {'instrument_id':'A', 'timeframe':'5m',
                'status':'VALID', 'available_at':now, 'opportunity':True})
            db.put_record('technical_history', 'old', {'instrument_id':'A', 'timeframe':'5m', 'action':'EMIT'})
        original = AppConfig()
        save_settings(db, original)
        changed = original.model_copy(update={'rvol_threshold':2.0})
        status = save_settings(db, changed)
        assert status['technical_projection_status'] == 'RECOMPUTATION_REQUIRED'
        assert db.db.execute("SELECT COUNT(*) FROM records WHERE kind='settings_version'").fetchone()[0] == 2
        assert db.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_history'").fetchone()[0] == 1
    assert query(path, opportunity=True)['total'] == 0
    row = query(path)['records'][0]
    assert row['freshness'] == 'STALE'
    assert row['projection_status'] == 'RECOMPUTATION_REQUIRED'
    with Store(path) as db:
        assert projection_status(db)['technical_projection_status'] == 'RECOMPUTATION_REQUIRED'
        save_settings(db, original)
        assert projection_status(db)['technical_projection_status'] == 'RECOMPUTATION_REQUIRED'


def test_invalid_configuration_does_not_change_stored_version(tmp_path):
    with Store(tmp_path / 'db.sqlite') as db:
        original = AppConfig()
        save_settings(db, original)
        with pytest.raises(ValidationError):
            AppConfig(rvol_threshold=-1)
        row = db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        assert AppConfig.model_validate_json(row[0]).fingerprint() == original.fingerprint()


def test_calendar_backed_rebuild_applies_rvol_and_preserves_history(tmp_path):
    from datetime import date
    from argus.providers import FixtureProvider
    from argus.technical_repository import TechnicalRepository
    from argus.temporal import fixture_calendar, expected_intervals

    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    intervals = expected_intervals(sessions, '1d', 'A')[:201]
    candles = FixtureProvider().session_candles('A', '1d', intervals)
    for candle in candles:
        candle.update(open=100, high=100, low=100, close=100, volume=100)
    candles[-1].update(open=120, high=120, low=120, close=120, volume=150)
    with Store(tmp_path / 'rebuild.sqlite') as db:
        with db.transaction():
            db.put_instrument({'id':'A'})
            for session in sessions:
                db.put_record('market_session', session.session_id, session.model_dump(mode='json'))
            for candle in candles:
                db.put_candle(candle)
        repo = TechnicalRepository(db, sessions)
        before = repo.restore('A', '1d', as_of=datetime.fromisoformat(candles[-1]['available_at']))
        assert before['snapshot']['volume_confirmation'] == 'CONFIRMED'
        assert len(before['active_opportunities']) == 1
        prior_history = repo.history('A', '1d')
        config = AppConfig(rvol_threshold=2)
        save_settings(db, config)
        assert recompute_technical(db)['technical_projection_status'] == 'CURRENT'
        after = repo.active('A', '1d')
        assert after['snapshot']['volume_confirmation'] == 'UNCONFIRMED'
        assert not after['active_opportunities']
        assert after['effective_config_fingerprint'] == config.fingerprint()
        assert all(entry in repo.history('A', '1d') for entry in prior_history)
        assert any(entry['action'] == 'RETRACT' and entry['object_type'] == 'OPPORTUNITY'
                   for entry in repo.history('A', '1d'))


def test_rebuild_failure_keeps_settings_marked_incomplete(tmp_path):
    with Store(tmp_path / 'missing-calendar.sqlite') as db:
        save_settings(db, AppConfig(rvol_lookback=10))
        with pytest.raises(ValueError, match='session calendar'):
            recompute_technical(db)
        assert projection_status(db)['technical_projection_status'] == 'RECOMPUTATION_REQUIRED'
