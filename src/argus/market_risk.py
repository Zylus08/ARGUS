"""Point-in-time market-risk metrics from finalized, calendar-aligned daily bars."""
from __future__ import annotations

from collections import defaultdict
from contextlib import nullcontext
from copy import deepcopy
from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from functools import lru_cache
import hashlib
import json

from .domain import MarketSession
from .historical import instant, validate_candle
from .temporal import IST, expected_intervals


_ADJUSTED_BASES = {'SPLIT_ADJUSTED', 'TOTAL_RETURN_ADJUSTED', 'SPLIT_AND_DIVIDEND_ADJUSTED'}
_PRICE_WINDOW = 364
_ANNUALIZATION_SESSIONS = 252
_DEFINITIONS = {
    'beta': ('Beta', 'ratio', 'Covariance of aligned daily simple returns divided by benchmark return variance.'),
    'annualized_volatility': ('Annualised volatility', 'percent', 'Sample standard deviation of daily simple returns multiplied by the square root of 252.'),
    '52_week_high': ('52-week high', 'price', 'Maximum adjusted daily high over 52 weeks.'),
    '52_week_low': ('52-week low', 'price', 'Minimum adjusted daily low over 52 weeks.'),
}


def _metric(name, state, reason='', **details):
    label, unit, method = _DEFINITIONS[name]
    return {'metric': name, 'display_name': label, 'unit': unit, 'methodology': method,
            'value': None, 'state': state, 'reason': reason, 'inputs': [], 'coverage': 0.0,
            'period_start': None, 'period_end': None, 'available_at': None,
            'freshness': 'UNAVAILABLE', 'currency': None, **details}


@lru_cache(maxsize=2048)
def _session(payload):
    return MarketSession.model_validate_json(payload)


def _basis(bar):
    basis = bar['adjustment_basis'].strip().upper().replace('-', '_')
    if (basis == 'FIXTURE_UNADJUSTED' and bar['data_mode'] == 'SYNTHETIC'
            and bar['source'] == 'fixture'):
        return 'SYNTHETIC_NO_CORPORATE_ACTIONS'
    return basis if basis in _ADJUSTED_BASES else None


def _series(payloads, slots):
    """Choose the latest eligible revision per session, without mixing sources."""
    groups = defaultdict(list)
    for payload in payloads:
        row = json.loads(payload)
        try:
            start = instant(row['start'])
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if start in slots:
            groups[start].append(row)

    accepted = {}
    for start, candidates in groups.items():
        if len({row.get('source') for row in candidates}) != 1:
            return {}, 'INCOMPATIBLE_BASIS', 'Multiple price sources overlap the same session.'
        latest = max(candidates, key=lambda row: row.get('revision', -1))
        if any(row['revision'] == latest['revision'] and row != latest for row in candidates):
            return {}, 'UNVERIFIED', 'Conflicting revisions were reported for the same session.'
        try:
            validate_candle(latest)
            end, session_id = slots[start]
            if (latest['session_id'] != session_id or instant(latest['end']) != end
                    or not latest['finalized']):
                continue
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if latest.get('corporate_action_discontinuity'):
            return {}, 'INVALID', 'An unresolved corporate-action discontinuity affects the window.'
        if _basis(latest) is None:
            return {}, 'UNVERIFIED', 'The price adjustment basis is missing or unverified.'
        accepted[start] = latest

    signatures = {(_basis(row), row['data_mode'], row['source']) for row in accepted.values()}
    if len(signatures) > 1:
        return {}, 'INCOMPATIBLE_BASIS', 'Price source, data mode or adjustment basis changes within the window.'
    return accepted, None, ''


def _pair_slots(slots, calendar_days, start_day):
    starts = [value for value in sorted(slots) if value.astimezone(IST).date() >= start_day]
    pairs = []
    for left, right in zip(starts, starts[1:]):
        left_day, right_day = left.astimezone(IST).date(), right.astimezone(IST).date()
        days_between = (right_day - left_day).days
        if all(left_day + timedelta(days=offset) in calendar_days for offset in range(1, days_between)):
            pairs.append((left, right))
    return pairs


def _returns(prices, intervals):
    return [(left, right, Decimal(str(prices[right]['close'])) / Decimal(str(prices[left]['close'])) - 1)
            for left, right in intervals if left in prices and right in prices]


def _source_summary(rows):
    if not rows:
        return {}
    ordered = sorted(rows, key=lambda row: instant(row['start']))
    first = ordered[0]
    revision_keys = [(row['session_id'], row['revision'], row['available_at']) for row in ordered]
    return {'instrument_id': first['instrument_id'], 'field': 'daily_adjusted_price',
            'source': first['source'], 'data_mode': first['data_mode'], 'adjustment_basis': _basis(first),
            'observations': len(ordered), 'available_at': max(instant(r['available_at']) for r in ordered).isoformat(),
            'revision_digest': hashlib.sha256(json.dumps(revision_keys, separators=(',', ':')).encode()).hexdigest()}


