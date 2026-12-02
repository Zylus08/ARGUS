from datetime import date, datetime, timedelta, timezone
import pytest

pytest.importorskip('google.protobuf')
from argus.aggregation import CandleAggregator
from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
from argus.live_normalization import normalize_upstox_frame
from argus.scanner import TechnicalScanner
from argus.schema import MarketDataFeed_pb2 as schema
from argus.temporal import expected_intervals, fixture_calendar
from test_upstox_v3_offline import FakeProvider, FakeSocket


def test_official_protobuf_to_sampled_candle_to_scanner_never_confirms():
    sessions=fixture_calendar(date(2024,1,2),date(2024,1,2))
    interval=expected_intervals(sessions,'5m','A')[0]
    when=interval['start']+timedelta(seconds=1)
    recv=when+timedelta(seconds=1)
    msg=schema.FeedResponse(type=schema.live_feed,currentTs=int(when.timestamp()*1000))
    msg.feeds['NSE_EQ|A'].ltpc.ltp=100
    msg.feeds['NSE_EQ|A'].ltpc.ltt=int(when.timestamp()*1000)
    msg.feeds['NSE_EQ|A'].ltpc.ltq=12
    socket=FakeSocket(msg.SerializeToString())
    stream=UpstoxV3Stream(FakeProvider(),SuppliedProtobufDecoder(schema),connector=lambda *_:socket,
                         instrument_mapping={'NSE_EQ|A':'A'},utcnow=lambda:recv)
    assert stream.connect(['NSE_EQ|A'],operator_authorized=True)
    assert stream.poll_once()=='QUEUED'
    item=stream.queue.get()
    from argus.domain import MarketEvent
    event=MarketEvent.model_validate(item['events'][0])
    assert event.instrument_id=='A' and event.volume is None and event.volume_semantics=='UNKNOWN'
    aggregator=CandleAggregator('A','5m',sessions,source_kind='SAMPLED_PRICE',volume_semantics='UNKNOWN')
    assert aggregator.push(event)=='QUEUED' and aggregator.push(event)=='DUPLICATE'
    repeated=event.model_copy(update={'received_at':recv+timedelta(seconds=1),
                                       'available_at':recv+timedelta(seconds=1),
                                       'provenance':event.provenance.model_copy(update={'retrieved_at':recv+timedelta(seconds=1)})})
    assert aggregator.push(repeated)=='DUPLICATE'
    bar=aggregator.finish(interval['end'])[0]
    output=TechnicalScanner(sessions=sessions).update(bar)
    assert bar['volume'] is None and output['status']=='STALE' and not output['opportunity']
    assert output['events']==[]
    stream.close()


def test_normalization_rejects_missing_identity_price_and_future_timestamps():
    now=datetime(2024,1,2,tzinfo=timezone.utc)
    frame={'type':'live_feed','feeds':{'a':{'ltpc':{'ltp':10,'ltt':int(now.timestamp()*1000)}},
                                      'b':{'ltpc':{'ltt':int(now.timestamp()*1000)}},
                                      'c':{'ltpc':{'ltp':5,'ltt':int((now+timedelta(seconds=1)).timestamp()*1000)}}}}
    result=normalize_upstox_frame(frame,{'b':'B','c':'C'},received_at=now)
    assert not result['events']
    assert {issue['code'] for issue in result['issues']}=={'UNMAPPED_INSTRUMENT','MISSING_OR_INVALID_PRICE','INVALID_TIMESTAMP'}


def test_documented_protobuf_feed_variants_and_market_status():
    now=datetime(2024,1,2,5,tzinfo=timezone.utc)
    stamp=int(now.timestamp()*1000)
    message=schema.FeedResponse(type=schema.live_feed,currentTs=stamp)
    for key,ltpc in [('market',message.feeds['market'].fullFeed.marketFF.ltpc),
                     ('index',message.feeds['index'].fullFeed.indexFF.ltpc),
                     ('greeks',message.feeds['greeks'].firstLevelWithGreeks.ltpc)]:
        ltpc.ltp=125; ltpc.ltt=stamp; ltpc.ltq=10
    decoded=SuppliedProtobufDecoder(schema).decode(message.SerializeToString())
    result=normalize_upstox_frame(decoded,{'market':'M','index':'I','greeks':'G'},received_at=now)
    assert {event.instrument_id for event in result['events']}=={'M','I','G'}
    assert all(event.volume is None and event.provenance.verification=='UNVERIFIED' for event in result['events'])
    status=schema.FeedResponse(type=schema.market_info,currentTs=stamp)
    assert normalize_upstox_frame(SuppliedProtobufDecoder(schema).decode(status.SerializeToString()),{},received_at=now)['kind']=='MARKET_INFO'
