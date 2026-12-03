"""Offline tests for LiveMarketService and reconcile_historical_backfill."""
from datetime import date, datetime, timedelta, timezone
import json

import pytest

pytest.importorskip('google.protobuf')
from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
from argus.live_health import read_feed_health, verified_live_health
from argus.live_service import LiveMarketService
from argus.pipeline import reconcile_historical_backfill
from argus.providers import AuthorizedFeedEndpoint, FixtureProvider, normalize_upstox_candles
from argus.schema import MarketDataFeed_pb2 as schema
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from argus.temporal import expected_intervals, fixture_calendar


class _FakeProvider:
    def __init__(self):
        self.calls = 0

    def authorize_market_feed(self, *, operator_authorized=False):
        assert operator_authorized is True
        self.calls += 1
        return AuthorizedFeedEndpoint('wss://example.upstox.com/fixture')


class _ScriptedSocket:
    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []
        self.closed = False

    def send(self, value):
        self.sent.append(value)

    def recv(self, timeout):
        if not self.responses:
            raise ConnectionError('synthetic disconnect')
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closed = True


def test_authorized_runtime_drops_owner_before_fallible_gap_persistence(tmp_path):
    from argus.live_owner import owner_is_running
    path=tmp_path/'owner.sqlite'
    with Store(path) as db:
        sessions,rows=_prepare_history(db,count=200)
    now=datetime.fromisoformat(rows[199]['available_at'])
    stream=UpstoxV3Stream(_FakeProvider(),SuppliedProtobufDecoder(schema),
                          connector=lambda *_:_ScriptedSocket([]),max_attempts=1)
    service=LiveMarketService(path,sessions,timeframes=('1d',),data_mode='AUTHORIZED_LIVE',utcnow=lambda:now)
    try:
        service.start(stream,keys=['NSE_EQ|A'],mapping={'NSE_EQ|A':'A'},
                      historical_fetch=lambda *_:[],operator_authorized=True)
        token=service._owner_lock.token
        assert owner_is_running(path,token)
        def fail(_): raise OSError('simulated persistence failure')
        service.coordinator.on_gap=fail
        service.step(as_of=now)
        assert stream.recovery_callback_failed and not owner_is_running(path,token)
        with Store(path) as reader: assert not verified_live_health(reader,now,require_owner=True)
    finally:
        service.shutdown()


def _prepare_history(store, *, count=200):
    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    intervals = expected_intervals(sessions, '1d', 'A')[:202]
    rows = FixtureProvider().session_candles('A', '1d', intervals)
    for row in rows:
        row.update(open=100, high=100, low=100, close=100, volume=100)
    rows[200].update(open=120, high=120, low=120, close=120, volume=150)
    with store.transaction():
        store.put_instrument({'id': 'A', 'data_mode': 'SYNTHETIC'})
        for row in rows[:count]:
            store.put_candle(row)
    if count > 0:
        TechnicalRepository(store, sessions).restore(
            'A', '1d', as_of=datetime.fromisoformat(rows[count - 1]['available_at'])
        )
    return sessions, rows


def _make_ltpc_frame(key, price, ts_dt, *, ltq=25, with_market_ff=False):
    stamp = int(ts_dt.timestamp() * 1000)
    msg = schema.FeedResponse(type=schema.live_feed, currentTs=stamp)
    if with_market_ff:
        ff = msg.feeds[key].fullFeed.marketFF
        ff.ltpc.ltp = price
        ff.ltpc.ltt = stamp
        ff.ltpc.ltq = ltq
        ff.vtt = 999999
        bar = ff.marketOHLC.ohlc.add()
        bar.interval = '1d'
        bar.open = price - 1
        bar.high = price + 1
        bar.low = price - 2
        bar.close = price
        bar.vol = 88888
        bar.ts = stamp
    else:
        ltpc = msg.feeds[key].ltpc
        ltpc.ltp = price
        ltpc.ltt = stamp
        ltpc.ltq = ltq
    return msg.SerializeToString()


