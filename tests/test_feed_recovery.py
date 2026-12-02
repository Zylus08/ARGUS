from datetime import datetime, timedelta
import pytest

from argus.feed_recovery import mark_gap, recover_gap
from argus.live_health import mark_gap_persistence_failure, read_feed_health, verified_live_health, write_feed_health
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from test_technical_repository import inputs


def test_recovery_is_atomic_and_requires_complete_calendar_coverage(tmp_path):
    sessions,rows=inputs()
    rows=rows[:201]
    path=tmp_path/'recovery.sqlite'
    with Store(path) as store:
        with store.transaction():
            store.put_instrument({'id':'A'})
            for row in rows: store.put_candle(row)
        repo=TechnicalRepository(store,sessions)
        as_of=datetime.fromisoformat(rows[-1]['available_at'])
        prior=repo.restore('A','1d',as_of=as_of)
        start=datetime.fromisoformat(rows[-1]['start']); end=datetime.fromisoformat(rows[-1]['end'])
        mark_gap(store,'A','1d',start=start,end=end)
        from argus.product import opportunities
        before=opportunities(path,mode='technical',evaluation_at=as_of)['records']
        assert before and all(x['lifecycle']=='STALE' and x['result']!='MATCH' for x in before)
        with pytest.raises(ValueError,match='authorization'):
            recover_gap(store,sessions,'A','1d',fetch=lambda *_:rows[-1:],as_of=as_of)
        with pytest.raises(ValueError,match='missing'):
            recover_gap(store,sessions,'A','1d',fetch=lambda *_:[],as_of=as_of,authorized=True)
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==1
        assert repo.active('A','1d')==prior
        result=recover_gap(store,sessions,'A','1d',fetch=lambda *_:rows[-1:],as_of=as_of,authorized=True)
        assert result['snapshot']['status']=='VALID'
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==0


def test_missing_bar_recovery_matches_uninterrupted_projection(tmp_path):
    sessions,rows=inputs(); rows=rows[:201]
    now=datetime.fromisoformat(rows[-1]['available_at'])
    paths=[tmp_path/'continuous.sqlite',tmp_path/'interrupted.sqlite']
    for path in paths:
        with Store(path) as store:
            with store.transaction():
                store.put_instrument({'id':'A'})
                for row in (rows if path==paths[0] else rows[:-1]): store.put_candle(row)
            repo=TechnicalRepository(store,sessions)
            repo.restore('A','1d',as_of=now if path==paths[0] else datetime.fromisoformat(rows[-2]['available_at']))
            if path==paths[1]:
                mark_gap(store,'A','1d',start=rows[-1]['start'],end=rows[-1]['end'])
                recover_gap(store,sessions,'A','1d',fetch=lambda *_:rows[-1:],as_of=now,authorized=True)
    with Store(paths[0]) as left, Store(paths[1]) as right:
        a=TechnicalRepository(left,sessions).active('A','1d')
        b=TechnicalRepository(right,sessions).active('A','1d')
        assert a==b


def test_disconnect_marks_gap_reconnects_and_recovery_clears_it(tmp_path):
    pytest.importorskip('google.protobuf')
    from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
    from argus.schema import MarketDataFeed_pb2 as schema
    from test_upstox_v3_offline import FakeProvider, FakeSocket
    from argus.product import opportunities
    sessions,rows=inputs(); rows=rows[:201]
    path=tmp_path/'network.sqlite'
    with Store(path) as store:
        with store.transaction():
            store.put_instrument({'id':'A'})
            for row in rows[:-1]: store.put_candle(row)
        repo=TechnicalRepository(store,sessions)
        before=datetime.fromisoformat(rows[-2]['available_at'])
        now=datetime.fromisoformat(rows[-1]['available_at'])
        repo.restore('A','1d',as_of=before)
        sockets=[]
        def connect(*_):
            sock=FakeSocket(b'\xff'); sockets.append(sock); return sock
        def gap(event):
            assert event['instrument_keys']==('PROVIDER|A',)
            mark_gap(store,'A','1d',start=rows[-1]['start'],end=rows[-1]['end'])
        stream=UpstoxV3Stream(FakeProvider(),SuppliedProtobufDecoder(schema),connector=connect,gap_recovery=gap)
        assert stream.connect(['PROVIDER|A'],operator_authorized=True)
        assert stream.poll_once()=='FEED_ERROR' and stream.state=='STALE'
        assert stream.reconnect(operator_authorized=True) and stream.state=='STALE'
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==1
        recovered=recover_gap(store,sessions,'A','1d',fetch=lambda *_:rows[-1:],as_of=now,authorized=True)
        assert recovered['snapshot']['status']=='VALID'
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]==0
        stream.close()


def test_feed_health_helpers_and_active_gap_gate(tmp_path):
    sessions,rows=inputs(); rows=rows[:201]
    path=tmp_path/'health_helpers.sqlite'
    now=datetime.fromisoformat(rows[-1]['available_at'])
    with Store(path) as store:
        with store.transaction():
            store.put_instrument({'id':'A'})
        write_feed_health(store,state='CONNECTED',verified=True,gap_persistence_ok=True,
                          heartbeat_at=now,valid_until=now+timedelta(seconds=60),subscriptions=['NSE_EQ|A'])
        assert verified_live_health(store,now) is True
        assert read_feed_health(store,now)['verified_live'] is True

        mark_gap(store,'A','1d',start=rows[-1]['start'],end=rows[-1]['end'])
        assert verified_live_health(store,now) is False
        status=read_feed_health(store,now)
        assert status['verified_live'] is False and status['active_gaps']==1

        mark_gap_persistence_failure(store,reason='simulated failure',now=now)
        assert verified_live_health(store,now) is False
        failed=read_feed_health(store,now)
        assert failed['state']=='STALE' and failed['gap_persistence_ok'] is False
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_issue'").fetchone()[0]==1
