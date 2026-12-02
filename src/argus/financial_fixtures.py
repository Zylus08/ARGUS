"""Deterministic synthetic financial data; never an authentic provider response.

These fixtures exercise calculation and missing-data behaviour, not financial
advice, provider coverage, point-in-time history quality or trading alpha.
"""
from __future__ import annotations

from decimal import Decimal

SYNTHETIC_AS_OF = '2025-01-01T00:00:00Z'
SYNTHETIC_SCREENING_POLICIES = {
    'revenue_consistency':'strictly_increasing', 'earnings_consistency':'positive',
    'eps_growth_policy':0, 'margin_consistency':0, 'reasonable_pe':20, 'reasonable_peg':1,
    'promoter_ownership':10, 'institutional_ownership':10, 'operating_cash_flow_policy':0,
    'freshness_max_days':365,
}
VARIANTS = ('complete', 'missing_cash_flow', 'recent_listing', 'bank', 'nbfc',
            'insurer', 'negative_earnings', 'mixed_basis', 'unknown_availability', 'restated')


def synthetic_observations(instrument_id, variant='complete'):
    """Return normalized, explicitly labelled synthetic observations for one issuer."""
    if not isinstance(instrument_id, str) or not instrument_id:
        raise ValueError('synthetic instrument identifier is required')
    if variant not in VARIANTS:
        raise ValueError('unsupported synthetic fixture variant')
    source='synthetic fixture; not market data'
    base=Decimal(100 + sum(ord(char) for char in instrument_id) % 30)

    def row(field, year, value, *, unit='crore', frequency='annual', **extra):
        result={'instrument_id':instrument_id, 'field':field, 'source_field':field,
                'period_end':f'{year}-03-31', 'frequency':frequency, 'basis':'consolidated',
                'currency':'INR', 'unit':unit, 'state':'VALID', 'value':str(value),
                'available_at':f'{year}-06-01T00:00:00Z', 'revision':'original',
                'source':source, 'data_mode':'SYNTHETIC', 'semantics_verified':True}
        result.update(extra)
        return result

    records=[]
    first=2022 if variant=='recent_listing' else 2019
    for year in range(first,2025):
        growth=Decimal('1.12')**(year-2019)
        revenue=(base*growth).quantize(Decimal('0.01'))
        income=(Decimal('25')*growth).quantize(Decimal('0.01'))
        values={'revenue':revenue, 'net_profit':income, 'net_income_common':income,
                'common_equity':Decimal('120'), 'ebit':Decimal('35'), 'total_assets':Decimal('300'),
                'current_liabilities':Decimal('100'), 'operating_profit':Decimal('40'),
                'short_term_borrowings':Decimal('8'), 'long_term_borrowings':Decimal('20'),
                'current_maturities':Decimal('2'), 'total_equity':Decimal('120'),
                'interest_expense':Decimal('6'), 'operating_cash_flow':Decimal('30'),
                'capital_expenditure_outflow':Decimal('10')}
        if variant=='negative_earnings' and year==2024:
            values['net_profit']=values['net_income_common']=Decimal('-10')
        for field,value in values.items():
            if variant=='missing_cash_flow' and field in ('operating_cash_flow','capital_expenditure_outflow'):
                continue
            meta={}
            if field in ('short_term_borrowings','long_term_borrowings','current_maturities'):
                meta['non_overlapping_components']=True
            if variant=='mixed_basis' and field=='net_profit' and year==2024:
                meta['basis']='standalone'
            if variant=='unknown_availability' and field=='interest_expense':
                meta['available_at']=None
            records.append(row(field,year,value,**meta))
        eps=Decimal(year-2017)/Decimal(2)
        if variant=='negative_earnings' and year==2024: eps=Decimal('-1')
        records.append(row('adjusted_diluted_eps',year,eps,unit='currency_per_share'))
    records.extend([
        row('price_per_share',2024,Decimal('25'),frequency='current',unit='currency_per_share'),
        row('diluted_ttm_eps',2024,Decimal('2.5'),frequency='ttm',unit='currency_per_share'),
        row('forecast_eps_growth_percent',2024,Decimal('20'),frequency='current',unit='percent',
            forecast_horizon='one-year synthetic forecast'),
        row('promoter_holding',2024,Decimal('48'),frequency='quarterly',unit='percent',
            category_definition='synthetic promoter group',denominator_type='total_outstanding_shares'),
        row('institutional_ownership',2024,Decimal('22'),frequency='quarterly',unit='percent',
            category_definition='synthetic FII plus DII; disjoint categories',denominator_type='total_outstanding_shares'),
        row('fii_holding',2024,Decimal('8'),frequency='quarterly',unit='percent',
            category_definition='synthetic foreign institutions; percent of total shares',denominator_type='total_outstanding_shares'),
        row('dii_holding',2024,Decimal('14'),frequency='quarterly',unit='percent',
            category_definition='synthetic domestic institutions; percent of total shares',denominator_type='total_outstanding_shares'),
        row('mutual_fund_ownership',2024,Decimal('5'),frequency='quarterly',unit='percent',
            category_definition='synthetic mutual funds; subset of DII, do not add to DII',denominator_type='total_outstanding_shares'),
        row('promoter_pledging',2024,Decimal('3'),frequency='quarterly',unit='percent',
            category_definition='synthetic pledged shares as percent of promoter holding',denominator_type='promoter_shares')])
    if variant=='restated':
        original=next(x for x in records if x['field']=='revenue' and x['period_end']=='2023-03-31')
        revision=dict(original,value=str(Decimal(original['value'])+Decimal('5')),
                      available_at='2024-10-01T00:00:00Z',revision='synthetic-restatement-1')
        records.append(revision)
    return records


def synthetic_universe(count=500):
    """Return deterministic, varied fixtures; count is a workload size, not an index cap."""
    if type(count) is not int or count < 1:
        raise ValueError('count must be a positive integer')
    result=[]
    for i in range(count):
        variant=VARIANTS[i % len(VARIANTS)]
        instrument_id=f'SYN-FIN-{i:04d}'
        sector=variant if variant in ('bank','nbfc','insurer') else 'industrial'
        result.append({'instrument_id':instrument_id,'id':instrument_id,'symbol':f'SYNFIN{i:04d}',
                       'sector':sector,'variant':variant,'data_mode':'SYNTHETIC',
                       'mode':'SYNTHETIC','observations':synthetic_observations(instrument_id,variant)})
    return result
