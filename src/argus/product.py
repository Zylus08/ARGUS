"""Small product query layer over persistent, explicitly dated fixture data."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json

from argus.alerts import query_alerts
from argus.config import AppConfig
from argus.fundamental import rank_quality, strict_screen
from argus.fundamental_service import _screening_args
from argus.opportunities import evaluate_opportunities
from argus.storage import Store

_FUNDAMENTAL_ORDER_FIELDS = ('instrument_id', 'verdict', 'score', 'roe', 'roce', 'revenue_cagr', 'pe')
_OPPORTUNITY_ORDER_FIELDS = ('instrument_id', 'timeframe', 'result', 'lifecycle', 'decision_at')
_VALID_RESULTS = ('MATCH', 'NO_MATCH', 'INSUFFICIENT_DATA')


def _sort_fundamental_rows(rows, order_by, descending):
    if order_by in ('score', 'roe', 'roce', 'revenue_cagr', 'pe'):
        def extract(row):
            raw = (
                (row.get('ranking') or {}).get('score')
                if order_by == 'score'
                else ((row.get('metrics') or {}).get(order_by) or {}).get('value')
            )
            if raw is None:
                return None
            try:
                return Decimal(str(raw))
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
        rows = [json.loads(x[0]) for x in db.db.execute("SELECT payload FROM records WHERE kind='fundamental_snapshot' ORDER BY id")]
        inst_sectors = {
            row[0]: json.loads(row[1]).get('sector')
            for row in db.db.execute('SELECT id, payload FROM instruments')
        }
        settings = db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
    config = AppConfig.model_validate_json(settings[0]) if settings else AppConfig()
    rows = [row for row in rows if datetime.fromisoformat(row['as_of'].replace('Z', '+00:00')) <= now]
    for row in rows:
        if not row.get('sector') and inst_sectors.get(row['instrument_id']):
            row['sector'] = inst_sectors[row['instrument_id']]
    if instrument:
        rows = [r for r in rows if r['instrument_id'] == instrument]
    if search:
        search_cf = search.casefold()
        rows = [
            r for r in rows
            if search_cf in (str(r['instrument_id']) + ' ' + str(r.get('symbol', '')) + ' ' + str(r.get('sector', ''))).casefold()
        ]
    if sector:
        sector_cf = sector.strip().casefold()
        rows = [r for r in rows if str(r.get('sector') or '').strip().casefold() == sector_cf]

    thresholds, policies, weights = _screening_args(config)
    for row in rows:
        if 'metrics' in row and 'trends' in row:
            dated = {**row, 'as_of': now.isoformat()}
            row['screen'] = strict_screen(
                dated,
                thresholds=thresholds,
                policies=policies,
                sector_profiles=config.sector_profiles,
            )
            row['screen_evaluated_at'] = now.isoformat()
            row['configuration_fingerprint'] = config.fingerprint()
            row['ranking'] = rank_quality(
                dated,
                thresholds=thresholds,
                policies=policies,
                weights=weights,
                minimum_coverage=config.ranking.minimum_coverage,
                sector_profiles=config.sector_profiles,
            )
            row['ranking']['policy_version'] = config.fingerprint()

    if verdict:
        verdict_norm = verdict.strip().upper()
        rows = [
            r for r in rows
            if str((r.get('screen') or {}).get('verdict') or r.get('verdict') or '').upper() == verdict_norm
        ]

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
        results, _ = evaluate_opportunities(
            db,
            as_of=now,
            mode=mode,
            profile=profile,
            timeframe=timeframe,
            search=search,
        )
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

    results.sort(
        key=lambda row: (
            str(row.get(order_by) or ''),
            str(row.get('instrument_id') or ''),
            str(row.get('timeframe') or ''),
        ),
        reverse=descending,
    )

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
