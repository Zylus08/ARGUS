from datetime import date, datetime, timezone

import pytest

from argus import live_cli
from argus.storage import Store
from argus.temporal import fixture_calendar


def test_cli_requires_explicit_authorization_before_provider_access(monkeypatch, capsys):
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN', 'test-token-do-not-print')
    monkeypatch.setattr(live_cli, 'UpstoxProvider', lambda *_: pytest.fail('unexpected provider construction'))
    with pytest.raises(SystemExit) as error:
        live_cli.main(['--database', 'unused.sqlite', '--instrument', 'A', '--max-steps', '2', '--timeframe', '1d'])
    assert error.value.code == 2
    assert 'test-token-do-not-print' not in capsys.readouterr().err


def test_cli_rejects_synthetic_calendar_before_provider_access(tmp_path, monkeypatch, capsys):
    path = tmp_path / 'fixture.sqlite'
    session = fixture_calendar(date(2024, 1, 2), date(2024, 1, 2))[0]
    with Store(path) as store:
        with store.transaction():
            store.put_record('market_session', session.session_id, session.model_dump(mode='json'))
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN', 'test-token-do-not-print')
    monkeypatch.setattr(live_cli, 'UpstoxProvider', lambda *_: pytest.fail('unexpected provider construction'))
    with pytest.raises(SystemExit) as error:
        live_cli.main(['--authorized', '--database', str(path), '--instrument', 'A', '--max-steps', '2', '--timeframe', '1d'])
    assert error.value.code == 1
    assert 'test-token-do-not-print' not in capsys.readouterr().err


def test_cli_calls_bounded_driver_only_after_validation(monkeypatch, capsys):
    calls = []
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN', 'test-token-do-not-print')
    monkeypatch.setattr(live_cli, 'load_runtime_inputs', lambda *_: (['calendar'], {'NSE_EQ|A': 'A'}))
    monkeypatch.setattr(live_cli, 'UpstoxProvider', lambda token: object())
    monkeypatch.setattr(live_cli, 'UpstoxV3Stream', lambda *args, **kwargs: object())
    class Service:
        def __init__(self, *args, **kwargs): pass
        def run(self, stream, keys, **kwargs): calls.append((keys, kwargs))
    monkeypatch.setattr(live_cli, 'LiveMarketService', Service)
    live_cli.main(['--authorized', '--database', 'unused.sqlite', '--instrument', 'A', '--max-steps', '2', '--timeframe', '1d'])
    assert calls[0][0] == ['NSE_EQ|A']
    assert calls[0][1]['operator_authorized'] is True and calls[0][1]['max_steps'] == 2
    assert 'test-token-do-not-print' not in capsys.readouterr().out


def _authorized_db(path, *, mapping_updates=None, duplicate_calendar=False):
    session = fixture_calendar(date(2024, 1, 2), date(2024, 1, 2))[0].model_dump(mode='json')
    session['provenance'].update(data_mode='AUTHORIZED_HISTORICAL', verification='VALID')
    mapping = {'id': 'mapping-a', 'instrument_id': 'A', 'provider_key': 'NSE_EQ|A',
               'provider': 'upstox', 'status': 'VALID',
               'valid_from': '2024-01-01T00:00:00+00:00', 'valid_to': '2024-01-03T00:00:00+00:00',
               'provenance': {'data_mode': 'AUTHORIZED_HISTORICAL', 'verification': 'VALID'}}
    mapping.update(mapping_updates or {})
    with Store(path) as store:
        with store.transaction():
            store.put_instrument({'id': 'A', 'data_mode': 'AUTHORIZED_HISTORICAL'})
            store.put_mapping(mapping)
            store.put_record('market_session', session['session_id'], session)
            if duplicate_calendar:
                duplicate = dict(session, session_id='duplicate')
                store.put_record('market_session', 'duplicate', duplicate)
    return datetime(2024, 1, 2, 6, tzinfo=timezone.utc)


def test_runtime_inputs_accept_only_verified_current_upstox_mapping(tmp_path):
    path = tmp_path / 'valid.sqlite'
    now = _authorized_db(path)
    sessions, mapping = live_cli.load_runtime_inputs(path, ['A'], now=now)
    assert len(sessions) == 1 and mapping == {'NSE_EQ|A': 'A'}


@pytest.mark.parametrize('updates', [
    {'provider': 'another-provider'}, {'status': 'UNVERIFIED'},
    {'valid_to': '2024-01-02T06:00:00+00:00'},
    {'valid_from': '2024-01-02T06:00:01+00:00'},
    {'valid_from': '2024-01-01T00:00:00'},
    {'valid_from': None},
    {'provenance': {'data_mode': 'AUTHORIZED_HISTORICAL', 'verification': 'UNVERIFIED'}},
    {'provenance': {'data_mode': 'SYNTHETIC', 'verification': 'VALID'}},
])
def test_runtime_inputs_reject_untrusted_or_outdated_mapping(tmp_path, updates):
    path = tmp_path / 'invalid.sqlite'
    now = _authorized_db(path, mapping_updates=updates)
    with pytest.raises(ValueError, match='authorized provider mapping'):
        live_cli.load_runtime_inputs(path, ['A'], now=now)


def test_runtime_inputs_reject_duplicate_calendar(tmp_path):
    path = tmp_path / 'ambiguous.sqlite'
    now = _authorized_db(path, duplicate_calendar=True)
    with pytest.raises(ValueError, match='ambiguous sessions'):
        live_cli.load_runtime_inputs(path, ['A'], now=now)


def test_cli_repairs_durable_screening_marker_without_provider_or_token(tmp_path, monkeypatch):
    path = tmp_path / 'repair.sqlite'
    with Store(path) as store:
        with store.transaction():
            store.put_record('feed_issue', 'opportunity_sync_required', {'code': 'OPPORTUNITY_SYNC_REQUIRED'})
    monkeypatch.delenv('UPSTOX_ACCESS_TOKEN', raising=False)
    monkeypatch.setattr(live_cli, 'UpstoxProvider', lambda *_: pytest.fail('unexpected provider construction'))
    live_cli.main(['--authorized', '--repair-screening', '--database', str(path)])
    with Store(path) as store:
        assert not store.db.execute("SELECT 1 FROM records WHERE kind='feed_issue' AND id='opportunity_sync_required'").fetchone()


def test_cli_failed_screening_repair_keeps_marker(tmp_path, monkeypatch):
    import argus.opportunities as opportunity_service
    path = tmp_path / 'failed-repair.sqlite'
    with Store(path) as store:
        with store.transaction():
            store.put_record('feed_issue', 'opportunity_sync_required', {'code': 'OPPORTUNITY_SYNC_REQUIRED'})
    def fail(*args, **kwargs): raise RuntimeError('fixture failure')
    monkeypatch.setattr(opportunity_service, 'sync_opportunities', fail)
    with pytest.raises(SystemExit) as error:
        live_cli.main(['--authorized', '--repair-screening', '--database', str(path)])
    assert error.value.code == 1
    with Store(path) as store:
        assert store.db.execute("SELECT 1 FROM records WHERE kind='feed_issue' AND id='opportunity_sync_required'").fetchone()
