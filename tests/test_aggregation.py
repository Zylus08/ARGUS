from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import pytest
from argus.aggregation import CandleAggregator
from argus.domain import DataMode, DataProvenance, MarketEvent
from argus.temporal import fixture_calendar, expected_intervals
from argus.historical import validate_candle

UTC = timezone.utc
PROVENANCE = DataProvenance(source='fixture',retrieved_at=datetime(2025,1,1,tzinfo=UTC),data_mode=DataMode.SYNTHETIC)


def event(identity, timestamp, price, volume, semantics='TRADE_QUANTITY', available=None):
    return MarketEvent(event_id=identity,instrument_id='A',exchange_event_at=timestamp,
                       received_at=available or timestamp,available_at=available or timestamp,
                       price=Decimal(str(price)),volume=None if volume is None else Decimal(str(volume)),
                       volume_semantics=semantics,provenance=PROVENANCE)


def calendar():
    return fixture_calendar(date(2024,1,2),date(2024,1,3))


def test_ohlcv_duplicate_provisional_transition_and_finish():
    sessions=calendar()
    intervals=expected_intervals(sessions,'5m','A')
    agg=CandleAggregator('A','5m',sessions,source_kind='TRADE_COMPLETE_FIXTURE',volume_semantics='TRADE_QUANTITY')
    start=intervals[0]['start']
    e1=event('a',start+timedelta(seconds=1),100,2)
    assert agg.push(e1)=='QUEUED' and agg.push(e1)=='DUPLICATE'
    agg.push(event('b',start+timedelta(seconds=2),105,3))
    agg.push(event('c',start+timedelta(seconds=3),98,1))
    assert not agg.advance(start+timedelta(seconds=4))
    provisional=agg.provisional()[0]
    assert not provisional['finalized'] and (provisional['open'],provisional['high'],provisional['low'],provisional['close'],provisional['volume'])==(100,105,98,98,6)
    agg.push(event('d',intervals[1]['start']+timedelta(seconds=1),101,4))
    first=agg.advance(intervals[1]['start']+timedelta(seconds=2))
    assert len(first)==1 and first[0]['finalized'] and validate_candle(first[0])
    final=agg.finish(intervals[1]['end'])
    assert len(final)==1 and final[0]['close']==101 and final[0]['volume']==4
    with pytest.raises(ValueError): agg.push(e1)


def test_out_of_order_within_lateness_and_late_rejection():
    sessions=calendar(); interval=expected_intervals(sessions,'5m','A')[0]; start=interval['start']
    agg=CandleAggregator('A','5m',sessions,source_kind='TRADE_COMPLETE_FIXTURE',volume_semantics='TRADE_QUANTITY',lateness=timedelta(seconds=10))
    agg.push(event('later',start+timedelta(seconds=15),105,3))
    agg.push(event('earlier',start+timedelta(seconds=10),100,2))
    assert agg.advance(start+timedelta(seconds=20))==[]
    assert agg.provisional()[0]['open']==100
    assert agg.push(event('too-late',start+timedelta(seconds=9),99,1))=='LATE_REJECTED'
    bars=agg.finish(interval['end']+timedelta(seconds=10))
    assert bars[0]['open']==100 and bars[0]['close']==105 and bars[0]['volume'] is None
    assert any(i['code']=='LATE_EVENT' for i in agg.issues)


def test_cumulative_baseline_correction_and_session_reset():
    sessions=calendar(); intervals=expected_intervals(sessions,'1d','A')
    s1,s2=intervals
    baselines={s1['session_id']:0,s2['session_id']:0}
    agg=CandleAggregator('A','1d',sessions,source_kind='SAMPLED_PRICE',volume_semantics='CUMULATIVE_SESSION',cumulative_baselines=baselines)
    agg.push(event('a',s1['start']+timedelta(seconds=1),100,10,'CUMULATIVE_SESSION'))
    agg.push(event('b',s1['start']+timedelta(seconds=2),101,14,'CUMULATIVE_SESSION'))
    agg.push(event('c',s1['start']+timedelta(seconds=3),102,12,'CUMULATIVE_SESSION'))
    agg.push(event('d',s2['start']+timedelta(seconds=1),99,4,'CUMULATIVE_SESSION'))
    first=agg.advance(s1['end'])
    assert len(first)==1 and first[0]['volume'] is None
    assert first[0]['ohlc_quality']=='OBSERVED_UPDATES_NOT_EXCHANGE_OHLC'
    second=agg.finish(s2['end'])
    assert second[0]['volume']==4 and any(x['code']=='NEGATIVE_VOLUME_DELTA' for x in agg.issues)