def _sample(name, expected, intervals, legs, **metadata):
    if not intervals:
        return _metric(name, 'INSUFFICIENT_HISTORY', 'No eligible observations in the requested window.',
                       observations=0, expected_observations=expected, **metadata)
    endpoints = {stamp for interval in intervals for stamp in interval}
    inputs = [_source_summary([leg[stamp] for stamp in endpoints if stamp in leg]) for leg in legs]
    return _metric(name, 'VALID', period_start=min(endpoints).astimezone(IST).date().isoformat(),
                   period_end=max(endpoints).astimezone(IST).date().isoformat(),
                   observations=len(intervals), expected_observations=expected,
                   coverage=len(intervals) / expected if expected else 0.0, inputs=inputs,
                   available_at=max((instant(r['available_at']) for r in inputs if r), default=None).isoformat(),
                   adjustment_basis=inputs[0].get('adjustment_basis'), **metadata)


def _sample_with_minimum(name, expected, intervals, legs, minimum, **metadata):
    result = _sample(name, expected, intervals, legs, min_observations=minimum, **metadata)
    if len(intervals) < minimum:
        result.update(state='INSUFFICIENT_HISTORY', reason=f'At least {minimum} eligible daily return intervals are required.')
    return result


def _freshness(result, expected_slots, covered_days, start_day, end_day):
    """Report input freshness separately from the mathematical validity state."""
    if result['period_end'] is None:
        return
    latest = max((stamp.astimezone(IST).date().isoformat() for stamp in expected_slots), default=None)
    if latest is not None and result['period_end'] < latest:
        result['freshness'] = 'STALE'
    elif any(start_day + timedelta(days=offset) not in covered_days
             for offset in range((end_day - start_day).days)):
        result['freshness'] = 'UNVERIFIED'
    else:
        result['freshness'] = 'FRESH'


def _calendar(payloads, instrument_id, cutoff):
    sessions = [_session(payload) for payload in payloads]
    if len({(s.exchange, s.timezone) for s in sessions}) > 1 or any(s.timezone != str(IST) for s in sessions):
        raise ValueError('Daily market risk requires one compatible exchange calendar.')
    intervals = expected_intervals(sessions, '1d', instrument_id)
    slots = {row['start']: (row['end'], row['session_id']) for row in intervals if row['end'] <= cutoff}
    calendar_days = {session.trading_date for session in sessions}
    verified = bool(sessions) and all(s.provenance.verification.value == 'VALID' for s in sessions)
    modes = {s.provenance.data_mode.value for s in sessions}
    versions = {s.calendar_version for s in sessions}
    exchanges = {s.exchange for s in sessions}
    return slots, calendar_days, verified, modes, next(iter(versions), None), next(iter(exchanges), None)


def _available_series(payloads, slots, verified_calendar, calendar_modes):
    prices, issue, reason = _series(payloads, slots)
    if not issue and prices:
        mode = next(iter(prices.values()))['data_mode']
        if ((mode == 'SYNTHETIC' and calendar_modes != {'SYNTHETIC'})
                or (mode != 'SYNTHETIC' and (not verified_calendar or 'SYNTHETIC' in calendar_modes))):
            return {}, 'UNVERIFIED', 'Price data and calendar provenance are incompatible or unverified.'
    return prices, issue, reason


