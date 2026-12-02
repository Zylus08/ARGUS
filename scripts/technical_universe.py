"""Offline synthetic universe technical workload. Never uses live data."""
from datetime import date
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from argus.artifacts import write_json
from argus.pipeline import run_pipeline
from argus.providers import FixtureProvider
from argus.scanner import TechnicalScanner
from argus.storage import Store
from argus.temporal import fixture_calendar, expected_intervals


def main():
    output=Path(os.environ.get('ARGUS_OUTPUT_DIR','reports/M2/run1'))
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31),holidays=[date(2024,1,26)])
    schedules={}
    for tf in ('5m','15m','60m','1d'):
        intervals=expected_intervals(sessions,tf,'SYN0000')[-201:]
        schedules[tf]=intervals
    provider=FixtureProvider(seed=12)
    all_events=[]; samples=[]; bootstrap_start=time.perf_counter()
    counts={'instruments':500,'contexts':0,'historical_candles':0,'crossover_events':0,'opportunities':0}
    with tempfile.TemporaryDirectory(prefix='argus-m2-') as tmp:
        db_path=Path(tmp)/'technical.sqlite'
        with Store(db_path) as db:
            scanner=TechnicalScanner(db,sessions=sessions)
            with db.transaction():
                for i in range(500): db.put_instrument({'id':f'SYN{i:04d}','data_mode':'SYNTHETIC'})
            for i in range(500):
                iid=f'SYN{i:04d}'
                for tf,intervals in schedules.items():
                    valid={(x['session_id'],x['start'].isoformat(),x['end'].isoformat()) for x in intervals}
                    bars=provider.session_candles(iid,tf,intervals)
                    # Deliberate variation creates fresh bullish, bearish and neutral cases.
                    for j,bar in enumerate(bars):
                        value=100 if j<200 or i%4==2 else (120 if i%4==0 else 80 if i%4==1 else 110)
                        bar.update(open=value,high=value,low=value,close=value,volume=150 if j==200 and i%4==0 else 100)
                    result=run_pipeline(db,lambda *_:bars,lambda x:x,[(intervals[0]['start'],intervals[-1]['end'])],
                                        lambda x:(x['session_id'],x['start'],x['end']) in valid)
                    assert result['inserted']==201 and result['rejected']==0
                    stored=[json.loads(x[0]) for x in db.db.execute('SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? ORDER BY start',(iid,tf))]
                    for row in stored:
                        result=scanner.update(row)
                        counts['crossover_events']+=len(result.get('events',[]))
                        if result.get('opportunity'):
                            counts['opportunities']+=1
                            if len(samples)<10: samples.append(result)
                        all_events.extend(result.get('events',[]))
                    # Independent batch reference over source observations.
                    for n in (5,20,50,200):
                        expected=sum(Decimal(str(row['close'])) for row in stored[-n:])/n
                        assert Decimal(result['sma'][str(n)])==expected
                    counts['contexts']+=1; counts['historical_candles']+=len(stored)
            counts['bootstrap_seconds']=round(time.perf_counter()-bootstrap_start,3)
            counts['event_hash']=hashlib.sha256(json.dumps(all_events,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            counts['persisted_event_count']=db.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_event'").fetchone()[0]
            assert counts['persisted_event_count']==counts['crossover_events']
            db.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            counts['database_bytes']=db_path.stat().st_size
            counts['data_mode']='SYNTHETIC'
            counts['limitations']=['only historical bootstrap; no streaming replay, restart, correction or live verification',
                                   'session calendar synthetic and unverified','no HTTP or network latency measured']
            write_json(output,'result.json',counts)
            write_json(output,'sample_technical_signals.json',samples)
            print(json.dumps(counts,indent=2))


if __name__=='__main__': main()
