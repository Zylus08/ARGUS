"""Incremental, completed-bar technical calculations; caller supplies continuity evidence."""
from collections import deque
from decimal import Decimal, InvalidOperation
import hashlib
import json
from argus.historical import instant, validate_candle

VERSION = 'sma-rvol-1'
PERIODS = (5, 20, 50, 200)


def _decimal(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError('invalid number') from None
    if not result.is_finite():
        raise ValueError('invalid number')
    return result


class TechnicalContext:
    """One instrument/timeframe; call invalidate when eligible intervals are missing.

    Expected session continuity must be established by the caller. Revisions and
    out-of-order records require a replay, never an in-place silent correction.
    """
    def __init__(self, instrument_id, timeframe, lookback=20, threshold='1.5'):
        if timeframe not in ('5m','15m','60m','1d') or lookback < 1 or _decimal(threshold) <= 0:
            raise ValueError('invalid technical configuration')
        self.instrument_id, self.timeframe = instrument_id, timeframe
        self.lookback, self.threshold = lookback, _decimal(threshold)
        self.prices = {n: deque() for n in PERIODS}
        self.sums = {n: 0 for n in PERIODS}
        self.volumes = deque(maxlen=lookback)
        self.previous = {pair: None for pair in ((5,20),(50,200))}
        self.last_start = None
        self.last_record = None
        self.signature = None
        self.invalidated = False
        self.config_fingerprint = hashlib.sha256(json.dumps({'lookback':lookback,'threshold':str(self.threshold)},sort_keys=True).encode()).hexdigest()

    def invalidate(self):
        for q in self.prices.values(): q.clear()
        for n in PERIODS: self.sums[n] = 0
        self.volumes.clear()
        self.previous = {pair: None for pair in self.previous}
        self.signature = None
        self.invalidated = True

    def update(self, candle, *, contiguous, stale=False):
        validate_candle(candle)
        if candle['instrument_id'] != self.instrument_id or candle['timeframe'] != self.timeframe:
            raise ValueError('wrong technical context')
        if not candle['finalized']:
            return {'status':'PROVISIONAL', 'events':[]}
        close = _decimal(candle['close'])
        ticks = close * 10000
        if ticks != ticks.to_integral_value() or abs(ticks) > 10**16:
            raise ValueError('price requires at most four decimal places and a supported scale')
        ticks = int(ticks)
        start = instant(candle['start'])
        if self.last_start is not None and start <= self.last_start:
            if start == self.last_start and candle == self.last_record:
                return {'status':'DUPLICATE', 'events':[]}
            raise ValueError('correction or out-of-order candle requires explicit reconstruction')
        signature = (candle['source'],candle['data_mode'],candle['adjustment_basis'],candle.get('volume_unit','UNSPECIFIED'))
        if not contiguous or (self.signature is not None and signature != self.signature):
            self.invalidate()
        self.signature = signature
        self.last_start, self.last_record = start, dict(candle)
        current_volume = None if candle['volume'] is None else _decimal(candle['volume'])
        average = sum(self.volumes,Decimal(0))/self.lookback if len(self.volumes)==self.lookback and all(v is not None for v in self.volumes) else None
        ratio = current_volume/average if current_volume is not None and average is not None and average > 0 else None
        if current_volume is None or (average is not None and average == 0): confirmation = 'UNAVAILABLE'
        elif average is None: confirmation = 'INSUFFICIENT_HISTORY'
        else: confirmation = 'CONFIRMED' if ratio >= self.threshold else 'UNCONFIRMED'
        self.volumes.append(current_volume)
        for n in PERIODS:
            q=self.prices[n]
            if len(q)==n: self.sums[n]-=q.popleft()
            q.append(ticks); self.sums[n]+=ticks
        averages = {n:Decimal(self.sums[n])/Decimal(n*10000) if len(self.prices[n])==n else None for n in PERIODS}
        states, events = {}, []
        for fast, slow in self.previous:
            pair=(fast,slow)
            if averages[slow] is None: states[f'{fast}/{slow}']='INSUFFICIENT_HISTORY'; continue
            # Exact comparison of sums avoids division/rounding errors.
            comparison = self.sums[fast]*slow - self.sums[slow]*fast
            states[f'{fast}/{slow}'] = 'BULLISH' if comparison>0 else 'BEARISH' if comparison<0 else 'NEUTRAL'
            previous=self.previous[pair]
            direction='BULLISH' if previous is not None and previous<=0 and comparison>0 else 'BEARISH' if previous is not None and previous>=0 and comparison<0 else None
            self.previous[pair]=comparison
            if direction:
                identity={'instrument_id':self.instrument_id,'timeframe':self.timeframe,'pair':f'{fast}/{slow}','direction':direction,'candle_start':candle['start'],'candle_end':candle['end'],'algorithm_version':VERSION}
                event_id=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
                events.append({**identity,'event_id':event_id,'revision':candle['revision']})
        opportunity=any(e['pair']=='5/20' and e['direction']=='BULLISH' for e in events) and states['50/200']=='BULLISH' and confirmation=='CONFIRMED' and not stale
        return {'status':'STALE' if stale else 'VALID','instrument_id':self.instrument_id,'timeframe':self.timeframe,
                'candle_start':candle['start'],'candle_end':candle['end'],'available_at':candle['available_at'],
                'close':str(close),'sma':{str(n):str(v) if v is not None else None for n,v in averages.items()},
                'trend':states,'volume':str(current_volume) if current_volume is not None else None,
                'average_volume':str(average) if average is not None else None,'rvol':str(ratio) if ratio is not None else None,
                'volume_confirmation':confirmation,'events':events,'opportunity':opportunity,
                'provenance':candle.get('provenance'), 'data_mode':candle['data_mode'],
                'configuration_fingerprint':self.config_fingerprint,'algorithm_version':VERSION,
                'explanation':'Fresh bullish 5/20 crossover with bullish 50/200 trend and confirmed volume.' if opportunity else 'No default bullish opportunity on this completed candle.'}
