"""Offline recovery orchestration; no authenticated provider call occurs."""
from datetime import datetime
import json
import pytest

from argus.live_coordinator import LiveRecoveryCoordinator
from argus.providers import ProviderError
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from argus.temporal import expected_intervals
from test_technical_repository import inputs


def prepare(store):
    sessions,rows=inputs()
    rows=rows[:201]
    with store.transaction():
        store.put_instrument({'id':'A'})
        for row in rows[:-1]: store.put_candle(row)
    repo=TechnicalRepository(store,sessions)
    repo.restore('A','1d',as_of=datetime.fromisoformat(rows[-2]['available_at']))
    return sessions,rows


def coordinator(store,sessions,rows,fetch,**kwargs):
    return LiveRecoveryCoordinator(store,sessions,{'NSE_EQ|A':'A'},['1d'],
        bounds=lambda iid,tf,event:(rows[-1]['start'],rows[-1]['end']),fetch=fetch,
        feed_connected=lambda:True,**kwargs)


def test_disconnect_persists_gap_and_recovery_matches_uninterrupted(tmp_path):
    with Store(tmp_path/'uninterrupted.sqlite') as direct, Store(tmp_path/'recovered.sqlite') as interrupted:
        sessions,rows=prepare(direct)
        prepare(interrupted)
        now=datetime.fromisoformat(rows[-1]['available_at'])
        reference=TechnicalRepository(direct,sessions).process(rows[-1],as_of=now)['projection']
        calls=[]
        def fetch(key,tf,start,end):
            calls.append((key,tf,start,end))
            return rows[-1:]
        co=coordinator(interrupted,sessions,rows,fetch)
        gap=co.on_gap({'status':'RECOVERY_REQUIRED','reason':'DISCONNECT','instrument_keys':('NSE_EQ|A',)})
        assert len(gap)==1 and interrupted.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==1
        with pytest.raises(ValueError,match='authorization'): co.recover('A','1d',as_of=now)
        assert not calls
        projection=co.recover('A','1d',as_of=now,authorized=True)
        assert len(calls)==1 and projection==reference
        assert interrupted.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==0


def test_failed_or_incomplete_recovery_keeps_durable_stale_marker(tmp_path):
    with Store(tmp_path/'failure.sqlite') as store:
        sessions,rows=prepare(store)
        prior=TechnicalRepository(store,sessions).active('A','1d')
        now=datetime.fromisoformat(rows[-1]['available_at'])
        co=coordinator(store,sessions,rows,lambda *_:[])
        co.on_gap({'status':'RECOVERY_REQUIRED','instrument_keys':['NSE_EQ|A']})
        with pytest.raises(ValueError,match='missing'):
            co.recover('A','1d',as_of=now,authorized=True)
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==1
        assert TechnicalRepository(store,sessions).active('A','1d')==prior


def test_recovery_retries_are_bounded_and_sensitive_error_is_redacted(tmp_path):
    with Store(tmp_path/'rate.sqlite') as store:
        sessions,rows=prepare(store)
        attempts=[]; sleeps=[]
        def fetch(*_):
            attempts.append(1)
            raise ProviderError('RATE_LIMITED','SYNTHETIC_SECRET',retryable=True,retry_after=.2)
        co=coordinator(store,sessions,rows,fetch,max_attempts=2,sleep=sleeps.append)
        co.on_gap({'status':'RECOVERY_REQUIRED','instrument_keys':['NSE_EQ|A']})
        with pytest.raises(ProviderError) as error:
            co.recover('A','1d',as_of=rows[-1]['available_at'],authorized=True)
        assert len(attempts)==2 and sleeps==[.2]
        assert 'SYNTHETIC_SECRET' not in str(error.value)
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==1


