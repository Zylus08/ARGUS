"""Synthetic end-to-end historical bootstrap and subsequent candle streaming."""
from datetime import date, datetime
from contextlib import ExitStack
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import statistics
import tempfile
import time

from argus.artifacts import write_json
from argus.pipeline import run_pipeline
from argus.providers import FixtureProvider
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from argus.technical_service import query
from argus.temporal import fixture_calendar, expected_intervals


def main():
    output=Path(os.environ.get('ARGUS_OUTPUT_DIR','reports/M2_1/run1'))
    sessions=fixture_calendar(date(2023,1,1),date(2024,12,31),holidays=[date(2024,1,26)])
    schedules={tf:expected_intervals(sessions,tf,'SYN0000')[-211:] for tf in ('5m','15m','60m','1d')}
    provider=FixtureProvider(seed=31)
    latency=[]; generated=[]; snapshots=[]; examples=[]
    number=int(os.environ.get('ARGUS_INSTRUMENT_COUNT','500'))
    if number < 1: raise ValueError('instrument count must be positive')
    counters={'data_mode':'SYNTHETIC','instruments':number,'contexts':0,'historical_candles':0,'streaming_updates':0,
              'streaming_crossover_events':0,'streaming_opportunities':0,'rejected':0,'duplicate_updates':0}
    begin_total=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='argus-stream-') as temp:
        dbpath=Path(temp)/'stream.sqlite'
        with ExitStack() as resources:
            db=resources.enter_context(Store(dbpath))
            with db.transaction():
                for i in range(number): db.put_instrument({'id':f'SYN{i:04d}','data_mode':'SYNTHETIC'})
            repo=TechnicalRepository(db,sessions)
            bootstrap_time=stream_time=0.0
            for i in range(number):
                iid=f'SYN{i:04d}'
                for tf,intervals in schedules.items():
                    valid={(x['session_id'],x['start'].isoformat(),x['end'].isoformat()) for x in intervals}
                    bars=provider.session_candles(iid,tf,intervals)
                    for j,bar in enumerate(bars):
                        # Constant bootstrap; streaming cases produce different directions and volume.
                        close=(100 if j<151 else 105) if j<201 else (105 if i%4==2 else ((95 if j<206 else 130) if i%4 in (0,3) else (120 if j<206 else 80)))
                        volume=200 if j>=206 and i%4==0 else 100
                        bar.update(open=close,high=close,low=close,close=close,volume=volume)
                    tick=time.perf_counter()
                    result=run_pipeline(db,lambda *_:bars[:201],lambda x:x,
                        [(intervals[0]['start'],intervals[200]['end'])],
                        lambda x:(x['session_id'],x['start'],x['end']) in valid)
                    assert result['inserted']==201 and result['rejected']==0
                    projection=repo.restore(iid,tf,as_of=intervals[200]['end'])
                    snap=projection['snapshot']
                    for n in (5,20,50,200):
                        assert Decimal(snap['sma'][str(n)])==sum(Decimal(str(x['close'])) for x in bars[201-n:201])/n
                    bootstrap_time+=time.perf_counter()-tick
                    counters['historical_candles']+=201; counters['contexts']+=1
                    for stream_index,bar in enumerate(bars[201:]):
                        tick=time.perf_counter()
                        outcome=repo.process(bar,as_of=datetime.fromisoformat(bar['available_at']))
                        elapsed=time.perf_counter()-tick; latency.append(elapsed); stream_time+=elapsed
                        state=outcome['projection']['snapshot']
                        counters['streaming_updates']+=1
                        counters['streaming_crossover_events']+=len(state['events'])
                        counters['streaming_opportunities']+=int(state['opportunity'])
                        generated.extend(e['event_id'] for e in state['events'])
                        if state['opportunity'] and len(examples)<10: examples.append(state)
                        if os.environ.get('ARGUS_TEST_RESTART')=='1' and i==250 and tf=='5m' and stream_index==4:
                            restart_start=time.perf_counter()
                            db.close()
                            db=resources.enter_context(Store(dbpath))
                            repo=TechnicalRepository(db,sessions)
                            counters['restart_reopen_seconds']=round(time.perf_counter()-restart_start,4)
                            counters['interruption_after_updates']=counters['streaming_updates']
                    snapshots.append(outcome['projection'])
            assert counters['contexts']==number*4 and counters['streaming_updates']==number*40
            t=time.perf_counter()
            page=query(dbpath,limit=10)
            counters['query_seconds']=round(time.perf_counter()-t,4)
            assert page['total']==number*4
            db.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            counters['database_bytes']=dbpath.stat().st_size
        with Store(dbpath) as reopened:
            assert reopened.count('candles')==number*4*211
            assert reopened.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_state'").fetchone()[0]==number*4
        ordered=sorted(latency)
        def pct(p): return round(ordered[min(len(ordered)-1,int((len(ordered)-1)*p))]*1000,3)
        counters.update(bootstrap_seconds=round(bootstrap_time,3),streaming_seconds=round(stream_time,3),
                        updates_per_second=round(len(latency)/stream_time,2),mean_ms=round(statistics.mean(latency)*1000,3),
                        p50_ms=pct(.5),p95_ms=pct(.95),p99_ms=pct(.99),max_ms=round(max(latency)*1000,3),
                        output_hash=hashlib.sha256(json.dumps({'states':snapshots,'events':generated},sort_keys=True,separators=(',',':')).encode()).hexdigest(),
                        total_seconds=round(time.perf_counter()-begin_total,3),rss_bytes=None,
                        restart=('single deterministic interrupted reopen performed; compare output hash to uninterrupted run'
                                 if 'interruption_after_updates' in counters else 'DB reopen counts verified; interrupted replay equivalence NOT TESTED'),
                        limitations=['fixture calendar not verified NSE history','no market-event streaming or historical correction in this workload',
                                     'latency measures repo.process including SQLite writes','no live access or HTTP transport'])
        write_json(output,'streaming.json',counters)
        write_json(output,'examples.json',examples)
        print(json.dumps(counters,indent=2))


if __name__=='__main__': main()
