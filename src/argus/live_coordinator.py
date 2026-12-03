"""Fail-closed bridge between live disconnect events and canonical backfill.

The caller supplies reconciled provider-key mappings and exact, calendar-aligned
recovery bounds. No credentials are collected here and no network operation is
performed unless recover() receives explicit authorization.
"""
from datetime import datetime, timedelta, timezone
from itertools import islice
import json
import time

from argus.feed_recovery import recover_gap
from argus.live_health import mark_gap_persistence_failure
from argus.storage import Store
from argus.technical_repository import _key
from argus.providers import ProviderError
from argus.temporal import expected_intervals
from argus.live_normalization import upstox_candles_to_canonical


def _utc(value):
    if isinstance(value,str):
        value=datetime.fromisoformat(value.replace('Z','+00:00'))
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timezone-aware gap boundaries are required')
    return value.astimezone(timezone.utc)


class LiveRecoveryCoordinator:
    """Persist stale contexts and explicitly recover their missing bar ranges.

    bounds(iid, timeframe, event) must return (start,end) for complete eligible
    intervals using the supplied versioned session calendar. No time boundary is
    guessed from a quote's last-traded timestamp. The fetch callback receives
    (provider_key, timeframe, start, end) and must itself be authorized and return
    canonical bars. A successful WebSocket reconnect does not clear a stale gap.
    """
    def __init__(self, store, sessions, mapping, timeframes, *, bounds, fetch,
                 feed_connected=None, max_bars=500, max_attempts=2, max_retry_delay=10.0, sleep=time.sleep):
        if not sessions or not isinstance(mapping,dict) or not mapping or not callable(bounds) or not callable(fetch):
            raise ValueError('calendar, mappings, gap bounds and fetch callback are required')
        if any(not isinstance(k,str) or not k or not isinstance(v,str) or not v for k,v in mapping.items()):
            raise ValueError('provider mappings must be explicit nonempty strings')
        if len(set(mapping.values())) != len(mapping):
            raise ValueError('provider mappings must be unambiguous')
        if not timeframes or any(tf not in ('5m','15m','60m','1d') for tf in timeframes) or len(set(timeframes))!=len(timeframes):
            raise ValueError('invalid timeframe selection')
        if not 1<=max_bars<=5000 or not 1<=max_attempts<=5 or not 0<=max_retry_delay<=30:
            raise ValueError('invalid recovery bounds')
        self.store,self.sessions,self.mapping=store,list(sessions),dict(mapping)
        self.timeframes=tuple(timeframes)
        self.bounds,self.fetch=bounds,fetch
        # A restored historical gap is not sufficient if the feed is still
        # disconnected: clearing its marker would expose stale values as fresh.
        self.feed_connected=feed_connected or (lambda: False)
        if not callable(self.feed_connected): raise ValueError('feed_connected must be callable')
        self.max_bars,self.max_attempts,self.max_retry_delay,self.sleep=max_bars,max_attempts,max_retry_delay,sleep
        self._reverse={value:key for key,value in mapping.items()}

    def _validated_range(self, instrument_id, timeframe, start, end):
        start,end=_utc(start),_utc(end)
        if end<=start: raise ValueError('gap end must follow start')
        selected=[x for x in expected_intervals(self.sessions,timeframe,instrument_id)
                  if x['start']>=start and x['end']<=end]
        if not selected or len(selected)>self.max_bars:
            raise ValueError('gap has no eligible bars or exceeds the recovery limit')
        if selected[0]['start']!=start or selected[-1]['end']!=end:
            raise ValueError('gap boundaries must match eligible interval boundaries')
        return start,end

    def on_gap(self, event):
        """Callback for the stream's RECOVERY_REQUIRED event.

        Validation runs for every context before writes begin. If a persistence
        failure occurs, the exception propagates; callers must keep the whole
        stream stale rather than assume all contexts were durably recorded.
        """
        if not isinstance(event,dict) or event.get('status')!='RECOVERY_REQUIRED':
            raise ValueError('invalid stream gap event')
        keys=event.get('instrument_keys')
        if not isinstance(keys,(list,tuple)) or not keys or len(set(keys))!=len(keys):
            raise ValueError('explicit unique provider keys required')
        planned=[]
        for key in keys:
            iid=self.mapping.get(key)
            if iid is None: raise ValueError('unmapped provider instrument')
            for tf in self.timeframes:
                start,end=self.bounds(iid,tf,event)
                start,end=self._validated_range(iid,tf,start,end)
                planned.append((iid,tf,start,end))
        marked=[]
        # All affected contexts become stale atomically. A partial disconnect
        # marker could otherwise leave other contexts appearing fresh.
        try:
            with self.store.transaction():
                for iid,tf,start,end in planned:
                    identity=_key(iid,tf)
                    previous=self.store.db.execute(
                        "SELECT payload FROM records WHERE kind='feed_gap' AND id=?", (identity,)).fetchone()
                    if previous:
                        old=json.loads(previous[0])
                        start=min(start,_utc(old['start'])); end=max(end,_utc(old['end']))
                    value={'instrument_id':iid,'timeframe':tf,'start':start.isoformat(),'end':end.isoformat(),
                           'status':'RECOVERY_REQUIRED'}
                    self.store.db.execute("INSERT INTO records(kind,id,payload) VALUES('feed_gap',?,?) "
                        "ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload",
                        (identity,json.dumps(value,sort_keys=True)))
                    marked.append(value)
        except Exception as exc:
            try:
                if self.store.db.in_transaction:
                    self.store.db.rollback()
                mark_gap_persistence_failure(
                    self.store,
                    reason=f'Gap persistence failed ({type(exc).__name__})',
                )
            except Exception:
                path = getattr(self.store, 'path', ':memory:')
                if path and path != ':memory:':
                    try:
                        with Store(path) as fresh_store:
                            mark_gap_persistence_failure(
                                fresh_store,
                                reason=f'Gap persistence failed ({type(exc).__name__})',
                            )
                    except Exception:
                        pass
            raise
        return marked

    def recover(self, instrument_id, timeframe, *, as_of, authorized=False):
        """Fetch with bounded retries and reconstruct via the existing recovery path."""
        if authorized is not True:
            raise ValueError('explicit recovery authorization required')
        if not self.feed_connected():
            raise ValueError('feed connection must be restored before clearing a gap')
        if instrument_id not in self._reverse or timeframe not in self.timeframes:
            raise ValueError('unknown recovery context')
        now=_utc(as_of)
        provider_key=self._reverse[instrument_id]

        def fetch(iid, tf, start, end):
            self._validated_range(iid,tf,start,end)
            last=None
            for attempt in range(self.max_attempts):
                try:
                    rows=list(islice(iter(self.fetch(provider_key,tf,start,end)),self.max_bars+1))
                    if len(rows)>self.max_bars:
                        raise ValueError('provider response exceeds recovery limit')
                    return rows
                except ProviderError as exc:
                    last=exc
                    if not exc.retryable or attempt+1==self.max_attempts:
                        raise ProviderError(exc.code,'Authorized historical recovery failed',retryable=exc.retryable) from None
                    delay=max(0.1*2**attempt,exc.retry_after or 0)
                    if delay>self.max_retry_delay:
                        raise ProviderError('RATE_LIMITED','Recovery retry delay exceeds configured bound',retryable=True) from None
                    self.sleep(delay)
            raise ProviderError('ENDPOINT_UNAVAILABLE','Authorized historical recovery failed') from last

        gap_row = self.store.db.execute("SELECT payload FROM records WHERE kind='feed_gap' AND id=?",
                                        (_key(instrument_id,timeframe),)).fetchone()
        if not gap_row:
            raise ValueError('no pending gap')
        gap = json.loads(gap_row[0])
        start, end = self._validated_range(instrument_id, timeframe, gap['start'], gap['end'])
        rows = fetch(instrument_id, timeframe, start, end)
        if rows and all(isinstance(row, dict) and 'timestamp' in row and 'start' not in row for row in rows):
            # UpstoxProvider.get_historical returns provider-normalized rows,
            # not canonical candles. Preserve their actual retrieval time.
            if any(row.get('instrument_key') != provider_key or row.get('timeframe') != timeframe for row in rows):
                raise ValueError('historical provider mapping or timeframe mismatch')
            modes = {(row.get('provenance') or {}).get('data_mode') for row in rows}
            if len(modes) != 1:
                raise ValueError('historical provider returned mixed data modes')
            mode = (rows[0].get('provenance') or {}).get('data_mode')
            mode = mode if mode in ('SYNTHETIC', 'HISTORICAL_REPLAY', 'AUTHORIZED_HISTORICAL') else 'AUTHORIZED_HISTORICAL'
            rows = upstox_candles_to_canonical(rows, instrument_id, self.sessions, timeframe, data_mode=mode)
            retrieved = max(_utc(row['provenance']['retrieved_at']) for row in rows)
            if retrieved > datetime.now(timezone.utc):
                raise ValueError('historical retrieval time is in the future')
            now = max(now, retrieved)
        return recover_gap(self.store,self.sessions,instrument_id,timeframe,
                           fetch=lambda *_: rows,as_of=now,authorized=True)

    def recover_all(self, contexts, *, as_of, authorized=False):
        """Recover multiple (instrument_id, timeframe) contexts with bounded retries."""
        if authorized is not True:
            raise ValueError('explicit recovery authorization required')
        if not self.feed_connected():
            raise ValueError('feed connection must be restored before clearing a gap')
        normalized = list(dict.fromkeys((iid, tf) for iid, tf in contexts))
        if not normalized:
            raise ValueError('at least one recovery context is required')
        for iid, tf in normalized:
            if iid not in self._reverse or tf not in self.timeframes:
                raise ValueError('unknown recovery context')
        now = _utc(as_of)
        return {
            (iid, tf): self.recover(iid, tf, as_of=now, authorized=True)
            for iid, tf in normalized
        }
