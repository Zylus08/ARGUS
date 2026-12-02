"""Official schema snapshot and fake transport; no provider connection."""
import json

import pytest

pytest.importorskip('google.protobuf')
from argus.schema import MarketDataFeed_pb2 as schema
from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
from argus.providers import AuthorizedFeedEndpoint, ProviderError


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
