"""December 3 client metric groups and their canonical observation requirements."""

CLIENT_GROUPS = (
    ('FR-F01', 'Market capitalisation', ('market_cap',), ('market_cap_reported', 'outstanding_equity_shares', 'price_per_share'), 'Total eligible equity shares × compatible price, or documented total market capitalisation.'),
    ('FR-F02', 'Stock P/E', ('pe',), ('pe_reported', 'price_per_share', 'diluted_ttm_eps'), 'Compatible price divided by positive EPS, with explicit earnings horizon.'),
    ('FR-F03', 'Sector P/E', ('sector_pe', 'pe_relative_to_sector'), ('sector_pe', 'pe'), 'Dated sector benchmark with compatible methodology. Relative P/E is stock P/E divided by sector P/E.'),
    ('FR-F04', 'Price to book', ('price_to_book',), ('price_to_book_reported', 'price_per_share', 'book_value_per_share', 'common_equity', 'outstanding_equity_shares'), 'Compatible price divided by positive common book value per share.'),
    ('FR-F05', 'Dividend yield', ('dividend_yield',), ('dividend_yield_reported', 'ttm_cash_dividends_per_share', 'price_per_share'), 'Complete trailing cash dividends per share divided by compatible price, expressed as a percentage.'),
    ('FR-F06', 'Return on equity', ('roe',), ('net_income_common', 'common_equity'), 'Net income attributable to common equity divided by average common equity.'),
    ('FR-F07', 'Return on capital employed', ('roce',), ('ebit', 'total_assets', 'current_liabilities'), 'EBIT divided by average total assets less current liabilities.'),
    ('FR-F08', 'Debt to equity', ('debt_to_equity',), ('interest_bearing_debt', 'short_term_borrowings', 'long_term_borrowings', 'current_maturities', 'total_equity'), 'Interest-bearing financial debt divided by positive compatible total equity.'),
    ('FR-F09', 'Three-year revenue', ('annual.revenue',), ('revenue',), 'Revenue for the three latest comparable fiscal-year slots.'),
    ('FR-F10', 'Three-year profit', ('annual.net_profit',), ('net_profit',), 'Net profit for the three latest comparable fiscal-year slots.'),
    ('FR-F11', 'Three-year debt', ('annual.debt',), ('interest_bearing_debt',), 'Interest-bearing debt at the three latest comparable fiscal-year ends.'),
    ('FR-F12', 'Three-quarter revenue', ('quarterly.revenue',), ('revenue',), 'Standalone revenue flows for the three latest comparable fiscal-quarter slots.'),
    ('FR-F13', 'Three-quarter profit', ('quarterly.net_profit',), ('net_profit',), 'Standalone net profit flows for the three latest comparable fiscal-quarter slots.'),
    ('FR-F14', 'Three-quarter debt', ('quarterly.debt',), ('interest_bearing_debt',), 'Interest-bearing debt at each of the three latest comparable quarter ends.'),
    ('FR-F15', 'Interest coverage', ('interest_coverage',), ('ebit', 'interest_expense'), 'Comparable EBIT divided by positive interest expense.'),
    ('FR-F16', 'Liquidity', ('current_ratio', 'quick_ratio'), ('current_assets', 'current_liabilities', 'cash_and_equivalents', 'short_term_marketable_investments', 'eligible_receivables'), 'Current assets or eligible quick assets divided by current liabilities.'),
    ('FR-F17', 'PEG', ('peg',), ('pe', 'forecast_eps_growth_percent'), 'Compatible positive P/E divided by meaningful positive EPS growth in percentage points.'),
    ('FR-F18', 'Promoter holding', ('promoter_holding',), ('promoter_holding',), 'Reported promoter-group ownership as a percentage of outstanding shares.'),
    ('FR-F19', 'Promoter pledging', ('promoter_pledging', 'promoter_pledging_outstanding'), ('pledged_promoter_shares', 'promoter_held_shares', 'outstanding_equity_shares'), 'Pledged promoter shares divided by promoter-held shares or total outstanding shares, reported separately.'),
    ('FR-F20', 'Stock beta', ('beta',), ('stock_adjusted_close', 'benchmark_adjusted_close', 'market_session'), 'Covariance of aligned stock and benchmark daily simple returns divided by benchmark return variance.'),
)

SCALAR_METRICS = frozenset(metric for _, _, ids, _, _ in CLIENT_GROUPS for metric in ids if '.' not in metric) | frozenset({
    'revenue_cagr', 'revenue_cagr_3y', 'revenue_cagr_5y', 'profit_cagr_3y', 'profit_cagr_5y',
    'eps_growth', 'eps_cagr', 'operating_profit_margin', 'net_profit_margin', 'operating_cash_flow',
    'free_cash_flow', 'institutional_ownership', 'fii_holding', 'dii_holding', 'cash_conversion',
    'quarterly_revenue_growth', 'quarterly_profit_growth', 'annualized_volatility', '52_week_high', '52_week_low',
    'roa', 'cash_ratio', 'debt', 'revenue_yoy', 'capital_expenditure', 'mutual_fund_ownership',
})
HISTORY_METRICS = frozenset(metric for _, _, ids, _, _ in CLIENT_GROUPS for metric in ids if '.' in metric)


def registry():
    return [
        {'id': identity, 'name': label, 'metrics': list(metrics), 'source_fields': list(fields),
         'definition': definition, 'mandatory_for_display': True, 'eligibility': 'CONFIGURABLE'}
        for identity, label, metrics, fields, definition in CLIENT_GROUPS
    ]
