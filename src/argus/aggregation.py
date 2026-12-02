"""Session-aware event aggregation; never asserts exchange OHLC equivalence."""
from __future__ import annotations
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from heapq import heappop, heappush
from .domain import MarketEvent
from .temporal import expected_intervals


def _utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('aware timestamp required')
    return value.astimezone(timezone.utc)


class CandleAggregator:
    """One instrument/timeframe with explicit fixture calendar and watermark.

    Cumulative baselines are explicit trusted pre-event session volumes.
    Missing baseline, a gap, or negative delta renders session volume unavailable.
    Events after an established watermark are never silently backfilled.
    """
    def __init__(self, instrument_id, timeframe, sessions, *, source_kind,
                 volume_semantics, lateness=timedelta(0), cumulative_baselines=None, max_pending=10000,
                 max_event_ids=100000):
        if not instrument_id or source_kind not in ('TRADE_COMPLETE_FIXTURE', 'SAMPLED_PRICE'):
            raise ValueError('explicit instrument and source kind required')
        if volume_semantics not in ('TRADE_QUANTITY', 'CUMULATIVE_SESSION', 'UNKNOWN'):
            raise ValueError('unknown volume semantics')
        if source_kind == 'SAMPLED_PRICE' and volume_semantics == 'TRADE_QUANTITY':
            raise ValueError('sampled quotes cannot be treated as complete trades')
        if not isinstance(lateness, timedelta) or lateness < timedelta(0):
            raise ValueError('lateness must be nonnegative')
        if type(max_pending) is not int or max_pending < 1:
            raise ValueError('max_pending must be positive')
        if type(max_event_ids) is not int or max_event_ids < 1:
            raise ValueError('max_event_ids must be positive')
        self.instrument_id, self.timeframe = instrument_id, timeframe
        self.sessions, self.source_kind, self.volume_semantics = list(sessions), source_kind, volume_semantics
        self.lateness = lateness
        self.max_pending = max_pending
        self.max_event_ids = max_event_ids
        self.intervals = expected_intervals(self.sessions, timeframe, instrument_id)
        self.starts = [x['start'] for x in self.intervals]
        self.session_by_id = {s.session_id: s for s in self.sessions if s.instrument_id in (None, instrument_id)}
        self._previous = {}
        for key, value in (cumulative_baselines or {}).items():
            val = Decimal(str(value))
            if not val.is_finite() or val < 0:
                raise ValueError('invalid cumulative baseline')
            self._previous[key] = val
        self._invalid_sessions, self._seen, self._heap, self._bars = set(), {}, [], {}
        self._watermark, self._closed = None, False
        self.issues = []

    def _interval(self, timestamp):
        index = bisect_right(self.starts, timestamp) - 1
        if index < 0:
            raise ValueError('event outside eligible interval')
        interval = self.intervals[index]
        session = self.session_by_id[interval['session_id']]
        if not (interval['start'] <= timestamp < interval['end']) or not any(
            p.trading and p.start <= timestamp < p.end for p in session.phases
        ):
            raise ValueError('event outside trading phase')
        return index, interval

    def push(self, event):
        if self._closed: raise ValueError('aggregator is closed')
        if not isinstance(event, MarketEvent): raise TypeError('event must be a MarketEvent')
        if self.source_kind == 'TRADE_COMPLETE_FIXTURE' and event.provenance.data_mode.value != 'SYNTHETIC':
            raise ValueError('complete trade fixture must be explicitly synthetic')
        if event.instrument_id != self.instrument_id or event.exchange_event_at is None or event.price is None:
            raise ValueError('instrument, exchange timestamp and observed price required')
        timestamp = _utc(event.exchange_event_at)
        if event.available_at < timestamp: raise ValueError('event available before exchange timestamp')
        if event.volume_semantics != self.volume_semantics: raise ValueError('event volume semantics mismatch')
        index, interval = self._interval(timestamp)
        fingerprint = event.model_dump(mode='json')
        # Re-delivery of the same observation can have a new receive/transport
        # timestamp; identity-bearing market data must still match exactly.
        fingerprint.pop('received_at',None)
        fingerprint.pop('available_at',None)
        fingerprint.pop('provider_at',None)
        fingerprint['provenance'].pop('retrieved_at',None)
        if event.event_id in self._seen:
            if self._seen[event.event_id] != fingerprint: raise ValueError('conflicting duplicate event ID')
            return 'DUPLICATE'
        if self._watermark is not None and timestamp <= self._watermark:
            self._invalid_sessions.add(interval['session_id'])
            self.issues.append({'code': 'LATE_EVENT', 'event_id': event.event_id,
                                'instrument_id': self.instrument_id, 'timeframe': self.timeframe,
                                'session_id': interval['session_id'],
                                'candle_start': interval['start'].isoformat(), 'candle_end': interval['end'].isoformat(),
                                'requires_recovery_and_possible_retraction': True})
            return 'LATE_REJECTED'
        if len(self._heap) >= self.max_pending or len(self._seen) >= self.max_event_ids:
            self._invalid_sessions.add(interval['session_id'])
            self.issues.append({'code': 'BACKPRESSURE', 'event_id': event.event_id,
                                'instrument_id': self.instrument_id, 'timeframe': self.timeframe,
                                'session_id': interval['session_id'],
                                'candle_start': interval['start'].isoformat(),
                                'requires_recovery_and_possible_retraction': True})
            return 'BACKPRESSURE'
        self._seen[event.event_id] = fingerprint
        heappush(self._heap, (timestamp, event.sequence if event.sequence is not None else -1,
                              event.event_id, index, event))
        return 'QUEUED'

    def mark_gap(self, session_id):
        if session_id not in self.session_by_id: raise ValueError('unknown session')
        self._invalid_sessions.add(session_id)
        self.issues.append({'code': 'GAP', 'session_id': session_id})

    def _apply(self, index, event):
        interval = self.intervals[index]
        sid = interval['session_id']
        bar = self._bars.get(index)
        source, mode = event.provenance.source, event.provenance.data_mode.value
        if bar is None:
            bar = {'instrument_id': self.instrument_id, 'timeframe': self.timeframe, 'session_id': sid,
                   'start': interval['start'].isoformat(), 'end': interval['end'].isoformat(),
                   'available_at': event.available_at.isoformat(), 'open': event.price, 'high': event.price,
                   'low': event.price, 'close': event.price, 'volume': Decimal(0),
                   'source': source, 'data_mode': mode, 'adjustment_basis': 'UNVERIFIED',
                   'revision': 1, 'finalized': False,
                   'provenance': event.provenance.model_dump(mode='json'),
                   'construction': self.source_kind, 'volume_semantics': self.volume_semantics,
                   'ohlc_quality': 'SYNTHETIC_TRADES' if self.source_kind == 'TRADE_COMPLETE_FIXTURE'
                                   else 'OBSERVED_UPDATES_NOT_EXCHANGE_OHLC'}
            self._bars[index] = bar
        elif source != bar['source'] or mode != bar['data_mode']:
            raise ValueError('mixed provider provenance within candle')
        bar['high'] = max(bar['high'], event.price)
        bar['low'] = min(bar['low'], event.price)
        bar['close'] = event.price
        bar['available_at'] = max(_utc(datetime.fromisoformat(bar['available_at'])), event.available_at).isoformat()
        if self.volume_semantics == 'UNKNOWN':
            bar['volume'] = None
        elif event.volume is None:
            self._invalid_sessions.add(sid)
            self.issues.append({'code': 'MISSING_VOLUME', 'event_id': event.event_id})
            bar['volume'] = None
        elif self.volume_semantics == 'TRADE_QUANTITY':
            if sid not in self._invalid_sessions and bar['volume'] is not None:
                bar['volume'] += event.volume
        else:
            previous = self._previous.get(sid)
            if previous is None:
                self._invalid_sessions.add(sid)
                self.issues.append({'code': 'CUMULATIVE_BASELINE_UNAVAILABLE', 'session_id': sid})
            elif event.volume < previous:
                self._invalid_sessions.add(sid)
                self.issues.append({'code': 'NEGATIVE_VOLUME_DELTA', 'event_id': event.event_id})
            elif sid not in self._invalid_sessions and bar['volume'] is not None:
                bar['volume'] += event.volume - previous
            self._previous[sid] = event.volume
        if sid in self._invalid_sessions: bar['volume'] = None

    @staticmethod
    def _serialize(bar, finalized, at):
        result = dict(bar)
        for field in ('open', 'high', 'low', 'close', 'volume'):
            if result[field] is not None: result[field] = float(result[field])
        result['finalized'] = finalized
        if finalized: result['available_at'] = max(_utc(datetime.fromisoformat(result['end'])), at).isoformat()
        return result

    def advance(self, clock):
        if self._closed: raise ValueError('aggregator is closed')
        clock = _utc(clock)
        watermark = clock - self.lateness
        if self._watermark is not None and watermark < self._watermark: raise ValueError('clock cannot move backwards')
        while self._heap and self._heap[0][0] <= watermark:
            _, _, _, index, event = self._heap[0]
            if event.available_at > clock: break
            heappop(self._heap)
            self._apply(index, event)
        pending = self._heap[0][0] if self._heap else None
        ready = [i for i in self._bars if self.intervals[i]['end'] <= watermark
                 and (pending is None or self.intervals[i]['end'] <= pending)]
        output = []
        for i in sorted(ready):
            bar = self._bars.pop(i)
            if bar['session_id'] in self._invalid_sessions: bar['volume'] = None
            output.append(self._serialize(bar, True, clock))
        self._watermark = watermark
        return output

    def provisional(self):
        return [self._serialize(self._bars[i], False, _utc(datetime.fromisoformat(self._bars[i]['available_at'])))
                for i in sorted(self._bars)]

    def finish(self, clock):
        output = self.advance(clock)
        if self._heap or self._bars: self.issues.append({'code': 'INCOMPLETE_AT_END_OF_STREAM'})
        self._closed = True
        return output
