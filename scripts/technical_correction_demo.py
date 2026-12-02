"""Demonstrate correction and retraction on the synthetic demo database only."""
import argparse
from datetime import date, datetime, timedelta
import json
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from argus.temporal import fixture_calendar


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',default='data/m21_demo.sqlite')
    args=parser.parse_args()
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31))
    with Store(args.db) as db:
        repo=TechnicalRepository(db,sessions)
        prior=repo.active('SYN-DEMO','1d')
        if not prior or prior['snapshot']['data_mode']!='SYNTHETIC': raise ValueError('synthetic demo state required')
        opportunity=next(iter(prior['active_opportunities'].values()))
        stamp=opportunity['signal']['candle_start']
        stored=db.db.execute('SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? AND start=? AND revision=1',('SYN-DEMO','1d',stamp)).fetchone()
        old=json.loads(stored[0])
        at=datetime.fromisoformat(prior['as_of'])+timedelta(minutes=1)
        corrected=dict(old,revision=2,open=100,high=100,low=100,close=100,available_at=at.isoformat())
        result=repo.process(corrected,as_of=at)
        changes=[x for x in repo.history('SYN-DEMO','1d') if x['action']=='RETRACT']
        print(json.dumps({'mode':'SYNTHETIC','status':result['status'],'retractions':len(changes),
                          'active_opportunities':len(result['projection']['active_opportunities'])},indent=2))


if __name__=='__main__': main()
