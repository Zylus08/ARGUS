"""Create an isolated synthetic ARGUS research database. No provider access."""
import argparse
import csv
from datetime import date, datetime
import json
from pathlib import Path
import tempfile
from argus.financial_fixtures import SYNTHETIC_AS_OF, SYNTHETIC_SCREENING_POLICIES, synthetic_universe
from argus.config import AppConfig, FreshnessConfig, FundamentalPolicies, RankingConfig
from argus.fundamental import compute_metrics, strict_screen
from argus.pipeline import run_pipeline
from argus.providers import FixtureProvider
from argus.registry import parse_constituents, parse_upstox_master, reconcile
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from argus.temporal import fixture_calendar, expected_intervals


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',default='data/argus_demo.sqlite')
    parser.add_argument('--instruments',type=int,default=20)
    parser.add_argument('--demonstration-strategy',action='store_true',help='Use explicitly provisional synthetic-only policies; not client approved.')
    args=parser.parse_args()
    if not 1<=args.instruments<=1000: raise ValueError('instrument count must be 1..1000')
    path=Path(args.db)
    if path.exists(): raise SystemExit('Refusing to overwrite existing database; choose another --db path.')
    as_of=datetime.fromisoformat(SYNTHETIC_AS_OF.replace('Z','+00:00'))
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31))
    provider=FixtureProvider(seed=42)
    cases=synthetic_universe(args.instruments)
    demo_config=(AppConfig(fundamental_policies=FundamentalPolicies(**SYNTHETIC_SCREENING_POLICIES),
                          ranking=RankingConfig(minimum_coverage='0.9'),
                          freshness=FreshnessConfig(market_seconds=259200), opportunity_expiry_seconds=259200)
                 if args.demonstration_strategy else None)
    with tempfile.TemporaryDirectory(prefix='argus-seed-') as temp:
        constituent_path=Path(temp)/'constituents.csv'
        master_path=Path(temp)/'master.json'
        provider_rows=[]
        with constituent_path.open('w',newline='',encoding='utf-8') as stream:
            writer=csv.writer(stream)
            writer.writerow(['Company Name','Industry','Symbol','Series','ISIN Code'])
            for i,case in enumerate(cases):
                isin=f'IN{i:010d}'
                writer.writerow([case['id'],case['sector'],case['symbol'],'EQ',isin])
                provider_rows.append({'instrument_key':'NSE_EQ|'+case['id'],'isin':isin,'exchange':'NSE',
                                      'segment':'NSE_EQ','instrument_type':'EQ','trading_symbol':case['symbol']})
        master_path.write_text(json.dumps(provider_rows),encoding='utf-8')
        constituents=parse_constituents(constituent_path,'fixture:constituents',SYNTHETIC_AS_OF,'SYNTHETIC')
        master=parse_upstox_master(master_path,'fixture:master',SYNTHETIC_AS_OF,'SYNTHETIC')
        mapping=reconcile(constituents,master)
        if mapping['counts']['MATCHED']!=len(cases): raise RuntimeError('Synthetic mapping incomplete.')
    metrics_count=0
    with Store(path) as db:
        with db.transaction():
            for session in sessions:
                db.put_record('market_session',session.session_id,session.model_dump(mode='json'))
            if demo_config:
                db.put_record('settings','current',demo_config.model_dump(mode='json'))
                db.put_record('demo_strategy','current',{'label':'SYNTHETIC DEMONSTRATION; NOT CLIENT APPROVED',
                              'evaluation_at':SYNTHETIC_AS_OF,'configuration_fingerprint':demo_config.fingerprint()})
            for case in cases:
                db.put_instrument({'id':case['id'],'symbol':case['symbol'],'name':'Synthetic company '+case['id'],
                                   'sector':case['sector'],'data_mode':'SYNTHETIC'})
            db.put_snapshot({'id':'synthetic-demo','observed_at':SYNTHETIC_AS_OF,
                             'data_mode':'SYNTHETIC','source_hash':constituents['provenance']['sha256']},
                            [case['id'] for case in cases])
            for row,case in zip(mapping['records'],cases):
                db.put_mapping({'id':'synthetic-map-'+case['id'],'instrument_id':case['id'],
                                'provider_key':row['provider_instrument_key'],'data_mode':'SYNTHETIC'})
        repository=TechnicalRepository(db,sessions,expiry_seconds=demo_config.opportunity_expiry_seconds if demo_config else None)
        for i,case in enumerate(cases):
            iid=case['id']
            metrics=compute_metrics(case['observations'],as_of=as_of,sector=case['sector'])
            screen=strict_screen(metrics)
            record={**metrics,'instrument_id':iid,'symbol':case['symbol'],'data_mode':'SYNTHETIC',
                    'variant':case['variant'],'screen':screen}
            with db.transaction():
                db.put_record('fundamental_snapshot',iid,record)
                db.put_record('financial_observations',iid,{'instrument_id':iid,'data_mode':'SYNTHETIC',
                                                           'observations':case['observations']})
            metrics_count+=1
            for tf in ('5m','15m','60m','1d'):
                intervals=expected_intervals(sessions,tf,iid)[-201:]
                valid={(x['session_id'],x['start'].isoformat(),x['end'].isoformat()) for x in intervals}
                rows=provider.session_candles(iid,tf,intervals)
                if i%3!=2:
                    price=120 if i%3==0 else 80
                    rows[-1].update(open=price,high=price,low=price,close=price,volume=1500)
                result=run_pipeline(db,lambda *_:rows,lambda x:x,[(intervals[0]['start'],intervals[-1]['end'])],
                                    lambda x:(x['session_id'],x['start'],x['end']) in valid)
                if result['inserted']!=201 or result['rejected']: raise RuntimeError('synthetic ingestion failed')
                repository.restore(iid,tf,as_of=as_of)
        print(json.dumps({'data_mode':'SYNTHETIC','database':str(path),'instruments':len(cases),
                          'fundamental_snapshots':metrics_count,'technical_contexts':len(cases)*4,
                          'candles':db.count('candles'),'mapping_counts':mapping['counts'],
                          'demonstration_strategy':bool(demo_config),'replay_as_of':SYNTHETIC_AS_OF,
                          'limitations':['fixture data is not real market data','expiry and client policies are not approved']}))


if __name__=='__main__': main()
