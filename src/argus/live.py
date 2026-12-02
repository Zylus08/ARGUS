"""Unverified feed lifecycle boundary; no WebSocket or protobuf implementation."""
from queue import Queue, Full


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
