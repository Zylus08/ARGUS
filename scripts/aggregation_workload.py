"""Synthetic complete-trade events through four aggregators and the scanner."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from time import perf_counter

from argus.aggregation import CandleAggregator
from argus.artifacts import write_json
from argus.domain import DataMode, DataProvenance, MarketEvent
from argus.scanner import TechnicalScanner
from argus.temporal import expected_intervals, fixture_calendar


def main():
    start=perf_counter()
    sessions=fixture_calendar(date(2024,1,2),date(2024,1,3))
    provenance=DataProvenance(source='complete synthetic trades',retrieved_at=datetime(2025,1,1,tzinfo=timezone.utc),data_mode=DataMode.SYNTHETIC)
    frames=('5m','15m','60m','1d')
    scanner=TechnicalScanner(sessions=sessions)
    bars=0; pushes=0; partial=0; status=Counter()
    for index in range(500):
        iid=f'SYN-AGG-{index:04d}'
        events=[]
        for day,session in enumerate(sessions):
            phase=session.phases[0]
            for position,(when,price,volume) in enumerate(((phase.start+timedelta(seconds=1),100,2),
                    (phase.start+timedelta(seconds=2),105,3),(phase.end-timedelta(seconds=2),98,1),
                    (phase.end-timedelta(seconds=1),101,4))):
                events.append(MarketEvent(event_id=f'{iid}-{day}-{position}',instrument_id=iid,
                    exchange_event_at=when,received_at=when,available_at=when,price=Decimal(price),
                    volume=Decimal(volume),volume_semantics='TRADE_QUANTITY',provenance=provenance))
        for frame in frames:
            intervals=expected_intervals(sessions,frame,iid)
            aggregator=CandleAggregator(iid,frame,sessions,source_kind='TRADE_COMPLETE_FIXTURE',volume_semantics='TRADE_QUANTITY')
            for event in events:
                assert aggregator.push(event)=='QUEUED'; pushes+=1
            actual=aggregator.finish(sessions[-1].phases[-1].end)
            expected=[]
            for interval in intervals:
                inside=[e for e in events if interval['start']<=e.exchange_event_at<interval['end']]
                if not inside: continue
                prices=[e.price for e in inside]
                expected.append((interval['start'].isoformat(),prices[0],max(prices),min(prices),prices[-1],sum(e.volume for e in inside)))
                if frame=='60m' and interval['end']-interval['start']<timedelta(hours=1): partial+=1
            observed=[(b['start'],b['open'],b['high'],b['low'],b['close'],b['volume']) for b in actual]
            assert observed==expected
            for bar in actual:
                result=scanner.update(bar); status[result['status']]+=1; bars+=1
    result={'data_mode':'SYNTHETIC','instruments':500,'timeframes':list(frames),'sessions':2,
            'underlying_trade_events':4000,'aggregator_pushes':pushes,'completed_bars':bars,
            'partial_hour_bars':partial,'scanner_statuses':dict(status),
            'elapsed_seconds':round(perf_counter()-start,3),
            'limitations':['only two fixture sessions and sparse synthetic trades',
                           'same underlying complete-trade events across timeframes',
                           'does not test live provider transport, corrections, or exchange OHLC equivalence']}
    write_json('reports/FINAL','aggregation_workload.json',result)
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
