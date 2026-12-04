"""Independent examples for the December client valuation and liquidity contract."""
from decimal import Decimal

import pytest

from argus.fundamental import compute_metrics, normalize_financial_observations


AS_OF = '2025-04-05T00:00:00Z'
SHARE_BASIS = {'adjustment_basis': 'split_adjusted_2025_03', 'share_class': 'common'}


def observation(field, value, *, frequency='annual', unit='crore', date='2025-03-31', **metadata):
    return {
        'instrument_id': 'SYN-VALUATION', 'field': field, 'value': value, 'period_end': date,
        'frequency': frequency, 'unit': unit, 'basis': 'consolidated', 'currency': 'INR',
        'available_at': '2025-04-03T00:00:00Z', 'revision': 'first', 'state': 'VALID',
        'semantics_verified': True, 'source': 'synthetic valuation fixture', 'data_mode': 'SYNTHETIC',
        **metadata,
    }


def valuation_rows():
    return [
        observation('price_per_share', 100, frequency='current', unit='currency_per_share', **SHARE_BASIS),
        observation('outstanding_equity_shares', 2_000_000, frequency='current', unit='shares', **SHARE_BASIS),
        observation('diluted_ttm_eps', 5, frequency='ttm', unit='currency_per_share', **SHARE_BASIS),
        observation('book_value_per_share', 20, frequency='current', unit='currency_per_share', **SHARE_BASIS),
        observation('ttm_cash_dividends_per_share', 3, frequency='ttm', unit='currency_per_share',
                    coverage_complete=True, period_start='2024-04-01', **SHARE_BASIS),
        observation('sector_pe', 25, frequency='current', unit='ratio', methodology='ttm_diluted_eps',
                    effective_at='2025-03-31T10:00:00Z', sector='industrial'),
    ]


def metric_rows(rows, **kwargs):
    return compute_metrics(rows, as_of=AS_OF, sector=kwargs.pop('sector', 'industrial'), **kwargs)['metrics']


def test_valuation_uses_compatible_shares_earnings_financial_book_and_published_sector():
    normalized = normalize_financial_observations(
        valuation_rows(), instrument_id='SYN-VALUATION', source='synthetic valuation fixture')
    assert normalized['rejected'] == []
    metrics = metric_rows(normalized['observations'])
    for name, expected in [('market_cap', 20), ('pe', 20), ('price_to_book', 5),
                           ('dividend_yield', 3), ('sector_pe', 25), ('pe_relative_to_sector', '0.8')]:
        row = metrics[name]
        assert row['state'] == 'VALID'
        assert Decimal(row['value']) == Decimal(expected)
        assert row['available_at'] == '2025-04-03T00:00:00+00:00'
        assert row['basis'] == 'consolidated'
        assert row['coverage'] == 1
    assert metrics['market_cap']['value_inr'] == '200000000'
    assert metrics['market_cap']['unit'] == 'crore'
    assert metrics['sector_pe']['benchmark']['sector'] == 'industrial'
    assert metrics['pe_relative_to_sector']['benchmark']['methodology'] == 'ttm_diluted_eps'


@pytest.mark.parametrize(('field', 'value', 'metric'), [
    ('price_per_share', 0, 'market_cap'), ('diluted_ttm_eps', 0, 'pe'),
    ('diluted_ttm_eps', -5, 'pe'), ('book_value_per_share', 0, 'price_to_book'),
    ('book_value_per_share', -20, 'price_to_book'),
])
def test_valuation_rejects_nonmeaningful_inputs(field, value, metric):
    rows = valuation_rows()
    next(row for row in rows if row['field'] == field)['value'] = value
    result = metric_rows(rows)[metric]
    assert result['state'] == 'INVALID' and result['value'] is None


def test_valuation_rejects_missing_or_incompatible_evidence():
    rows = valuation_rows()
    missing_shares = metric_rows([row for row in rows if row['field'] != 'outstanding_equity_shares'])
    assert missing_shares['market_cap']['state'] == 'MISSING'
    future_sector = next(row for row in rows if row['field'] == 'sector_pe')
    future_sector['available_at'] = '2025-04-07T00:00:00Z'
    assert metric_rows(rows)['pe_relative_to_sector']['state'] == 'MISSING'
    future_sector.update(available_at='2025-04-03T00:00:00Z', methodology='forward_eps')
    assert metric_rows(rows)['pe_relative_to_sector']['state'] == 'INCOMPATIBLE_BASIS'
    future_sector['sector'] = 'technology'
    assert metric_rows(rows)['sector_pe']['state'] == 'INCOMPATIBLE_BASIS'
    shares = next(row for row in rows if row['field'] == 'outstanding_equity_shares')
    shares['adjustment_basis'] = 'raw'
    assert metric_rows(rows)['market_cap']['state'] == 'INCOMPATIBLE_BASIS'


