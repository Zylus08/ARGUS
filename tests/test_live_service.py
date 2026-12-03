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
