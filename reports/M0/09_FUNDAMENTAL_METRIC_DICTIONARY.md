# 09 — Fundamental metric dictionary (provisional)

**Status:** Proposed definitions for engineering discussion, not a claim of provider availability. The unrounded value is used for comparisons; percentage = 100 × ratio, ratios are dimensionless x, and cash figures retain source currency and scale after normalization. Unless specifically named as direct, independently compute from source fields; direct reported ratios are supplementary, labelled and reconciled, never silently substituted. Each source observation needs provider/source ID, filing/document reference, fiscal start/end, first availability instant, retrieved time, revision/restatement, entity scope, currency/scale, unit and quality status. Annual means fiscal-year duration, TTM means four consistent quarters or a sourced explicit TTM, never a simple annual substitution. Average balance uses both opening and closing points; if opening unavailable the metric is unavailable. Fiscal-date mismatches, unit mismatches, invalid dates or incomplete source fields yield unavailable/invalid, not zero. Missing publication time blocks point-in-time replay. No threshold for a 'reasonable' valuation is presumed. Financial-sector screens remain unsupported until vetted data and profiles exist.

## Roe (`roe`)

- Numerator / operation: Net income attributable to common shareholders.
- Denominator / operation: Average opening and closing common equity.
- Unit and reporting period: percent; annual or TTM numerator; matching opening/closing balance dates.
- Required inputs: net income, common equity at both dates.
- Validity, missing and denominator policy: positive average equity; negative or zero => unavailable; average requires both dates; any missing required input yields unavailable.
- Sector exception: financial entities: potentially meaningful only with approved sector policy.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Roce (`roce`)

- Numerator / operation: EBIT (before interest and tax).
- Denominator / operation: Average opening and closing capital employed = total assets minus current liabilities.
- Unit and reporting period: percent; annual EBIT; matching opening/closing balance dates.
- Required inputs: EBIT, total assets and current liabilities at both dates.
- Validity, missing and denominator policy: positive average capital employed; otherwise unavailable; any missing required input yields unavailable.
- Sector exception: banks/NBFC/insurers: unsupported absent vetted sector definition.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Operating Profit Margin (`operating_profit_margin`)

- Numerator / operation: Operating profit from consistent continuing operations.
- Denominator / operation: Revenue from operations.
- Unit and reporting period: percent; each fiscal year.
- Required inputs: operating profit, revenue.
- Validity, missing and denominator policy: revenue must be positive; negative profit is valid; any missing required input yields unavailable.
- Sector exception: financial entities: sector-specific income definition needed; unsupported until approved.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Net Profit Margin (`net_profit_margin`)

- Numerator / operation: Net profit after tax on consistent attributable basis.
- Denominator / operation: Revenue from operations.
- Unit and reporting period: percent; each fiscal year.
- Required inputs: net profit, revenue.
- Validity, missing and denominator policy: revenue positive; negative profit valid; any missing required input yields unavailable.
- Sector exception: financial entities: denominator may not be comparable; sector policy required.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Revenue Cagr (`revenue_cagr`)

- Numerator / operation: Ending revenue / beginning revenue.
- Denominator / operation: Exponent 1 / elapsed years, minus 1.
- Unit and reporting period: percent per year; five fiscal years from t-5 to t; six annual observations.
- Required inputs: beginning and ending annual revenue, fiscal dates.
- Validity, missing and denominator policy: both endpoints > 0; matching basis; exactly 5 years or disclose actual interval; any missing required input yields unavailable.
- Sector exception: sector-appropriate revenue definition required.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Eps Cagr (`eps_cagr`)

- Numerator / operation: Ending diluted EPS / beginning diluted EPS.
- Denominator / operation: Exponent 1 / elapsed years, minus 1.
- Unit and reporting period: percent per year; five fiscal years from t-5 to t.
- Required inputs: adjusted diluted EPS at endpoints, fiscal dates, share actions.
- Validity, missing and denominator policy: both endpoints > 0; same EPS basis and splits adjusted consistently; any missing required input yields unavailable.
- Sector exception: sector-appropriate EPS definition; restatements point-in-time.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Revenue Yoy (`revenue_yoy`)

- Numerator / operation: Current revenue minus prior comparable revenue.
- Denominator / operation: Prior comparable revenue.
- Unit and reporting period: percent; annual year vs preceding fiscal year.
- Required inputs: current and prior revenue.
- Validity, missing and denominator policy: prior > 0; same scope and duration; any missing required input yields unavailable.
- Sector exception: sector-appropriate revenue definition required.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Earnings Yoy (`earnings_yoy`)

- Numerator / operation: Current net earnings minus prior comparable earnings.
- Denominator / operation: Prior comparable earnings.
- Unit and reporting period: percent; annual year vs preceding fiscal year.
- Required inputs: current and prior net profit.
- Validity, missing and denominator policy: prior > 0; current loss may produce negative growth; prior <= 0 => unavailable; any missing required input yields unavailable.
- Sector exception: common attributable earnings, consistent entity scope.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Debt To Equity (`debt_to_equity`)

- Numerator / operation: Interest-bearing short- and long-term borrowings including current maturities.
- Denominator / operation: Total equity (matching consolidated entity basis).
- Unit and reporting period: ratio x; fiscal period end.
- Required inputs: borrowings, current maturities, total equity.
- Validity, missing and denominator policy: equity > 0; avoid double counting; net debt is not assumed; any missing required input yields unavailable.
- Sector exception: banks/NBFC/insurers unsupported under general debt policy.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Interest Coverage (`interest_coverage`)

