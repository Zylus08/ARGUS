"""Inspect persisted local technical state; never initiates brokerage connections."""
import argparse
import json
from argus.technical_service import query


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',default='data/argus.sqlite3')
    parser.add_argument('area',choices=['technical'])
    parser.add_argument('action',choices=['scan','opportunities','history'])
    parser.add_argument('--timeframe',choices=['5m','15m','60m','1d'])
    parser.add_argument('--instrument')
    parser.add_argument('--confirmed-only',action='store_true')
    parser.add_argument('--limit',type=int,default=100)
    args=parser.parse_args()
    result=query(args.db,kind='history' if args.action=='history' else 'state',
                 instrument=args.instrument,timeframe=args.timeframe,
                 opportunity=True if args.action=='opportunities' or args.confirmed_only else None,
                 limit=args.limit)
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
