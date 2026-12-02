from datetime import datetime, timezone
from decimal import Decimal
import pytest
from argus.config import SectorProfile
from argus.fundamental import compute_metrics, strict_screen, rank_quality

AS_OF=datetime(2026,1,1,tzinfo=timezone.utc)


def obs(field, year, value, *, unit='crore', frequency='annual', **overrides):
    data={'field':field,'period_end':f'{year}-03-31','frequency':frequency,
          'basis':'consolidated','currency':'INR','unit':unit,'state':'VALID','value':value,
          'available_at':f'{year}-06-01T00:00:00Z','revision':'original',
          'source':'synthetic fixture','semantics_verified':True}
    data.update(overrides)
    return data


def sample():
    rows=[]
    for year in range(2019,2025):
        revenue=100*(2**(year-2019))
        vals={'revenue':revenue,'net_profit':20,'net_income_common':20,'common_equity':100,
              'ebit':30,'total_assets':200,'current_liabilities':50,'operating_profit':25,
              'short_term_borrowings':10,'long_term_borrowings':20,'current_maturities':5,
              'total_equity':100,'interest_expense':5,'operating_cash_flow':40,'capital_expenditure_outflow':10}
        rows.extend(obs(k,year,v,non_overlapping_components=True) for k,v in vals.items())
        rows.append(obs('adjusted_diluted_eps',year,year-2018,unit='currency_per_share'))
    rows.extend([obs('price_per_share',2024,50,frequency='current',unit='currency_per_share'),
                 obs('diluted_ttm_eps',2024,5,frequency='ttm',unit='currency_per_share'),
                 obs('forecast_eps_growth_percent',2024,20,frequency='current',unit='percent',forecast_horizon='1y'),
                 obs('promoter_holding',2024,50,frequency='quarterly',unit='percent',category_definition='promoter',denominator_type='total_outstanding_shares'),
                 obs('institutional_ownership',2024,20,frequency='quarterly',unit='percent',category_definition='synthetic FII and DII',denominator_type='total_outstanding_shares')])
    return rows


def test_known_metrics_and_five_year_trends():
    result=compute_metrics(sample(),as_of=AS_OF,sector='industrial')
    metrics=result['metrics']
    expected={'roe':'20.0','roce':'20.0','operating_profit_margin':'0.78125',
              'net_profit_margin':'0.625','revenue_cagr':'100','operating_cash_flow':'40',
              'debt_to_equity':'0.35','interest_coverage':'6','free_cash_flow':'30',
              'pe':'10','peg':'0.5','promoter_holding':'50','institutional_ownership':'20'}
    for name,value in expected.items():
        assert metrics[name]['state']=='VALID', (name,metrics[name])
        assert Decimal(metrics[name]['value'])==Decimal(value)
    assert len(result['trends']['revenue'])==5
    assert all(p['state']=='VALID' for p in result['trends']['operating_profit_margin'])
    assert result['metrics']['eps_growth']['state']=='VALID'


def test_growth_cash_conversion_and_ownership_missingness():
    rows=sample()
    rows.append(obs('fii_holding',2024,12,frequency='quarterly',unit='percent',category_definition='foreign institutions',denominator_type='total_outstanding_shares'))
    result=compute_metrics(rows,as_of=AS_OF,sector='industrial')['metrics']
    assert Decimal(result['revenue_yoy']['value'])==100
    assert result['eps_cagr']['state']=='VALID'
    assert Decimal(result['cash_conversion']['value'])==2
    assert Decimal(result['capital_expenditure']['value'])==10
    assert Decimal(result['fii_holding']['value'])==12
    assert result['dii_holding']['state']=='MISSING'
    for row in rows:
        if row['field']=='net_profit' and row['period_end']=='2024-03-31': row['value']=0
    assert compute_metrics(rows,as_of=AS_OF,sector='industrial')['metrics']['cash_conversion']['state']=='INVALID'


