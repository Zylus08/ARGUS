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
            'valid_until':(now+timedelta(seconds=30)).isoformat(),'data_mode':'AUTHORIZED_LIVE'}
    with Store(path) as db:
        with db.transaction(): db.put_record('feed_health','current',health)
        assert verified_live_health(db,now)
        assert not verified_live_health(db,now+timedelta(seconds=31))
    from argus.live_owner import LiveOwnerLock
    owner=LiveOwnerLock(path)
    owner.acquire()
    try:
        health['owner_token']=owner.token
        with Store(path) as db:
            with db.transaction(): db.db.execute("UPDATE records SET payload=? WHERE kind='feed_health' AND id='current'",(json.dumps(health),))
        assert opportunities(path,mode='technical',evaluation_at=now)['records'][0]['result']=='MATCH'
        assert opportunities(path,mode='technical',evaluation_at=now+timedelta(seconds=31))['records'][0]['lifecycle']=='STALE'
    finally:
        owner.close()
    assert opportunities(path,mode='technical',evaluation_at=now)['records'][0]['lifecycle']=='STALE'
    from argus.live_health import read_feed_health
    with Store(path) as db:
        assert not read_feed_health(db,now)['verified_live']


def test_owner_process_death_immediately_invalidates_live_lock(tmp_path):
    import os, subprocess, sys
    from argus.live_owner import owner_is_running
    path=tmp_path/'cross_process.sqlite'
    with Store(path): pass
    code=('import sys,time; from argus.live_owner import LiveOwnerLock; '
          'owner=LiveOwnerLock(sys.argv[1]); owner.acquire(); print(owner.token,flush=True); time.sleep(60)')
    env=dict(os.environ)
    env['PYTHONPATH']=str(__import__('pathlib').Path(__file__).resolve().parents[1]/'src')
    process=subprocess.Popen([getattr(sys,'_base_executable',sys.executable),'-c',code,str(path)],stdout=subprocess.PIPE,text=True,env=env)
    try:
        token=process.stdout.readline().strip()
        assert len(token)==32 and owner_is_running(path,token)
    finally:
        process.kill(); process.wait(timeout=10)
        if process.stdout: process.stdout.close()
    assert not owner_is_running(path,token)
    from argus.live_owner import LiveOwnerLock
    replacement=LiveOwnerLock(path)
    replacement.acquire()
    try:
        assert owner_is_running(path,replacement.token)
        assert not owner_is_running(path,token)
    finally:
        replacement.close()
