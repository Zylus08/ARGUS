from datetime import date, timedelta
from decimal import Decimal

import pytest

from argus.fundamental import compute_metrics, normalize_financial_observations


def observation(field, period, value, *, frequency='annual', **metadata):
    filing = date.fromisoformat(period) + timedelta(days=30)
    return {
        'field': field, 'instrument_id': 'SYN-HISTORY', 'period_end': period, 'value': str(value),
        'frequency': frequency, 'basis': 'consolidated', 'currency': 'INR', 'unit': 'crore',
        'state': 'VALID', 'semantics_verified': True, 'data_mode': 'SYNTHETIC',
        'source': 'Synthetic fiscal history', 'revision': 'original',
        'available_at': f'{filing.isoformat()}T00:00:00Z', **metadata,
    }


def quarterly(field, period, value, **metadata):
    return observation(field, period, value, frequency='quarterly', fiscal_year_end_month=3, **metadata)


def test_consecutive_annual_periods_preserve_missing_profit_and_debt():
    observations = [observation('revenue', f'{year}-03-31', 200 + (year - 2022) * 20) for year in range(2022, 2025)]
    observations.extend([
        observation('net_profit', '2022-03-31', 10),
        observation('net_profit', '2024-03-31', 30),
        observation('interest_bearing_debt', '2022-03-31', 60),
        observation('interest_bearing_debt', '2024-03-31', 70),
        observation('total_liabilities', '2023-03-31', 300),
    ])
    result = compute_metrics(observations, as_of='2024-07-01T00:00:00Z', sector='industrial')
    annual = result['financial_history']['annual']
    assert [period['label'] for period in annual['periods']] == ['FY2022', 'FY2023', 'FY2024']
    assert [row['value'] for row in annual['series']['revenue']] == ['200', '220', '240']
    assert [row['value'] for row in annual['series']['net_profit']] == ['10', None, '30']
    assert [row['state'] for row in annual['series']['debt']] == ['VALID', 'MISSING', 'VALID']
    assert annual['coverage'] == {'expected_periods': 3, 'valid_periods': {'revenue': 3, 'net_profit': 2, 'debt': 2}}
    assert annual['series']['net_profit'][-1]['change']['state'] == 'MISSING'
    assert annual['series']['revenue'][1]['change_percent'] == '10'
    assert annual['series']['debt'][-1]['methodology'] == 'reported_interest_bearing_debt'


def test_quarter_gaps_and_cumulative_flows_keep_availability_and_revisions():
    observations = [
        quarterly('revenue', '2024-06-30', 100, flow_basis='cumulative', period_start='2024-04-01'),
        quarterly('net_profit', '2024-06-30', 20, flow_basis='cumulative', period_start='2024-04-01'),
        quarterly('revenue', '2024-09-30', 240, flow_basis='cumulative', period_start='2024-04-01'),
        quarterly('net_profit', '2024-09-30', 45, flow_basis='cumulative', period_start='2024-04-01'),
        quarterly('interest_bearing_debt', '2024-06-30', 70),
        quarterly('revenue', '2024-12-31', 180, flow_basis='standalone', period_start='2024-10-01'),
        quarterly('net_profit', '2024-12-31', 15, flow_basis='standalone', period_start='2024-10-01'),
        quarterly('interest_bearing_debt', '2024-12-31', 85),
    ]
    observations.append({**observations[3], 'value': '50', 'available_at': '2025-03-01T12:00:00Z', 'revision': 'restated'})
    before = compute_metrics(observations, as_of='2025-02-01T00:00:00Z', sector='industrial')['financial_history']['quarterly']
    after = compute_metrics(observations, as_of='2025-03-02T00:00:00Z', sector='industrial')['financial_history']['quarterly']
    assert [period['label'] for period in before['periods']] == ['FY2025 Q1', 'FY2025 Q2', 'FY2025 Q3']
    assert [row['value'] for row in before['series']['revenue']] == ['100', '140', '180']
    assert [row['value'] for row in before['series']['net_profit']] == ['20', '25', '15']
    assert [row['value'] for row in before['series']['debt']] == ['70', None, '85']
    assert after['series']['net_profit'][1]['available_at'] == '2025-03-01T12:00:00+00:00'
    assert [row['revision'] for row in after['series']['net_profit'][1]['inputs']] == ['restated', 'original']
    assert after['series']['net_profit'][-1]['change_percent'] == '-50'


def test_missing_quarter_is_not_replaced_by_an_older_filing():
    observations = [quarterly('revenue', period, 10, flow_basis='standalone')
                    for period in ('2023-12-31', '2024-03-31', '2024-06-30', '2024-12-31')]
    result = compute_metrics(observations, as_of='2025-02-01T00:00:00Z', sector='industrial')
    quarterly_section = result['financial_history']['quarterly']
    assert [slot['period_end'] for slot in quarterly_section['periods']] == ['2024-06-30', '2024-09-30', '2024-12-31']
    assert quarterly_section['series']['revenue'][1]['state'] == 'MISSING'
    assert quarterly_section['series']['revenue'][-1]['yoy_percent'] == '0'
    assert result['metrics']['quarterly_revenue_growth']['state'] == 'INSUFFICIENT_HISTORY'


