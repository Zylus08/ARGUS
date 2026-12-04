"""Small product query layer over persistent, explicitly dated fixture data."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json

from argus.alerts import query_alerts
from argus.config import AppConfig
from argus.fundamental_service import read_fundamental_snapshot
from argus.metric_registry import SCALAR_METRICS
from argus.opportunities import evaluate_opportunities
from argus.live_health import verified_live_health
from argus.storage import Store

_FUNDAMENTAL_ORDER_FIELDS = SCALAR_METRICS | {'instrument_id', 'verdict', 'score', 'coverage'}
_OPPORTUNITY_ORDER_FIELDS = ('instrument_id', 'timeframe', 'result', 'lifecycle', 'decision_at', 'symbol', 'company', 'sector', 'score', 'coverage', 'rvol', 'price')
_VALID_RESULTS = ('MATCH', 'NO_MATCH', 'INSUFFICIENT_DATA')


def _sort_fundamental_rows(rows, order_by, descending):
    if order_by in SCALAR_METRICS | {'score', 'coverage'}:
        def extract(row):
            if order_by == 'score':
                raw = row.get('ranking', {}).get('score')
            elif order_by == 'coverage':
                raw = row.get('client_metric_coverage', {}).get('ratio')
            else:
                item = row.get('metrics', {}).get(order_by, {})
                raw = item.get('value') if item.get('state') == 'VALID' else None
            if raw is None:
                return None
            try:
                value = Decimal(str(raw))
                return value if value.is_finite() else None
            except (InvalidOperation, ValueError):
                return None

        present = [(extract(row), row) for row in rows]
        non_null = [pair for pair in present if pair[0] is not None]
        nulls = [pair[1] for pair in present if pair[0] is None]
        non_null.sort(key=lambda pair: (pair[0], str(pair[1].get('instrument_id', ''))), reverse=descending)
        nulls.sort(key=lambda row: str(row.get('instrument_id', '')))
        return [pair[1] for pair in non_null] + nulls
    if order_by == 'verdict':
        return sorted(
            rows,
            key=lambda row: (
                str((row.get('screen') or {}).get('verdict') or row.get('verdict') or ''),
                str(row.get('instrument_id', '')),
            ),
            reverse=descending,
        )
    return sorted(rows, key=lambda row: str(row.get('instrument_id', '')), reverse=descending)


def fundamentals(
    path,
    *,
    instrument=None,
    search=None,
    verdict=None,
    sector=None,
    metric=None,
    metric_min=None,
    metric_max=None,
    metric_state=None,
    market_cap_category=None,
    coverage_min=None,
    freshness=None,
    order_by='instrument_id',
    descending=False,
    limit=100,
    offset=0,
    evaluation_at=None,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError('invalid pagination')
    if order_by not in _FUNDAMENTAL_ORDER_FIELDS:
        raise ValueError('unsupported order_by')
    now = evaluation_at or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('evaluation_at must be timezone aware')
    with Store(path) as db:
        rows = [json.loads(x[0]) for x in db.db.execute(
            "SELECT payload FROM records WHERE kind='fundamental_snapshot' AND (? IS NULL OR id=?) ORDER BY id",
            (instrument, instrument))]
        instruments = {
            row[0]: json.loads(row[1])
            for row in db.db.execute('SELECT id, payload FROM instruments')
        }
        settings = db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        config = AppConfig.model_validate_json(settings[0]) if settings else AppConfig()
        has_benchmark = db.db.execute('SELECT 1 FROM instruments WHERE id=?', (config.beta.benchmark,)).fetchone() is not None
        evaluated = []
        for row in rows:
            iid = row['instrument_id']
            identity = instruments.get(iid, {})
            if not row.get('sector') and identity.get('sector'):
                row['sector'] = identity['sector']
            if sector and str(row.get('sector') or '').strip().casefold() != sector.strip().casefold():
                continue
            if search and search.casefold() not in ' '.join(str(x or '') for x in (iid, row.get('symbol'), row.get('sector'), identity.get('name'))).casefold():
                continue
            snapshot = read_fundamental_snapshot(db, row, now, config, with_market_risk=has_benchmark)
            if snapshot is not None:
                evaluated.append(snapshot)
        rows = evaluated

    if market_cap_category:
        rows = [row for row in rows if (row.get('market_cap_category') or 'UNAVAILABLE') == market_cap_category]
    if coverage_min is not None:
        rows = [row for row in rows if Decimal(row['client_metric_coverage']['ratio']) >= Decimal(str(coverage_min))]
    if freshness:
        rows = [row for row in rows if row['freshness'] == freshness]

    if verdict:
        verdict_norm = verdict.strip().upper()
        rows = [
            r for r in rows
            if str((r.get('screen') or {}).get('verdict') or r.get('verdict') or '').upper() == verdict_norm
        ]

    if any(value is not None for value in (metric_min, metric_max, metric_state)) and not metric:
        raise ValueError('metric is required for metric filters')
    if metric_min is not None and metric_max is not None and metric_min > metric_max:
        raise ValueError('metric minimum must not exceed maximum')
    if metric:
        def matches_metric(row):
            item = (row.get('metrics') or {}).get(metric) or {}
            if metric == 'score':
                item = row.get('ranking') or {}
            if metric_state and str(item.get('state') or 'UNAVAILABLE').upper() != metric_state.upper():
                return False
            if metric_min is None and metric_max is None:
                return True
            if item.get('state') != 'VALID' or item.get('value' if metric != 'score' else 'score') is None:
                return False
            try:
                value = Decimal(str(item.get('value' if metric != 'score' else 'score')))
                return value.is_finite() and (metric_min is None or value >= Decimal(str(metric_min))) and (metric_max is None or value <= Decimal(str(metric_max)))
            except (InvalidOperation, ValueError):
                return False
        rows = [row for row in rows if matches_metric(row)]

    rows = _sort_fundamental_rows(rows, order_by, descending)
    total = len(rows)
    rows = rows[offset:offset + limit]
    return {
        'total': total,
        'limit': limit,
        'offset': offset,
        'records': rows,
        'limitations': [
            'fundamental thresholds are provisional',
            'source and publication availability require verification',
        ],
    }


def opportunities(
    path,
    *,
    mode='combined',
    timeframe=None,
    search=None,
    instrument=None,
    sector=None,
    fundamental_verdict=None,
    volume_confirmation=None,
    min_rvol=None,
    direction=None,
    trend=None,
    freshness=None,
    result_filter=None,
    lifecycle_filter=None,
    watchlist=None,
    order_by='instrument_id',
    descending=False,
    limit=100,
    offset=0,
    evaluation_at=None,
    profile=None,
):
    if mode not in ('technical', 'fundamental', 'combined'):
        raise ValueError('invalid mode')
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError('invalid pagination')
    if order_by not in _OPPORTUNITY_ORDER_FIELDS:
        raise ValueError('unsupported order_by')
    if result_filter is not None and result_filter.strip().upper() not in _VALID_RESULTS:
        raise ValueError('invalid result filter')
    now = evaluation_at or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('evaluation_at must be timezone aware')

    with Store(path) as db:
        results, evaluation = evaluate_opportunities(
            db,
            as_of=now,
            mode=mode,
            profile=profile,
            timeframe=timeframe,
            search=None,
            instrument_id=instrument,
        )
        instruments = {key: json.loads(payload) for key, payload in db.db.execute('SELECT id,payload FROM instruments')}
        states = [json.loads(row[0]) for row in db.db.execute("SELECT payload FROM records WHERE kind='technical_state'")]
        gaps = {tuple(json.loads(row[0])) for row in db.db.execute("SELECT id FROM records WHERE kind='feed_gap'")}
        live_healthy = verified_live_health(db, now, require_owner=True)
        contexts = {}
        for state in states:
            snapshot = state.get('snapshot') or {}
            try:
                available = datetime.fromisoformat(snapshot['available_at'].replace('Z', '+00:00'))
                state_at = datetime.fromisoformat(state['as_of'].replace('Z', '+00:00'))
                if available.tzinfo is None or state_at.tzinfo is None or available > now or state_at > now:
                    continue
                age = (now - available).total_seconds()
            except (KeyError, TypeError, ValueError):
                continue
            fresh = (snapshot.get('status') == 'VALID'
                     and age <= evaluation['config'].freshness.market_seconds
                     and state.get('timeframe') in evaluation['config'].timeframes
                     and evaluation['projection']['technical_projection_status'] == 'CURRENT'
                     and (state.get('instrument_id'), state.get('timeframe')) not in gaps
                     and (snapshot.get('data_mode') != 'AUTHORIZED_LIVE' or live_healthy))
            contexts.setdefault(state.get('instrument_id'), {})[state.get('timeframe')] = {
                'trend': snapshot.get('trend'), 'status': snapshot.get('status'),
                'freshness': 'FRESH' if fresh else 'STALE', 'available_at': available.isoformat(),
            }
        for row in results:
            row['instrument'] = instruments.get(row.get('instrument_id'), {})
            row['timeframe_states'] = contexts.get(row.get('instrument_id'), {})
        if instrument:
            results = [r for r in results if r.get('instrument_id') == instrument]
        if search:
            needle = search.casefold()
            results = [r for r in results if needle in ' '.join(str(x or '') for x in (
                r.get('instrument_id'), r['instrument'].get('symbol'), r['instrument'].get('name'))).casefold()]
        if sector:
            results = [r for r in results if str(r['instrument'].get('sector') or '').casefold() == sector.casefold()]
        if fundamental_verdict:
            results = [r for r in results if str(r.get('fundamental_verdict') or '').upper() == fundamental_verdict.upper()]
        if volume_confirmation:
            results = [r for r in results if str((r.get('technical') or {}).get('volume_confirmation') or '').upper() == volume_confirmation.upper()]
        if direction:
            results = [r for r in results if any(str(event.get('direction') or '').upper() == direction.upper()
                       for event in (r.get('technical') or {}).get('events', []))]
        if trend:
            results = [r for r in results if str(((r.get('technical') or {}).get('trend') or {}).get('5/20') or '').upper() == trend.upper()]
        if freshness:
            results = [r for r in results if str((r.get('timeframe_states', {}).get(r.get('timeframe')) or {}).get('freshness') or 'UNAVAILABLE').upper() == freshness.upper()]
        if min_rvol is not None:
            def qualifies(row):
                try:
                    value = Decimal(str((row.get('technical') or {}).get('rvol')))
                    return value.is_finite() and value >= Decimal(str(min_rvol))
                except (InvalidOperation, ValueError):
                    return False
            results = [r for r in results if qualifies(r)]
        if watchlist is not None:
            wl_row = db.db.execute("SELECT payload FROM records WHERE kind='watchlist' AND id=?", (watchlist,)).fetchone()
            allowed = set(json.loads(wl_row[0]).get('instruments', [])) if wl_row else set()
            results = [r for r in results if r.get('instrument_id') in allowed]

    if result_filter is not None:
        rf = result_filter.strip().upper()
        results = [r for r in results if r.get('result') == rf]
    if lifecycle_filter is not None:
        lf = lifecycle_filter.strip().upper()
        results = [r for r in results if str(r.get('lifecycle') or '').upper() == lf]

    # A unique final tie-breaker keeps pagination deterministic for repeated
    # opportunities on the same instrument and timeframe.
    results.sort(key=lambda r: (str(r.get('instrument_id') or ''), str(r.get('timeframe') or ''), str(r.get('id') or '')))
    def sort_value(row):
        if order_by in ('symbol', 'company', 'sector'):
            return (row.get('instrument') or {}).get({'company': 'name'}.get(order_by, order_by))
        if order_by in ('score', 'coverage'):
            return ((row.get('fundamental') or {}).get('ranking') or {}).get(order_by)
        if order_by in ('rvol', 'price'):
            return (row.get('technical') or {}).get('close' if order_by == 'price' else 'rvol')
        return row.get(order_by)
    present, missing = [], []
    for row in results:
        value = sort_value(row)
        if order_by in ('score', 'coverage', 'rvol', 'price') and value is not None:
            try:
                value = Decimal(str(value))
                if not value.is_finite(): value = None
            except (InvalidOperation, ValueError):
                value = None
        elif value is not None:
            value = str(value).casefold()
        (present if value is not None else missing).append((value, row))
    present.sort(key=lambda pair: pair[0], reverse=descending)
    results = [row for _, row in present + missing]

    return {
        'total': len(results),
        'limit': limit,
        'offset': offset,
        'records': results[offset:offset + limit],
        'limitations': [
            'No authentic provider validation',
            'Signals are screening observations, not predictions',
            'Unapproved expiry is displayed explicitly',
        ],
    }


def alerts(
    path,
    *,
    acknowledged=None,
    alert_type=None,
    instrument=None,
    search=None,
    limit=100,
    offset=0,
):
    return query_alerts(
        path,
        acknowledged=acknowledged,
        alert_type=alert_type,
        instrument=instrument,
        search=search,
        limit=limit,
        offset=offset,
    )