def test_automatic_gap_bounds_refuse_unknown_or_truncated_history(tmp_path):
    sessions = fixture_calendar(date(2020, 1, 1), date(2024, 12, 31))
    intervals = expected_intervals(sessions, '1d', 'A')
    now = intervals[502]['end'] + timedelta(seconds=1)
    path = tmp_path / 'bounds.sqlite'
    with Store(path) as store:
        service = LiveMarketService(path, sessions, timeframes=('1d',), utcnow=lambda: now)
        service.store = store
        with pytest.raises(ValueError, match='authoritative prior candle'):
            service._default_bounds('A', '1d', {})
        first = FixtureProvider().session_candles('A', '1d', intervals[:1])[0]
        with store.transaction():
            store.put_instrument({'id': 'A', 'data_mode': 'SYNTHETIC'})
            store.put_candle(first)
        with pytest.raises(ValueError, match='exceeds 500 intervals'):
            service._default_bounds('A', '1d', {})
        explicit = (intervals[1]['start'], intervals[100]['end'])
        assert service._default_bounds('A', '1d', {'bounds': {('A', '1d'): explicit}}) == explicit


def test_start_without_stream_or_authorization_never_connects(tmp_path):
    db_path = tmp_path / 'no_auth.sqlite'
    with Store(db_path):
        pass

    provider = _FakeProvider()
    called = []

    def connector(*_):
        called.append(True)
        return _ScriptedSocket([])

    stream = UpstoxV3Stream(provider, SuppliedProtobufDecoder(schema), connector=connector)
    svc = LiveMarketService(db_path, utcnow=lambda: datetime(2024, 10, 10, 12, 0, tzinfo=timezone.utc))

    health_no_stream = svc.start(stream=None)
    assert health_no_stream['state'] == 'DISCONNECTED'
    assert health_no_stream['verified'] is False
    assert health_no_stream['verified_live'] is False

    health_unauth = svc.start(stream=stream, keys=['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'}, operator_authorized=False)
    assert health_unauth['state'] == 'DISCONNECTED'
    assert health_unauth['verified'] is False
    assert provider.calls == 0
    assert not called

    with Store(db_path) as reader:
        assert not verified_live_health(reader, datetime(2024, 10, 10, 12, 0, tzinfo=timezone.utc))


def test_bounded_service_driver_reconnects_and_recovers(tmp_path):
    path = tmp_path / 'driven.sqlite'
    with Store(path) as store:
        sessions, rows = _prepare_history(store, count=200)
    interval = expected_intervals(sessions, '1d', 'A')[200]
    now = interval['end'] + timedelta(seconds=1)
    frame = _make_ltpc_frame('NSE_EQ|A', 120, interval['start'] + timedelta(minutes=5))
    first = _ScriptedSocket([ConnectionError('synthetic disconnect')])
    second = _ScriptedSocket([frame])
    sockets = [first, second]
    provider = _FakeProvider()
    stream = UpstoxV3Stream(provider, SuppliedProtobufDecoder(schema),
                            connector=lambda *_: sockets.pop(0), utcnow=lambda: now, max_attempts=1)
    service = LiveMarketService(path, sessions, timeframes=('1d',), utcnow=lambda: now)
    with pytest.raises(ValueError, match='authorization'):
        service.run(stream, ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                    historical_fetch=lambda *_: [rows[200]], max_steps=2)
    assert provider.calls == 0
    calls = []
    def fetch(*args):
        calls.append(args)
        return [rows[200]]
    result = service.run(stream, ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                         historical_fetch=fetch, operator_authorized=True, max_steps=2)
    assert [step['poll_status'] for step in result['steps']] == ['FEED_ERROR', 'QUEUED']
    assert len(calls) == 1 and provider.calls == 2
    assert first.closed and second.closed and service.store is None
    with Store(path) as reader:
        assert reader.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0] == 0
        assert read_feed_health(reader, now=now)['state'] == 'DISCONNECTED'
        assert float(TechnicalRepository(reader, sessions).active('A', '1d')['snapshot']['close']) == rows[200]['close']


def test_service_driver_preserves_gap_and_closes_after_recovery_failure(tmp_path):
    path = tmp_path / 'driven_failure.sqlite'
    with Store(path) as store:
        sessions, rows = _prepare_history(store, count=200)
    interval = expected_intervals(sessions, '1d', 'A')[200]
    now = interval['end'] + timedelta(seconds=1)
    frame = _make_ltpc_frame('NSE_EQ|A', 120, interval['start'] + timedelta(minutes=5))
    first = _ScriptedSocket([ConnectionError('synthetic disconnect')])
    second = _ScriptedSocket([frame])
    sockets = [first, second]
    stream = UpstoxV3Stream(_FakeProvider(), SuppliedProtobufDecoder(schema),
                            connector=lambda *_: sockets.pop(0), utcnow=lambda: now, max_attempts=1)
    service = LiveMarketService(path, sessions, timeframes=('1d',), utcnow=lambda: now)
    with pytest.raises(ValueError, match='missing eligible intervals'):
        service.run(stream, ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                    historical_fetch=lambda *_: [], operator_authorized=True, max_steps=2)
    assert first.closed and second.closed and service.store is None
    with Store(path) as reader:
        assert reader.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0] == 1
        assert not verified_live_health(reader, now)


