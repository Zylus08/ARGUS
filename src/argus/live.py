"""Upstox V3 stream boundary. Authentic connectivity is unverified."""
from queue import Queue, Full
import random
import time

from argus.providers import ProviderError, encode_upstox_subscription


class LiveFeedBoundary:
    """Injected transport supplies connect, subscribe and close; no live claim."""
    def __init__(self, transport, max_queue=1000, retries=3):
        if max_queue < 1 or not 1 <= retries <= 10: raise ValueError('invalid limits')
        self.transport=transport
        self.queue=Queue(maxsize=max_queue)
        self.retries=retries
        self.subscriptions=()
        self.state='DISCONNECTED'
        self.gap=False

    def connect(self, instrument_keys):
        self.subscriptions=tuple(sorted(set(instrument_keys)))
        if not self.subscriptions: raise ValueError('no instruments')
        for _ in range(self.retries):
            try:
                self.transport.connect()
                self.transport.subscribe(self.subscriptions)
                self.state='CONNECTED_UNVERIFIED'
                return True
            except Exception:
                self.gap=True
        self.state='DISCONNECTED'
        return False

    def enqueue(self, item):
        try:
            self.queue.put_nowait(item)
            return True
        except Full:
            self.gap=True
            self.state='STALE'
            return False

    def disconnect(self):
        self.gap=True
        self.state='STALE'
        self.transport.close()

    def reconnect(self):
        return self.connect(self.subscriptions)

    def close(self):
        self.transport.close()
        self.state='DISCONNECTED'


class SuppliedProtobufDecoder:
    """Decode using an operator-supplied official generated protobuf module.

    A generated binding from a dated official schema snapshot is available in
    argus.schema. The operator must verify compatibility with the current feed;
    this wrapper does not certify authenticated operation.
    """
    def __init__(self, module):
        if not callable(getattr(module,'FeedResponse',None)):
            raise ValueError('a generated FeedResponse class is required')
        self.module = module

    def decode(self, payload):
        if not isinstance(payload,bytes) or not 0 < len(payload) <= 2_000_000:
            raise ProviderError('INVALID_RESPONSE','Invalid feed frame')
        try:
            from google.protobuf.json_format import MessageToDict
            message=self.module.FeedResponse()
            message.ParseFromString(payload)
            return MessageToDict(message, preserving_proto_field_name=True)
        except Exception:
            raise ProviderError('INVALID_RESPONSE','Feed frame could not be decoded') from None


def _websocket_connect(uri, timeout):
    """Optional websockets dependency; TLS certificate verification is default."""
    try:
        from websockets.sync.client import connect
    except ImportError:
        raise ProviderError('UNSUPPORTED','Optional websockets package is required') from None
    return connect(uri, open_timeout=timeout, close_timeout=timeout, max_size=2_000_000,
                   ping_interval=20, ping_timeout=20, proxy=None)