def test_missing_volume_untrusted_baseline_and_partial_hour():
    sessions=calendar(); hourly=expected_intervals(sessions,'60m','A')
    partial=[x for x in hourly if x['end']-x['start']<timedelta(hours=1)][0]
    agg=CandleAggregator('A','60m',sessions,source_kind='TRADE_COMPLETE_FIXTURE',volume_semantics='TRADE_QUANTITY')
    agg.push(event('a',partial['start']+timedelta(seconds=1),100,None))
    bar=agg.finish(partial['end'])[0]
    assert bar['volume'] is None and bar['end']==partial['end'].isoformat()
    day=expected_intervals(sessions,'1d','A')[0]
    other=CandleAggregator('A','1d',sessions,source_kind='SAMPLED_PRICE',volume_semantics='CUMULATIVE_SESSION')
    other.push(event('x',day['start']+timedelta(seconds=1),100,20,'CUMULATIVE_SESSION'))
    assert other.finish(day['end'])[0]['volume'] is None
    with pytest.raises(ValueError):
        CandleAggregator('A','1d',sessions,source_kind='SAMPLED_PRICE',volume_semantics='TRADE_QUANTITY')


def test_session_gap_and_nontrading_rejection():
    sessions=fixture_calendar(date(2024,1,5),date(2024,1,8))
    intervals=expected_intervals(sessions,'1d','A')
    agg=CandleAggregator('A','1d',sessions,source_kind='TRADE_COMPLETE_FIXTURE',volume_semantics='TRADE_QUANTITY')
    agg.mark_gap(intervals[0]['session_id'])
    agg.push(event('a',intervals[0]['start'],10,2))
    assert agg.advance(intervals[0]['end'])[0]['volume'] is None
    with pytest.raises(ValueError): agg.push(event('weekend',datetime(2024,1,6,6,tzinfo=UTC),10,1))
    agg.push(event('b',intervals[1]['start'],10,3))
    assert agg.finish(intervals[1]['end'])[0]['volume']==3


def test_bounded_pending_queue_marks_gap():
    sessions=calendar(); interval=expected_intervals(sessions,'5m','A')[0]
    agg=CandleAggregator('A','5m',sessions,source_kind='TRADE_COMPLETE_FIXTURE',volume_semantics='TRADE_QUANTITY',max_pending=1)
    assert agg.push(event('a',interval['start'],10,1))=='QUEUED'
    assert agg.push(event('b',interval['start']+timedelta(seconds=1),11,1))=='BACKPRESSURE'
    assert agg.finish(interval['end'])[0]['volume'] is None
    assert agg.issues[-1]['code']=='BACKPRESSURE'


def test_fixture_market_events_flow_into_actual_continuity_scanner():
    from argus.scanner import TechnicalScanner
    sessions=fixture_calendar(date(2024,1,1),date(2024,2,15),holidays=[date(2024,1,26)])
    intervals=expected_intervals(sessions,'1d','A')[:21]
    agg=CandleAggregator('A','1d',sessions,source_kind='TRADE_COMPLETE_FIXTURE',volume_semantics='TRADE_QUANTITY')
    scanner=TechnicalScanner(sessions=sessions)
    for i, interval in enumerate(intervals):
        tick=event(str(i),interval['start']+timedelta(seconds=1),100 if i<20 else 120,100 if i<20 else 150)
        assert agg.push(tick)=='QUEUED'
        emitted=agg.advance(interval['end'])
        assert len(emitted)==1
        output=scanner.update(emitted[0])
    assert output['trend']['5/20']=='BULLISH'
    assert output['volume_confirmation']=='CONFIRMED'
    assert any(item['pair']=='5/20' and item['direction']=='BULLISH' for item in output['events'])
    assert output['trend']['50/200']=='INSUFFICIENT_HISTORY' and not output['opportunity']