def test_dividend_missing_incomplete_and_confirmed_zero_are_distinct():
    rows = valuation_rows()
    missing = metric_rows([row for row in rows if row['field'] != 'ttm_cash_dividends_per_share'])
    assert missing['dividend_yield']['state'] == 'MISSING'
    dividend = next(row for row in rows if row['field'] == 'ttm_cash_dividends_per_share')
    dividend.update(value=0, coverage_complete=False)
    assert metric_rows(rows)['dividend_yield']['state'] == 'UNVERIFIED'
    dividend['coverage_complete'] = True
    assert Decimal(metric_rows(rows)['dividend_yield']['value']) == 0
    dividend['period_start'] = '2024-10-01'
    assert metric_rows(rows)['dividend_yield']['state'] == 'UNVERIFIED'


def test_documented_reported_ratios_require_usable_metadata_and_derived_book_is_compatible():
    rows = valuation_rows()
    rows = [row for row in rows if row['field'] not in ('book_value_per_share', 'price_per_share', 'diluted_ttm_eps')]
    reported = observation('pe_reported', 20, frequency='current', unit='ratio',
                           methodology='ttm_diluted_eps', effective_at='2025-03-31T10:00:00Z')
    rows.append(reported)
    metrics = metric_rows(rows)
    assert metrics['pe']['calculation'] == 'REPORTED'
    assert Decimal(metrics['pe_relative_to_sector']['value']) == Decimal('0.8')
    reported.pop('effective_at')
    assert metric_rows(rows)['pe']['state'] == 'UNVERIFIED'

    rows = [row for row in valuation_rows() if row['field'] != 'book_value_per_share']
    rows += [observation('common_equity', 4, **SHARE_BASIS),
             observation('outstanding_equity_shares', 2_000_000, unit='shares', **SHARE_BASIS)]
    assert Decimal(metric_rows(rows)['price_to_book']['value']) == 5


def test_market_cap_free_float_value_is_not_total_equity_value():
    row = observation('market_cap_reported', 200_000_000, frequency='current', unit='currency',
                      market_cap_kind='free_float')
    assert metric_rows([row])['market_cap']['state'] == 'UNVERIFIED'
    row['market_cap_kind'] = 'total_equity'
    result = metric_rows([row])['market_cap']
    assert Decimal(result['value']) == 20 and result['calculation'] == 'REPORTED'


def test_liquidity_requires_same_period_components_and_financial_sector_policy():
    rows = [
        observation('current_assets', 200), observation('current_liabilities', 100),
        observation('cash_and_equivalents', 30, non_overlapping_components=True),
        observation('short_term_marketable_investments', 20, non_overlapping_components=True),
        observation('eligible_receivables', 80, non_overlapping_components=True),
    ]
    data = metric_rows(rows)
    assert Decimal(data['current_ratio']['value']) == 2
    assert Decimal(data['quick_ratio']['value']) == Decimal('1.3')
    assert Decimal(data['cash_ratio']['value']) == Decimal('0.5')
    assert metric_rows(rows, sector='bank')['current_ratio']['state'] == 'UNSUPPORTED'
    assert metric_rows(rows[1:])['current_ratio']['state'] == 'MISSING'
    assert metric_rows(rows[:1])['current_ratio']['state'] == 'MISSING'
    rows[-1]['non_overlapping_components'] = False
    assert metric_rows(rows)['quick_ratio']['state'] == 'UNVERIFIED'
    rows[1]['value'] = 0
    assert metric_rows(rows)['current_ratio']['state'] == 'INVALID'


def test_pledge_denominators_use_the_same_quarter_without_inferring_zero():
    rows = [observation(field, value, frequency='quarterly', unit='shares', **SHARE_BASIS)
            for field, value in [('pledged_promoter_shares', 15), ('promoter_held_shares', 100),
                                 ('outstanding_equity_shares', 300)]]
    data = metric_rows(rows)
    promoter = data['promoter_pledging']
    outstanding = data['promoter_pledging_outstanding']
    assert Decimal(promoter['value']) == 15 and promoter['denominator_type'] == 'promoter_shares'
    assert Decimal(outstanding['value']) == 5 and outstanding['denominator_type'] == 'total_outstanding_shares'
    assert metric_rows(rows[1:])['promoter_pledging']['state'] == 'MISSING'
    rows.append({**rows[0], 'value': 18, 'available_at': '2025-04-08T00:00:00Z', 'revision': 'later'})
    assert Decimal(metric_rows(rows)['promoter_pledging']['value']) == 15
    rows[0]['value'] = 301
    assert metric_rows(rows)['promoter_pledging_outstanding']['state'] == 'INVALID'