def test_point_in_time_restatement_and_missing_availability():
    rows=sample()
    # A later filing cannot alter a prior as-of view.
    rows.append(obs('revenue',2024,999,available_at='2026-06-01T00:00:00Z',revision='revised'))
    result=compute_metrics(rows,as_of=AS_OF,sector='industrial')
    assert Decimal(result['metrics']['revenue_cagr']['value'])==100
    later=compute_metrics(rows,as_of=datetime(2027,1,1,tzinfo=timezone.utc),sector='industrial')
    assert Decimal(later['metrics']['revenue_cagr']['value'])!=100
    missing=[dict(x,available_at=None) if x['field']=='interest_expense' else x for x in rows]
    out=compute_metrics(missing,as_of=AS_OF,sector='industrial')
    assert out['metrics']['interest_coverage']['state']=='MISSING'
    assert any('availability time missing' in x for x in out['warnings'])


def test_invalid_denominators_nonpositive_cagr_and_incompatible_basis():
    rows=sample()
    for item in rows:
        if item['field']=='interest_expense' and item['period_end']=='2024-03-31': item['value']=0
        if item['field']=='revenue' and item['period_end']=='2019-03-31': item['value']=-1
        if item['field']=='net_profit' and item['period_end']=='2024-03-31': item['basis']='standalone'
    out=compute_metrics(rows,as_of=AS_OF,sector='industrial')['metrics']
    assert out['interest_coverage']['state']=='INVALID'
    assert out['revenue_cagr']['state']=='INVALID'
    assert out['net_profit_margin']['state']=='INCOMPATIBLE_BASIS'


def test_missing_sixth_year_unsupported_sectors_and_unset_policies():
    rows=[x for x in sample() if x['period_end']!='2019-03-31']
    out=compute_metrics(rows,as_of=AS_OF,sector='industrial')
    assert out['metrics']['revenue_cagr']['state']=='MISSING'
    decision=strict_screen(out)
    assert decision['verdict']=='INSUFFICIENT'
    assert 'reasonable_pe' in decision['policy_unset']
    sector=compute_metrics(sample(),as_of=AS_OF,sector='bank')
    assert sector['metrics']['roce']['state']=='UNSUPPORTED'
    assert strict_screen(sector)['verdict']=='UNSUPPORTED'


def test_provenance_semantics_and_threshold_boundaries():
    rows=sample()
    for row in rows:
        if row['field']=='net_income_common' and row['period_end']=='2024-03-31': row['value']=15
        if row['field']=='capital_expenditure_outflow': row['semantics_verified']=False
    result=compute_metrics(rows,as_of=AS_OF,sector='industrial')
    assert result['metrics']['free_cash_flow']['state']=='UNVERIFIED'
    assert strict_screen(result,policies={'freshness_max_days':5000})['verdict']=='FAIL'  # exactly 15 is not > 15
    with pytest.raises(ValueError): compute_metrics(rows,as_of='2026-01-01')
    with pytest.raises(ValueError): strict_screen(result,{'made_up':1})


def test_screen_pass_requires_explicit_policies_and_freshness():
    snapshot=compute_metrics(sample(),as_of=AS_OF,sector='industrial')
    assert strict_screen(snapshot)['verdict']=='INSUFFICIENT'
    policies={'revenue_consistency':'strictly_increasing','earnings_consistency':'positive',
              'eps_growth_policy':0,'margin_consistency':0,'reasonable_pe':20,'reasonable_peg':1,
              'promoter_ownership':10,'institutional_ownership':10,'operating_cash_flow_policy':0,
              'freshness_max_days':5000}
    assert strict_screen(snapshot,policies=policies)['verdict']=='PASS'
    stale=dict(policies,freshness_max_days=1)
    assert strict_screen(snapshot,policies=stale)['verdict']=='INSUFFICIENT'
    with pytest.raises(ValueError): strict_screen(snapshot,{'roce_min':21},policies)
    with pytest.raises(ValueError): strict_screen(snapshot,policies={**policies,'revenue_consistency':'guess'})