def test_driver_decodes_official_protobuf_and_rejects_unverified_provider_backfill(tmp_path):
    from argus.product import opportunities
    path = tmp_path / 'driven_unverified_upstox.sqlite'
    with Store(path) as store:
        sessions, rows = _prepare_history(store, count=200)
        prior = TechnicalRepository(store, sessions).active('A', '1d')
    interval = expected_intervals(sessions, '1d', 'A')[200]
    now = interval['end'] + timedelta(seconds=1)
    frame = _make_ltpc_frame('NSE_EQ|A', 120, interval['start'] + timedelta(minutes=5), with_market_ff=True)
    first = _ScriptedSocket([ConnectionError('synthetic disconnect')])
    second = _ScriptedSocket([frame])
    sockets = [first, second]
    stream = UpstoxV3Stream(_FakeProvider(), SuppliedProtobufDecoder(schema),
                            connector=lambda *_: sockets.pop(0), utcnow=lambda: now, max_attempts=1)
    # Real documented provider shape, generated synthetic values. The provider
    # normalizer does not certify volume semantics or grant data entitlement.
    provider_payload = {'status': 'success', 'data': {'candles': [[
        interval['start'].isoformat(), 120, 120, 120, 120, 150, 0,
    ]]}}
    normalized = normalize_upstox_candles(provider_payload, 'NSE_EQ|A', '1d', data_mode='SYNTHETIC')
    normalized[0]['provenance']['retrieved_at'] = now.isoformat()
    normalized[0]['adjustment_basis'] = rows[200]['adjustment_basis']
    service = LiveMarketService(path, sessions, timeframes=('1d',), utcnow=lambda: now)
    with pytest.raises(ValueError, match='continuous technical warm-up'):
        service.run(stream, ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                    historical_fetch=lambda *_: normalized, operator_authorized=True, max_steps=2)
    assert first.closed and second.closed and service.store is None
    with Store(path) as reader:
        assert reader.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0] == 1
        assert TechnicalRepository(reader, sessions).active('A', '1d') == prior
        assert not verified_live_health(reader, now)
    matches = opportunities(path, mode='technical', result_filter='MATCH', evaluation_at=now)
    assert matches['total'] == 0


