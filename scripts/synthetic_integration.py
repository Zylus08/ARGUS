"""Reproducible offline M1 workload; writes only to a dedicated temporary directory."""
import asyncio
import csv
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import threading
import time

import httpx
from argus.api import create_app
from argus.coverage import audit, stratified_sample
from argus.historical import ingest, warmup_status
from argus.registry import parse_constituents, parse_upstox_master, reconcile
from argus.storage import Store


def main():
    results = Path('reports/M1')
    results.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    try:
        import psutil
        process = psutil.Process()
        peak = [process.memory_info().rss]
        running = [True]
        def sample():
            while running[0]:
                peak[0] = max(peak[0], process.memory_info().rss)
                time.sleep(.05)
        sampler = threading.Thread(target=sample, daemon=True)
        sampler.start()
    except ImportError:
        peak = None
        running = [False]
    with tempfile.TemporaryDirectory(prefix='argus-m1-') as tmp:
        path = Path(tmp)
        const = path/'constituents.csv'
        master = path/'master.json'
        instruments = []
        categories = ['large_industrial','mid_cap','recent_listing','bank','nbfc','insurer','technology','negative_earnings']
        sectors = ['industrial','industrial','industrial','bank','nbfc','insurer','technology','industrial']
        items=[]
        with const.open('w',newline='',encoding='utf-8') as f:
            w=csv.writer(f)
            w.writerow(['Company Name','Industry','Symbol','Series','ISIN Code'])
            for i in range(500):
                isin=f'IN{i:010d}'
                symbol=f'SYN{i:04d}'
                w.writerow([f'Synthetic {i}',sectors[i%8],symbol,'EQ',isin])
                items.append({'instrument_key':f'NSE_EQ|SYN{i}', 'isin':isin, 'exchange':'NSE',
                              'segment':'NSE_EQ','instrument_type':'EQ','trading_symbol':symbol})
                instruments.append({'id':f'SYN{i:04d}','symbol':symbol,'sector':sectors[i%8],
                                    'audit_categories':[categories[i%8]], 'data_mode':'SYNTHETIC','mode':'SYNTHETIC'})
        master.write_text(json.dumps(items),encoding='utf-8')
        c=parse_constituents(const,'fixture:constituents','2025-01-01T00:00:00Z','SYNTHETIC')
        m=parse_upstox_master(master,'fixture:provider','2025-01-01T00:00:00Z','SYNTHETIC')
        reconciliation=reconcile(c,m)
        (results/'instrument_reconciliation.json').write_text(json.dumps(reconciliation,indent=2),encoding='utf-8')
        db_path=path/'benchmark.sqlite'
        db=Store(db_path)
        with db.transaction():
            for instrument in instruments: db.put_instrument(instrument)
            db.put_snapshot({'id':'synthetic-snapshot','observed_at':'2025-01-01T00:00:00Z','data_mode':'SYNTHETIC'},[x['id'] for x in instruments])
            for row,instrument in zip(reconciliation['records'],instruments):
                db.put_mapping({'id':'mapping-'+instrument['id'],'instrument_id':instrument['id'],
                                'provider_key':row['provider_instrument_key'],'data_mode':'SYNTHETIC'})
        obs=[]
        fields=('revenue','net_profit','equity','ebit','capital_employed','operating_profit','eps','operating_cash_flow','debt','interest_expense','capital_expenditure','pe','peg','promoter_holding','institutional_ownership')
        for i,inst in enumerate(instruments):
            for year in range(2019,2025):
                for field in fields:
                    if i % 7 == 0 and field in {'eps','peg'}: continue
                    obs.append({'instrument_id':inst['id'],'field':field,'value':float(year-1900),'state':'VALID',
                                'frequency':'annual','basis':'consolidated','period_end':f'{year}-03-31',
                                'currency':'INR','unit':'fixture-unit','available_at':None if i%11==0 else f'{year}-06-01T00:00:00Z',
                                'revision':None,'endpoint':'synthetic'})
        coverage=audit(instruments,obs)
        coverage['stratified_sample']=stratified_sample(instruments)
        (results/'financial_coverage.json').write_text(json.dumps(coverage,indent=2),encoding='utf-8')
        del obs
        epoch=datetime(2024,1,1,3,45,tzinfo=timezone.utc)
        def candles():
            for instrument in instruments:
                for timeframe,minutes in [('5m',5),('15m',15),('60m',60),('1d',375)]:
                    for day in range(201):
                        begin=epoch+timedelta(days=day)
                        end=begin+timedelta(minutes=minutes)
                        yield {'instrument_id':instrument['id'],'timeframe':timeframe,'session_id':f'fixture-{day}',
                               'start':begin.isoformat(),'end':end.isoformat(),'available_at':end.isoformat(),
                               'open':100,'high':102,'low':99,'close':101,'volume':1000,'source':'fixture',
                               'data_mode':'SYNTHETIC','adjustment_basis':'fixture-unadjusted','revision':0,'finalized':True}
        before=time.perf_counter()
        ingestion=ingest(db,candles())
        ingestion_seconds=time.perf_counter()-before
        # Explicit duplicate and invalid probes, without contaminating stored results.
        first=next(candles())
        assert ingest(db,[first])['duplicates']==1
        invalid=dict(first,revision=1,high=1)
        try: ingest(db,[invalid]); raise AssertionError('invalid candle accepted')
        except ValueError: pass
        counts={x:db.count(x) for x in ('instruments','snapshots','memberships','mappings','candles')}
        db.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        db.close()
        async def query_api():
            app=create_app(db_path)
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                    api_start=time.perf_counter()
                    response=await client.get('/api/v1/system/status')
                    elapsed=(time.perf_counter()-api_start)*1000
                    assert response.status_code==200 and response.json()['counts']['candles']==402000
                    assert response.json()['data_mode']=='SYNTHETIC'
                    return elapsed
        api_ms=None if os.environ.get('ARGUS_SKIP_API_TEST') == '1' else asyncio.run(query_api())
        reopened=Store(db_path)
        assert reopened.count('candles')==402000 and reopened.count('memberships')==500
        reopened.close()
        size=db_path.stat().st_size
        total=time.perf_counter()-start
        running[0]=False
        if peak is not None: sampler.join()
        result={'data_mode':'SYNTHETIC','instruments':500,'timeframes':4,'candles_per_context':201,
                'warmup_status':warmup_status(201),'reconciliation_counts':reconciliation['counts'],
                'counts':counts,'ingestion':ingestion,'ingestion_seconds':round(ingestion_seconds,3),
                'candles_per_second':round(ingestion['inserted']/ingestion_seconds),
                'total_seconds':round(total,3),'sampled_peak_process_rss_bytes':peak[0] if peak else None,
                'database_bytes':size,'api_status_latency_ms':round(api_ms,3) if api_ms is not None else None,
                'api_latency_method':'one in-process HTTPX ASGI request; includes full data-mode inspection; not network latency',
                'limitations':['synthetic records and fixture calendar; not authentic market sessions',
                               'no live network, actual provider, technical computation or browser', 'API skipped if latency is null',
                               'RSS sampled every 50 ms; single run; temporary SQLite database removed after run']}
        (results/'performance_results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(result,indent=2))


if __name__=='__main__': main()