def test_unverified_semantics_conflicting_revisions_and_unknown_sector():
    rows=sample()
    revenue=next(x for x in rows if x['field']=='revenue' and x['period_end']=='2024-03-31')
    rows.append(dict(revenue,value=999,revision='different'))
    result=compute_metrics(rows,as_of=AS_OF,sector='industrial')
    assert result['metrics']['revenue_cagr']['state']=='UNVERIFIED'
    assert compute_metrics(sample(),as_of=AS_OF)['metrics']['roce']['state']=='UNSUPPORTED'
    rows=sample()
    for item in rows:
        if item['field']=='interest_expense': item['semantics_verified']='false'
    assert compute_metrics(rows,as_of=AS_OF,sector='industrial')['metrics']['interest_coverage']['state']=='UNVERIFIED'


def test_basis_selection_and_impossible_publication_timestamp():
    rows=sample()
    original=next(x for x in rows if x['field']=='revenue' and x['period_end']=='2024-03-31')
    # A newer standalone report must not silently replace consolidated numbers.
    rows.append(dict(original,basis='standalone',value=777,available_at='2024-07-01T00:00:00Z'))
    result=compute_metrics(rows,as_of=AS_OF,sector='industrial')
    assert Decimal(result['metrics']['revenue_cagr']['value'])==100
    rows.append(obs('revenue',2025,2000,available_at='2025-02-01T00:00:00Z'))
    result=compute_metrics(rows,as_of=AS_OF,sector='industrial')
    assert result['latest_annual_period']=='2024-03-31'
    assert any('period ends after' in warning for warning in result['warnings'])


def test_weighted_ranking_has_fixed_weights_and_explicit_coverage():
    snapshot=compute_metrics(sample(),as_of=AS_OF,sector='industrial')
    policies={'revenue_consistency':'strictly_increasing','earnings_consistency':'positive',
              'eps_growth_policy':0,'margin_consistency':0,'reasonable_pe':20,'reasonable_peg':1,
              'promoter_ownership':10,'institutional_ownership':10,'operating_cash_flow_policy':0,
              'freshness_max_days':5000}
    assert rank_quality(snapshot,policies=policies)['state']=='UNAVAILABLE'
    assert rank_quality(snapshot,minimum_coverage='0.5')['state']=='UNAVAILABLE'
    ranked=rank_quality(snapshot,policies=policies,minimum_coverage='0.9')
    assert ranked['state']=='VALID' and Decimal(ranked['score'])==100
    assert Decimal(ranked['coverage'])==1 and Decimal(ranked['data_completeness'])==1
    incomplete=compute_metrics([x for x in sample() if x['field']!='promoter_holding'],as_of=AS_OF,sector='industrial')
    lower=rank_quality(incomplete,policies=policies,minimum_coverage='0.5')
    assert lower['state']=='VALID' and Decimal(lower['score']) < 100 and Decimal(lower['coverage']) < 1
    assert rank_quality(incomplete,policies=policies,minimum_coverage='1')['state']=='INSUFFICIENT'
    bank=compute_metrics(sample(),as_of=AS_OF,sector='bank')
    assert rank_quality(bank,policies=policies,minimum_coverage='0.5')['state']=='UNSUPPORTED'
    with pytest.raises(ValueError): rank_quality(snapshot,policies=policies,minimum_coverage='0.5',weights={'profitability':1})
    with pytest.raises(ValueError): rank_quality(snapshot,policies=policies,minimum_coverage=0)