@lru_cache(maxsize=128)
def _calculate(instrument_id, benchmark, start_day, price_start_day, lookback_days, min_observations,
               stock_sessions, benchmark_sessions, stock_payloads, benchmark_payloads, cutoff):
    risk_meta = {'benchmark': benchmark, 'lookback_days': lookback_days, 'return_frequency': 'daily',
                 'return_type': 'simple'}
    try:
        stock_slots, stock_days, stock_verified, stock_modes, stock_version, stock_exchange = _calendar(stock_sessions, instrument_id, cutoff)
        bench_slots, bench_days, bench_verified, bench_modes, bench_version, bench_exchange = _calendar(benchmark_sessions, benchmark, cutoff)
    except ValueError:
        return {key: _metric(key, 'INCOMPATIBLE_BASIS', 'The supplied trading calendar is ambiguous.', **risk_meta)
                for key in _DEFINITIONS}
    price_slots = {stamp: span for stamp, span in stock_slots.items() if stamp.astimezone(IST).date() >= price_start_day}
    stock_slots = {stamp: span for stamp, span in stock_slots.items() if stamp.astimezone(IST).date() >= start_day}
    bench_slots = {stamp: span for stamp, span in bench_slots.items() if stamp.astimezone(IST).date() >= start_day}
    stock, stock_issue, stock_reason = _available_series(stock_payloads, stock_slots, stock_verified, stock_modes)
    bench, bench_issue, bench_reason = _available_series(benchmark_payloads, bench_slots, bench_verified, bench_modes)
    prices, price_issue, price_reason = _available_series(stock_payloads, price_slots, stock_verified, stock_modes)

    stock_intervals = _pair_slots(stock_slots, stock_days, start_day)
    bench_intervals = set(_pair_slots(bench_slots, bench_days, start_day))
    # An interval must be adjacent for both series and have matching exchange
    # close boundaries. Omitting a candle suppresses both neighbouring returns.
    paired = [pair for pair in stock_intervals if pair in bench_intervals and all(
        stock_slots[stamp][0] == bench_slots[stamp][0] for stamp in pair)]
    with localcontext() as context:
        context.prec = 34
        stock_returns = _returns(stock, stock_intervals)
        vol = _sample_with_minimum('annualized_volatility', len(stock_intervals),
                                   [(left, right) for left, right, _ in stock_returns], [stock], min_observations,
                                   lookback_days=lookback_days, return_frequency='daily', return_type='simple',
                                   annualization_sessions=_ANNUALIZATION_SESSIONS, calendar_version=stock_version)
        if stock_issue:
            vol.update(state=stock_issue, reason=stock_reason)
        if vol['state'] == 'VALID':
            values = [value for _, _, value in stock_returns]
            mean = sum(values) / len(values)
            variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
            vol['value'] = str((variance * _ANNUALIZATION_SESSIONS).sqrt() * 100)

        missing = 'stock' if not stock else 'benchmark'
        beta = _metric('beta', 'INSUFFICIENT_HISTORY', f'No eligible {missing} prices are available.',
                       observations=0, expected_observations=len(paired), min_observations=min_observations, **risk_meta)
        if benchmark == instrument_id:
            beta.update(state='INVALID', reason='Stock and benchmark must identify separate instruments.')
        elif stock_issue:
            beta.update(state=stock_issue, reason=stock_reason)
        elif bench_issue:
            beta.update(state=bench_issue, reason=bench_reason)
        elif stock and bench:
            stock_first, bench_first = next(iter(stock.values())), next(iter(bench.values()))
            if (stock_version != bench_version or stock_exchange != bench_exchange
                    or _basis(stock_first) != _basis(bench_first) or stock_first['data_mode'] != bench_first['data_mode']):
                beta.update(state='INCOMPATIBLE_BASIS', reason='Stock and benchmark calendar, data mode and price adjustment must agree.')
            else:
                complete_pairs = [pair for pair in paired if all(stamp in stock and stamp in bench for stamp in pair)]
                beta = _sample_with_minimum('beta', len(paired), complete_pairs, [stock, bench], min_observations,
                                            calendar_version=stock_version, **risk_meta)
                if beta['state'] == 'VALID':
                    x = [value for _, _, value in _returns(bench, complete_pairs)]
                    y = [value for _, _, value in _returns(stock, complete_pairs)]
                    mx, my = sum(x) / len(x), sum(y) / len(y)
                    variation = sum((value - mx) ** 2 for value in x)
                    if variation == 0:
                        beta.update(state='INVALID', reason='Benchmark return variance is zero.')
                    else:
                        beta['value'] = str(sum((a - mx) * (b - my) for a, b in zip(x, y)) / variation)

    price_end_day = cutoff.astimezone(IST).date()
    _freshness(vol, stock_slots, stock_days, start_day, price_end_day)
    _freshness(beta, {right for _, right in paired}, stock_days & bench_days, start_day, price_end_day)
    observed_slots = [stamp for stamp in price_slots if stamp in prices]
    calendar_complete = bool(stock_days) and all(price_start_day + timedelta(days=offset) in stock_days
                                                for offset in range((price_end_day - price_start_day).days))
    result = {'beta': beta, 'annualized_volatility': vol}
    for name, field, choose in [('52_week_high', 'high', max), ('52_week_low', 'low', min)]:
        row = _sample(name, len(price_slots), [(stamp,) for stamp in observed_slots], [prices],
                      lookback_days=_PRICE_WINDOW, calendar_version=stock_version)
        if price_issue:
            row.update(state=price_issue, reason=price_reason)
        elif not calendar_complete or len(observed_slots) != len(price_slots):
            row.update(state='INSUFFICIENT_HISTORY', reason='Complete daily candle and calendar coverage is required for this window.')
        elif row['state'] == 'VALID':
            row['value'] = str(choose(Decimal(str(prices[stamp][field])) for stamp in observed_slots))
            currencies = {prices[stamp].get('currency') for stamp in observed_slots}
            if len(currencies) == 1:
                row['currency'] = currencies.pop()
        _freshness(row, price_slots, stock_days, price_start_day, price_end_day)
        result[name] = row
    return result


