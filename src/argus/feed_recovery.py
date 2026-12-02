"""Fail-closed, explicit calendar-bound recovery of a disconnected context."""
import json
from datetime import datetime, timezone

from argus.config import AppConfig
from argus.historical import instant, validate_candle
from argus.technical_repository import TechnicalRepository, _key
from argus.temporal import expected_intervals, audit_warmup


def _when(value):
    if isinstance(value,str): return instant(value)
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('aware timestamp required')
    return value.astimezone(timezone.utc)


def mark_gap(store, instrument_id, timeframe, *, start, end):
    start, end=_when(start),_when(end)
    if end<=start: raise ValueError('invalid gap interval')
    identity=_key(instrument_id,timeframe)
    with store.transaction():
        prior=store.db.execute("SELECT payload FROM records WHERE kind='feed_gap' AND id=?",(identity,)).fetchone()
        if prior:
            old=json.loads(prior[0])
            start=min(start,instant(old['start'])); end=max(end,instant(old['end']))
        value={'instrument_id':instrument_id,'timeframe':timeframe,'start':start.isoformat(),
               'end':end.isoformat(),'status':'RECOVERY_REQUIRED'}
        store.db.execute("INSERT INTO records(kind,id,payload) VALUES('feed_gap',?,?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload",
                         (identity,json.dumps(value)))
    return value


def recover_gap(store, sessions, instrument_id, timeframe, *, fetch, as_of, authorized=False):
    """Fetch complete expected bars, then atomically persist/rebuild/clear gap.

    `fetch` is injected and must be independently authorized. Failed retrieval,
    incomplete bars, or failed reconstruction leaves the durable gap active.
    """
    if authorized is not True: raise ValueError('explicit recovery authorization required')
    identity=_key(instrument_id,timeframe)
    row=store.db.execute("SELECT payload FROM records WHERE kind='feed_gap' AND id=?",(identity,)).fetchone()
    if not row: raise ValueError('no pending gap')
    gap=json.loads(row[0]); start,end=instant(gap['start']),instant(gap['end'])
    now=_when(as_of)
    expected={(x['session_id'],x['start'],x['end']) for x in expected_intervals(sessions,timeframe,instrument_id)
              if x['start']>=start and x['end']<=end}
    if not expected: raise ValueError('gap has no complete eligible intervals')
    if min(x[1] for x in expected)!=start or max(x[2] for x in expected)!=end:
        raise ValueError('gap boundaries must match eligible interval boundaries')
    bars=list(fetch(instrument_id,timeframe,start,end))
    observed=set()
    for bar in bars:
        validate_candle(bar)
        key=(bar['session_id'],instant(bar['start']),instant(bar['end']))
        if (bar['instrument_id']!=instrument_id or bar['timeframe']!=timeframe or key not in expected
            or key in observed or not bar['finalized'] or instant(bar['available_at'])>now):
            raise ValueError('invalid or ambiguous recovery candle')
        observed.add(key)
    if observed!=expected: raise ValueError('recovery is missing eligible intervals')
    prior_row=store.db.execute("SELECT payload FROM records WHERE kind='technical_state' AND id=?",(identity,)).fetchone()
    if not prior_row: raise ValueError('missing prior technical projection')
    prior=json.loads(prior_row[0])
    if instant(prior['as_of'])>now: raise ValueError('recovery time precedes prior projection')
    saved=store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
    config=AppConfig.model_validate_json(saved[0]) if saved else AppConfig()
    if config.sma_periods != (5,20,50,200): raise ValueError('unsupported technical configuration')
    if prior.get('expiry_seconds') != config.opportunity_expiry_seconds:
        raise ValueError('projection expiry differs from current configuration')
    repository=TechnicalRepository(store,sessions,expiry_seconds=prior.get('expiry_seconds'),
                                   rvol_lookback=config.rvol_lookback,rvol_threshold=config.rvol_threshold)
    if prior['calendar_version'] != repository.calendar_version: raise ValueError('calendar version mismatch')
    with store.transaction():
        current=store.db.execute("SELECT payload FROM records WHERE kind='feed_gap' AND id=?",(identity,)).fetchone()
        if not current or current[0] != row[0]: raise ValueError('gap changed during recovery; retry required')
        for bar in bars: store.put_candle(bar)
        candles=repository._load_candles(instrument_id,timeframe,now)
        audit=audit_warmup(instrument_id,timeframe,candles,sessions,now,rvol_lookback=config.rvol_lookback)
        if audit['valid_consecutive_closes'] < config.warmup_completed_candles or not audit['rvol'] or audit['invalid_records']:
            raise ValueError('recovery does not establish continuous technical warm-up')
        projection=repository._projection(repository._new_scanner(),instrument_id,timeframe,now)
        if not projection.get('snapshot') or projection['snapshot'].get('status')!='VALID':
            raise ValueError('recovery did not reconstruct a valid projection')
        repository._write_projection(prior,projection,{'type':'FEED_RECOVERY','as_of':now.isoformat()})
        store.db.execute("DELETE FROM records WHERE kind='feed_gap' AND id=?",(identity,))
    return projection
