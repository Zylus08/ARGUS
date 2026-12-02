from argus.financial_fixtures import SYNTHETIC_AS_OF, VARIANTS, synthetic_observations, synthetic_universe
from argus.fundamental import compute_metrics, strict_screen
import pytest


def test_fixture_universe_deterministic_and_labelled():
    universe=synthetic_universe(20)
    assert universe == synthetic_universe(20)
    assert len(universe)==20 and len({x['instrument_id'] for x in universe})==20
    assert {x['variant'] for x in universe} == set(VARIANTS)
    assert all(row['data_mode']=='SYNTHETIC' for company in universe for row in company['observations'])
    with pytest.raises(ValueError): synthetic_universe(0)
    with pytest.raises(ValueError): synthetic_observations('A','unknown')


def test_fixture_cases_exercise_valid_and_unavailable():
    companies=synthetic_universe(10)
    snapshots={company['variant']:compute_metrics(company['observations'],as_of=SYNTHETIC_AS_OF,
                                                   sector=company['sector']) for company in companies}
    assert snapshots['complete']['metrics']['roe']['state']=='VALID'
    assert snapshots['complete']['metrics']['revenue_cagr']['state']=='VALID'
    for metric in ('fii_holding','dii_holding','mutual_fund_ownership','promoter_pledging'):
        assert snapshots['complete']['metrics'][metric]['state']=='VALID'
    assert snapshots['missing_cash_flow']['metrics']['free_cash_flow']['state']=='MISSING'
    assert snapshots['recent_listing']['metrics']['revenue_cagr']['state']=='MISSING'
    assert snapshots['bank']['metrics']['roce']['state']=='UNSUPPORTED'
    assert snapshots['nbfc']['metrics']['roce']['state']=='UNSUPPORTED'
    assert snapshots['insurer']['metrics']['roce']['state']=='UNSUPPORTED'
    assert snapshots['mixed_basis']['metrics']['net_profit_margin']['state']=='INCOMPATIBLE_BASIS'
    assert snapshots['unknown_availability']['metrics']['interest_coverage']['state']=='MISSING'
    assert strict_screen(snapshots['negative_earnings'],policies={'freshness_max_days':365})['verdict']=='FAIL'


def test_mixed_instrument_observations_are_rejected():
    left=synthetic_observations('A')
    right=synthetic_observations('B')
    with pytest.raises(ValueError,match='one instrument'):
        compute_metrics(left+right,as_of=SYNTHETIC_AS_OF,sector='industrial')
    with pytest.raises(ValueError,match='consistent identity'):
        compute_metrics(left+[dict(right[0],instrument_id=None)],as_of=SYNTHETIC_AS_OF,sector='industrial')
    assert compute_metrics(left,as_of=SYNTHETIC_AS_OF,sector='industrial')['instrument_id']=='A'
