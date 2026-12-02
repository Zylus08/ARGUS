"""Conservative source-field availability audit, not a financial screen."""
from collections import Counter, defaultdict
from datetime import datetime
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
