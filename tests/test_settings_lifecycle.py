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


@pytest.mark.parametrize('change', ['screening', 'profile', 'freshness'])
def test_screening_and_profile_changes_invalidate_opportunities_without_staling_technical(tmp_path, change):
    import json
    from argus.config import FreshnessConfig, ScreeningConfig, StrategyProfile
    path = tmp_path / f'{change}.sqlite'
    profile = StrategyProfile(name='p', mode='technical', entry_timeframe='1d', enabled=True)
    original = AppConfig(strategies=(profile,))
    with Store(path) as db:
        save_settings(db, original)
        with db.transaction():
            db.put_record('opportunity_state', 'prior', {
                'id': 'prior', 'instrument_id': 'A', 'timeframe': '1d', 'mode': 'combined',
                'strategy_profile': 'p', 'lifecycle': 'ACTIVE', 'result': 'MATCH', 'conditions': [],
            })
        if change == 'screening':
            updated = original.model_copy(update={'screening': ScreeningConfig(mode='weighted', weighted_score_min=75)})
        elif change == 'profile':
            updated = original.model_copy(update={'strategies': [profile.model_copy(update={'enabled': False})]})
        else:
            updated = original.model_copy(update={'freshness': FreshnessConfig(market_seconds=300)})
        result = save_settings(db, updated)
        state = json.loads(db.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' AND id='prior'").fetchone()[0])
        assert state['result'] == 'INSUFFICIENT_DATA' and state['lifecycle'] == 'STALE'
        assert result['technical_projection_status'] == 'CURRENT'
        assert db.db.execute("SELECT COUNT(*) FROM records WHERE kind='opportunity_history'").fetchone()[0] == 1


def test_settings_failure_rolls_back_policy_invalidation_atomically(tmp_path):
    import json
    import sqlite3
    from argus.config import ScreeningConfig
    with Store(tmp_path / 'settings_atomic.sqlite') as db:
        original = AppConfig()
        save_settings(db, original)
        with db.transaction():
            db.put_record('opportunity_state', 'prior', {'id': 'prior', 'instrument_id': 'A', 'timeframe': '1d',
                'mode': 'combined', 'lifecycle': 'ACTIVE', 'result': 'MATCH', 'conditions': []})
            db.db.execute("CREATE TRIGGER reject_settings BEFORE UPDATE ON records WHEN NEW.kind='settings' BEGIN SELECT RAISE(ABORT,'failure'); END")
        with pytest.raises(sqlite3.IntegrityError):
            save_settings(db, original.model_copy(update={'screening': ScreeningConfig(mode='weighted')}))
        state = json.loads(db.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' AND id='prior'").fetchone()[0])
        assert state['result'] == 'MATCH' and state['lifecycle'] == 'ACTIVE'
        assert db.db.execute("SELECT COUNT(*) FROM records WHERE kind='opportunity_history'").fetchone()[0] == 0


def test_screening_settings_change_resynchronizes_persisted_opportunities(tmp_path):
    import json
    from datetime import timedelta
    from argus.config import FreshnessConfig, FundamentalPolicies
    from argus.financial_fixtures import SYNTHETIC_SCREENING_POLICIES
    from argus.opportunities import sync_opportunities
    from test_opportunity_lifecycle import _make_technical_signal, _seed_passing_fundamental
    now = datetime.now(timezone.utc)
    policies = {**SYNTHETIC_SCREENING_POLICIES, 'freshness_max_days': 3650}
    initial = AppConfig(opportunity_expiry_seconds=300,
                        freshness=FreshnessConfig(market_seconds=300, fundamentals_days=3650),
                        fundamental_policies=FundamentalPolicies(**policies))
    with Store(tmp_path / 'settings_resync.sqlite') as db:
        with db.transaction():
            db.put_record('settings', 'current', initial.model_dump(mode='json'))
            db.put_instrument({'id': 'IND-1', 'sector': 'industrial', 'data_mode': 'SYNTHETIC'})
            _seed_passing_fundamental(db, 'IND-1')
            signal = _make_technical_signal('IND-1', '1d', stamp=now.isoformat())
            db.put_record('technical_state', 'IND-1:1d', {'instrument_id': 'IND-1', 'timeframe': '1d',
                'as_of': now.isoformat(), 'snapshot': signal, 'active_opportunities': {'opp': {
                    'opportunity_id': 'opp', 'signal': signal, 'lifecycle_status': 'ACTIVE',
                    'expires_at': (now + timedelta(seconds=300)).isoformat()}}})
        sync_opportunities(db, as_of=now, mode='combined')
        before = json.loads(db.db.execute("SELECT payload FROM records WHERE kind='opportunity_state'").fetchone()[0])
        assert before['result'] == 'MATCH'
        updated = initial.model_copy(update={'fundamental_policies': FundamentalPolicies(**{**policies, 'reasonable_pe': 5})})
        status = save_settings(db, updated)
        after = json.loads(db.db.execute("SELECT payload FROM records WHERE kind='opportunity_state'").fetchone()[0])
        assert status['technical_projection_status'] == 'CURRENT' and status['opportunity_sync_status'] == 'CURRENT'
        assert after['result'] == 'NO_MATCH' and after['configuration_fingerprint'] == updated.fingerprint()


def test_failed_post_settings_sync_preserves_stale_state_and_reports_failure(tmp_path, monkeypatch):
    import json
    import argus.opportunities as opportunity_service
    from argus.config import ScreeningConfig
    with Store(tmp_path / 'settings_sync_failure.sqlite') as db:
        with db.transaction():
            db.put_record('opportunity_state', 'prior', {'id': 'prior', 'instrument_id': 'A', 'timeframe': '1d',
                'mode': 'combined', 'lifecycle': 'ACTIVE', 'result': 'MATCH', 'conditions': []})
        def fail(*args, **kwargs): raise RuntimeError('simulated internal error')
        monkeypatch.setattr(opportunity_service, 'sync_configured_opportunities', fail)
        updated = AppConfig(screening=ScreeningConfig(mode='weighted', weighted_score_min=75))
        result = save_settings(db, updated)
        assert result['technical_projection_status'] == 'CURRENT'
        assert result['opportunity_sync_status'] == 'RECOMPUTATION_REQUIRED'
        assert 'simulated internal error' not in result['opportunity_sync_error']
        state = json.loads(db.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' AND id='prior'").fetchone()[0])
        assert state['result'] == 'INSUFFICIENT_DATA' and state['lifecycle'] == 'STALE'
        assert AppConfig.model_validate_json(db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()[0]).fingerprint() == updated.fingerprint()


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


def test_rebuild_sync_failure_keeps_opportunity_status_incomplete(tmp_path, monkeypatch):
    from datetime import date
    import argus.opportunities as opportunity_service
    from argus.providers import FixtureProvider
    from argus.technical_repository import TechnicalRepository
    from argus.temporal import fixture_calendar, expected_intervals
    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    candles = FixtureProvider().session_candles('A', '1d', expected_intervals(sessions, '1d', 'A')[:201])
    with Store(tmp_path / 'sync_failed.sqlite') as db:
        with db.transaction():
            db.put_instrument({'id': 'A'})
            for session in sessions:
                db.put_record('market_session', session.session_id, session.model_dump(mode='json'))
            for candle in candles:
                db.put_candle(candle)
        TechnicalRepository(db, sessions).restore('A', '1d', as_of=datetime.fromisoformat(candles[-1]['available_at']))
        save_settings(db, AppConfig(rvol_threshold=2))
        def fail(*args, **kwargs): raise RuntimeError('synthetic sync failure')
        monkeypatch.setattr(opportunity_service, 'sync_opportunities', fail)
        with pytest.raises(RuntimeError, match='synthetic sync failure'):
            recompute_technical(db)
        status = projection_status(db)
        assert status['technical_projection_status'] == 'CURRENT'
        assert status['opportunity_sync_status'] == 'RECOMPUTATION_REQUIRED'


def test_settings_change_invalidates_opportunities_and_recompute_restores_and_logs_history(tmp_path):
    from datetime import date
    import json
    from decimal import Decimal
    from argus.alerts import query_alerts
    from argus.config import FundamentalPolicies, RankingConfig
    from argus.financial_fixtures import SYNTHETIC_SCREENING_POLICIES, synthetic_observations
    from argus.fundamental_service import ingest_financial_observations
    from argus.opportunities import sync_opportunities
    from argus.providers import FixtureProvider
    from argus.settings import settings_history
    from argus.technical_repository import TechnicalRepository
    from argus.temporal import expected_intervals, fixture_calendar

    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    intervals = expected_intervals(sessions, '1d', 'A')[:201]
    candles = FixtureProvider().session_candles('A', '1d', intervals)
    for candle in candles:
        candle.update(open=100, high=100, low=100, close=100, volume=100)
    candles[-1].update(open=120, high=120, low=120, close=120, volume=250)
    signal_at = datetime.fromisoformat(candles[-1]['available_at'])

    config = AppConfig(
        opportunity_expiry_seconds=300,
        fundamental_policies=FundamentalPolicies(**SYNTHETIC_SCREENING_POLICIES),
        ranking=RankingConfig(minimum_coverage=Decimal('0.8')),
    )

    with Store(tmp_path / 'full_settings_lifecycle.sqlite') as db:
        with db.transaction():
            db.put_record('settings', 'current', config.model_dump(mode='json'))
            db.put_record('settings_version', config.fingerprint(), config.model_dump(mode='json'))
            db.put_instrument({'id': 'A', 'sector': 'industrial', 'data_mode': 'SYNTHETIC'})
            for session in sessions:
                db.put_record('market_session', session.session_id, session.model_dump(mode='json'))
            for candle in candles:
                db.put_candle(candle)
        ingest_financial_observations(
            db,
            'A',
            synthetic_observations('A', 'complete'),
            as_of=signal_at,
            sector='industrial',
            symbol='A',
            config=config,
        )
        repo = TechnicalRepository(db, sessions, expiry_seconds=300)
        repo.restore('A', '1d', as_of=signal_at)
        sync_opportunities(db, as_of=signal_at, mode='combined')

        # Changing technical policy invalidates persisted opportunity_state to STALE and emits STALE_DATA_WARNING
        changed = config.model_copy(update={'rvol_threshold': 2.0})
        save_settings(db, changed)
        stale_opp = json.loads(db.db.execute("SELECT payload FROM records WHERE kind='opportunity_state'").fetchone()[0])
        assert stale_opp['lifecycle'] == 'STALE'
        assert stale_opp['result'] == 'INSUFFICIENT_DATA'
        assert query_alerts(db, alert_type='STALE_DATA_WARNING')['total'] >= 1

        # Recomputing restores technical, re-evaluates fundamentals, and re-syncs opportunity_state to ACTIVE/MATCH
        meta = recompute_technical(db)
        assert meta['technical_projection_status'] == 'CURRENT'
        restored_opp = json.loads(db.db.execute("SELECT payload FROM records WHERE kind='opportunity_state'").fetchone()[0])
        assert restored_opp['lifecycle'] == 'ACTIVE'
        assert restored_opp['result'] == 'MATCH'

        hist = settings_history(db)
        assert hist['total'] == 1
        assert hist['records'][0]['current'] == changed.fingerprint()
        assert hist['records'][0]['previous'] == config.fingerprint()
        assert hist['records'][0]['current_config'] is not None
