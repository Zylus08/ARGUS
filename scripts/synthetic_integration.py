"""M1.2 synthetic certification: provider -> pipeline -> SQLite -> temporal audit."""
from contextlib import ExitStack
from datetime import date, datetime, timezone
import csv
import json
import os
from pathlib import Path
import tempfile
import time

from argus.artifacts import write_json
from argus.coverage import audit
from argus.pipeline import run_pipeline
from argus.providers import FixtureProvider
from argus.registry import parse_constituents, parse_upstox_master, reconcile
from argus.storage import Store
from argus.temporal import fixture_calendar, expected_intervals, audit_warmup


def main():
    output = Path(os.environ.get('ARGUS_OUTPUT_DIR', 'reports/M1_2/run1'))
    start = time.perf_counter()
    provider = FixtureProvider(seed=42)
    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31), holidays=[date(2024, 1, 26)])
    schedules = {}
    for tf in ('5m', '15m', '60m', '1d'):
        all_intervals = expected_intervals(sessions, tf, 'SYN0000')
        first = all_intervals[-201]['session_id']
        begin = next(i for i, s in enumerate(sessions) if s.session_id == first)
        selected = sessions[begin:]
        intervals = expected_intervals(selected, tf, 'SYN0000')
        schedules[tf] = (selected, intervals, {(x['session_id'], x['start'], x['end']) for x in intervals})
    metrics = {'data_mode': 'SYNTHETIC', 'calendar': 'fixture-v1; not an exchange calendar', 'instruments': 500,
               'contexts': 0, 'ready_contexts': 0, 'inserted': 0, 'rejected': 0, 'duplicates': 0}
    with tempfile.TemporaryDirectory(prefix='argus-m12-') as temporary, ExitStack() as resources:
        path = Path(temporary)
        csv_path, json_path = path/'index.csv', path/'provider.json'
        instruments, master = [], []
        with csv_path.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['Company Name', 'Industry', 'Symbol', 'Series', 'ISIN Code'])
            for i in range(500):
                symbol, isin = f'SYN{i:04d}', f'IN{i:010d}'
                instruments.append({'id':symbol, 'symbol':symbol, 'sector':'industrial', 'mode':'SYNTHETIC', 'data_mode':'SYNTHETIC'})
                writer.writerow([symbol, 'synthetic', symbol, 'EQ', isin])
                master.append({'instrument_key':f'NSE_EQ|{symbol}', 'isin':isin, 'exchange':'NSE', 'segment':'NSE_EQ', 'instrument_type':'EQ', 'trading_symbol':symbol})
        json_path.write_text(json.dumps(master), encoding='utf-8')
        c = parse_constituents(csv_path, 'fixture:constituents', '2025-01-01T00:00:00Z', 'SYNTHETIC')
        m = parse_upstox_master(json_path, 'fixture:master', '2025-01-01T00:00:00Z', 'SYNTHETIC')
        mapping = reconcile(c,m)
        assert mapping['counts']['MATCHED'] == len(instruments)
        metrics['reconciliation_counts'] = mapping['counts']
        dbpath = path/'data.sqlite'
        store = resources.enter_context(Store(dbpath))
        with store.transaction():
            for instrument in instruments: store.put_instrument(instrument)
            store.put_snapshot({'id':'fixture','observed_at':'2025-01-01T00:00:00Z'}, [i['id'] for i in instruments])
            for row, instrument in zip(mapping['records'], instruments):
                store.put_mapping({'id':'map-'+instrument['id'], 'instrument_id':instrument['id'], 'provider_key':row['provider_instrument_key']})
        audits = []
        t_ingest = t_audit = 0.0
        for instrument in instruments:
            for tf, (calendar, intervals, valid) in schedules.items():
                begin, end = intervals[0]['start'], intervals[-1]['end']
                tick = time.perf_counter()
                result = run_pipeline(store, lambda a,b: provider.session_candles(instrument['id'],tf,intervals),
                                      lambda payload: payload, [(begin,end)],
                                      lambda row: (row['session_id'],datetime.fromisoformat(row['start']),datetime.fromisoformat(row['end'])) in valid)
                t_ingest += time.perf_counter()-tick
                metrics['inserted'] += result['inserted']; metrics['rejected'] += result['rejected']; metrics['duplicates'] += result['duplicates']
                assert result['inserted'] == len(intervals) and result['rejected'] == 0
                tick = time.perf_counter()
                rows = [json.loads(x[0]) for x in store.db.execute('SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? ORDER BY start', (instrument['id'],tf))]
                check = audit_warmup(instrument['id'],tf,rows,calendar,end)
                t_audit += time.perf_counter()-tick
                check['distinct_finalized_count'] = len({(r['session_id'],r['start'],r['end']) for r in rows if r['finalized']})
                ready = all(check['sma'].values()) and check['first_5_20_cross'] and check['first_50_200_cross'] and check['rvol'] and not check['missing_intervals'] and not check['invalid_records']
                assert ready and check['distinct_finalized_count'] >= 201
                metrics['contexts'] += 1; metrics['ready_contexts'] += int(ready)
                audits.append(check)
        assert metrics['contexts']==2000 and metrics['ready_contexts']==2000 and store.count('candles')==metrics['inserted']
        coverage = audit(instruments, [])
        assert coverage['instrument_count'] == 500
        write_json(output,'warmup_audit.json',{'mode':'SYNTHETIC','contexts':audits})
        write_json(output,'financial_coverage.json',coverage)
        store.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        size = dbpath.stat().st_size
        store.close()
        tick=time.perf_counter()
        with Store(dbpath) as reopened:
            assert reopened.count('candles')==metrics['inserted'] and reopened.count('memberships')==500
        metrics.update(ingestion_seconds=round(t_ingest,3), audit_seconds=round(t_audit,3),
                       restart_seconds=round(time.perf_counter()-tick,3),database_bytes=size,
                       throughput=round(metrics['inserted']/t_ingest), total_seconds=round(time.perf_counter()-start,3),
                       rss_bytes=None, api_transport='BLOCKED_BY_ENVIRONMENT',
                       financial_coverage='empty synthetic observations; no authentic coverage claim')
        write_json(output,'result.json',metrics)
        print(json.dumps(metrics,indent=2))


if __name__ == '__main__': main()
