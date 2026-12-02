from datetime import date, datetime, timedelta
import sqlite3
import pytest

from argus.providers import FixtureProvider
from argus.storage import Store
from argus.technical_repository import TechnicalRepository, classify_lifecycle
from argus.temporal import expected_intervals, fixture_calendar


def inputs():
    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    intervals = expected_intervals(sessions, '1d', 'A')[:202]
    rows = FixtureProvider().session_candles('A', '1d', intervals)
    for row in rows:
        row.update(open=100, high=100, low=100, close=100, volume=100)
    rows[200].update(open=120, high=120, low=120, close=120, volume=150)
    return sessions, rows


def when(row):
    return datetime.fromisoformat(row['available_at'])


def test_restart_and_new_bar_are_idempotent(tmp_path):
    sessions, rows = inputs()
    path = tmp_path / 'state.sqlite'
    with Store(path) as store:
        with store.transaction():
            store.put_instrument({'id':'A'})
        repository = TechnicalRepository(store, sessions)
        for row in rows[:201]:
            repository.process(row, as_of=when(row))
        before = repository.active('A','1d')
        assert len(before['active_events']) == 2
        assert len(before['active_opportunities']) == 1
        opportunity = next(iter(before['active_opportunities'].values()))
        assert opportunity['lifecycle_status'] == 'EXPIRY_POLICY_UNSET'
        assert opportunity['freshness'] == 'UNKNOWN' and opportunity['expires_at'] is None
        prior_history = repository.history('A','1d')
    with Store(path) as store:
        repository = TechnicalRepository(store, sessions)
        restored = repository.restore('A','1d',as_of=when(rows[200]))
        assert restored == before
        assert repository.process(rows[200], as_of=when(rows[200]))['status'] == 'DUPLICATE'
        assert repository.history('A','1d') == prior_history
        result = repository.process(rows[201], as_of=when(rows[201]))
        assert result['status'] == 'VALID'
        assert result['projection']['snapshot']['candle_start'] == rows[201]['start']


def test_revision_retracts_opportunity_and_is_idempotent(tmp_path):
    sessions, rows = inputs()
    with Store(tmp_path/'state.sqlite') as store:
        with store.transaction():
            store.put_instrument({'id':'A'})
        repository = TechnicalRepository(store,sessions)
        for row in rows[:201]:
            repository.process(row,as_of=when(row))
        correction = dict(rows[200], revision=2, open=100,high=100,low=100,close=100,
                          available_at=(when(rows[200])+timedelta(minutes=1)).isoformat())
        changed = repository.process(correction,as_of=when(correction))
        assert changed['status'] == 'REBUILT'
        assert changed['projection']['active_events'] == {}
        assert changed['projection']['active_opportunities'] == {}
        history = repository.history('A','1d')
        assert sum(x['action']=='RETRACT' and x['object_type']=='EVENT' for x in history) == 2
        assert sum(x['action']=='RETRACT' and x['object_type']=='OPPORTUNITY' for x in history) == 1
        assert repository.process(correction,as_of=when(correction))['status']=='DUPLICATE'
        assert repository.history('A','1d') == history
        assert store.count('candles') == 202


def test_no_signal_change_and_future_data_never_used(tmp_path):
    sessions, rows = inputs()
    with Store(tmp_path/'state.sqlite') as store:
        with store.transaction():
            store.put_instrument({'id':'A'})
        repository=TechnicalRepository(store,sessions)
        for row in rows[:201]:
            repository.process(row,as_of=when(row))
        before=repository.history('A','1d')
        correction=dict(rows[0], revision=2, available_at=(when(rows[200])+timedelta(minutes=1)).isoformat())
        repository.process(correction, as_of=when(correction))
        assert repository.history('A','1d') == before
        with pytest.raises(ValueError,match='not yet available'):
            repository.process(rows[201],as_of=when(rows[200]))


def test_changed_but_still_valid_opportunity_gets_linked_revision(tmp_path):
    sessions, rows = inputs()
    with Store(tmp_path/'state.sqlite') as store:
        with store.transaction(): store.put_instrument({'id':'A'})
        repository = TechnicalRepository(store,sessions)
        for row in rows[:201]:
            repository.process(row,as_of=when(row))
        previous = repository.active('A','1d')
        opportunity_id = next(iter(previous['active_opportunities']))
        correction = dict(rows[200], revision=2, open=121,high=121,low=121,close=121,
                          available_at=(when(rows[200])+timedelta(minutes=1)).isoformat())
        result = repository.process(correction,as_of=when(correction))
        assert opportunity_id in result['projection']['active_opportunities']
        history = repository.history('A','1d')
        revision = next(x for x in history if x['object_type']=='OPPORTUNITY'
                        and x['action']=='REVISE')
        assert revision['object_id']==opportunity_id
        assert revision['cause']['available_at']==correction['available_at']


