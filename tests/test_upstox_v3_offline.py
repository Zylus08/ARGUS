"""Official schema snapshot and fake transport; no provider connection."""
import json

import pytest

pytest.importorskip('google.protobuf.runtime_version')
from argus.schema import MarketDataFeed_pb2 as schema
from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
from argus.providers import AuthorizedFeedEndpoint, ProviderError, UpstoxProvider


class FakeProvider:
    def __init__(self): self.calls = 0
    def authorize_market_feed(self, *, operator_authorized=False):
        assert operator_authorized
        self.calls += 1
        return AuthorizedFeedEndpoint('wss://example.upstox.com/fixture')


class FakeSocket:
    def __init__(self, frame): self.frame, self.sent, self.closed = frame, [], False
    def send(self, value): self.sent.append(value)
    def recv(self, timeout): return self.frame
    def close(self): self.closed = True


def test_official_protobuf_roundtrip_and_bounded_stream_reconnect():
    message = schema.FeedResponse(type=schema.live_feed, currentTs=1700000000000)
    message.feeds['A'].ltpc.ltp = 123.5
    message.feeds['B'].ltpc.ltp = 42.0
    wire = message.SerializeToString()
    decoder = SuppliedProtobufDecoder(schema)
    decoded = decoder.decode(wire)
    assert decoded['feeds']['A']['ltpc']['ltp'] == 123.5
    assert decoded['feeds']['B']['ltpc']['ltp'] == 42.0
    sockets=[]
    def connect(uri, timeout):
        assert uri.startswith('wss://')
        sock=FakeSocket(wire); sockets.append(sock); return sock
    provider=FakeProvider()
    stream=UpstoxV3Stream(provider, decoder, connector=connect, queue_size=1)
    with pytest.raises(ProviderError): stream.connect(['A','B'])
    assert stream.connect(['A','B'], operator_authorized=True)
    request=json.loads(sockets[0].sent[0].decode())
    assert request['method']=='sub' and request['data']['instrumentKeys']==['A','B']
    assert stream.poll_once()=='QUEUED'
    assert stream.queue.get()['verification']=='UNVERIFIED'
    assert stream.poll_once()=='QUEUED'
    assert stream.poll_once()=='BACKPRESSURE' and stream.gap
    assert stream.reconnect(operator_authorized=True) and sockets[0].closed
    assert provider.calls==2 and len(sockets)==2
    assert json.loads(sockets[1].sent[0])['data']['instrumentKeys']==['A','B']
    stream.close()
    assert sockets[1].closed and stream.state=='DISCONNECTED'


def test_malformed_schema_payload_is_safely_rejected():
    with pytest.raises(ProviderError) as exc:
        SuppliedProtobufDecoder(schema).decode(b'\xff')
    assert exc.value.code=='INVALID_RESPONSE'


def test_failed_gap_persistence_prevents_resubscription():
    wire=schema.FeedResponse(type=schema.live_feed,currentTs=1).SerializeToString()
    sockets=[]
    def connect(*_):
        socket=FakeSocket(wire); sockets.append(socket); return socket
    def fail(_): raise OSError('simulated storage failure')
    stream=UpstoxV3Stream(FakeProvider(),SuppliedProtobufDecoder(schema),connector=connect,gap_recovery=fail)
    assert stream.connect(['A'],operator_authorized=True)
    assert not stream.reconnect(operator_authorized=True)
    assert stream.state=='STALE' and stream.recovery_callback_failed and len(sockets)==1


def test_poll_once_propagates_market_info_and_issues_and_blocks_until_cleared():
    from datetime import datetime, timezone
    now = datetime(2024, 1, 2, 5, tzinfo=timezone.utc)
    stamp = int(now.timestamp() * 1000)

    info_msg = schema.FeedResponse(type=schema.market_info, currentTs=stamp)
    info_msg.marketInfo.segmentStatus['NSE_EQ'] = schema.NORMAL_OPEN
    issue_msg = schema.FeedResponse(type=schema.live_feed, currentTs=stamp)
    issue_msg.feeds['UNMAPPED'].ltpc.ltp = 10.0
    issue_msg.feeds['UNMAPPED'].ltpc.ltt = stamp

    frames = [info_msg.SerializeToString(), issue_msg.SerializeToString(), b'\xff']
    sockets = []

    class MultiSocket:
        def __init__(self, items):
            self.items = list(items)
            self.sent = []
            self.closed = False
        def send(self, val): self.sent.append(val)
        def recv(self, timeout): return self.items.pop(0)
        def close(self): self.closed = True

    def connect(*_):
        sock = MultiSocket(frames)
        sockets.append(sock)
        return sock

    should_fail = [True]
    def gap_cb(_):
        if should_fail[0]:
            raise OSError('storage down')

    stream = UpstoxV3Stream(
        FakeProvider(),
        SuppliedProtobufDecoder(schema),
        connector=connect,
        gap_recovery=gap_cb,
        instrument_mapping={'NSE_EQ|A': 'A'},
        utcnow=lambda: now,
    )
    assert stream.connect(['NSE_EQ|A'], operator_authorized=True)
    assert stream.poll_once() == 'QUEUED'
    first = stream.queue.get()
    assert first['kind'] == 'MARKET_INFO' and first['market_info']['segmentStatus']['NSE_EQ'] == 'NORMAL_OPEN'

    assert stream.poll_once() == 'QUEUED'
    second = stream.queue.get()
    assert second['issues'] == [{'code': 'UNMAPPED_INSTRUMENT', 'provider_key': 'UNMAPPED'}]

    assert stream.poll_once() == 'FEED_ERROR'
    assert stream.state == 'STALE' and stream.recovery_callback_failed is True

    # Even if underlying storage recovers, resubscription remains blocked until cleared.
    should_fail[0] = False
    assert stream.connect(['NSE_EQ|A'], operator_authorized=True) is False
    assert stream.reconnect(operator_authorized=True) is False
    assert stream.state == 'STALE' and len(sockets) == 1

    stream.clear_recovery_failure()
    assert stream.reconnect(operator_authorized=True) is True
    assert stream.state == 'STALE' and len(sockets) == 2
    stream.close()


def test_upstox_provider_capability_profile_reports_official_v3_bindings():
    profile = UpstoxProvider().capability_profile()
    assert profile['feed_decoder'] == 'OFFICIAL_V3_SNAPSHOT_BINDINGS'
    assert profile['feed_verification'] == 'UNVERIFIED'
