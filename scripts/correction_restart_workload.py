"""Compare corrections with and without restart on copies of a 500-issuer fixture."""
from datetime import date, datetime, timezone
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
from time import perf_counter

from argus.artifacts import write_json
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from argus.temporal import fixture_calendar


def digest(db):
    hasher=hashlib.sha256()
    for table,sql in [('records',"SELECT kind,id,payload FROM records WHERE kind IN ('technical_state','technical_history','fundamental_snapshot','settings','settings_version','alert_ack') ORDER BY kind,id"),
                      ('revisions',"SELECT instrument_id,timeframe,start,revision,payload FROM candles WHERE revision>1 ORDER BY instrument_id,timeframe,start,revision")]:
        hasher.update(table.encode())
        for row in db.db.execute(sql): hasher.update(json.dumps(row,separators=(',',':')).encode())
    return hasher.hexdigest()


def run(source, target, interrupt):
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst: src.backup(dst)
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31))
    contexts=[(f'SYN-FIN-{i:04d}',tf) for i in (0,3,6) for tf in ('5m','15m','60m','1d')]
    stamp=datetime(2025,1,1,0,1,tzinfo=timezone.utc)
    db=Store(target); repo=TechnicalRepository(db,sessions,expiry_seconds=259200)
    untouched=repo.active('SYN-FIN-0009','1d')
    duplicates=0
    for index,(iid,tf) in enumerate(contexts):
        prior=repo.active(iid,tf)
        assert prior and len(prior['active_opportunities'])==1
        opportunity=next(iter(prior['active_opportunities'].values()))
        start=opportunity['signal']['candle_start']
        stored=db.db.execute('SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? AND start=? ORDER BY revision DESC LIMIT 1',(iid,tf,start)).fetchone()
        old=json.loads(stored[0])
        corrected=dict(old,revision=old['revision']+1,available_at=stamp.isoformat())
        if index%2: corrected['volume']=100
        else: corrected.update(open=100,high=100,low=100,close=100)
        result=repo.process(corrected,as_of=stamp)
        assert result['status']=='REBUILT' and not result['projection']['active_opportunities']
        assert repo.process(corrected,as_of=stamp)['status']=='DUPLICATE'; duplicates+=1
        if interrupt and index==5:
            db.close(); db=Store(target); repo=TechnicalRepository(db,sessions,expiry_seconds=259200)
    assert repo.active('SYN-FIN-0009','1d')==untouched
    retractions=db.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_history' AND json_extract(payload,'$.action')='RETRACT'").fetchone()[0]
    assert retractions>=len(contexts)
    result={'hash':digest(db),'corrected_contexts':len(contexts),'duplicate_corrections':duplicates,'retractions':retractions}
    db.close(); return result


def main():
    source=Path('data/closure_demo_500.sqlite')
    if not source.exists(): raise SystemExit('Create the 500-instrument demonstration database first.')
    started=perf_counter()
    with tempfile.TemporaryDirectory(prefix='argus-correction-',dir='data') as temp:
        first=run(source,Path(temp)/'first.sqlite',False)
        second=run(source,Path(temp)/'second.sqlite',True)
    assert first==second
    result={'status':'PASS_FOR_TESTED_FIXTURE','data_mode':'SYNTHETIC','uninterrupted':first,'interrupted':second,
            'restart_after_corrections':6,'elapsed_seconds':round(perf_counter()-started,3),
            'coverage':'500 instruments and 2000 persisted contexts; 12 corrected contexts across 3 instruments and 4 timeframes',
            'compared':'all technical states and histories, fundamental snapshots, settings/version records, acknowledged alerts and corrected candles',
            'limitations':['not a combined 20,000-update stream with corrections',
                           'no financial revision or provider network interruption','synthetic fixture calendar']}
    write_json('reports/FINAL','correction_restart_workload.json',result)
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
