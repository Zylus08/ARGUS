"""Read-only projections over persisted technical state and history."""
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
import json
from argus.config import AppConfig
from argus.storage import Store
from argus.settings import projection_status
from argus.live_health import verified_live_health


def query(path, *, kind='state', instrument=None, search=None, timeframe=None, short_trend=None,
          long_trend=None, direction=None, min_rvol=None, opportunity=None, status=None, freshness=None,
          order_by='instrument_id', descending=False, limit=100, offset=0):
    if kind not in ('state','history') or order_by not in ('instrument_id','timeframe','candle_end','rvol','status'):
        raise ValueError('unsupported query')
    if not 1 <= limit <= 500 or offset < 0: raise ValueError('invalid pagination')
    with Store(path) as store:
        entries=[json.loads(row[0]) for row in store.db.execute('SELECT payload FROM records WHERE kind=?',
                 ('technical_state' if kind=='state' else 'technical_history',))]
        saved=store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        projection=projection_status(store)
        gaps={tuple(json.loads(row[0])) for row in store.db.execute("SELECT id FROM records WHERE kind='feed_gap'")}
        live_healthy=verified_live_health(store)
    config=AppConfig.model_validate_json(saved[0]) if saved else AppConfig()
    now=datetime.now(timezone.utc)
    rows=[]
    for row in entries:
        snapshot=row.get('snapshot') or row
        freshness_state='UNKNOWN'
        if kind=='state' and snapshot.get('available_at'):
            try:
                received=datetime.fromisoformat(snapshot['available_at'].replace('Z','+00:00'))
                age=(now-received).total_seconds()
                freshness_state='FRESH' if 0<=age<=config.freshness.market_seconds else 'STALE' if age>=0 else 'UNKNOWN'
            except (ValueError,TypeError): pass
        if kind=='state' and (projection['technical_projection_status'] != 'CURRENT' or (row.get('instrument_id'),row.get('timeframe')) in gaps):
            freshness_state='STALE'
        if kind=='state' and snapshot.get('data_mode')=='AUTHORIZED_LIVE' and not live_healthy:
            freshness_state='STALE'
        if freshness and freshness_state!=freshness: continue
        trend=snapshot.get('trend') or {}
        if instrument and row.get('instrument_id')!=instrument: continue
        if search and search.casefold() not in str(row.get('instrument_id','')).casefold(): continue
        if timeframe and row.get('timeframe')!=timeframe: continue
        if short_trend and trend.get('5/20')!=short_trend: continue
        if long_trend and trend.get('50/200')!=long_trend: continue
        if status and snapshot.get('status')!=status: continue
        if direction and not any(e.get('direction')==direction for e in snapshot.get('events',[])): continue
        active=row.get('active_opportunities')
        def active_now(value):
            expires=value.get('expires_at')
            try:
                unexpired=not expires or now < datetime.fromisoformat(expires.replace('Z','+00:00'))
            except (ValueError,TypeError):
                unexpired=False
            return value.get('lifecycle_status')=='ACTIVE' and value.get('freshness')=='FRESH' and unexpired
        confirmed=(any(active_now(x) for x in active.values())
                   if isinstance(active,dict) else bool(snapshot.get('opportunity'))) and freshness_state=='FRESH'
        if opportunity is not None and confirmed!=opportunity: continue
        if min_rvol is not None:
            try:
                if snapshot.get('rvol') is None or Decimal(str(snapshot['rvol'])) < Decimal(str(min_rvol)): continue
            except (InvalidOperation, ValueError): continue
        if 'snapshot' in row and row['snapshot']:
            row={**row, **row['snapshot']}
        if kind=='state': row={**row,'freshness':freshness_state,
                               'projection_status':projection['technical_projection_status']}
        rows.append(row)
    def key(row):
        value=row.get(order_by)
        if order_by=='rvol':
            try: return (value is not None, Decimal(str(value)) if value is not None else Decimal(0))
            except InvalidOperation: return (False, Decimal(0))
        return (value is not None, str(value or ''), str(row.get('instrument_id','')),str(row.get('timeframe','')))
    rows.sort(key=key,reverse=descending)
    return {'total':len(rows),'offset':offset,'limit':limit,'records':rows[offset:offset+limit],
            'provenance':'persisted technical records','live_verified':False}
