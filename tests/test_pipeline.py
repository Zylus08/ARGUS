from datetime import datetime, timedelta, timezone

import pytest

from argus.pipeline import run_pipeline
from argus.providers import FixtureProvider, ProviderError
from argus.storage import Store


UTC = timezone.utc
T0 = datetime(2025, 1, 2, 3, 45, tzinfo=UTC)


def bar(offset=0, **changes):
    start = T0 + timedelta(minutes=offset)
    end = start + timedelta(minutes=5)
    candle = {'instrument_id': 'a', 'timeframe': '5m', 'session_id': 'fixture',
              'start': start.isoformat(), 'end': end.isoformat(), 'available_at': end.isoformat(),
              'open': 10, 'high': 12, 'low': 9, 'close': 11, 'volume': 100,
              'source': 'fixture', 'data_mode': 'SYNTHETIC', 'adjustment_basis': 'fixture',
              'revision': 1, 'finalized': True,
              'provenance': {'source': 'fixture', 'data_mode': 'SYNTHETIC',
                             'retrieved_at': '2025-01-03T00:00:00+00:00'}}
    return {**candle, **changes}


@pytest.fixture
def db(tmp_path):
    store = Store(tmp_path/'p.sqlite')
    with store.transaction():
        store.put_instrument({'id': 'a', 'data_mode': 'SYNTHETIC'})
    yield store
    store.close()


def test_windows_order_duplicates_and_revisions(db):
    windows = [(T0, T0 + timedelta(minutes=10)), (T0 + timedelta(minutes=10), T0 + timedelta(minutes=20))]
    replies = iter([[bar(5), bar(0)], [bar(5), bar(10), bar(10, revision=2, close=10)]])
    result = run_pipeline(db, lambda *_: next(replies), lambda x: x, windows, lambda _: True,
                          audit=lambda rows: {'status': 'fixture_only', 'records': len(rows)})
    assert result['inserted'] == 4 and result['duplicates'] == 1
    assert result['coverage_status'] == 'AUDITED' and db.count('candles') == 4
    # Re-running an identical window does not add data.
    again = run_pipeline(db, lambda *_: [bar(0)], lambda x: x, windows[:1], lambda _: True)
    assert again['duplicates'] == 1 and again['coverage_status'] == 'UNVERIFIED'


def test_rejects_invalid_session_and_values(db):
    rows = [bar(), bar(5, high=1), bar(10), bar(15, provenance={})]
    result = run_pipeline(db, lambda *_: rows, lambda x: x, [(T0, T0+timedelta(days=1))],
                          lambda row: row['start'] != bar(10)['start'])
    assert result['rejected'] == 3 and result['inserted'] == 1
    assert result['windows'][0]['status'] == 'PARTIAL'


def test_rate_limit_retry_and_auth_failure(db):
    calls = []
    sleeps = []
    def request(*_):
        calls.append(1)
        if len(calls) == 1:
            raise ProviderError('RATE_LIMITED', 'synthetic', retryable=True, retry_after=.5)
        return [bar()]
    result = run_pipeline(db, request, lambda x: x, [(T0, T0+timedelta(days=1))], lambda _: True,
                          backoff_seconds=.1, sleep=sleeps.append)
    assert result['inserted'] == 1 and result['windows'][0]['attempts'] == 2 and sleeps == [.5]
    def denied(*_):
        raise ProviderError('AUTHENTICATION_FAILED', 'synthetic')
    failure = run_pipeline(db, denied, lambda x: x, [(T0, T0+timedelta(days=1))], lambda _: True)
    assert failure['windows'][0]['error'] == 'AUTHENTICATION_FAILED'
    assert failure['windows'][0]['attempts'] == 1 and failure['status'] == 'PARTIAL'


def test_interrupted_window_resume_and_conflict_rollback(db):
    window = [(T0, T0+timedelta(days=1))]
    def disconnected(*_):
        raise ConnectionError('sensitive details must not be recorded')
    failed = run_pipeline(db, disconnected, lambda x: x, window, lambda _: True, attempts=2, sleep=lambda _: None)
    assert failed['windows'][0]['error'] == 'TRANSIENT' and db.count('candles') == 0
    assert 'sensitive' not in str(failed)
    assert run_pipeline(db, lambda *_: [bar()], lambda x: x, window, lambda _: True)['inserted'] == 1
    # New record must roll back when the existing revision conflicts.
    result = run_pipeline(db, lambda *_: [bar(-5), bar(close=10)], lambda x: x, window, lambda _: True)
    assert result['windows'][0]['error'] == 'REVISION_IDENTITY_CONFLICT' and db.count('candles') == 1


def test_fixture_provider_to_normalization_to_persistence(db):
    """The calendar here is explicitly artificial; this is not market validation."""
    provider = FixtureProvider(seed=4)
    def request(start, end):
        return provider.historical('a', '1d', start.date(), (end-timedelta(days=1)).date())
    def normalize(payload):
        for row in payload:
            begin = datetime.fromisoformat(row['timestamp'])
            end = begin + timedelta(hours=6)
            yield {'instrument_id': row['instrument_id'], 'timeframe': row['timeframe'],
                   'session_id': f"fixture-{begin.date()}", 'start': begin.isoformat(),
                   'end': end.isoformat(), 'available_at': end.isoformat(),
                   **{k: row[k] for k in ('open', 'high', 'low', 'close', 'volume')},
                   'source': 'fixture', 'data_mode': 'SYNTHETIC', 'adjustment_basis': 'fixture',
                   'revision': 1, 'finalized': True,
                   'provenance': {'source': 'fixture', 'data_mode': 'SYNTHETIC',
                                  'retrieved_at': '2025-01-05T00:00:00+00:00'}}
    start = datetime(2025, 1, 2, tzinfo=UTC)
    result = run_pipeline(db, request, normalize, [(start, start+timedelta(days=2))],
                          lambda row: row['session_id'].startswith('fixture-'))
    assert result['inserted'] == 2 and result['coverage_status'] == 'UNVERIFIED'
    assert db.count('candles') == 2
