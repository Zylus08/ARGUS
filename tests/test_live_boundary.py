from argus.live import LiveFeedBoundary


def test_lifecycle_restoration_and_bounded_queue():
    class Transport:
        def __init__(self): self.subscriptions=[]
        def connect(self): pass
        def subscribe(self, keys): self.subscriptions.append(keys)
        def close(self): pass
    transport=Transport(); feed=LiveFeedBoundary(transport,max_queue=1)
    assert feed.connect(['b','a']) and feed.enqueue({'synthetic':True})
    assert not feed.enqueue({'synthetic':True}) and feed.state=='STALE' and feed.gap
    feed.disconnect()
    assert feed.reconnect() and transport.subscriptions==[('a','b'),('a','b')]
    assert feed.gap
    feed.close(); assert feed.state=='DISCONNECTED'