- Numerator / operation: EBIT.
- Denominator / operation: Finance cost representing interest expense.
- Unit and reporting period: ratio x; annual or TTM matching periods.
- Required inputs: EBIT, interest expense.
- Validity, missing and denominator policy: interest expense > 0; zero expense => unavailable rather than infinity; negative EBIT valid; any missing required input yields unavailable.
- Sector exception: financial entities unsupported absent vetted definition.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Operating Cash Flow (`operating_cash_flow`)

- Numerator / operation: Net cash from operating activities.
- Denominator / operation: None.
- Unit and reporting period: currency; annual or TTM.
- Required inputs: cash-flow statement operating cash flow.
- Validity, missing and denominator policy: must be reported with units; negative valid; missing unavailable; any missing required input yields unavailable.
- Sector exception: financial entity cash flows are not necessarily comparable; sector policy required.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Free Cash Flow (`free_cash_flow`)

- Numerator / operation: Operating cash flow minus cash capital expenditure.
- Denominator / operation: None.
- Unit and reporting period: currency; annual or TTM matching periods.
- Required inputs: operating cash flow, cash purchases of property plant equipment and other approved capex.
- Validity, missing and denominator policy: normalize capex as positive outflow; negative FCF valid; missing capex unavailable; any missing required input yields unavailable.
- Sector exception: banks/NBFC/insurers unsupported under general FCF policy.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Pe (`pe`)

- Numerator / operation: Price per share.
- Denominator / operation: Positive diluted trailing twelve-month EPS.
- Unit and reporting period: ratio x; price timestamp / latest available TTM EPS.
- Required inputs: timestamped price, diluted TTM EPS, matching share basis.
- Validity, missing and denominator policy: price >= 0 and EPS > 0; zero/negative EPS unavailable, not cheap; any missing required input yields unavailable.
- Sector exception: sector-specific valuation and thresholds required.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Peg (`peg`)

- Numerator / operation: P/E.
- Denominator / operation: Approved positive expected annual EPS growth expressed in percentage points.
- Unit and reporting period: ratio x; timestamped P/E and explicitly dated forecast horizon.
- Required inputs: positive P/E, sourced growth estimate and forecast horizon.
- Validity, missing and denominator policy: P/E and growth > 0; no historical growth substitution without explicit policy; missing forecast unavailable; any missing required input yields unavailable.
- Sector exception: sector and growth model may make PEG unsuitable; no default reasonable cutoff.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Promoter Holding (`promoter_holding`)

- Numerator / operation: Promoter and promoter-group shares held.
- Denominator / operation: Total outstanding shares in same filing.
- Unit and reporting period: percent; latest published shareholding quarter.
- Required inputs: promoter shares or reported percentage, denominator, availability date.
- Validity, missing and denominator policy: denominator > 0; 0–100%; no silent carry-forward beyond freshness policy; any missing required input yields unavailable.
- Sector exception: ownership labels follow issuer filing; different entity classes not interchangeable.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Fii Holding (`fii_holding`)

- Numerator / operation: Foreign institutional/portfolio investor shares in source-defined category.
- Denominator / operation: Total outstanding shares in same filing.
- Unit and reporting period: percent; latest published shareholding quarter.
- Required inputs: institutional category shares or percentage, source category definition.
- Validity, missing and denominator policy: denominator > 0; 0–100%; disclose exact source classification; any missing required input yields unavailable.
- Sector exception: FII/FPI definitions must match source; do not assume they are interchangeable.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Dii Holding (`dii_holding`)

- Numerator / operation: Domestic institutional investor shares in source-defined category.
- Denominator / operation: Total outstanding shares in same filing.
- Unit and reporting period: percent; latest published shareholding quarter.
- Required inputs: institutional category shares or percentage, source category definition.
- Validity, missing and denominator policy: denominator > 0; 0–100%; disclose exact source classification; any missing required input yields unavailable.
- Sector exception: aggregate only disjoint source categories.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Promoter Pledging (`promoter_pledging`)

- Numerator / operation: Promoter shares pledged or otherwise encumbered, as explicitly defined by source.
- Denominator / operation: Total promoter shares held.
- Unit and reporting period: percent; latest published shareholding quarter.
- Required inputs: pledged/encumbered shares, promoter shares, source definition.
- Validity, missing and denominator policy: promoter shares > 0; 0–100%; distinguish % of promoter holding from % of total shares; any missing required input yields unavailable.
- Sector exception: do not conflate pledging with broader encumbrance; label source.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.

## Ocf To Net Profit (`ocf_to_net_profit`)

- Numerator / operation: Net cash from operating activities.
- Denominator / operation: Net profit after tax on consistent entity basis.
- Unit and reporting period: ratio x; annual or TTM matching periods.
- Required inputs: operating cash flow, net profit.
- Validity, missing and denominator policy: net profit > 0; negative OCF valid; net profit <= 0 => unavailable; any missing required input yields unavailable.
- Sector exception: financial entities require approved policy; currency and scope must match.
- Origin: calculated from source fields unless the source explicitly reports the same defined value; retain source and reconciliation evidence.
