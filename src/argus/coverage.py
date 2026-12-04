"""Conservative source-field availability audit, not a financial screen."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import math

REQUIREMENTS = {
    'roe': ('net_profit', 'equity'), 'roce': ('ebit', 'capital_employed'),
    'operating_margin': ('operating_profit', 'revenue'), 'net_margin': ('net_profit', 'revenue'),
    'revenue_cagr': ('revenue',), 'eps_growth': ('eps',), 'operating_cash_flow': ('operating_cash_flow',),
    'debt_equity': ('debt', 'equity'), 'interest_coverage': ('ebit', 'interest_expense'),
    'free_cash_flow': ('operating_cash_flow', 'capital_expenditure'), 'pe': ('pe',), 'peg': ('peg',),
    'promoter_holding': ('promoter_holding',), 'institutional_ownership': ('institutional_ownership',),
}
FINANCIAL_SECTORS = {'bank', 'nbfc', 'insurer'}
UNSUPPORTED_FINANCIAL = {'roce', 'operating_margin', 'net_margin', 'debt_equity', 'interest_coverage', 'free_cash_flow'}
VALUATION = {'pe', 'peg', 'promoter_holding', 'institutional_ownership'}


def _numeric(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _period_valid(value):
    try:
        return isinstance(value, str) and len(value) == 10 and datetime.fromisoformat(value).date().isoformat() == value
    except ValueError:
        return False


def _computability(metric, relevant, required, sector, common, missing, compatible, sufficient):
    """Conservative provisional audit: never substitute fields or infer revisions."""
    if sector in FINANCIAL_SECTORS and metric in UNSUPPORTED_FINANCIAL:
        return 'UNSUPPORTED', 'Corporate formula is not approved for this financial sector.'
    if not relevant:
        return 'MISSING_INPUTS', 'No required observations were supplied.'
    if any(o.get('state') == 'VALID' and not _period_valid(o.get('period_end')) for o in relevant):
        return 'INVALID_INPUTS', 'A fiscal period endpoint is missing or malformed.'
    if missing:
        supplied = {o.get('field') for o in relevant}
        if set(required).issubset(supplied):
            bases = {o.get('basis') for o in relevant}
            if bases != {'consolidated'}:
                return 'INCOMPATIBLE_BASIS', 'Required inputs do not share the selected consolidated basis.'
            return 'INVALID_INPUTS', 'Required fields exist but none are valid annual values.'
        return 'MISSING_INPUTS', 'At least one required input is absent.'
    if not compatible:
        return 'INCOMPATIBLE_BASIS', 'Units, currency or fiscal periods cannot be reconciled.'
    if not sufficient:
        return 'INSUFFICIENT_HISTORY', 'Required comparable fiscal periods are unavailable.'
    eligible = [o for o in relevant if o.get('state') == 'VALID' and o.get('frequency') == 'annual'
                and o.get('basis') == 'consolidated' and o.get('period_end') in common]
    try:
        for value in common:
            datetime.fromisoformat(value).date()
    except (TypeError, ValueError):
        return 'INVALID_INPUTS', 'A fiscal period endpoint is malformed.'
    if any(not _numeric(o.get('value')) for o in eligible):
        return 'INVALID_INPUTS', 'A required observation is non-numeric or non-finite.'
    by_key = defaultdict(list)
    for item in eligible:
        by_key[(item['field'], item['period_end'])].append(item)
    if any(len(items) != 1 for items in by_key.values()):
        return 'UNVERIFIED_SEMANTICS', 'Duplicate or restated observations require explicit revision selection.'
    latest = max(common)
    values = {f: by_key[(f, latest)][0]['value'] for f in required}
    if metric in {'roe', 'roce'}:
        return 'UNVERIFIED_SEMANTICS', 'Opening and closing balance definitions are not established by current field mapping.'
    denominators = {'operating_margin': 'revenue', 'net_margin': 'revenue',
                    'debt_equity': 'equity', 'interest_coverage': 'interest_expense'}
    denominator = denominators.get(metric)
    if denominator and values[denominator] <= 0:
        return 'INVALID_INPUTS', 'Denominator must be positive under the provisional metric definition.'
    if metric in {'pe', 'peg'} and values[metric] <= 0:
        return 'INVALID_INPUTS', 'Nonpositive valuation is not treated as an attractive valid ratio.'
    if metric in {'promoter_holding', 'institutional_ownership'} and not 0 <= values[metric] <= 100:
        return 'INVALID_INPUTS', 'Ownership percent is outside 0–100.'
    if metric == 'revenue_cagr':
        periods = sorted(common)
        try:
            end = datetime.fromisoformat(periods[-1]).date()
            start = end.replace(year=end.year - 5).isoformat()
        except (ValueError, TypeError):
            return 'INVALID_INPUTS', 'Fiscal period endpoint is malformed.'
        if start not in common:
            return 'INSUFFICIENT_HISTORY', 'A matching endpoint exactly five calendar years earlier is unavailable.'
        if by_key[('revenue', start)][0]['value'] <= 0 or values['revenue'] <= 0:
            return 'INVALID_INPUTS', 'CAGR endpoints must both be positive.'
    if metric == 'eps_growth':
        return 'UNVERIFIED_SEMANTICS', 'EPS dilution and corporate-action adjustment basis are not established.'
    if metric == 'free_cash_flow':
        return 'UNVERIFIED_SEMANTICS', 'Capital expenditure sign and definition require source verification.'
    if any(not o.get('semantics_verified', False) for o in eligible):
        return 'UNVERIFIED_SEMANTICS', 'Source field semantics are not explicitly verified.'
    return 'COMPUTABLE', 'Inputs and provisional arithmetic requirements are satisfied; no PIT claim.'


def audit(instruments, observations):
    """Audit matching annual consolidated observations; never infer missing PIT metadata.

    Input observations are already normalized and carry explicit state, period, basis,
    currency/unit, availability and restatement metadata. Computability here is field
    coverage only; financial validity and denominator checks remain later work.
    """
    by_instrument = defaultdict(list)
    for obs in observations:
        by_instrument[obs['instrument_id']].append(obs)
    rows, quality = [], []
    for instrument in instruments:
        iid = instrument['id']
        sector = instrument.get('sector', 'unknown').lower()
        for metric, required in REQUIREMENTS.items():
            relevant = [o for o in by_instrument[iid] if o.get('field') in required]
            valid = [o for o in relevant if o.get('state') == 'VALID' and o.get('value') is not None and o.get('frequency') == 'annual' and o.get('basis') == 'consolidated' and _period_valid(o.get('period_end'))]
            fields = {f: [o for o in valid if o['field'] == f] for f in required}
            missing = [f for f, values in fields.items() if not values]
            periods = sorted({o['period_end'] for o in valid})
            endpoints = {f: {o['period_end'] for o in values} for f, values in fields.items()}
            common = set.intersection(*endpoints.values()) if endpoints and all(endpoints.values()) else set()
            sources = sorted({o.get('endpoint', 'unknown') for o in relevant})
            currencies = sorted({str(o.get('currency') or 'unknown') for o in valid})
            units = sorted({str(o.get('unit') or 'unknown') for o in valid})
            availability = bool(valid) and all(o.get('available_at') for o in valid)
            revisions = bool(valid) and all(o.get('revision') is not None for o in valid)
            compatible = len(currencies) == 1 and len(units) == 1 and 'unknown' not in currencies and 'unknown' not in units and len(common) > 0
            if metric == 'revenue_cagr':
                years = {int(p[:4]) for p in common}
                sufficient = any(all(y - offset in years for offset in range(6)) for y in years)
            elif metric == 'eps_growth':
                sufficient = len(common) >= 2
            else:
                sufficient = bool(common)
            unsupported = sector in FINANCIAL_SECTORS and metric in UNSUPPORTED_FINANCIAL
            state, reason = _computability(metric, relevant, required, sector, common, missing, compatible, sufficient)
            if relevant and not valid:
                quality.append({'instrument_id': iid, 'metric': metric, 'reason': 'no valid annual consolidated observations'})
            if not availability:
                quality.append({'instrument_id': iid, 'metric': metric, 'reason': 'availability timestamp incomplete or absent'})
            rows.append({'instrument_id': iid, 'sector': sector, 'metric': metric, 'source_endpoint': sources,
                         'source_fields': list(required), 'valid_observation_count': len(valid),
                         'earliest_period': min(periods) if periods else None, 'latest_period': max(periods) if periods else None,
                         'frequency': 'annual', 'basis': 'consolidated', 'currencies': currencies, 'units': units,
                         'availability_timestamps_complete': availability, 'restatement_metadata_complete': revisions,
                         'missing_required_inputs': missing, 'common_period_count': len(common),
                         'five_annual_trend_observations': len(common) >= 5,
                         'six_endpoint_five_year_cagr': metric == 'revenue_cagr' and sufficient,
                         'historical_valuation_series': metric in VALUATION and len(common) > 1,
                         'point_in_time_eligible': False, 'computability': state,
                         'reason': reason,
                         'limitations': ['source semantics require explicit verification', 'PIT revision completeness not established']})
    summary = {}
    for metric in REQUIREMENTS:
        summary[metric] = dict(Counter(r['computability'] for r in rows if r['metric'] == metric))
    sectors = {}
    for sector in sorted({r['sector'] for r in rows}):
        sectors[sector] = dict(Counter(r['computability'] for r in rows if r['sector'] == sector))
    return {'mode': 'SYNTHETIC' if all(i.get('mode') == 'SYNTHETIC' for i in instruments) else 'AUTHENTIC_UNVERIFIED',
            'instrument_count': len(instruments), 'rows': rows, 'metric_summary': summary,
            'sector_summary': sectors, 'historical_depth': dict(Counter(r['common_period_count'] for r in rows)),
            'quality_exceptions': quality, 'unresolved': ['Field presence alone does not prove metric validity.',
              'Availability dates and complete revision history require source evidence.', 'No synthetic result establishes real coverage.']}


def stratified_sample(instruments):
    """Deterministic representative candidates; categories must come from source metadata."""
    categories = ('large_industrial', 'mid_cap', 'recent_listing', 'bank', 'nbfc', 'insurer', 'technology', 'negative_earnings')
    return {category: next((i['id'] for i in sorted(instruments, key=lambda x: x['id']) if category in i.get('audit_categories', [])), None)
            for category in categories}


def _aware_utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('as_of must be timezone aware')
    return value.astimezone(timezone.utc)


def audit_store_coverage(store, *, as_of=None) -> dict:
    """Compute universe, technical, fundamental, and sector coverage from Store."""
    decision = _aware_utc(as_of) if as_of is not None else None

    instrument_rows = store.db.execute('SELECT id, payload FROM instruments ORDER BY id').fetchall()
    instruments = {}
    benchmarks = set()
    modes = set()
    for iid, raw in instrument_rows:
        payload = json.loads(raw)
        if payload.get('kind') == 'benchmark':
            benchmarks.add(iid)
            continue
        instruments[iid] = payload
        modes.add(payload.get('data_mode') or payload.get('mode') or 'UNAVAILABLE')

    mapping_rows = store.db.execute('SELECT id, instrument_id, payload FROM mappings ORDER BY id').fetchall()
    mapped_ids = {row[1] for row in mapping_rows}

    candle_rows = store.db.execute(
        'SELECT instrument_id, timeframe, available_at, payload FROM candles'
    ).fetchall()
    candle_count = 0
    candle_instruments = set()
    candles_by_tf = defaultdict(set)
    for iid, tf, avail_raw, raw_payload in candle_rows:
        if iid in benchmarks or (decision is not None and _aware_utc(avail_raw) > decision):
            continue
        candle_count += 1
        candle_instruments.add(iid)
        candles_by_tf[tf].add(iid)
        modes.add(json.loads(raw_payload).get('data_mode') or 'UNAVAILABLE')

    tech_rows = store.db.execute("SELECT id, payload FROM records WHERE kind='technical_state' ORDER BY id").fetchall()
    tech_states = []
    tech_instruments = set()
    tech_by_tf = defaultdict(set)
    valid_tech = 0
    stale_or_invalid_tech = 0
    for _, raw in tech_rows:
        state = json.loads(raw)
        state_as_of = state.get('as_of')
        if decision is not None and state_as_of and _aware_utc(state_as_of) > decision:
            continue
        tech_states.append(state)
        iid = state.get('instrument_id')
        tf = state.get('timeframe')
        if iid:
            tech_instruments.add(iid)
        if iid and tf:
            tech_by_tf[tf].add(iid)
        snap = state.get('snapshot') or {}
        if snap.get('status') == 'VALID':
            valid_tech += 1
        else:
            stale_or_invalid_tech += 1

    snap_rows = store.db.execute(
        "SELECT id, payload FROM records WHERE kind='fundamental_snapshot' ORDER BY id"
    ).fetchall()
    snapshots = {}
    verdict_counts = Counter()
    metric_state_counts = defaultdict(Counter)
    for iid, raw in snap_rows:
        snap = json.loads(raw)
        snap_as_of = snap.get('as_of')
        if decision is not None and snap_as_of and _aware_utc(snap_as_of) > decision:
            continue
        snapshots[iid] = snap
        modes.add(snap.get('data_mode') or 'UNAVAILABLE')
        verdict = (snap.get('screen') or {}).get('verdict') or snap.get('verdict') or 'UNAVAILABLE'
        verdict_counts[verdict] += 1
        for metric_name, metric_val in (snap.get('metrics') or {}).items():
            if isinstance(metric_val, dict):
                metric_state_counts[metric_name][metric_val.get('state') or 'UNAVAILABLE'] += 1

    obs_rows = store.db.execute(
        "SELECT id, payload FROM records WHERE kind='financial_observations' ORDER BY id"
    ).fetchall()
    obs_by_instrument = {}
    missing_availability_observations = 0
    for iid, raw in obs_rows:
        payload = json.loads(raw)
        rows = payload if isinstance(payload, list) else (payload.get('observations') or [])
        obs_by_instrument[iid] = rows
        for item in rows:
            if not item.get('available_at'):
                missing_availability_observations += 1

    gap_rows = store.db.execute("SELECT id FROM records WHERE kind='feed_gap' ORDER BY id").fetchall()
    gap_ids = [row[0] for row in gap_rows]

    universe_ids = set(instruments.keys())
    all_ids = universe_ids | set(snapshots.keys()) | set(obs_by_instrument.keys()) | tech_instruments | candle_instruments

    sector_buckets = defaultdict(lambda: {
        'instrument_count': 0,
        'mapped_instruments': 0,
        'with_candles': 0,
        'with_technical_state': 0,
        'with_fundamental_snapshot': 0,
        'with_financial_observations': 0,
        'verdict_counts': Counter(),
    })
    for iid in sorted(all_ids):
        inst = instruments.get(iid) or {}
        snap = snapshots.get(iid) or {}
        sector = str(inst.get('sector') or snap.get('sector') or 'unknown').strip().lower() or 'unknown'
        bucket = sector_buckets[sector]
        if iid in universe_ids:
            bucket['instrument_count'] += 1
        if iid in mapped_ids:
            bucket['mapped_instruments'] += 1
        if iid in candle_instruments:
            bucket['with_candles'] += 1
        if iid in tech_instruments:
            bucket['with_technical_state'] += 1
        if iid in snapshots:
            bucket['with_fundamental_snapshot'] += 1
            verdict = (snap.get('screen') or {}).get('verdict') or snap.get('verdict') or 'UNAVAILABLE'
            bucket['verdict_counts'][verdict] += 1
        if iid in obs_by_instrument:
            bucket['with_financial_observations'] += 1

    sectors_summary = {
        sector: {
            **{k: v for k, v in data.items() if k != 'verdict_counts'},
            'verdict_counts': dict(data['verdict_counts']),
        }
        for sector, data in sorted(sector_buckets.items())
    }

    inst_count = len(universe_ids)
    mapped_count = len(universe_ids & mapped_ids)
    with_candles_count = len(universe_ids & candle_instruments) if universe_ids else len(candle_instruments)
    with_tech_count = len(universe_ids & tech_instruments) if universe_ids else len(tech_instruments)
    with_snaps_count = len(universe_ids & set(snapshots.keys())) if universe_ids else len(snapshots)
    with_obs_count = len(universe_ids & set(obs_by_instrument.keys())) if universe_ids else len(obs_by_instrument)

    missing_counts = {
        'unmapped_instruments': max(inst_count - mapped_count, 0),
        'missing_candles_instruments': max(inst_count - with_candles_count, 0),
        'missing_technical_state_instruments': max(inst_count - with_tech_count, 0),
        'missing_fundamental_snapshot_instruments': max(inst_count - with_snaps_count, 0),
        'missing_financial_observations_instruments': max(inst_count - with_obs_count, 0),
        'feed_gaps': len(gap_ids),
        'missing_availability_observations': missing_availability_observations,
    }

    if not all_ids and not candle_count:
        data_mode = 'UNAVAILABLE'
        status = 'EMPTY'
    elif modes == {'SYNTHETIC'}:
        data_mode = 'SYNTHETIC'
        status = 'SYNTHETIC_AUDITED'
    else:
        data_mode = 'MIXED' if len(modes) > 1 else next(iter(modes), 'UNAVAILABLE')
        status = 'UNVERIFIED'

    all_tfs = sorted(candles_by_tf.keys() | tech_by_tf.keys())
    timeframes_summary = {
        tf: {
            'instruments_with_candles': len(candles_by_tf[tf]),
            'instruments_with_technical_state': len(tech_by_tf[tf]),
        }
        for tf in all_tfs
    }

    return {
        'as_of': decision.isoformat() if decision else None,
        'data_mode': data_mode,
        'status': status,
        'universe': {
            'instrument_count': inst_count,
            'mapped_instruments': mapped_count,
            'unmapped_instruments': missing_counts['unmapped_instruments'],
            'mapping_count': len(mapping_rows),
            'mapping_coverage_ratio': round(mapped_count / inst_count, 6) if inst_count else 0.0,
        },
        'technical': {
            'instruments_with_candles': with_candles_count,
            'instruments_missing_candles': missing_counts['missing_candles_instruments'],
            'candle_count': candle_count,
            'technical_state_count': len(tech_states),
            'instruments_with_technical_state': with_tech_count,
            'valid_technical_states': valid_tech,
            'stale_or_invalid_technical_states': stale_or_invalid_tech,
            'timeframes': timeframes_summary,
            'feed_gap_count': len(gap_ids),
            'affected_feed_gap_contexts': gap_ids,
        },
        'fundamental': {
            'instruments_with_snapshots': with_snaps_count,
            'instruments_missing_snapshots': missing_counts['missing_fundamental_snapshot_instruments'],
            'snapshot_count': len(snapshots),
            'instruments_with_observations': with_obs_count,
            'instruments_missing_observations': missing_counts['missing_financial_observations_instruments'],
            'verdict_counts': dict(verdict_counts),
            'metric_state_counts': {k: dict(v) for k, v in sorted(metric_state_counts.items())},
            'missing_availability_observations': missing_availability_observations,
        },
        'sectors': sectors_summary,
        'missing_counts': missing_counts,
        'limitations': [
            'Coverage is computed strictly from persisted local store records.',
            'Synthetic fixtures do not establish authentic provider coverage or corporate-action completeness.',
            'Point-in-time completeness requires verified availability timestamps and full revision history.',
        ],
    }