def test_live_disconnect_and_recovery_synchronize_persisted_combined_lifecycle(tmp_path):
    from argus.config import AppConfig, FreshnessConfig, FundamentalPolicies, StrategyProfile
    from argus.financial_fixtures import SYNTHETIC_SCREENING_POLICIES, synthetic_observations
    from argus.fundamental_service import ingest_financial_observations
    from argus.opportunities import sync_opportunities
    path = tmp_path / 'combined_lifecycle.sqlite'
    with Store(path) as store:
        sessions, rows = _prepare_history(store, count=200)
        settings = AppConfig(opportunity_expiry_seconds=1000000,
                             freshness=FreshnessConfig(market_seconds=1000000, fundamentals_days=365),
                             fundamental_policies=FundamentalPolicies(**SYNTHETIC_SCREENING_POLICIES),
                             strategies=(StrategyProfile(name='with-fundamentals', mode='technical',
                                                         entry_timeframe='1d', fundamental_required=True,
                                                         enabled=True),))
        with store.transaction():
            store.put_record('settings', 'current', settings.model_dump(mode='json'))
            state_row = store.db.execute("SELECT id,payload FROM records WHERE kind='technical_state'").fetchone()
            state = json.loads(state_row[1])
            state['expiry_seconds'] = 1000000
            store.db.execute("UPDATE records SET payload=? WHERE kind='technical_state' AND id=?",
                             (store._json(state), state_row[0]))
        spike = dict(rows[199], revision=2, open=120, high=120, low=120, close=120, volume=150)
        t0 = datetime.fromisoformat(spike['available_at'])
        TechnicalRepository(store, sessions, expiry_seconds=1000000).process(spike, as_of=t0)
        ingest_financial_observations(store, 'A', synthetic_observations('A'), as_of=t0,
                                      sector='industrial', config=settings)
        sync_opportunities(store, as_of=t0, mode='combined')
        sync_opportunities(store, as_of=t0, mode='technical', profile='with-fundamentals')
        prior = [json.loads(row[0]) for row in store.db.execute(
            "SELECT payload FROM records WHERE kind='opportunity_state'")]
        assert any(row['result'] == 'MATCH' and row['lifecycle'] == 'ACTIVE' for row in prior)
        assert any(row.get('strategy_profile') == 'with-fundamentals' and row['result'] == 'MATCH' for row in prior)
    interval = expected_intervals(sessions, '1d', 'A')[200]
    now = interval['end'] + timedelta(seconds=1)
    frame = _make_ltpc_frame('NSE_EQ|A', 120, interval['start'] + timedelta(minutes=5))
    sockets = [_ScriptedSocket([ConnectionError('disconnect')]), _ScriptedSocket([frame])]
    stream = UpstoxV3Stream(_FakeProvider(), SuppliedProtobufDecoder(schema),
                            connector=lambda *_: sockets.pop(0), utcnow=lambda: now, max_attempts=1)
    service = LiveMarketService(path, sessions, timeframes=('1d',), utcnow=lambda: now)
    try:
        service.start(stream, ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                      historical_fetch=lambda *_: [rows[200]], operator_authorized=True)
        service.step()
        with Store(path) as reader:
            values = [json.loads(row[0]) for row in reader.db.execute(
                "SELECT payload FROM records WHERE kind='opportunity_state'")]
            assert values and all(row['result'] != 'MATCH' and row['lifecycle'] != 'ACTIVE' for row in values)
            assert any(row.get('strategy_profile') == 'with-fundamentals' and row['lifecycle'] == 'STALE' for row in values)
            history = [json.loads(row[0]) for row in reader.db.execute(
                "SELECT payload FROM records WHERE kind='opportunity_history'")]
            assert any(row['action'] == 'STALE' for row in history)
        assert stream.reconnect(operator_authorized=True)
        service.step()
        service.reconcile_backfill('A', '1d', as_of=now, authorized=True)
        with Store(path) as reader:
            assert reader.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0] == 0
            history = [json.loads(row[0]) for row in reader.db.execute(
                "SELECT payload FROM records WHERE kind='opportunity_history'")]
            assert any(row['action'] in ('REVISE', 'EMIT', 'RETRACT') and row['as_of'] == now.isoformat()
                       for row in history)
    finally:
        service.shutdown()


