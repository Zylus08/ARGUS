"""Conservative source-field availability audit, not a financial screen."""
from collections import Counter, defaultdict
from datetime import datetime

REQUIREMENTS = {
    'roe': ('net_profit', 'equity'), 'roce': ('ebit', 'capital_employed'),
    'operating_margin': ('operating_profit', 'revenue'), 'net_margin': ('net_profit', 'revenue'),
    'revenue_cagr': ('revenue',), 'eps_growth': ('eps',), 'operating_cash_flow': ('operating_cash_flow',),
    'debt_equity': ('debt', 'equity'), 'interest_coverage': ('ebit', 'interest_expense'),
    'free_cash_flow': ('operating_cash_flow', 'capital_expenditure'), 'pe': ('pe',), 'peg': ('peg',),
    'promoter_holding': ('promoter_holding',), 'institutional_ownership': ('institutional_ownership',),
}
FINANCIAL_SECTORS = {'bank', 'nbfc', 'insurer'}
UNSUPPORTED_FINANCIAL = {'roce', 'operating_margin', 'debt_equity', 'interest_coverage', 'free_cash_flow'}
VALUATION = {'pe', 'peg', 'promoter_holding', 'institutional_ownership'}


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
            valid = [o for o in relevant if o.get('state') == 'VALID' and o.get('value') is not None and o.get('frequency') == 'annual' and o.get('basis') == 'consolidated']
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
            state = 'UNSUPPORTED' if unsupported else ('FIELD_COVERAGE_ONLY' if not missing and sufficient and compatible else 'INSUFFICIENT')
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
                         'limitations': ['field coverage only; value and denominator validity not assessed', 'PIT revision completeness not established']})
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
