from datetime import datetime, timedelta, timezone
import json

from argus.live_health import verified_live_health
from argus.product import opportunities
from argus.storage import Store


def test_authenticated_mode_projection_fails_closed_without_current_verified_health(tmp_path):
    path=tmp_path/'health.sqlite'
    now=datetime.now(timezone.utc)
    stamp=now.isoformat()
    # Fabricated test input only; no authenticated connection is claimed.
    signal={'instrument_id':'A','timeframe':'5m','available_at':stamp,'status':'VALID',
            'data_mode':'AUTHORIZED_LIVE','trend':{'50/200':'BULLISH'},'volume_confirmation':'CONFIRMED',
            'events':[{'pair':'5/20','direction':'BULLISH','event_id':'fixture'}]}
    with Store(path) as db:
        with db.transaction():
            db.put_record('technical_state','a',{'instrument_id':'A','timeframe':'5m','as_of':stamp,'snapshot':signal,
                'active_opportunities':{'a':{'signal':signal,'lifecycle_status':'ACTIVE'}}})
        assert not verified_live_health(db,now)
    first=opportunities(path,mode='technical',evaluation_at=now)['records'][0]
    assert first['lifecycle']=='STALE' and first['result']=='INSUFFICIENT_DATA'
    health={'state':'CONNECTED','verified':True,'gap_persistence_ok':True,'heartbeat_at':stamp,
            'valid_until':(now+timedelta(seconds=30)).isoformat()}
    with Store(path) as db:
        with db.transaction(): db.put_record('feed_health','current',health)
        assert verified_live_health(db,now)
        assert not verified_live_health(db,now+timedelta(seconds=31))
    assert opportunities(path,mode='technical',evaluation_at=now)['records'][0]['result']=='MATCH'
    assert opportunities(path,mode='technical',evaluation_at=now+timedelta(seconds=31))['records'][0]['lifecycle']=='STALE'
