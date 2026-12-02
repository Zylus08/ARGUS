"""Offline, policy-explicit composition across provider, scanner and fundamentals."""
from datetime import date, datetime
from argus.financial_fixtures import synthetic_universe
from argus.fundamental import compute_metrics, strict_screen
from argus.fusion import evaluate
from argus.providers import FixtureProvider
from argus.scanner import TechnicalScanner
from argus.temporal import fixture_calendar, expected_intervals


def test_synthetic_combined_screen_uses_available_evidence():
    case=synthetic_universe(1)[0]
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31))
    intervals=expected_intervals(sessions,'1d',case['id'])[-201:]
    bars=FixtureProvider().session_candles(case['id'],'1d',intervals)
    bars[-1].update(open=120,high=120,low=120,close=120,volume=1500)
    scanner=TechnicalScanner(sessions=sessions)
    for bar in bars: technical=scanner.update(bar)
    assert technical['opportunity']
    as_of=datetime.fromisoformat(technical['available_at'])
    fundamental=compute_metrics(case['observations'],as_of=as_of,sector=case['sector'])
    policies={'revenue_consistency':'strictly_increasing','earnings_consistency':'positive',
              'eps_growth_policy':0,'margin_consistency':0,'reasonable_pe':20,'reasonable_peg':1,
              'promoter_ownership':10,'institutional_ownership':10,'operating_cash_flow_policy':0,
              'freshness_max_days':5000}
    screen=strict_screen(fundamental,policies=policies)
    assert screen['verdict']=='PASS'
    result=evaluate(technical,{**screen,'as_of':fundamental['as_of']},decision_at=as_of)
    assert result['result']=='MATCH'
    assert all(c['state']=='PASS' for c in result['conditions'])