class UpstoxV3Stream:
    """Authorized connection lifecycle with explicitly injected decoder.

    Operator permission, token and a decoder are required before attempting any
    network access. Message bodies remain provider-shaped and are not advertised
    as complete trades or verified authoritative OHLCV.
    """
    def __init__(self, provider, decoder, *, connector=_websocket_connect, queue_size=1000,
                 max_attempts=3, timeout=10, stale_after=60, gap_recovery=None,
                 sleep=time.sleep, random_value=random.random, monotonic=time.monotonic,
                 instrument_mapping=None, data_mode='SYNTHETIC', utcnow=None):
        if queue_size < 1 or not 1 <= max_attempts <= 5 or not 0 < timeout <= 30 or stale_after <= 0:
            raise ValueError('invalid feed settings')
        if not callable(getattr(decoder,'decode',None)):
            raise ValueError('a decoder is required')
        self.provider,self.decoder,self.connector=provider,decoder,connector
        self.queue=Queue(maxsize=queue_size)
        self.max_attempts,self.timeout,self.stale_after=max_attempts,timeout,stale_after
        self.gap_recovery=gap_recovery
        self.instrument_mapping=instrument_mapping
        self.data_mode=data_mode
        if utcnow is None:
            from datetime import datetime, timezone
            utcnow=lambda: datetime.now(timezone.utc)
        self.utcnow=utcnow
        self.sleep,self.random_value,self.monotonic=sleep,random_value,monotonic
        self._connection=None
        self._keys=()
        self.last_event_at=None
        self.state='DISCONNECTED'
        self.gap=False
        self.recovery_callback_failed=False

    def connect(self, keys, *, operator_authorized=False):
        if operator_authorized is not True:
            raise ProviderError('AUTHENTICATION_REQUIRED','Explicit operator authorization required')
        if self.recovery_callback_failed:
            self.state='STALE'
            return False
        # Validate request before acquiring a sensitive one-use URI.
        keys=tuple(keys)
        message=encode_upstox_subscription(keys,guid='argus-subscription',mode='full')
        self._keys=keys
        for attempt in range(self.max_attempts):
            connection=None
            try:
                endpoint=self.provider.authorize_market_feed(operator_authorized=True)
                connection=self.connector(endpoint.consume(),self.timeout)
                connection.send(message)
                self._connection=connection
                self.last_event_at=self.monotonic()
                self.state='CONNECTED_UNVERIFIED'
                return True
            except Exception:
                self.gap=True
                if connection is not None:
                    try: connection.close()
                    except Exception: pass
                if attempt+1 < self.max_attempts:
                    self.sleep(min(2**attempt,8)+min(max(float(self.random_value()),0),1)*0.25)
        self.state='STALE'
        return False

    def poll_once(self):
        if self._connection is None:
            raise ProviderError('ENDPOINT_UNAVAILABLE','Feed is not connected')
        try:
            raw=self._connection.recv(timeout=self.timeout)
            item=self.decoder.decode(raw)
            if not isinstance(item,dict): raise ValueError
            entry={'provider':'upstox','verification':'UNVERIFIED',
                                   'source_kind':'SAMPLED_UPDATE_NOT_COMPLETE_TRADE',
                                   'volume_semantics':'UNVERIFIED','payload':item,
                                   'issues':[]}
            if self.instrument_mapping is not None:
                from argus.live_normalization import normalize_upstox_frame
                normalized=normalize_upstox_frame(item,self.instrument_mapping,received_at=self.utcnow(),data_mode=self.data_mode)
                entry['events']=[event.model_dump(mode='json') for event in normalized['events']]
                entry['issues']=normalized['issues']
                entry['kind']=normalized['kind']
                if normalized.get('market_info') is not None:
                    entry['market_info']=normalized['market_info']
                if normalized.get('notes'):
                    entry['notes']=normalized['notes']
            elif item.get('type')=='market_info':
                entry['kind']='MARKET_INFO'
                if isinstance(item.get('marketInfo'),dict):
                    entry['market_info']=item['marketInfo']
            self.queue.put_nowait(entry)
            self.last_event_at=self.monotonic()
            return 'QUEUED'
        except Full:
            self._signal_gap('BACKPRESSURE')
            return 'BACKPRESSURE'
        except TimeoutError:
            if self.last_event_at is None or self.monotonic()-self.last_event_at >= self.stale_after:
                self._signal_gap('TIMEOUT')
            return 'TIMEOUT'
        except Exception:
            self._signal_gap('FEED_ERROR')
            return 'FEED_ERROR'

    def _signal_gap(self, reason):
        self.gap=True
        self.state='STALE'
        if self.gap_recovery is not None:
            try:
                self.gap_recovery({'status':'RECOVERY_REQUIRED','reason':reason,
                                   'instrument_keys':self._keys})
            except Exception:
                # Do not resume this stream if stale-state persistence failed.
                self.recovery_callback_failed=True
            else:
                if not self.recovery_callback_failed:
                    self.recovery_callback_failed=False

    def clear_recovery_failure(self):
        """Explicitly clear recovery_callback_failed after operator/service remediation."""
        self.recovery_callback_failed=False

    def reconnect(self, *, operator_authorized=False):
        if self._connection is not None:
            try: self._connection.close()
            except Exception: pass
            self._connection=None
        if self.recovery_callback_failed:
            self.state='STALE'
            return False
        self._signal_gap('DISCONNECT')
        if self.recovery_callback_failed:
            self.state='STALE'
            return False
        connected=self.connect(self._keys,operator_authorized=operator_authorized)
        if connected: self.state='STALE'
        return connected

    def close(self):
        try:
            if self._connection is not None: self._connection.close()
        finally:
            self._connection=None
            self.state='DISCONNECTED'
