from datetime import date, datetime, timedelta, timezone
import pytest

pytest.importorskip('google.protobuf.runtime_version')
from argus.aggregation import CandleAggregator
from argus.domain import OHLCVCandle
from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
from argus.live_normalization import normalize_upstox_frame, upstox_candles_to_canonical
from argus.providers import normalize_upstox_candles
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


def test_normalization_issue_coverage_and_non_authoritative_market_ohlc_vtt():
    now=datetime(2024,1,2,5,tzinfo=timezone.utc)
    stamp=int(now.timestamp()*1000)

    bad_frame={'type':'live_feed','feeds':None}
    assert normalize_upstox_frame(bad_frame,{},received_at=now)['issues']==[{'code':'UNSUPPORTED_FRAME'}]

    mixed={
        'type':'live_feed',
        'currentTs':stamp,
        'feeds':{
            'k_unmapped':{'ltpc':{'ltp':10,'ltt':stamp}},
            'k_invalid':'not-a-dict',
            'k_variant':{'fullFeed':{}},
            'k_price':{'ltpc':{'ltp':True,'ltt':stamp}},
            'k_ts':{'ltpc':{'ltp':10,'ltt':0}},
        },
    }
    res=normalize_upstox_frame(
        mixed,
        {'k_invalid':'I1','k_variant':'I2','k_price':'I3','k_ts':'I4'},
        received_at=now,
    )
    assert res['events']==[]
    assert {issue['code'] for issue in res['issues']}=={
        'UNMAPPED_INSTRUMENT','INVALID_FEED','UNSUPPORTED_FEED_VARIANT','MISSING_OR_INVALID_PRICE','INVALID_TIMESTAMP'
    }

    msg=schema.FeedResponse(type=schema.live_feed,currentTs=stamp)
    mff=msg.feeds['NSE_EQ|M'].fullFeed.marketFF
    mff.ltpc.ltp=250.5; mff.ltpc.ltt=stamp; mff.ltpc.ltq=99
    mff.vtt=123456
    bar=mff.marketOHLC.ohlc.add()
    bar.interval='1d'; bar.open=248; bar.high=252; bar.low=247; bar.close=250.5; bar.vol=7777; bar.ts=stamp

    iff=msg.feeds['NSE_INDEX|N'].fullFeed.indexFF
    iff.ltpc.ltp=21500.0; iff.ltpc.ltt=stamp
    ibar=iff.marketOHLC.ohlc.add()
    ibar.interval='1d'; ibar.open=21400; ibar.high=21550; ibar.low=21390; ibar.close=21500; ibar.vol=0; ibar.ts=stamp

    decoded=SuppliedProtobufDecoder(schema).decode(msg.SerializeToString())
    normalized=normalize_upstox_frame(decoded,{'NSE_EQ|M':'M','NSE_INDEX|N':'N'},received_at=now)
    assert len(normalized['events'])==2
    assert all(e.volume is None and e.volume_semantics=='UNKNOWN' for e in normalized['events'])
    assert len(normalized['notes'])==2
    assert all(n['authoritative'] is False and n['used_as_candle_volume'] is False for n in normalized['notes'])


def test_upstox_candles_to_canonical_matches_sessions_and_preserves_missing_volume():
    sessions=fixture_calendar(date(2024,1,2),date(2024,1,3))
    intervals=expected_intervals(sessions,'5m','A')[:2]
    payload={
        'status':'success',
        'data':{
            'candles':[
                [intervals[0]['start'].isoformat(),100,105,99,103,None],
                [intervals[1]['start'].isoformat(),103,106,102,104,500],
            ]
        },
    }
    raw=normalize_upstox_candles(payload,'NSE_EQ|A','5m',data_mode='AUTHORIZED_HISTORICAL')
    retrieved=datetime(2024,1,4,tzinfo=timezone.utc)
    canonical=upstox_candles_to_canonical(raw,'A',sessions,'5m',retrieved_at=retrieved)
    assert len(canonical)==2
    assert canonical[0]['volume'] is None
    assert canonical[1]['volume']==500.0
    assert canonical[0]['session_id']==intervals[0]['session_id']
    assert datetime.fromisoformat(canonical[0]['available_at'])==retrieved
    with pytest.raises(ValueError,match='retrieval time'):
        upstox_candles_to_canonical(raw,'A',sessions,'5m')
    OHLCVCandle.model_validate({
        k:canonical[0][k] for k in (
            'instrument_id','timeframe','session_id','start','end','available_at',
            'open','high','low','close','volume','adjustment_basis','provenance','finalized','revision'
        )
    })

    # Unaligned / outside-session candles must be rejected.
    outside=normalize_upstox_candles(
        {'status':'success','data':{'candles':[['2024-01-06T03:45:00+00:00',10,12,9,11,10]]}},
        'NSE_EQ|A','5m',data_mode='AUTHORIZED_HISTORICAL',
    )
    with pytest.raises(ValueError,match='outside eligible'):
        upstox_candles_to_canonical(outside,'A',sessions,'5m')
