"""Transactional technical projection over canonical candles and existing SQLite store.

All reconstruction uses the same calendar-enforcing scanner used for incremental
updates.  It is deliberately simple: a correction replays its whole context.
External callers must provide the complete, versioned calendar and an as-of time.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json

from argus.historical import instant, validate_candle
from argus.scanner import TechnicalScanner


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _hash(value):
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _key(instrument_id, timeframe):
    return json.dumps([instrument_id, timeframe], separators=(',', ':'))


def _as_of(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('as_of must be an aware datetime')
    return value.astimezone(timezone.utc)


def classify_lifecycle(available_at, as_of, *, expiry_seconds=None, stale=False,
                       retracted=False, historical=False):
    """Evaluate an explicitly configured policy at a deterministic instant."""
    available, now = _as_of(available_at), _as_of(as_of)
    if now < available:
        raise ValueError('cannot evaluate a signal before it is available')
    if expiry_seconds is not None and (type(expiry_seconds) is not int or expiry_seconds < 1):
        raise ValueError('expiry_seconds must be a positive integer or unset')
    expires = available + timedelta(seconds=expiry_seconds) if expiry_seconds is not None else None
    state = ('RETRACTED' if retracted else 'STALE' if stale else 'HISTORICAL' if historical else
             'EXPIRY_POLICY_UNSET' if expires is None else 'EXPIRED' if now >= expires else 'ACTIVE')
    freshness = ('STALE' if state in ('STALE','EXPIRED') else
                 'FRESH' if state == 'ACTIVE' else 'UNKNOWN')
    return {'lifecycle_status':state, 'freshness':freshness,
            'expires_at':expires.isoformat() if expires else None,
            'lifecycle_reason':('Historical screening signal; no approved expiry or freshness policy.'
                                if state == 'EXPIRY_POLICY_UNSET' else
                                'Evaluated against the configured policy at the supplied as-of time.')}


class TechnicalRepository:
    """Persist active projections and immutable change history using Store.records.

    Canonical candles remain in Store.candles. Records:
    technical_state / JSON [instrument,timeframe] -> active projection;
    technical_history / SHA256(payload) -> EMIT, REVISE or RETRACT record.
    Each public call performs its writes in one Store transaction.  A failed
    transaction discards the in-memory scanner; next call reconstructs it.
    """

    def __init__(self, store, sessions, *, expiry_seconds=None, rvol_lookback=20, rvol_threshold=1.5):
        if not sessions:
            raise ValueError('a versioned session calendar is required')
        self.store = store
        self.sessions = list(sessions)
        versions = {s.calendar_version for s in self.sessions}
        if len(versions) != 1:
            raise ValueError('mixed calendar versions')
        self.calendar_version = next(iter(versions))
        if expiry_seconds is not None and (type(expiry_seconds) is not int or expiry_seconds < 1):
            raise ValueError('expiry_seconds must be a positive integer or unset')
        self.expiry_seconds = expiry_seconds
        self.rvol_lookback, self.rvol_threshold = rvol_lookback, rvol_threshold
        self._scanners = {}
        # Identical calendars share immutable interval-index maps across contexts.
        self._interval_cache = {}
        self._calendar_versions = {}

    def _new_scanner(self):
        scanner = TechnicalScanner(sessions=self.sessions, rvol_lookback=self.rvol_lookback,
                                   rvol_threshold=self.rvol_threshold)
        scanner._interval_cache = self._interval_cache
        scanner._calendar_versions = self._calendar_versions
        return scanner

    @staticmethod
    def _update(scanner, candle):
        key = (candle['instrument_id'], candle['timeframe'])
        old = scanner.contexts.get(key)
        previous_signature = old.signature if old else None
        current_signature = (candle['source'], candle['data_mode'], candle['adjustment_basis'],
                             candle.get('volume_unit', 'UNSPECIFIED'))
        result = scanner.update(candle)
        if (candle['finalized'] and previous_signature is not None
                and previous_signature != current_signature
                and result['status'] in ('VALID', 'STALE')):
            result['data_quality_issue'] = {'kind':'INCOMPATIBLE_DATA_BASIS',
                                            'instrument_id':key[0], 'timeframe':key[1]}
        return result

    def active(self, instrument_id, timeframe):
        result = self.store.db.execute(
            "SELECT payload FROM records WHERE kind='technical_state' AND id=?",
            (_key(instrument_id, timeframe),),
        ).fetchone()
        return json.loads(result[0]) if result else None

    def history(self, instrument_id, timeframe):
        rows = self.store.db.execute(
            "SELECT payload FROM records WHERE kind='technical_history' ORDER BY rowid"
        )
        return [value for row in rows
                if (value := json.loads(row[0]))['instrument_id'] == instrument_id
                and value['timeframe'] == timeframe]

    def _previous(self, instrument_id, timeframe, now):
        prior = self.active(instrument_id, timeframe)
        if prior:
            if prior['calendar_version'] != self.calendar_version:
                raise ValueError('calendar version mismatch; explicit migration is required')
            if prior.get('expiry_seconds') != self.expiry_seconds:
                raise ValueError('expiry policy mismatch; explicit migration is required')
            if _as_of(datetime.fromisoformat(prior['as_of'])) > now:
                raise ValueError('as_of cannot move backwards on the active projection')
        return prior

    def _load_candles(self, instrument_id, timeframe, now):
        records = self.store.db.execute(
            'SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? ORDER BY start,revision',
            (instrument_id, timeframe),
        )
        grouped = {}
        for row in records:
            candle = json.loads(row[0])
            if instant(candle['available_at']) > now:
                continue
            key = (instant(candle['start']), instant(candle['end']), candle['session_id'])
            # More than one source for one interval is ambiguous: never merge.
            existing = grouped.get(key)
            if existing and existing['source'] != candle['source']:
                raise ValueError('multiple candle sources require explicit reconciliation')
            if not existing or candle['revision'] > existing['revision']:
                grouped[key] = candle
        return [grouped[key] for key in sorted(grouped)]

    def _add_output(self, active_events, active_opportunities, output):
        if output['status'] not in ('VALID', 'STALE'):
            return
        # A gap is not evidence that the earlier crossover never happened.
        # Preserve its identity while marking its present usability as unknown.
        if output.get('data_quality_issue') or output['status'] == 'STALE':
            for identity, existing in list(active_opportunities.items()):
                active_opportunities[identity] = {
                    **existing, 'lifecycle_status':'STALE', 'freshness':'STALE',
                    'lifecycle_reason':'Data gap, incompatible basis or stale input; recovery required.',
                }
        for event in output['events']:
            active_events[event['event_id']] = event
        if output['opportunity']:
            trigger = next(e for e in output['events'] if e['pair'] == '5/20' and e['direction'] == 'BULLISH')
            identity = _hash({'event_id': trigger['event_id'], 'configuration_fingerprint': output['configuration_fingerprint']})
            available_at = datetime.fromisoformat(output['available_at'])
            active_opportunities[identity] = {
                'opportunity_id':identity, 'trigger_event_id':trigger['event_id'], 'signal':output,
                **classify_lifecycle(available_at, available_at, expiry_seconds=self.expiry_seconds),
            }

    def _age_opportunities(self, opportunities, now):
        for identity, opportunity in list(opportunities.items()):
            stale = opportunity.get('lifecycle_status') == 'STALE'
            signal_at = datetime.fromisoformat(opportunity['signal']['available_at'])
            opportunities[identity] = {**opportunity, **classify_lifecycle(
                signal_at, now, expiry_seconds=self.expiry_seconds, stale=stale)}

    def _projection(self, scanner, instrument_id, timeframe, now):
        candles = self._load_candles(instrument_id, timeframe, now)
        events, opportunities = {}, {}
        snapshot = None
        for candle in candles:
            output = self._update(scanner, candle)
            if output['status'] in ('VALID','STALE'):
                snapshot = output
            self._add_output(events, opportunities, output)
        self._age_opportunities(opportunities, now)
        return {'instrument_id':instrument_id, 'timeframe':timeframe,
                'calendar_version':self.calendar_version, 'expiry_seconds':self.expiry_seconds, 'as_of':now.isoformat(),
                'snapshot':snapshot, 'active_events':events, 'active_opportunities':opportunities}

    def _write_projection(self, prior, projection, cause):
        for field, kind in (('active_events','EVENT'), ('active_opportunities','OPPORTUNITY')):
            before = (prior or {}).get(field, {})
            after = projection[field]
            for identity in sorted(before.keys() | after.keys()):
                old, new = before.get(identity), after.get(identity)
                if old == new:
                    continue
                action = 'EMIT' if old is None else ('RETRACT' if new is None else 'REVISE')
                change = {'action':action, 'object_type':kind, 'object_id':identity,
                          'instrument_id':projection['instrument_id'], 'timeframe':projection['timeframe'],
                          'cause':cause, 'value':new if new is not None else old,
                          'lifecycle_status':'RETRACTED' if action == 'RETRACT' else
                              (new or {}).get('lifecycle_status', 'HISTORICAL')}
                self.store.put_record('technical_history', _hash(change), change)
        payload = _json(projection)
        self.store.db.execute(
            "INSERT INTO records(kind,id,payload) VALUES('technical_state',?,?) "
            "ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload",
            (_key(projection['instrument_id'], projection['timeframe']), payload),
        )

    def restore(self, instrument_id, timeframe, *, as_of):
        """Reconstruct latest known canonical revisions and persist projection."""
        now = _as_of(as_of)
        key = (instrument_id, timeframe)
        prior = self._previous(*key, now)
        scanner = self._new_scanner()
        projection = self._projection(scanner, *key, now)
        cause = {'type':'REBUILD', 'as_of':now.isoformat()}
        try:
            with self.store.transaction():
                self._write_projection(prior, projection, cause)
        except Exception:
            self._scanners.pop(key, None)
            raise
        self._scanners[key] = scanner
        return projection

    def advance_clock(self, instrument_id, timeframe, *, as_of):
        """Evaluate an existing lifecycle at an explicit time without new bars."""
        now = _as_of(as_of)
        prior = self._previous(instrument_id, timeframe, now)
        if prior is None:
            raise ValueError('no existing technical projection')
        projection = dict(prior)
        projection['active_events'] = dict(prior['active_events'])
        projection['active_opportunities'] = dict(prior['active_opportunities'])
        projection['as_of'] = now.isoformat()
        self._age_opportunities(projection['active_opportunities'], now)
        with self.store.transaction():
            self._write_projection(prior, projection, {'type':'CLOCK', 'as_of':now.isoformat()})
        return projection

    def process(self, candle, *, as_of):
        """Insert/update a candle and atomically project its technical consequences.

        Later revisions or out-of-order observations trigger a full reconstruction;
        ordinary next bars update a bounded incremental state. Any persistence
        failure discards that context's in-memory state.
        """
        validate_candle(candle)
        now = _as_of(as_of)
        if instant(candle['available_at']) > now:
            raise ValueError('candle is not yet available as_of')
        key = (candle['instrument_id'], candle['timeframe'])
        prior = self._previous(*key, now)
        if key not in self._scanners:
            # Reconstruct cached state from durable data first; this never uses
            # future observations and never mutates the input payload.
            self.restore(*key, as_of=now)
            prior = self.active(*key)
        scanner = self._scanners[key]
        last = scanner.contexts.get(key)
        is_revision = last is not None and instant(candle['start']) <= last.last_start
        cause = {'type':'CANDLE', 'start':candle['start'], 'revision':candle['revision'],
                 'source':candle['source'], 'available_at':candle['available_at'], 'as_of':now.isoformat()}
        try:
            with self.store.transaction():
                inserted = self.store.put_candle(candle)
                if is_revision and not inserted:
                    return {'status':'DUPLICATE', 'projection':prior}
                if is_revision:
                    scanner = self._new_scanner()
                    projection = self._projection(scanner, *key, now)
                else:
                    output = self._update(scanner, candle)
                    projection = dict(prior) if prior else {'instrument_id':key[0], 'timeframe':key[1],
                        'calendar_version':self.calendar_version, 'expiry_seconds':self.expiry_seconds,
                        'active_events':{}, 'active_opportunities':{}, 'snapshot':None}
                    # Avoid mutating the prior projection while diffing it.
                    projection['active_events'] = dict(projection['active_events'])
                    projection['active_opportunities'] = dict(projection['active_opportunities'])
                    projection['as_of'] = now.isoformat()
                    if output['status'] in ('VALID','STALE'):
                        projection['snapshot'] = output
                    self._add_output(projection['active_events'], projection['active_opportunities'], output)
                    self._age_opportunities(projection['active_opportunities'], now)
                self._write_projection(prior, projection, cause)
        except Exception:
            self._scanners.pop(key, None)
            raise
        self._scanners[key] = scanner
        return {'status':'REBUILT' if is_revision else output['status'], 'projection':projection}