def compute_market_risk(store, instrument_id, *, as_of, benchmark='NIFTY 50', lookback_days=365,
                        min_observations=200):
    """Compute on a versioned daily calendar, caching immutable eligible inputs.

    New finalized revisions change the eligible inputs and invalidate the cached
    result. No market data is fetched by this function.
    """
    if not isinstance(as_of, datetime) or as_of.utcoffset() is None:
        raise ValueError('Market-risk evaluation requires an aware timestamp.')
    if (not isinstance(benchmark, str) or not benchmark.strip() or type(lookback_days) is not int
            or type(min_observations) is not int or not 1 <= lookback_days <= 3650
            or not 2 <= min_observations <= 3650):
        raise ValueError('Invalid market-risk configuration.')
    day = as_of.astimezone(IST).date()
    start_day = day - timedelta(days=lookback_days)
    price_start_day = day - timedelta(days=_PRICE_WINDOW)
    first_day = min(start_day, price_start_day).isoformat()
    sessions = store.db.execute(
        "SELECT json_extract(payload,'$.instrument_id'),payload FROM records WHERE kind='market_session' "
        "AND json_extract(payload,'$.trading_date') BETWEEN ? AND ? "
        "AND (json_extract(payload,'$.instrument_id') IS NULL OR json_extract(payload,'$.instrument_id') IN (?,?)) ORDER BY id",
        (first_day, day.isoformat(), instrument_id, benchmark)).fetchall()
    stock_sessions = tuple(payload for iid, payload in sessions if iid in (None, instrument_id))
    benchmark_sessions = tuple(payload for iid, payload in sessions if iid in (None, benchmark))
    # This SQL guard narrows by start date. Final availability uses normalized
    # instants below so fractional seconds and UTC spelling cannot leak future data.
    payloads = defaultdict(list)
    for iid, available, payload in store.db.execute(
        "SELECT instrument_id,available_at,payload FROM candles WHERE timeframe='1d' AND instrument_id IN (?,?) "
        "AND start >= ? AND start < ? ORDER BY instrument_id,start,source,revision",
        (instrument_id, benchmark, (date.fromisoformat(first_day) - timedelta(days=1)).isoformat(),
         (day + timedelta(days=1)).isoformat())):
        if instant(available) <= as_of:
            payloads[iid].append(payload)
    # Between daily session closures the available calendar slots are identical.
    # Cache on that last closure (and on the publication-gated candle payloads).
    try:
        latest_close = max((phase.end for payload in (*stock_sessions, *benchmark_sessions)
                            for phase in _session(payload).phases if phase.trading and phase.end <= as_of),
                           default=None)
    except ValueError:
        return {key: _metric(key, 'UNVERIFIED', 'The supplied trading calendar is malformed.',
                             computation_time=as_of.isoformat()) for key in _DEFINITIONS}
    cutoff = datetime.combine(day, datetime.min.time(), IST)
    if latest_close is not None and latest_close > cutoff:
        cutoff = latest_close
    values = _calculate(instrument_id, benchmark, start_day, price_start_day, lookback_days, min_observations,
                        stock_sessions, benchmark_sessions, tuple(payloads[instrument_id]),
                        tuple(payloads[benchmark]), cutoff)
    return {key: {**deepcopy(value), 'computation_time': as_of.isoformat()} for key, value in values.items()}


def store_synthetic_benchmark(store, sessions, *, benchmark='NIFTY 50'):
    """Store an explicitly synthetic daily benchmark outside universe membership."""
    if not sessions or any(session.provenance.data_mode.value != 'SYNTHETIC' for session in sessions):
        raise ValueError('Synthetic benchmark requires a labelled synthetic calendar.')
    intervals = expected_intervals(sessions, '1d', benchmark)
    with (nullcontext() if store.db.in_transaction else store.transaction()):
        store.put_instrument({'id': benchmark, 'symbol': benchmark, 'name': 'Synthetic demonstration benchmark',
                              'kind': 'benchmark', 'data_mode': 'SYNTHETIC'})
        for index, interval in enumerate(intervals):
            close = float(17000 + index * 13 + (index * 137 % 89) - (index * 49 % 51))
            end = interval['end'].isoformat()
            store.put_candle({'instrument_id': benchmark, 'timeframe': '1d', 'session_id': interval['session_id'],
                              'start': interval['start'].isoformat(), 'end': end, 'available_at': end,
                              'open': close, 'close': close, 'high': close + 25, 'low': close - 25, 'volume': None,
                              'data_mode': 'SYNTHETIC', 'source': 'fixture', 'adjustment_basis': 'fixture-unadjusted',
                              'revision': 1, 'finalized': True,
                              'provenance': {'source': 'synthetic benchmark fixture', 'data_mode': 'SYNTHETIC',
                                             'retrieved_at': end}})
