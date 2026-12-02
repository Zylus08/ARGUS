"""Build a small deterministic synthetic local dataset for CLI demonstrations."""
import argparse
from datetime import date, datetime
from pathlib import Path
from argus.providers import FixtureProvider
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from argus.temporal import fixture_calendar, expected_intervals


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',default='data/m21_demo.sqlite')
    args=parser.parse_args()
    path=Path(args.db)
    if path.exists(): raise SystemExit('Refusing to overwrite an existing database; choose a new --db path.')
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31))
    intervals=expected_intervals(sessions,'1d','SYN-DEMO')[:202]
    rows=FixtureProvider().session_candles('SYN-DEMO','1d',intervals)
    rows[200].update(open=120,high=120,low=120,close=120,volume=1500)
    with Store(path) as db:
        with db.transaction(): db.put_instrument({'id':'SYN-DEMO','data_mode':'SYNTHETIC'})
        repo=TechnicalRepository(db,sessions)
        for row in rows: repo.process(row,as_of=datetime.fromisoformat(row['available_at']))
        projection=repo.active('SYN-DEMO','1d')
        print(f"SYNTHETIC db={path} candles={len(rows)} active_events={len(projection['active_events'])} active_opportunities={len(projection['active_opportunities'])}")


if __name__=='__main__': main()
