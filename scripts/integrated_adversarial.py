"""Synthetic restart/correction/settings acceptance; no real market data or orders.

Run as `python -m scripts.integrated_adversarial`. Existing source DB is read-only;
all mutations occur on two temporary SQLite backup copies.
"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
from time import perf_counter

from argus.config import AppConfig
from argus.live import LiveFeedBoundary
from argus.product import opportunities
from argus.settings import projection_status, save_settings
from argus.storage import Store
from scripts.correction_restart_workload import run


def canonical_hash(db):
    h=hashlib.sha256()
    for row in db.db.execute("SELECT kind,id,payload FROM records WHERE kind IN "
            "('technical_state','technical_history','fundamental_snapshot','settings','settings_version','alert_ack') ORDER BY kind,id"):
        h.update(json.dumps(row,separators=(',',':')).encode())
    for row in db.db.execute('SELECT instrument_id,timeframe,start,revision,payload FROM candles WHERE revision>1 ORDER BY instrument_id,timeframe,start,revision'):
        h.update(json.dumps(row,separators=(',',':')).encode())
    return h.hexdigest()


def scenario(source, target, restart):
    # Existing end-to-end repository replay: price and volume corrections with
    # duplicate suppression, including optional restart halfway through.
    correction=run(source,target,restart)
    db=Store(target)
    try:
        assert db.count('instruments') >= 500
        contexts=db.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_state'").fetchone()[0]
        assert contexts >= 2000
        before=db.count('records')
        try:
            with db.transaction():
                db.put_record('acceptance_probe','rollback',{'data_mode':'SYNTHETIC'})
                raise RuntimeError('synthetic forced transaction failure')
        except RuntimeError:
            pass
        assert db.count('records')==before
        try:
            AppConfig(rvol_threshold=-1)
        except ValueError:
            pass
        else:
            raise AssertionError('invalid policy accepted')
        meta=save_settings(db,AppConfig(rvol_threshold=2))
        assert meta['technical_projection_status']=='RECOMPUTATION_REQUIRED'
        # Acknowledgement records must survive reopening; this synthetic record
        # refers to an existing history entry, not an invented alert.
        alert=db.db.execute("SELECT id FROM records WHERE kind='technical_history' LIMIT 1").fetchone()
        if not alert: raise AssertionError('fixture has no underlying history')
        with db.transaction(): db.put_record('alert_ack',alert[0],{'acknowledged':True,'data_mode':'SYNTHETIC'})
        db.close()
        db=Store(target)
        assert projection_status(db)['technical_projection_status']=='RECOMPUTATION_REQUIRED'
        assert db.db.execute("SELECT 1 FROM records WHERE kind='alert_ack' AND id=?",(alert[0],)).fetchone()
        digest=canonical_hash(db)
    finally:
        db.close()
    # Use an explicit replay time: stale projections must not produce MATCH.
    rows=opportunities(target,mode='technical',limit=500,evaluation_at=datetime(2024,12,31,tzinfo=timezone.utc))
    assert not any(r['result']=='MATCH' for r in rows['records'])
    class Transport:
        def __init__(self): self.subscriptions=[]
        def connect(self): pass
        def subscribe(self,keys): self.subscriptions.append(keys)
        def close(self): pass
    transport=Transport(); feed=LiveFeedBoundary(transport,max_queue=1)
    assert feed.connect(['SYNTHETIC'])
    assert feed.enqueue({'mode':'SYNTHETIC'}) and not feed.enqueue({'mode':'SYNTHETIC'})
    assert feed.state=='STALE' and feed.gap
    feed.disconnect()
    assert feed.reconnect() and feed.gap and len(transport.subscriptions)==2
    feed.close()
    return {'canonical_hash':digest,'contexts':contexts,'corrections':correction['corrected_contexts'],
            'duplicate_corrections':correction['duplicate_corrections'],'retractions':correction['retractions'],
            'projection_after_settings':meta['technical_projection_status'],'feed_gap_after_reconnect':feed.gap}


def main():
    source=Path('data/closure_demo_500.sqlite')
    if not source.exists(): raise SystemExit('Missing synthetic demo database; create it first.')
    start=perf_counter()
    with tempfile.TemporaryDirectory(prefix='argus-integrated-',dir='data') as directory:
        uninterrupted=scenario(source,Path(directory)/'a.sqlite',False)
        interrupted=scenario(source,Path(directory)/'b.sqlite',True)
    assert uninterrupted==interrupted
    result={'status':'PASS_FOR_TESTED_SYNTHETIC_SCENARIOS','data_mode':'SYNTHETIC',
            'uninterrupted':uninterrupted,'interrupted':interrupted,'elapsed_seconds':round(perf_counter()-start,3),
            'covered':['12 price/volume correction contexts','duplicate correction suppression','retractions',
                       'restart during correction replay','rollback on forced transaction failure',
                       'invalid configuration rejected','settings invalidate projections','stale matches suppressed',
                       'acknowledgement persists across restart','bounded feed queue disconnect and resubscription'],
            'limitations':['Not a full integrated live-feed-to-scanner test; feed boundary is isolated',
                           'No historical gap recovery, financial revision or combined opportunity reevaluation',
                           'No scheduled closure, provisional/missing/negative-volume or out-of-order event injection here',
                           'Compares selected persisted domain tables, not every database byte',
                           'Synthetic fixture; no authentic provider or exchange verification']}
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