@pytest.mark.parametrize(('updates', 'expected'), [
    ({'flow_basis': None}, 'UNVERIFIED'),
    ({'currency': 'USD'}, 'INCOMPATIBLE_BASIS'),
    ({'unit': 'million'}, 'INCOMPATIBLE_BASIS'),
    ({'basis': 'standalone'}, 'INCOMPATIBLE_BASIS'),
    ({'period_start': '2024-07-01'}, 'INCOMPATIBLE_BASIS'),
])
def test_quarter_flow_refuses_ambiguous_or_incompatible_inputs(updates, expected):
    q1 = quarterly('revenue', '2024-06-30', 100, flow_basis='cumulative')
    q2 = quarterly('revenue', '2024-09-30', 240, flow_basis='cumulative')
    if 'basis' in updates:
        q1.update(updates)
    else:
        q2.update(updates)
    rows = compute_metrics([q1, q2], as_of='2024-12-03T00:00:00Z', sector='industrial')['financial_history']['quarterly']['series']['revenue']
    assert (rows[-1]['state'], rows[-1]['value']) == (expected, None)


def test_fiscal_year_change_prevents_old_annual_values_from_joining_new_series():
    rows = [observation('revenue', '2022-12-31', 80, fiscal_year_end_month=12),
            observation('revenue', '2023-12-31', 100, fiscal_year_end_month=12),
            observation('revenue', '2024-03-31', 20, fiscal_year_end_month=3, period_start='2024-01-01'),
            observation('revenue', '2025-03-31', 140, fiscal_year_end_month=3, period_start='2024-04-01')]
    annual = compute_metrics(rows, as_of='2025-07-01T00:00:00Z', sector='industrial')['financial_history']['annual']
    assert [item['state'] for item in annual['series']['revenue']] == ['MISSING', 'INCOMPATIBLE_BASIS', 'VALID']


def test_history_growth_uses_four_or_six_endpoints_and_keeps_negative_quarter_growth():
    rows = [observation(field, f'{year}-03-31', base * Decimal('1.1') ** (year - 2019))
            for field, base in [('revenue', 100), ('net_profit', 20)] for year in range(2019, 2025)]
    rows += [quarterly('net_profit', '2024-06-30', 20, flow_basis='standalone'),
             quarterly('net_profit', '2024-09-30', 15, flow_basis='standalone')]
    metrics = compute_metrics(rows, as_of='2024-12-03T00:00:00Z', sector='industrial')['metrics']
    for name, year_count in [('revenue_cagr_3y', 3), ('revenue_cagr_5y', 5), ('profit_cagr_3y', 3), ('profit_cagr_5y', 5)]:
        assert Decimal(metrics[name]['value']) == Decimal(10)
        assert len(metrics[name]['inputs']) == year_count + 1
    assert Decimal(metrics['quarterly_profit_growth']['value']) == Decimal(-25)
    missing = [r for r in rows if r['field'] != 'net_profit' or r['period_end'] != '2020-03-31']
    metrics = compute_metrics(missing, as_of='2024-12-03T00:00:00Z', sector='industrial')['metrics']
    assert metrics['profit_cagr_5y']['state'] == 'INSUFFICIENT_HISTORY'
    assert metrics['profit_cagr_3y']['state'] == 'VALID'
    for row in rows:
        if row['field'] == 'net_profit' and row['period_end'] == '2024-03-31':
            row['value'] = '-5'
    assert compute_metrics(rows, as_of='2024-12-03T00:00:00Z', sector='industrial')['metrics']['profit_cagr_3y']['state'] == 'INVALID'


def test_quarterly_debt_is_one_balance_sheet_and_sector_policy_applies():
    rows = []
    for period in ('2024-06-30', '2024-09-30'):
        rows.extend([quarterly(field, period, value, non_overlapping_components=True)
                     for field, value in [('short_term_borrowings', 2), ('long_term_borrowings', 20), ('current_maturities', 3)]])
    industrial = compute_metrics(rows, as_of='2024-12-03T00:00:00Z', sector='industrial')
    debt = industrial['financial_history']['quarterly']['series']['debt']
    assert [item['value'] for item in debt] == [None, '25', '25']
    assert sorted(item['field'] for item in debt[-1]['inputs']) == ['current_maturities', 'long_term_borrowings', 'short_term_borrowings']
    assert {item['period_end'] for item in debt[-1]['inputs']} == {'2024-09-30'}
    financial = compute_metrics(rows, as_of='2024-12-03T00:00:00Z', sector='banking')
    assert financial['financial_history']['quarterly']['series']['debt'][-1]['state'] == 'UNSUPPORTED'


def test_financial_normalization_retains_flow_metadata_for_real_derivation():
    raw = [quarterly('revenue', '2024-06-30', 80, flow_basis='cumulative', period_start='2024-04-01', quarter=1, fiscal_year=2025),
           quarterly('revenue', '2024-09-30', 180, flow_basis='cumulative', period_start='2024-04-01', quarter=2, fiscal_year=2025)]
    normalized = normalize_financial_observations(raw, instrument_id='SYN-HISTORY', source='Synthetic fiscal history')
    assert normalized['rejected'] == []
    rows = compute_metrics(normalized['observations'], as_of='2024-12-03T00:00:00Z', sector='industrial')['financial_history']['quarterly']['series']['revenue']
    assert rows[-1]['value'] == '100'
    assert [item['quarter'] for item in rows[-1]['inputs']] == [2, 1]