def test_ownership_requires_source_category_and_correct_denominator():
    rows=sample()
    rows.append(obs('promoter_pledging',2024,3,frequency='quarterly',unit='percent',
                    category_definition='pledged shares',denominator_type='total_outstanding_shares'))
    result=compute_metrics(rows,as_of=AS_OF,sector='industrial')['metrics']
    assert result['promoter_pledging']['state']=='UNVERIFIED'
    rows[-1]['denominator_type']='promoter_shares'
    assert compute_metrics(rows,as_of=AS_OF,sector='industrial')['metrics']['promoter_pledging']['state']=='VALID'
    rows[-1]['category_definition']=''
    assert compute_metrics(rows,as_of=AS_OF,sector='industrial')['metrics']['promoter_pledging']['state']=='UNVERIFIED'
    promoter=next(x for x in rows if x['field']=='promoter_holding')
    promoter.pop('denominator_type')
    assert compute_metrics(rows,as_of=AS_OF,sector='industrial')['metrics']['promoter_holding']['state']=='UNVERIFIED'


@pytest.mark.parametrize('sector',['Private sector bank','Financial Services','NBFCs','Life insurance','unknown'])
def test_broad_financial_sector_labels_are_not_treated_as_corporates(sector):
    result=compute_metrics(sample(),as_of=AS_OF,sector=sector)
    assert result['metrics']['roce']['state']=='UNSUPPORTED'
    assert result['metrics']['debt_to_equity']['state']=='UNSUPPORTED'


def test_configurable_sector_profiles_restrict_and_enable_explicit_metrics():
    policies={'revenue_consistency':'strictly_increasing','earnings_consistency':'positive',
              'eps_growth_policy':0,'margin_consistency':0,'reasonable_pe':20,'reasonable_peg':1,
              'promoter_ownership':10,'institutional_ownership':10,'operating_cash_flow_policy':0,
              'freshness_max_days':5000}
    disabled=[SectorProfile(sector='bank',enabled=False,supported_metrics=('roe','net_profit_margin'))]
    empty=[SectorProfile(sector='bank',enabled=True,supported_metrics=())]
    for profs in (None, disabled, empty):
        snap=compute_metrics(sample(),as_of=AS_OF,sector='bank',sector_profiles=profs)
        assert snap['metrics']['roe']['state']=='UNSUPPORTED'
        assert strict_screen(snap,policies=policies,sector_profiles=profs)['verdict']=='UNSUPPORTED'
        assert rank_quality(snap,policies=policies,minimum_coverage='0.1',sector_profiles=profs)['state']=='UNSUPPORTED'

    partial=[SectorProfile(sector='bank',enabled=True,supported_metrics=('roe','net_profit_margin'))]
    snap_partial=compute_metrics(sample(),as_of=AS_OF,sector='bank',sector_profiles=partial)
    assert snap_partial['metrics']['roe']['state']=='VALID'
    assert snap_partial['metrics']['net_profit_margin']['state']=='VALID'
    assert snap_partial['metrics']['roce']['state']=='UNSUPPORTED'
    assert snap_partial['metrics']['debt_to_equity']['state']=='UNSUPPORTED'
    # Unconfigured corporate criteria still prevent a silent PASS.
    assert strict_screen(snap_partial,policies=policies,sector_profiles=partial)['verdict']=='UNSUPPORTED'
    ranked=rank_quality(snap_partial,policies=policies,minimum_coverage='0.2',sector_profiles=partial)
    assert ranked['state']=='VALID'
    assert Decimal('0.2') <= Decimal(ranked['coverage']) < Decimal('1')

    full=SectorProfile(
        sector='bank',
        enabled=True,
        supported_metrics=(
            'roe','roce','operating_profit_margin','net_profit_margin','revenue_cagr',
            'eps_growth','debt_to_equity','interest_coverage','operating_cash_flow',
            'free_cash_flow','debt','revenue_yoy','eps_cagr','cash_conversion','capital_expenditure',
        ),
    )
    snap_full=compute_metrics(sample(),as_of=AS_OF,sector='bank',sector_profiles=[full])
    assert strict_screen(snap_full,policies=policies,sector_profiles=[full])['verdict']=='PASS'
    assert rank_quality(snap_full,policies=policies,minimum_coverage='0.9',sector_profiles=[full])['state']=='VALID'