def test_invalid_mapping_or_unaligned_interval_never_creates_gap(tmp_path):
    with Store(tmp_path/'invalid.sqlite') as store:
        sessions,rows=prepare(store)
        co=coordinator(store,sessions,rows,lambda *_:rows[-1:])
        with pytest.raises(ValueError,match='unmapped'):
            co.on_gap({'status':'RECOVERY_REQUIRED','instrument_keys':['NSE_EQ|UNKNOWN']})
        bad=LiveRecoveryCoordinator(store,sessions,{'NSE_EQ|A':'A'},['1d'],
            bounds=lambda *_:(rows[-1]['start'],'2026-01-01T00:00:00+00:00'),fetch=lambda *_:[])
        with pytest.raises(ValueError,match='boundaries'):
            bad.on_gap({'status':'RECOVERY_REQUIRED','instrument_keys':['NSE_EQ|A']})
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==0


def test_marking_multiple_contexts_is_atomic_on_storage_failure(tmp_path):
    import sqlite3
    with Store(tmp_path/'atomic.sqlite') as store:
        sessions,rows=prepare(store)
        interval=expected_intervals(sessions,'5m','A')[-1]
        bounds={'1d':(rows[-1]['start'],rows[-1]['end']),
                '5m':(interval['start'],interval['end'])}
        co=LiveRecoveryCoordinator(store,sessions,{'NSE_EQ|A':'A'},['1d','5m'],
                                    bounds=lambda iid,tf,event:bounds[tf],fetch=lambda *_:[])
        store.db.execute("CREATE TRIGGER reject_gap BEFORE INSERT ON records WHEN NEW.kind='feed_gap' AND NEW.id LIKE '%5m%' BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        with pytest.raises(sqlite3.IntegrityError):
            co.on_gap({'status':'RECOVERY_REQUIRED','instrument_keys':['NSE_EQ|A']})
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==0


def test_disconnect_cannot_clear_gap_before_reconnection(tmp_path):
    with Store(tmp_path/'disconnected.sqlite') as store:
        sessions,rows=prepare(store)
        co=LiveRecoveryCoordinator(store,sessions,{'NSE_EQ|A':'A'},['1d'],
            bounds=lambda *_:(rows[-1]['start'],rows[-1]['end']),fetch=lambda *_:rows[-1:])
        co.on_gap({'status':'RECOVERY_REQUIRED','instrument_keys':['NSE_EQ|A']})
        with pytest.raises(ValueError,match='connection'):
            co.recover('A','1d',as_of=rows[-1]['available_at'],authorized=True)
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==1


def test_actual_stream_callback_marks_gap_and_recovery_waits_for_reconnect(tmp_path):
    from argus.live import UpstoxV3Stream
    from argus.providers import AuthorizedFeedEndpoint
    class Provider:
        def authorize_market_feed(self,*,operator_authorized):
            assert operator_authorized
            return AuthorizedFeedEndpoint('wss://fixture.upstox.com/fixture')
    connection={'active':False}
    class Socket:
        def send(self,data): pass
        def recv(self,timeout):
            connection['active']=False
            raise ConnectionError('synthetic disconnection')
        def close(self): connection['active']=False
    def connect(*_):
        connection['active']=True
        return Socket()
    class Decoder:
        def decode(self,payload): return {}
    with Store(tmp_path/'stream.sqlite') as store:
        sessions,rows=prepare(store)
        co=LiveRecoveryCoordinator(store,sessions,{'NSE_EQ|A':'A'},['1d'],
            bounds=lambda *_:(rows[-1]['start'],rows[-1]['end']),fetch=lambda *_:rows[-1:],
            feed_connected=lambda:connection['active'])
        stream=UpstoxV3Stream(Provider(),Decoder(),connector=connect,gap_recovery=co.on_gap)
        assert stream.connect(['NSE_EQ|A'],operator_authorized=True)
        assert stream.poll_once()=='FEED_ERROR' and stream.state=='STALE'
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==1
        with pytest.raises(ValueError,match='connection'):
            co.recover('A','1d',as_of=rows[-1]['available_at'],authorized=True)
        assert stream.reconnect(operator_authorized=True)
        assert stream.state=='STALE'  # reconnection alone cannot certify continuity
        co.recover('A','1d',as_of=rows[-1]['available_at'],authorized=True)
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==0
        assert stream.gap  # feed remains explicitly unverified
        stream.close()