def test_rollback_leaves_durable_and_memory_state_consistent(tmp_path, monkeypatch):
    sessions, rows=inputs()
    with Store(tmp_path/'state.sqlite') as store:
        with store.transaction(): store.put_instrument({'id':'A'})
        repository=TechnicalRepository(store,sessions)
        repository.process(rows[0],as_of=when(rows[0]))
        previous=repository.active('A','1d')
        original=repository._write_projection
        def fail(*args):
            original(*args)
            raise sqlite3.OperationalError('fixture failure')
        monkeypatch.setattr(repository,'_write_projection',fail)
        with pytest.raises(sqlite3.OperationalError):
            repository.process(rows[1],as_of=when(rows[1]))
        assert store.count('candles') == 1
        assert repository.active('A','1d') == previous
        monkeypatch.setattr(repository,'_write_projection',original)
        assert repository.process(rows[1],as_of=when(rows[1]))['status']=='VALID'
        assert store.count('candles') == 2


def test_gap_invalidates_readiness_and_marks_opportunity_stale(tmp_path):
    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    intervals = expected_intervals(sessions, '1d', 'A')[:203]
    rows = FixtureProvider().session_candles('A', '1d', intervals)
    for row in rows:
        row.update(open=100, high=100, low=100, close=100, volume=100)
    rows[200].update(open=120,high=120,low=120,close=120,volume=150)
    with Store(tmp_path/'state.sqlite') as store:
        with store.transaction(): store.put_instrument({'id':'A'})
        repository=TechnicalRepository(store,sessions)
        for row in rows[:201]:
            repository.process(row,as_of=when(row))
        assert len(repository.active('A','1d')['active_opportunities']) == 1
        result=repository.process(rows[202],as_of=when(rows[202]))
        assert result['projection']['snapshot']['sma']['200'] is None
        retained = next(iter(result['projection']['active_opportunities'].values()))
        assert retained['lifecycle_status'] == 'STALE' and retained['freshness'] == 'STALE'
        assert any(x['action']=='REVISE' and x['lifecycle_status']=='STALE' and x['object_type']=='OPPORTUNITY'
                   for x in repository.history('A','1d'))
        # Backfilled data is only available later; rebuilding must recover
        # the original signal without inventing an approved expiry policy.
        backfill_at = when(rows[202]) + timedelta(minutes=1)
        backfill = dict(rows[201], available_at=backfill_at.isoformat())
        recovered = repository.process(backfill, as_of=backfill_at)
        restored = next(iter(recovered['projection']['active_opportunities'].values()))
        assert restored['lifecycle_status'] == 'EXPIRY_POLICY_UNSET'
        assert restored['freshness'] == 'UNKNOWN'


def test_lifecycle_policy_is_explicit_and_uses_as_of():
    from datetime import timezone
    available = datetime(2024,1,1,tzinfo=timezone.utc)
    assert classify_lifecycle(available,available)['lifecycle_status'] == 'EXPIRY_POLICY_UNSET'
    assert classify_lifecycle(available,available,expiry_seconds=60)['lifecycle_status'] == 'ACTIVE'
    assert classify_lifecycle(available,available+timedelta(seconds=60),expiry_seconds=60)['lifecycle_status'] == 'EXPIRED'
    assert classify_lifecycle(available,available,stale=True)['lifecycle_status'] == 'STALE'
    assert classify_lifecycle(available,available,historical=True)['lifecycle_status'] == 'HISTORICAL'
    assert classify_lifecycle(available,available,retracted=True)['lifecycle_status'] == 'RETRACTED'
    with pytest.raises(ValueError): classify_lifecycle(available,available-timedelta(seconds=1))
    with pytest.raises(ValueError): classify_lifecycle(available,available,expiry_seconds=0)


def test_expiry_persists_and_policy_change_requires_migration(tmp_path):
    sessions, rows = inputs()
    with Store(tmp_path/'state.sqlite') as store:
        with store.transaction(): store.put_instrument({'id':'A'})
        repository = TechnicalRepository(store, sessions, expiry_seconds=60)
        for row in rows[:201]: repository.process(row, as_of=when(row))
        current = next(iter(repository.active('A','1d')['active_opportunities'].values()))
        assert current['lifecycle_status'] == 'ACTIVE'
        expired = repository.advance_clock('A','1d',as_of=when(rows[200])+timedelta(seconds=60))
        assert next(iter(expired['active_opportunities'].values()))['lifecycle_status'] == 'EXPIRED'
        assert any(item['action']=='REVISE' and item['lifecycle_status']=='EXPIRED'
                   and item['cause']['type']=='CLOCK' for item in repository.history('A','1d'))
        with pytest.raises(ValueError, match='expiry policy mismatch'):
            TechnicalRepository(store,sessions).restore('A','1d',as_of=when(rows[201]))
