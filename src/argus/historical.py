"""Historical ingestion primitives; no assertion of live/historical equivalence."""
from datetime import datetime, timedelta, timezone
import math
import time

TIMEFRAMES = {'5m', '15m', '60m', '1d'}


def instant(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('timestamp requires offset')
    if result.utcoffset() != timedelta(0):
        raise ValueError('canonical timestamp must be UTC')
    return result.astimezone(timezone.utc)


def validate_candle(candle):
    required = {'instrument_id', 'timeframe', 'session_id', 'start', 'end', 'available_at', 'open', 'high', 'low', 'close', 'volume', 'source', 'data_mode', 'adjustment_basis', 'revision', 'finalized'}
    if not required.issubset(candle):
        raise ValueError('missing candle fields')
    if candle['timeframe'] not in TIMEFRAMES or not candle['instrument_id'] or not candle['session_id'] or not candle['source'] or not candle['adjustment_basis']:
        raise ValueError('invalid candle identity')
    start, end, available = (instant(candle[x]) for x in ('start', 'end', 'available_at'))
    if start >= end or (candle['finalized'] and available < end):
        raise ValueError('invalid candle chronology')
    prices = [candle[x] for x in ('open', 'high', 'low', 'close')]
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in prices):
        raise ValueError('invalid OHLC price')
    o, h, l, c = prices
    if h < max(o, l, c) or l > min(o, h, c):
        raise ValueError('invalid OHLC ordering')
    v = candle['volume']
    if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0):
        raise ValueError('invalid volume')
    if candle['data_mode'] not in {'SYNTHETIC', 'HISTORICAL_REPLAY', 'AUTHORIZED_HISTORICAL'} or type(candle['revision']) is not int or candle['revision'] < 0 or type(candle['finalized']) is not bool:
        raise ValueError('invalid candle metadata')
    return True


def partition_range(start, end, maximum_days):
    if maximum_days <= 0 or start >= end or start.tzinfo is None or end.tzinfo is None:
        raise ValueError('invalid range')
    while start < end:
        next_end = min(end, start + timedelta(days=maximum_days))
        yield start, next_end
        start = next_end


def warmup_status(count, rvol_lookback=20):
    if count < 0 or rvol_lookback < 1:
        raise ValueError('invalid history')
    return {'counts': count, 'qualification': 'COUNT_ONLY_UNVERIFIED_CONTIGUITY_AND_FINALITY', 'sma': {str(n): count >= n for n in (5, 20, 50, 200)},
            'first_5_20_cross': count >= 21, 'first_50_200_cross': count >= 201,
            'rvol': count >= rvol_lookback + 1}


def ingest(store, candles):
    inserted = duplicates = 0
    previous = {}
    with store.transaction():
        for candle in candles:
            validate_candle(candle)
            key = (candle['instrument_id'], candle['timeframe'], candle['source'])
            start = instant(candle['start'])
            if key in previous and start < previous[key]:
                raise ValueError('candles out of chronological order')
            previous[key] = start
            if store.put_candle(candle):
                inserted += 1
            else:
                duplicates += 1
    return {'inserted': inserted, 'duplicates': duplicates}


def bounded_retry(operation, attempts=3, base_delay=0.1, sleep=time.sleep):
    if attempts < 1 or base_delay < 0:
        raise ValueError('invalid retry policy')
    for attempt in range(attempts):
        try:
            return operation()
        except (TimeoutError, ConnectionError):
            if attempt + 1 == attempts:
                raise
            sleep(base_delay * 2 ** attempt)