def test_live_sync_failure_invalidates_persisted_opportunities_and_fails_closed(tmp_path, monkeypatch):
    import argus.opportunities as opportunity_service
    path = tmp_path / 'sync_failure.sqlite'
    with Store(path) as store:
        sessions, rows = _prepare_history(store, count=200)
        with store.transaction():
            store.put_record('opportunity_state', 'prior', {
                'id': 'prior', 'instrument_id': 'A', 'timeframe': '1d', 'mode': 'combined',
                'result': 'MATCH', 'lifecycle': 'ACTIVE', 'conditions': [],
            })
    interval = expected_intervals(sessions, '1d', 'A')[200]
    now = interval['end'] + timedelta(seconds=1)
    socket = _ScriptedSocket([ConnectionError('disconnect')])
    stream = UpstoxV3Stream(_FakeProvider(), SuppliedProtobufDecoder(schema),
                            connector=lambda *_: socket, utcnow=lambda: now, max_attempts=1)
    service = LiveMarketService(path, sessions, timeframes=('1d',), utcnow=lambda: now)
    def fail(*args, **kwargs):
        raise RuntimeError('synthetic sync failure')
    monkeypatch.setattr(opportunity_service, 'sync_opportunities', fail)
    with pytest.raises(RuntimeError, match='durable gap persistence failed'):
        service.run(stream, ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                    historical_fetch=lambda *_: [rows[200]], operator_authorized=True, max_steps=2)
    with Store(path) as reader:
        assert reader.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0] == 1
        row = json.loads(reader.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' AND id='prior'").fetchone()[0])
        assert row['lifecycle'] == 'STALE' and row['result'] == 'INSUFFICIENT_DATA'
        assert not verified_live_health(reader, now)


def test_sync_rolls_back_all_scopes_before_fallback_invalidation(tmp_path, monkeypatch):
    import argus.opportunities as opportunity_service
    path = tmp_path / 'sync_atomic.sqlite'
    service = LiveMarketService(path)
    service.store = Store(path)
    try:
        with service.store.transaction():
            service.store.put_record('opportunity_state', 'prior', {
                'id': 'prior', 'instrument_id': 'A', 'timeframe': '1d', 'mode': 'technical',
                'result': 'MATCH', 'lifecycle': 'ACTIVE', 'conditions': [],
            })
        calls = []
        def failing_second(store, **kwargs):
            calls.append(kwargs['mode'])
            if len(calls) == 1:
                store.put_record('sync_probe', 'partial', {'value': 'must roll back'})
                return {}
            raise RuntimeError('second scope failed')
        original = opportunity_service.invalidate_stale_opportunities
        def check_fallback(store, **kwargs):
            assert store.db.execute("SELECT 1 FROM records WHERE kind='sync_probe'").fetchone() is None
            return original(store, **kwargs)
        monkeypatch.setattr(opportunity_service, 'sync_opportunities', failing_second)
        monkeypatch.setattr(opportunity_service, 'invalidate_stale_opportunities', check_fallback)
        with pytest.raises(RuntimeError, match='second scope'):
            service._sync_screening(datetime.now(timezone.utc))
        assert calls == ['combined', 'technical']
        row = json.loads(service.store.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' AND id='prior'").fetchone()[0])
        assert row['lifecycle'] == 'STALE' and row['result'] == 'INSUFFICIENT_DATA'
    finally:
        service.store.close()
        service.store = None


def test_recovery_sync_failure_never_leaves_healthy_feed(tmp_path, monkeypatch):
    import argus.opportunities as opportunity_service
    path = tmp_path / 'recovery_sync_failure.sqlite'
    with Store(path) as store:
        sessions, rows = _prepare_history(store, count=200)
    interval = expected_intervals(sessions, '1d', 'A')[200]
    now = interval['end'] + timedelta(seconds=1)
    frame = _make_ltpc_frame('NSE_EQ|A', 120, interval['start'] + timedelta(minutes=5))
    sockets = [_ScriptedSocket([ConnectionError('disconnect')]), _ScriptedSocket([frame])]
    stream = UpstoxV3Stream(_FakeProvider(), SuppliedProtobufDecoder(schema),
                            connector=lambda *_: sockets.pop(0), utcnow=lambda: now, max_attempts=1)
    service = LiveMarketService(path, sessions, timeframes=('1d',), utcnow=lambda: now)
    try:
        service.start(stream, ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                      historical_fetch=lambda *_: [rows[200]], operator_authorized=True)
        service.step()
        assert stream.reconnect(operator_authorized=True)
        service.step()
        original = opportunity_service.sync_opportunities
        def fail(*args, **kwargs): raise RuntimeError('synthetic synchronization failure')
        monkeypatch.setattr(opportunity_service, 'sync_opportunities', fail)
        with pytest.raises(RuntimeError, match='synchronization failure'):
            service.reconcile_backfill('A', '1d', as_of=now, authorized=True)
        with Store(path) as reader:
            health = read_feed_health(reader, now=now)
            assert health['state'] == 'STALE' and not health['verified_live']
            assert reader.db.execute("SELECT 1 FROM records WHERE kind='feed_issue' AND id='opportunity_sync_required'").fetchone()
    finally:
        service.shutdown()
    replacement = LiveMarketService(path, sessions, timeframes=('1d',), utcnow=lambda: now)
    def make_stream():
        return UpstoxV3Stream(_FakeProvider(), SuppliedProtobufDecoder(schema),
                              connector=lambda *_: _ScriptedSocket([]), utcnow=lambda: now, max_attempts=1)
    with pytest.raises(ValueError, match='repair required'):
        replacement.run(make_stream(), ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                        historical_fetch=lambda *_: [], operator_authorized=True, max_steps=1)
    monkeypatch.setattr(opportunity_service, 'sync_opportunities', original)
    replacement.repair_screening(operator_authorized=True)
    with Store(path) as reader:
        assert not reader.db.execute("SELECT 1 FROM records WHERE kind='feed_issue' AND id='opportunity_sync_required'").fetchone()
    replacement.shutdown()


def test_driver_startup_failure_does_not_overwrite_existing_live_owner(tmp_path):
    path = tmp_path / 'exclusive.sqlite'
    with Store(path) as store:
        sessions, rows = _prepare_history(store, count=200)
    now = datetime.fromisoformat(rows[199]['available_at'])
    first = LiveMarketService(path, sessions, timeframes=('1d',), data_mode='AUTHORIZED_LIVE', utcnow=lambda: now)
    second = LiveMarketService(path, sessions, timeframes=('1d',), data_mode='AUTHORIZED_LIVE', utcnow=lambda: now)
    def make_stream():
        return UpstoxV3Stream(_FakeProvider(), SuppliedProtobufDecoder(schema),
                              connector=lambda *_: _ScriptedSocket([]), utcnow=lambda: now, max_attempts=1)
    try:
        first.start(make_stream(), ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                    historical_fetch=lambda *_: [], operator_authorized=True)
        with Store(path) as reader:
            before = reader.db.execute("SELECT payload FROM records WHERE kind='feed_health' AND id='current'").fetchone()[0]
        with pytest.raises((OSError, RuntimeError)):
            second.run(make_stream(), ['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'},
                       historical_fetch=lambda *_: [], operator_authorized=True, max_steps=1)
        with Store(path) as reader:
            after = reader.db.execute("SELECT payload FROM records WHERE kind='feed_health' AND id='current'").fetchone()[0]
        assert before == after
    finally:
        first.shutdown()


def test_full_live_service_lifecycle_sampling_disconnect_recovery_and_shutdown(tmp_path):
    direct_path = tmp_path / 'direct.sqlite'
    live_path = tmp_path / 'live.sqlite'
    with Store(direct_path) as direct:
        sessions, rows = _prepare_history(direct, count=200)
        direct_as_of = datetime.fromisoformat(rows[200]['available_at'])
        expected_projection = TechnicalRepository(direct, sessions).process(rows[200], as_of=direct_as_of)['projection']

    with Store(live_path) as seeded:
        _prepare_history(seeded, count=200)

    target_interval = expected_intervals(sessions, '1d', 'A')[200]
    tick_time = target_interval['start'] + timedelta(minutes=5)
    after_bar_end = target_interval['end'] + timedelta(seconds=1)
    clock = [tick_time]

    frame1 = _make_ltpc_frame('NSE_EQ|A', 120.0, tick_time, ltq=50, with_market_ff=True)
    frame_bad_unmapped = _make_ltpc_frame('NSE_EQ|UNKNOWN', 121.0, tick_time)
    sock1 = _ScriptedSocket([frame1, frame_bad_unmapped, ConnectionError('drop')])
    sock2 = _ScriptedSocket([])
    sockets = [sock1, sock2]

    def connect(*_):
        return sockets.pop(0)

    provider = _FakeProvider()
    stream = UpstoxV3Stream(
        provider,
        SuppliedProtobufDecoder(schema),
        connector=connect,
        utcnow=lambda: clock[0],
        max_attempts=1,
    )

    fetch_calls = []

    def historical_fetch(provider_key, timeframe, start, end):
        fetch_calls.append((provider_key, timeframe, start, end))
        return [rows[200]]

    svc = LiveMarketService(
        live_path,
        sessions,
        timeframes=('1d',),
        data_mode='SYNTHETIC',
        lease_seconds=60,
        utcnow=lambda: clock[0],
    )
    started = svc.start(
        stream,
        keys=['NSE_EQ|A'],
        mapping={'NSE_EQ|A': 'A'},
        historical_fetch=historical_fetch,
        operator_authorized=True,
    )
    assert started['state'] == 'CONNECTED'
    assert started['verified_live'] is True

    # Step 1: Receive valid marketFF quote -> buffered in aggregator (bar not yet closed).
    step1 = svc.step(as_of=tick_time)
    assert step1['poll_status'] == 'QUEUED'
    assert step1['events_pushed'] == 1
    assert step1['health']['verified_live'] is True

    # Step 2: Advance past bar end with unmapped instrument issue -> sampled bar stays STALE, no confirmed opportunity.
    clock[0] = after_bar_end
    step2 = svc.step(as_of=after_bar_end)
    assert step2['poll_status'] == 'QUEUED'
    assert len(step2['sampled_bars']) == 1
    bar = step2['sampled_bars'][0]
    out = step2['scanner_outputs'][0]
    assert bar['volume'] is None
    assert out['status'] == 'STALE'
    assert out['events'] == []
    assert out['opportunity'] is False
    assert any(issue['code'] == 'UNMAPPED_INSTRUMENT' for issue in step2['issues'])

    with Store(live_path) as reader:
        assert reader.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_issue'").fetchone()[0] >= 1
        sampled_row = reader.db.execute("SELECT payload FROM records WHERE kind='live_sampled_state'").fetchone()
        assert sampled_row is not None
        sampled_state = json.loads(sampled_row[0])
        assert sampled_state['status'] == 'STALE'
        assert sampled_state['volume'] is None
        assert sampled_state['opportunity'] is False

    # Step 3: Disconnect triggers durable feed_gap + STALE feed_health + deduplicated alerts.
    step3 = svc.step(as_of=after_bar_end + timedelta(seconds=1))
    assert step3['poll_status'] == 'FEED_ERROR'
    assert step3['health']['state'] == 'STALE'
    assert step3['health']['verified'] is False
    assert step3['health']['verified_live'] is False
    assert step3['health']['active_gaps'] == 1

    # Step 4: Repeated step while disconnected must NOT duplicate alert rows.
    step4 = svc.step(as_of=after_bar_end + timedelta(seconds=2))
    assert step4['health']['state'] == 'STALE'

    with Store(live_path) as reader:
        assert not verified_live_health(reader, after_bar_end + timedelta(seconds=2))
        alerts = [
            json.loads(r[0])
            for r in reader.db.execute("SELECT payload FROM records WHERE kind='alert_event' ORDER BY rowid")
        ]
        alert_types = [a['alert_type'] for a in alerts]
        assert alert_types.count('PROVIDER_DISCONNECT') == 1
        assert alert_types.count('STALE_DATA_WARNING') == 1

    # Reconnect keeps STALE until authoritative backfill clears feed_gap.
    assert stream.reconnect(operator_authorized=True) is True
    assert stream.state == 'STALE'
    with pytest.raises(ValueError, match='authorization'):
        svc.reconcile_backfill('A', '1d', as_of=after_bar_end + timedelta(seconds=3), authorized=False)

    recovered = svc.reconcile_backfill('A', '1d', as_of=after_bar_end + timedelta(seconds=3), authorized=True)
    assert len(fetch_calls) == 1
    assert recovered['snapshot']['close'] == expected_projection['snapshot']['close']
    assert recovered['active_opportunities'] == expected_projection['active_opportunities']
    assert recovered['active_events'] == expected_projection['active_events']

    with Store(live_path) as reader:
        health_after = read_feed_health(reader, now=after_bar_end + timedelta(seconds=3))
        assert health_after['state'] == 'CONNECTED'
        assert health_after['verified_live'] is True
        assert health_after['active_gaps'] == 0
        alerts = [
            json.loads(r[0])
            for r in reader.db.execute("SELECT payload FROM records WHERE kind='alert_event' ORDER BY rowid")
        ]
        assert [a['alert_type'] for a in alerts].count('PROVIDER_RECOVERY') == 1

    closed_health = svc.shutdown()
    assert sock2.closed is True
    assert closed_health['state'] == 'DISCONNECTED'
    assert closed_health['verified'] is False
    assert closed_health['verified_live'] is False


def test_gap_persistence_failure_marks_cross_process_unhealthy_and_blocks_resubscription(tmp_path):
    live_path = tmp_path / 'gap_fail.sqlite'
    with Store(live_path) as seeded:
        sessions, rows = _prepare_history(seeded, count=200)
        seeded.db.execute(
            "CREATE TRIGGER block_gap BEFORE INSERT ON records "
            "WHEN NEW.kind='feed_gap' BEGIN SELECT RAISE(ABORT, 'disk failure'); END"
        )

    target_interval = expected_intervals(sessions, '1d', 'A')[200]
    now = target_interval['end'] + timedelta(seconds=1)
    sock = _ScriptedSocket([ConnectionError('disconnect')])
    provider = _FakeProvider()
    stream = UpstoxV3Stream(
        provider,
        SuppliedProtobufDecoder(schema),
        connector=lambda *_: sock,
        utcnow=lambda: now,
        max_attempts=1,
    )
    svc = LiveMarketService(live_path, sessions, timeframes=('1d',), utcnow=lambda: now)
    svc.start(stream, keys=['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'}, operator_authorized=True)

    result = svc.step(as_of=now)
    assert result['poll_status'] == 'FEED_ERROR'
    assert stream.recovery_callback_failed is True
    assert stream.state == 'STALE'
    assert stream.reconnect(operator_authorized=True) is False
    assert result['health']['gap_persistence_ok'] is False
    assert result['health']['verified_live'] is False

    # Cross-process reader must immediately fail closed and observe feed_issue.
    with Store(live_path) as cross_process_reader:
        assert not verified_live_health(cross_process_reader, now)
        health = read_feed_health(cross_process_reader, now)
        assert health['state'] == 'STALE'
        assert health['gap_persistence_ok'] is False
        issues = [
            json.loads(r[0])
            for r in cross_process_reader.db.execute("SELECT payload FROM records WHERE kind='feed_issue'")
        ]
        assert any(i['code'] == 'GAP_PERSISTENCE_FAILURE' for i in issues)

    # Shutdown preserves unresolved state / does not erase feed_issue.
    svc.shutdown()


def test_shutdown_preserves_unresolved_feed_gaps(tmp_path):
    live_path = tmp_path / 'unresolved_shutdown.sqlite'
    with Store(live_path) as seeded:
        sessions, rows = _prepare_history(seeded, count=200)
    now = expected_intervals(sessions, '1d', 'A')[200]['end']
    sock = _ScriptedSocket([ConnectionError('drop')])
    stream = UpstoxV3Stream(
        _FakeProvider(), SuppliedProtobufDecoder(schema), connector=lambda *_: sock, utcnow=lambda: now, max_attempts=1
    )
    svc = LiveMarketService(live_path, sessions, timeframes=('1d',), utcnow=lambda: now)
    svc.start(stream, keys=['NSE_EQ|A'], mapping={'NSE_EQ|A': 'A'}, operator_authorized=True)
    svc.step(as_of=now)
    closed = svc.shutdown()
    assert closed['state'] == 'DISCONNECTED'
    assert closed['active_gaps'] == 1
    with Store(live_path) as reader:
        assert reader.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0] == 1
        assert not verified_live_health(reader, now)


def test_reconcile_historical_backfill_revisions_missing_intervals_and_warmup(tmp_path):
    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    intervals = expected_intervals(sessions, '1d', 'A')[:205]
    as_of = intervals[200]['end']

    # Build Upstox raw historical payload for first 201 intervals (200 steady + 1 bullish spike).
    raw_candles = []
    for idx, item in enumerate(intervals[:201]):
        price = 120.0 if idx == 200 else 100.0
        vol = 150.0 if idx == 200 else 100.0
        raw_candles.append([item['start'].isoformat(), price, price, price, price, vol, 0])

    db_path = tmp_path / 'backfill.sqlite'
    with Store(db_path) as store:
        with store.transaction():
            store.put_instrument({'id': 'A', 'data_mode': 'AUTHORIZED_HISTORICAL'})

        windows = [(intervals[0]['start'], intervals[100]['end']), (intervals[100]['start'], intervals[200]['end'])]

        def fetch_initial(start, end):
            subset = [c for c in raw_candles if start <= datetime.fromisoformat(c[0]) < end]
            return {'status': 'success', 'data': {'candles': subset}}

        res1 = reconcile_historical_backfill(store, sessions, 'A', '1d', fetch_initial, windows, as_of=as_of)
        assert res1['pipeline']['coverage_status'] == 'AUDITED'
        assert res1['warmup_ready'] is True
        assert res1['projection']['snapshot']['status'] == 'VALID'
        assert len(res1['projection']['active_opportunities']) == 1

        # Revision 2 retracts the spike on bar 200.
        revised_bar = normalize_upstox_candles(
            {'status': 'success', 'data': {'candles': [[intervals[200]['start'].isoformat(), 100, 100, 100, 100, 100]]}},
            'NSE_EQ|A',
            '1d',
            data_mode='AUTHORIZED_HISTORICAL',
        )[0]
        revised_bar['revision'] = 2

        res2 = reconcile_historical_backfill(
            store, sessions, 'A', '1d', lambda *_: [revised_bar], [(intervals[200]['start'], intervals[200]['end'])], as_of=as_of
        )
        assert res2['projection']['active_opportunities'] == {}
        history = TechnicalRepository(store, sessions).history('A', '1d')
        assert any(h['action'] == 'RETRACT' for h in history)

        # Missing interval at index 201 breaks trailing continuity when interval 202 arrives.
        bar_202 = normalize_upstox_candles(
            {'status': 'success', 'data': {'candles': [[intervals[202]['start'].isoformat(), 101, 101, 101, 101, 100]]}},
            'NSE_EQ|A',
            '1d',
            data_mode='AUTHORIZED_HISTORICAL',
        )[0]
        res3 = reconcile_historical_backfill(
            store,
            sessions,
            'A',
            '1d',
            lambda *_: [bar_202],
            [(intervals[202]['start'], intervals[202]['end'])],
            as_of=intervals[202]['end'],
        )
        assert res3['warmup_ready'] is False
        assert intervals[201]['start'].isoformat() in res3['warmup_audit']['missing_intervals']
        assert res3['warmup_audit']['valid_consecutive_closes'] == 1
