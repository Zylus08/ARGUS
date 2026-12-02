"""Explicit fixture calendar and conservative, per-context warm-up audit.

Fixture sessions are not NSE history. Interval boundaries are phase-anchored;
daily bars span all trading phases of a session. No bars are invented for
holidays or scheduled closures. Caller supplies the entire expected calendar.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .domain import DataMode, DataProvenance, DataState, MarketSession, SessionPhase
from .historical import instant, validate_candle
from .sessions import trading_intervals

UTC = timezone.utc
IST = ZoneInfo('Asia/Kolkata')


def fixture_calendar(start_date: date, end_date: date, *, holidays=(), special=None,
                     instrument_id: str | None = None, version: str = 'fixture-v1') -> list[MarketSession]:
    """Generate a weekday fixture calendar; specials map dates to phase tuples.

    Each phase tuple is (name, local start time, local end time, is_trading).
    Explicit specials override weekends/holidays; empty phases denote closure.
    """
    if end_date < start_date or not version:
        raise ValueError('invalid calendar bounds/version')
    special = special or {}
    holidays = set(holidays)
    provenance = DataProvenance(source='synthetic fixture calendar', retrieved_at=datetime(2000, 1, 1, tzinfo=UTC),
                                data_mode=DataMode.SYNTHETIC, verification=DataState.UNVERIFIED)
    sessions = []
    day = start_date
    while day <= end_date:
        if day in special:
            definitions = special[day]
            kind = 'SPECIAL' if definitions else 'HOLIDAY'
        elif day.weekday() >= 5 or day in holidays:
            definitions, kind = [], 'HOLIDAY'
        else:
            definitions, kind = [('continuous', time(9, 15), time(15, 30), True)], 'REGULAR'
        phases = [SessionPhase(name=name, start=datetime.combine(day, start, IST),
                               end=datetime.combine(day, end, IST), trading=trading)
                  for name, start, end, trading in definitions]
        sessions.append(MarketSession(session_id=f'fixture-{instrument_id or "all"}-{day.isoformat()}',
                         exchange='NSE', trading_date=day, phases=phases, provenance=provenance,
                         kind=kind, instrument_id=instrument_id, calendar_version=version))
        day += timedelta(days=1)
    return sessions


def expected_intervals(sessions: list[MarketSession], timeframe: str, instrument_id: str) -> list[dict]:
    if timeframe not in ('5m', '15m', '60m', '1d'):
        raise ValueError('unsupported timeframe')
    selected = [s for s in sessions if s.instrument_id in (None, instrument_id)]
    if len({s.calendar_version for s in selected}) > 1:
        raise ValueError('mixed calendar versions')
    if len({s.trading_date for s in selected}) != len(selected):
        raise ValueError('ambiguous session policy for instrument/date')
    result = []
    for session in sorted(selected, key=lambda s: s.trading_date):
        phases = [p for p in session.phases if p.trading]
        if not phases:
            continue
        spans = [(phases[0].start, phases[-1].end)] if timeframe == '1d' else trading_intervals(session, int(timeframe[:-1]))
        result.extend({'session_id': session.session_id, 'start': a, 'end': b} for a, b in spans)
    return result


def audit_warmup(instrument_id: str, timeframe: str, candles: list[dict], sessions: list[MarketSession],
                 as_of: datetime, *, rvol_lookback: int = 20) -> dict:
    """Audit the trailing expected interval sequence, choosing latest available revision.

    This checks only the supplied calendar horizon; it cannot prove that the
    caller supplied all sessions. Duplicate same-revision payload conflicts
    invalidate an interval; later finalized revisions supersede older records.
    """
    if as_of.tzinfo is None or as_of.utcoffset() is None or rvol_lookback < 1:
        raise ValueError('as_of must be aware and lookback positive')
    as_of = as_of.astimezone(UTC)
    expected = [x for x in expected_intervals(sessions, timeframe, instrument_id) if x['end'] <= as_of]
    expected_keys = {(x['session_id'], x['start'], x['end']) for x in expected}
    grouped = defaultdict(list)
    invalid = []
    for row in candles:
        try:
            if row['instrument_id'] != instrument_id or row['timeframe'] != timeframe:
                raise ValueError('wrong context')
            validate_candle(row)
            key = (row['session_id'], instant(row['start']), instant(row['end']))
            if key not in expected_keys:
                raise ValueError('candle outside eligible intervals')
            if instant(row['available_at']) > as_of:
                continue
            grouped[key].append(row)
        except (KeyError, ValueError, TypeError) as exc:
            invalid.append(str(exc))
    duplicate_count = sum(max(0, len(rows)-len({r['revision'] for r in rows})) for rows in grouped.values())
    missing, states = [], []
    for interval in expected:
        key = (interval['session_id'], interval['start'], interval['end'])
        rows = grouped.get(key, [])
        if not rows:
            missing.append(interval['start'].isoformat())
            states.append(None)
            continue
        max_revision = max(r['revision'] for r in rows)
        latest = [r for r in rows if r['revision'] == max_revision]
        if any(r != latest[0] for r in latest[1:]):
            invalid.append('conflicting payloads at same revision')
            states.append(None)
        elif not latest[0]['finalized']:
            states.append(None)
        else:
            states.append(latest[0])
    close_count = volume_count = 0
    signature = volume_signature = None
    for row in reversed(states):
        if row is None:
            break
        current = (row['source'], row['data_mode'], row['adjustment_basis'])
        if signature is not None and current != signature:
            break
        signature = current
        close_count += 1
        if row.get('corporate_action_discontinuity'):
            break
    for row in reversed(states):
        if row is None or row['volume'] is None:
            break
        current = (row['source'], row['data_mode'], row['adjustment_basis'], row.get('volume_unit', 'UNSPECIFIED'))
        if volume_signature is not None and current != volume_signature:
            break
        volume_signature = current
        volume_count += 1
        if row.get('corporate_action_discontinuity'):
            break
    versions = sorted({s.calendar_version for s in sessions if s.instrument_id in (None, instrument_id)})
    return {'instrument_id': instrument_id, 'timeframe': timeframe, 'calendar_version': versions[0] if len(versions) == 1 else None,
            'calendar_verified': False, 'calendar_horizon_note': 'Only supplied calendar dates are assessed.',
            'expected_interval_count': len(expected), 'valid_consecutive_closes': close_count,
            'valid_consecutive_volumes': volume_count, 'missing_intervals': missing,
            'duplicate_count': duplicate_count, 'invalid_records': invalid,
            'provisional_interval_count': sum(bool(rows) and not max(rows, key=lambda r:r['revision'])['finalized'] for rows in grouped.values()),
            'adjustment_compatible': close_count == len(states) if states else False,
            'sma': {str(n): close_count >= n for n in (5, 20, 50, 200)},
            'first_5_20_cross': close_count >= 21, 'first_50_200_cross': close_count >= 201,
            'rvol': volume_count >= rvol_lookback + 1,
            'reason': 'Trailing eligible sequence is incomplete or incompatible.' if close_count < len(states) else 'Readiness applies only to the supplied unverified calendar.'}
