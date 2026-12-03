"""Service-owned live market runtime coordinator over the canonical ARGUS pipeline.

Owns the end-to-end live lifecycle without network calls unless an explicit
authorized stream and operator flag are supplied:
UpstoxV3Stream -> official protobuf decoding -> normalize_upstox_frame ->
CandleAggregator(SAMPLED_PRICE, UNKNOWN) -> TechnicalScanner (STALE) ->
LiveRecoveryCoordinator -> TechnicalRepository reconstruction.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from queue import Empty

from argus.aggregation import CandleAggregator
from argus.domain import DataMode, MarketEvent
from argus.historical import instant
from argus.live_coordinator import LiveRecoveryCoordinator
from argus.live_health import read_feed_health, write_feed_health
from argus.providers import ProviderError
from argus.scanner import TechnicalScanner
from argus.storage import Store
from argus.technical_repository import _key
from argus.temporal import expected_intervals


_VALID_TIMEFRAMES = ('5m', '15m', '60m', '1d')


def _utc(value):
    if isinstance(value, str):
        value = instant(value)
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timezone-aware timestamp required')
    return value.astimezone(timezone.utc)


class LiveMarketService:
    """Runtime owner coordinating live quote sampling, fail-closed health, and backfill."""

    def __init__(
        self,
        db_path,
        sessions=None,
        *,
        timeframes=('5m', '15m', '60m', '1d'),
        data_mode='SYNTHETIC',
        lease_seconds=60,
        utcnow=None,
    ):
        if not timeframes or any(tf not in _VALID_TIMEFRAMES for tf in timeframes) or len(set(timeframes)) != len(timeframes):
            raise ValueError('invalid timeframe selection')
        mode = DataMode(data_mode)
        if mode not in (DataMode.SYNTHETIC, DataMode.AUTHORIZED_LIVE):
            raise ValueError('live service requires SYNTHETIC or AUTHORIZED_LIVE data_mode')
        if type(lease_seconds) is not int or not 0 < lease_seconds <= 120:
            raise ValueError('lease_seconds must be an integer in (0, 120]')
        if utcnow is not None and not callable(utcnow):
            raise ValueError('utcnow must be callable')

        self.db_path = db_path
        self.sessions = list(sessions) if sessions is not None else None
        self.timeframes = tuple(timeframes)
        self.data_mode = mode.value
        self.lease_seconds = lease_seconds
        self.utcnow = utcnow or (lambda: datetime.now(timezone.utc))

        self.store: Store | None = None
        self.stream = None
        self.coordinator: LiveRecoveryCoordinator | None = None
        self.scanner: TechnicalScanner | None = None
        self.aggregators: dict[tuple[str, str], CandleAggregator] = {}
        self.mapping: dict[str, str] = {}
        self._broken_connection = None
        self._last_event_at: datetime | None = None
        self._episode = 1
        self._emitted_outage_alerts: set[str] = set()
        self._emitted_recovery_episodes: set[int] = set()
        self._owner_lock = None

    def _open_existing_store(self) -> Store | None:
        if self.store is not None:
            return self.store
        if self.db_path == ':memory:':
            self.store = Store(':memory:')
            return self.store
        if Path(self.db_path).exists():
            self.store = Store(self.db_path)
            return self.store
        return None

    def _default_bounds(self, instrument_id, timeframe, event):
        if isinstance(event, dict) and isinstance(event.get('bounds'), dict):
            explicit = event['bounds'].get((instrument_id, timeframe))
            if explicit is not None:
                return explicit
        now = _utc(self.utcnow())
        last_end = None
        if self.store is not None:
            row = self.store.db.execute(
                'SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? ORDER BY start DESC LIMIT 1',
                (instrument_id, timeframe),
            ).fetchone()
            if row:
                last_end = instant(json.loads(row[0])['end'])
            state_row = self.store.db.execute(
                "SELECT payload FROM records WHERE kind='technical_state' AND id=?",
                (_key(instrument_id, timeframe),),
            ).fetchone()
            if state_row:
                snap = (json.loads(state_row[0]) or {}).get('snapshot') or {}
                if snap.get('candle_end'):
                    snap_end = instant(snap['candle_end'])
                    last_end = max(last_end, snap_end) if last_end is not None else snap_end

        intervals = expected_intervals(self.sessions, timeframe, instrument_id)
        if not intervals:
            raise ValueError('no eligible intervals for gap bounds')
        if last_end is None:
            raise ValueError('cannot infer gap bounds without an authoritative prior candle')
        after = [x for x in intervals if x['start'] >= last_end]
        if not after:
            after = [intervals[-1]]
        completed = [x for x in after if x['end'] <= now]
        if completed:
            if len(completed) > 500:
                raise ValueError('gap exceeds 500 intervals; explicitly partition recovery bounds')
            selected = completed
        else:
            active = [x for x in after if x['start'] <= now < x['end']]
            selected = active if active else [after[0]]
        return selected[0]['start'], selected[-1]['end']

    def _persist_alert(self, alert_type, *, now, severity, message, active_gaps, gap_persistence_ok):
        if self.store is None:
            return None
        if alert_type == 'PROVIDER_RECOVERY':
            if self._episode in self._emitted_recovery_episodes:
                return None
        elif alert_type in self._emitted_outage_alerts:
            return None

        identity = {'alert_type': alert_type, 'episode': self._episode, 'provider': 'upstox'}
        alert_id = hashlib.sha256(self.store._json(identity).encode('utf-8')).hexdigest()
        existing = self.store.db.execute(
            "SELECT 1 FROM records WHERE kind='alert_event' AND id=?",
            (alert_id,),
        ).fetchone()
        if existing is not None:
            if alert_type == 'PROVIDER_RECOVERY':
                self._emitted_recovery_episodes.add(self._episode)
            else:
                self._emitted_outage_alerts.add(alert_type)
            return None

        payload = {
            'alert_id': alert_id,
            'alert_type': alert_type,
            'provider': 'upstox',
            'severity': severity,
            'message': message,
            'timestamp': now.isoformat(),
            'episode': self._episode,
            'subscriptions': list(self.stream._keys) if self.stream is not None else [],
            'active_gaps': active_gaps,
            'gap_persistence_ok': gap_persistence_ok,
        }
        with self.store.transaction():
            self.store.put_record('alert_event', alert_id, payload)
        if alert_type == 'PROVIDER_RECOVERY':
            self._emitted_recovery_episodes.add(self._episode)
        else:
            self._emitted_outage_alerts.add(alert_type)
        return payload

    def _drop_authority(self):
        if self._owner_lock is not None:
            self._owner_lock.close()
            self._owner_lock=None
        if self.store is not None:
            self.store.live_owner_token=None

    def _sync_screening(self, now):
        """Persist lifecycle changes for default and enabled technical scopes."""
        from argus.config import AppConfig
        from argus.opportunities import invalidate_stale_opportunities, sync_opportunities
        row = self.store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        config = AppConfig.model_validate_json(row[0]) if row else AppConfig()
        scopes = [('combined', None)]
        if self.store.db.execute("SELECT 1 FROM records WHERE kind='opportunity_state' "
                                 "AND json_extract(payload,'$.mode')='technical' "
                                 "AND json_extract(payload,'$.strategy_profile') IS NULL LIMIT 1").fetchone():
            scopes.append(('technical', None))
        scopes.extend((profile.mode, profile.name) for profile in config.strategies
                      if profile.enabled and profile.mode in ('technical', 'combined'))
        savepoint_open = False
        try:
            self.store.db.execute('SAVEPOINT argus_live_sync')
            savepoint_open = True
            results = [sync_opportunities(self.store, as_of=now, mode=mode, profile=profile)
                       for mode, profile in scopes]
            self.store.db.execute("DELETE FROM records WHERE kind='feed_issue' AND id='opportunity_sync_required'")
            self.store.db.execute('RELEASE SAVEPOINT argus_live_sync')
            savepoint_open = False
            return results
        except Exception:
            if savepoint_open:
                try:
                    self.store.db.execute('ROLLBACK TO SAVEPOINT argus_live_sync')
                    self.store.db.execute('RELEASE SAVEPOINT argus_live_sync')
                except Exception:
                    pass
            # If the projection transaction fails, invalidate persisted results
            # conservatively when storage remains writable.
            try:
                with self.store.transaction():
                    self.store.db.execute("INSERT INTO records(kind,id,payload) VALUES('feed_issue','opportunity_sync_required',?) "
                                          "ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload",
                                          (self.store._json({'code': 'OPPORTUNITY_SYNC_REQUIRED',
                                                             'observed_at': now.isoformat()}),))
                    invalidate_stale_opportunities(self.store, as_of=now,
                                                   reason='Live opportunity synchronization failed')
            except Exception:
                pass
            raise

    def start(self, stream=None, keys=(), *, mapping=None, historical_fetch=None, operator_authorized=False):
        try:
            return self._start(stream, keys, mapping=mapping, historical_fetch=historical_fetch,
                               operator_authorized=operator_authorized)
        except BaseException:
            self._drop_authority()
            raise

    def _start(self, stream=None, keys=(), *, mapping=None, historical_fetch=None, operator_authorized=False):
        """Initialize service runtime; never performs network calls unless authorized with a stream."""
        now = _utc(self.utcnow())
        if stream is None or operator_authorized is not True:
            store = self._open_existing_store()
            reason = 'Operator authorization required' if stream is not None and operator_authorized is not True else None
            if store is not None:
                prior = read_feed_health(store, now=now)
                has_health = store.db.execute("SELECT 1 FROM records WHERE kind='feed_health' AND id='current'").fetchone() is not None
                gap_ok = prior['gap_persistence_ok'] if has_health else True
                write_feed_health(
                    store,
                    state='DISCONNECTED',
                    verified=False,
                    gap_persistence_ok=gap_ok,
                    heartbeat_at=now,
                    valid_until=None,
                    provider='upstox',
                    subscriptions=list(keys),
                    last_event_at=self._last_event_at,
                    last_error=reason,
                    data_mode=self.data_mode,
                )
                return read_feed_health(store, now=now)
            return {
                'state': 'DISCONNECTED',
                'verified': False,
                'verified_live': False,
                'active_gaps': 0,
                'gap_persistence_ok': False,
                'heartbeat_at': now.isoformat(),
                'valid_until': None,
                'provider': 'upstox',
                'subscriptions': list(keys),
                'last_event_at': None,
                'last_error': reason,
                'data_mode': self.data_mode,
            }

        if not self.sessions:
            raise ValueError('a versioned session calendar is required')
        resolved_mapping = dict(mapping if mapping is not None else (getattr(stream, 'instrument_mapping', None) or {}))
        if not resolved_mapping:
            raise ValueError('explicit instrument mapping is required')
        resolved_keys = tuple(keys) if keys else tuple(sorted(resolved_mapping.keys()))
        if not resolved_keys or any(k not in resolved_mapping for k in resolved_keys):
            raise ValueError('explicit mapped subscription keys are required')

        stream.instrument_mapping = resolved_mapping
        stream.data_mode = self.data_mode

        if self.store is None:
            self.store = Store(self.db_path)

        if self.store.db.execute("SELECT 1 FROM records WHERE kind='feed_issue' AND id='opportunity_sync_required'").fetchone():
            raise ValueError('opportunity synchronization repair required before connecting')

        if self.data_mode == 'AUTHORIZED_LIVE':
            from argus.live_owner import LiveOwnerLock
            self._owner_lock=LiveOwnerLock(self.db_path)
            self._owner_lock.acquire()
            self.store.live_owner_token=self._owner_lock.token
            try:
                write_feed_health(self.store,state='STALE',verified=False,gap_persistence_ok=True,
                                  heartbeat_at=now,data_mode=self.data_mode)
            except Exception:
                self._owner_lock.close(); self._owner_lock=None
                raise

        if historical_fetch is not None:
            if not callable(historical_fetch):
                raise ValueError('historical_fetch must be callable')
            fetch_cb = historical_fetch
        else:
            def fetch_cb(provider_key, tf, start, end):
                raise ProviderError('AUTHENTICATION_REQUIRED', 'Historical fetch callback is required for recovery')

        self.stream = stream
        self.mapping = resolved_mapping
        self._broken_connection = None

        def feed_connected():
            return (
                self.stream is not None
                and getattr(self.stream, '_connection', object()) is not None
                and getattr(self.stream, '_connection', None) is not self._broken_connection
                and self.stream.state in ('CONNECTED_UNVERIFIED', 'STALE')
                and not self.stream.recovery_callback_failed
                and (self.data_mode != 'AUTHORIZED_LIVE' or self._last_event_at is not None)
            )

        self.coordinator = LiveRecoveryCoordinator(
            self.store,
            self.sessions,
            resolved_mapping,
            self.timeframes,
            bounds=self._default_bounds,
            fetch=fetch_cb,
            feed_connected=feed_connected,
        )
        def on_gap(event):
            # Drop cross-process authority before any fallible database write.
            if self.data_mode == 'AUTHORIZED_LIVE':
                self._last_event_at=None
            self._drop_authority()
            marked = self.coordinator.on_gap(event)
            self._sync_screening(_utc(self.utcnow()))
            return marked
        self.stream.gap_recovery = on_gap
        self.scanner = TechnicalScanner(sessions=self.sessions)
        self.aggregators = {
            (iid, tf): CandleAggregator(
                iid,
                tf,
                self.sessions,
                source_kind='SAMPLED_PRICE',
                volume_semantics='UNKNOWN',
            )
            for iid in sorted(set(resolved_mapping.values()))
            for tf in self.timeframes
        }

        connected = self.stream.connect(resolved_keys, operator_authorized=True)
        active_gaps = self.store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]
        gap_persistence_ok = not self.stream.recovery_callback_failed
        if connected and gap_persistence_ok and active_gaps == 0:
            write_feed_health(
                self.store,
                state='CONNECTED',
                verified=self.data_mode != 'AUTHORIZED_LIVE',
                gap_persistence_ok=True,
                heartbeat_at=now,
                valid_until=now + timedelta(seconds=self.lease_seconds),
                provider='upstox',
                subscriptions=resolved_keys,
                last_event_at=self._last_event_at,
                last_error=None,
                data_mode=self.data_mode,
            )
        else:
            state = 'STALE' if (self.stream.state == 'STALE' or active_gaps > 0 or not gap_persistence_ok or not connected) else 'DISCONNECTED'
            write_feed_health(
                self.store,
                state=state,
                verified=False,
                gap_persistence_ok=gap_persistence_ok,
                heartbeat_at=now,
                valid_until=None,
                provider='upstox',
                subscriptions=resolved_keys,
                last_event_at=self._last_event_at,
                last_error=None if connected else 'Stream connection failed',
                data_mode=self.data_mode,
            )
        return read_feed_health(self.store, now=now)

    def step(self, as_of=None):
        try:
            return self._step(as_of)
        except BaseException:
            self._drop_authority()
            if self.stream is not None: self.stream.state='STALE'
            raise

    def _step(self, as_of=None):
        """Poll stream once, aggregate sampled quotes, scan safely, and update durable health."""
        if self.stream is None or self.coordinator is None or self.store is None:
            raise ValueError('service must be started before stepping')
        now = _utc(as_of if as_of is not None else self.utcnow())

        if getattr(self.stream, '_connection', object()) is not None:
            poll_status = self.stream.poll_once()
            if poll_status == 'FEED_ERROR':
                self._broken_connection = getattr(self.stream, '_connection', None)
        else:
            poll_status = 'DISCONNECTED'

        drained = []
        while True:
            try:
                drained.append(self.stream.queue.get_nowait())
            except Empty:
                break

        issues_recorded = []
        market_info_seen = []
        events_pushed = 0
        sampled_bars = []
        scanner_outputs = []

        for item in drained:
            for issue in item.get('issues') or ():
                issues_recorded.append({**issue, 'observed_at': now.isoformat()})
            if item.get('market_info') is not None:
                market_info_seen.append(item['market_info'])
            for raw_event in item.get('events') or ():
                event = MarketEvent.model_validate(raw_event)
                if event.volume is not None or event.volume_semantics != 'UNKNOWN':
                    raise ValueError('sampled live event must preserve volume=None and volume_semantics=UNKNOWN')
                if poll_status == 'QUEUED' and (self._last_event_at is None or event.received_at > self._last_event_at):
                    self._last_event_at = event.received_at
                for tf in self.timeframes:
                    agg = self.aggregators[(event.instrument_id, tf)]
                    prev_issues = len(agg.issues)
                    try:
                        push_status = agg.push(event)
                        if push_status == 'QUEUED':
                            events_pushed += 1
                    except (ValueError, TypeError) as exc:
                        issues_recorded.append({
                            'code': 'AGGREGATOR_EVENT_REJECTED',
                            'instrument_id': event.instrument_id,
                            'timeframe': tf,
                            'event_id': event.event_id,
                            'reason': str(exc),
                            'observed_at': now.isoformat(),
                        })
                    if len(agg.issues) > prev_issues:
                        for agg_issue in agg.issues[prev_issues:]:
                            issues_recorded.append({**agg_issue, 'observed_at': now.isoformat()})

        for (iid, tf), agg in sorted(self.aggregators.items()):
            if getattr(agg, '_closed', False):
                continue
            prev_issues = len(agg.issues)
            bars = agg.advance(now)
            if len(agg.issues) > prev_issues:
                for agg_issue in agg.issues[prev_issues:]:
                    issues_recorded.append({**agg_issue, 'observed_at': now.isoformat()})
            for bar in bars:
                if bar.get('volume') is not None:
                    raise ValueError('sampled bar must keep volume=None')
                output = self.scanner.update(bar)
                if output.get('status') != 'STALE' or output.get('events') != [] or output.get('opportunity') is not False:
                    raise ValueError('sampled bars must never emit confirmed events or opportunities')
                sampled_bars.append(bar)
                scanner_outputs.append(output)

        if issues_recorded or sampled_bars:
            with self.store.transaction():
                for issue in issues_recorded:
                    issue_id = hashlib.sha256(self.store._json(issue).encode('utf-8')).hexdigest()
                    self.store.put_record('feed_issue', issue_id, issue)
                for bar, output in zip(sampled_bars, scanner_outputs):
                    state_payload = {
                        'instrument_id': bar['instrument_id'],
                        'timeframe': bar['timeframe'],
                        'as_of': now.isoformat(),
                        'status': 'STALE',
                        'volume': None,
                        'events': [],
                        'opportunity': False,
                        'bar': bar,
                        'scanner_output': output,
                    }
                    self.store.db.execute(
                        "INSERT INTO records(kind,id,payload) VALUES('live_sampled_state',?,?) "
                        "ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload",
                        (_key(bar['instrument_id'], bar['timeframe']), self.store._json(state_payload)),
                    )

        active_gaps = self.store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]
        prior_health = read_feed_health(self.store, now=now)
        has_health = self.store.db.execute("SELECT 1 FROM records WHERE kind='feed_health' AND id='current'").fetchone() is not None
        gap_persistence_ok = (not self.stream.recovery_callback_failed) and (
            prior_health['gap_persistence_ok'] if has_health else True
        )
        is_healthy = (
            self.stream.state == 'CONNECTED_UNVERIFIED'
            and not self.stream.recovery_callback_failed
            and active_gaps == 0
            and gap_persistence_ok
            and poll_status in ('QUEUED', 'TIMEOUT')
            and (self.data_mode != 'AUTHORIZED_LIVE' or self._last_event_at is not None)
        )
        if is_healthy:
            write_feed_health(
                self.store,
                state='CONNECTED',
                verified=True,
                gap_persistence_ok=True,
                heartbeat_at=now,
                valid_until=now + timedelta(seconds=self.lease_seconds),
                provider='upstox',
                subscriptions=self.stream._keys,
                last_event_at=self._last_event_at,
                last_error=None,
                data_mode=self.data_mode,
            )
            if not prior_health['verified_live']:
                try:
                    self._sync_screening(now)
                except Exception:
                    self._drop_authority()
                    try:
                        write_feed_health(self.store, state='STALE', verified=False,
                                          gap_persistence_ok=True, heartbeat_at=now,
                                          last_error='Opportunity synchronization failed', data_mode=self.data_mode)
                    except Exception:
                        pass
                    raise
        else:
            reason = (
                poll_status if poll_status not in ('QUEUED', 'TIMEOUT')
                else ('Gap persistence failed' if not gap_persistence_ok else 'Feed is stale or has unresolved gaps')
            )
            write_feed_health(
                self.store,
                state='STALE',
                verified=False,
                gap_persistence_ok=gap_persistence_ok,
                heartbeat_at=now,
                valid_until=None,
                provider='upstox',
                subscriptions=self.stream._keys,
                last_event_at=self._last_event_at,
                last_error=reason,
                data_mode=self.data_mode,
            )
            self._persist_alert(
                'PROVIDER_DISCONNECT',
                now=now,
                severity='WARNING',
                message=f'Live provider disconnect or stale feed detected ({reason})',
                active_gaps=active_gaps,
                gap_persistence_ok=gap_persistence_ok,
            )
            self._persist_alert(
                'STALE_DATA_WARNING',
                now=now,
                severity='WARNING',
                message=f'Live data is STALE; confirmed signals suppressed ({reason})',
                active_gaps=active_gaps,
                gap_persistence_ok=gap_persistence_ok,
            )

        return {
            'poll_status': poll_status,
            'events_pushed': events_pushed,
            'sampled_bars': sampled_bars,
            'scanner_outputs': scanner_outputs,
            'issues': issues_recorded,
            'market_info': market_info_seen,
            'health': read_feed_health(self.store, now=now),
        }

    def poll_and_process(self, as_of=None):
        """Alias for step(as_of=as_of)."""
        return self.step(as_of=as_of)

    def repair_screening(self, *, operator_authorized=False):
        """Rebuild failed persisted screening state without opening a connection."""
        if operator_authorized is not True:
            raise ValueError('explicit operator authorization required')
        store = self._open_existing_store()
        if store is None:
            raise ValueError('existing database is required')
        return self._sync_screening(_utc(self.utcnow()))

    def run(self, stream, keys, *, mapping, historical_fetch, operator_authorized=False,
            max_steps, should_stop=None):
        """Drive an explicitly authorized, bounded live session and close it on exit.

        A disconnect is reconnected through the stream's existing bounded retry
        policy. Durable gaps are recovered only after a new connection is active;
        authorized-live recovery also requires a newly received canonical event.
        The caller may run successive bounded sessions or request an early stop.
        """
        if operator_authorized is not True:
            raise ValueError('explicit operator authorization required')
        if type(max_steps) is not int or not 1 <= max_steps <= 10000:
            raise ValueError('max_steps must be an integer between 1 and 10000')
        if should_stop is not None and not callable(should_stop):
            raise ValueError('should_stop must be callable')
        results = []
        started_ok = False
        try:
            started = self.start(stream, keys, mapping=mapping, historical_fetch=historical_fetch,
                                 operator_authorized=True)
            started_ok = True
            if self.stream is None or self.stream._connection is None:
                raise RuntimeError('live stream connection unavailable')
            for _ in range(max_steps):
                if should_stop is not None and should_stop():
                    break
                result = self.step()
                results.append(result)
                if self.stream.recovery_callback_failed:
                    raise RuntimeError('durable gap persistence failed')
                if (result['poll_status'] in ('FEED_ERROR', 'BACKPRESSURE', 'DISCONNECTED')
                        or (result['poll_status'] == 'TIMEOUT' and self.stream.state == 'STALE')):
                    if not self.stream.reconnect(operator_authorized=True):
                        raise RuntimeError('live stream reconnect failed')
                    continue
                if self.stream.state == 'STALE' and self.coordinator.feed_connected():
                    gaps = [json.loads(row[0]) for row in self.store.db.execute(
                        "SELECT payload FROM records WHERE kind='feed_gap' ORDER BY id")]
                    for gap in gaps:
                        self.reconcile_backfill(gap['instrument_id'], gap['timeframe'],
                                                as_of=_utc(self.utcnow()), authorized=True)
            return {'started': started, 'steps': results}
        finally:
            if started_ok:
                self.shutdown()
            else:
                # Do not overwrite another owner's health when startup fails
                # before this runtime has acquired authority.
                self._drop_authority()
                if self.stream is not None:
                    self.stream.close()
                if self.store is not None:
                    self.store.close()
                    self.store = None

    def reconcile_backfill(self, instrument_id, timeframe, *, as_of, authorized=False):
        try:
            return self._reconcile_backfill(instrument_id,timeframe,as_of=as_of,authorized=authorized)
        except BaseException:
            self._drop_authority()
            raise

    def _reconcile_backfill(self, instrument_id, timeframe, *, as_of, authorized=False):
        """Recover gap via authoritative historical backfill and clear health when all gaps resolve."""
        if self.coordinator is None or self.store is None or self.stream is None:
            raise ValueError('service must be started before reconciling backfill')
        now = _utc(as_of)
        projection = self.coordinator.recover(instrument_id, timeframe, as_of=now, authorized=authorized)
        remaining_gaps = self.store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]
        stream_connected = (
            getattr(self.stream, '_connection', object()) is not None
            and getattr(self.stream, '_connection', None) is not self._broken_connection
            and self.stream.state in ('CONNECTED_UNVERIFIED', 'STALE')
            and not self.stream.recovery_callback_failed
        )
        if remaining_gaps == 0 and stream_connected and (self.data_mode != 'AUTHORIZED_LIVE' or self._last_event_at is not None):
            if self.data_mode == 'AUTHORIZED_LIVE' and self._owner_lock is None:
                from argus.live_owner import LiveOwnerLock
                self._owner_lock=LiveOwnerLock(self.db_path)
                self._owner_lock.acquire()
                self.store.live_owner_token=self._owner_lock.token
            if self.stream.state == 'STALE':
                self.stream.state = 'CONNECTED_UNVERIFIED'
            write_feed_health(
                self.store,
                state='CONNECTED',
                verified=True,
                gap_persistence_ok=True,
                heartbeat_at=now,
                valid_until=now + timedelta(seconds=self.lease_seconds),
                provider='upstox',
                subscriptions=self.stream._keys,
                last_event_at=self._last_event_at,
                last_error=None,
                data_mode=self.data_mode,
            )
            self._persist_alert(
                'PROVIDER_RECOVERY',
                now=now,
                severity='INFO',
                message='All live feed gaps recovered and technical projections reconciled',
                active_gaps=0,
                gap_persistence_ok=True,
            )
            self._episode += 1
            self._emitted_outage_alerts.clear()
            try:
                self._sync_screening(now)
            except Exception:
                self._drop_authority()
                try:
                    write_feed_health(self.store, state='STALE', verified=False,
                                      gap_persistence_ok=True, heartbeat_at=now,
                                      last_error='Opportunity synchronization failed', data_mode=self.data_mode)
                except Exception:
                    pass
                raise
        return projection

    def shutdown(self):
        """Cleanly close stream and aggregators while preserving unresolved feed_gap records."""
        # Make live health unavailable immediately even if subsequent database
        # cleanup fails or blocks.
        self._drop_authority()
        now = _utc(self.utcnow())
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
        for agg in self.aggregators.values():
            if not getattr(agg, '_closed', False):
                finish_at = max(now, agg._watermark) if getattr(agg, '_watermark', None) is not None else now
                try:
                    agg.finish(finish_at)
                except Exception:
                    agg._closed = True
        health = None
        if self.store is not None:
            prior = read_feed_health(self.store, now=now)
            has_health = self.store.db.execute("SELECT 1 FROM records WHERE kind='feed_health' AND id='current'").fetchone() is not None
            gap_ok = (not (self.stream and self.stream.recovery_callback_failed)) and (
                prior['gap_persistence_ok'] if has_health else True
            )
            write_feed_health(
                self.store,
                state='DISCONNECTED',
                verified=False,
                gap_persistence_ok=gap_ok,
                heartbeat_at=now,
                valid_until=None,
                provider='upstox',
                subscriptions=self.stream._keys if self.stream is not None else (),
                last_event_at=self._last_event_at,
                last_error=None,
                data_mode=self.data_mode,
            )
            health = read_feed_health(self.store, now=now)
            self.store.close()
            self.store = None
        return health
