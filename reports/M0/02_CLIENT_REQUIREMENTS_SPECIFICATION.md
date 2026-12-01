# Client requirements specification

The authoritative original request distinguishes **mandatory baseline** from proposed expansions. We count 12 atomic mandatory capability groups below for traceability; the counts are our grouping, not contractual line items. All require acceptance by the client, with data licensing and access prerequisites. Detailed formula and test criteria are in 08, 09 and 16.

| ID | Baseline capability / user story | Acceptance criterion |
|---|---|---|
| B01 | As an analyst, cover the NIFTY 500 universe. | Current official constituents reconciled to stable identifiers, mapped/unmapped counts shown; all eligible instruments addressed, mapping issues explicit. |
| B02 | Connect to an Indian market data source such as Upstox or Zerodha. | Authorized, licensed connection, correct identity and entitlement demonstrated; outages visible. |
| B03 | Continuously screen without inspecting individual charts. | During entitled sessions, all mapped instruments processed with freshness and gap status and opportunities filterable in a table. |
| B04 | Analyze 5m, 15m, 1h and daily. | All four session-aware finalized candle streams computed/reconciled and time-labelled. |
| B05 | See short-term SMA 5 and SMA 20 and trends. | Both values match independent reference and bullish/bearish/equal/insufficient states are visible per timeframe. |
| B06 | Identify bullish and bearish 5/20 crosses. | Equality-inclusive formulas in 08 produce one stable event per fresh cross, no repeats on persistent state. |
| B07 | See longer-term SMA 50 and SMA 200 and trends. | Both match independent reference; warm-up and unavailable states visible per timeframe. |
| B08 | Identify bullish and bearish 50/200 crosses. | Same event rules and direction separation, including 201-close first crossover warm-up. |
| B09 | Confirm signals with volume. | Documented configurable confirmation shown with inputs and unavailable distinct from unconfirmed; validate provider volume semantics. |
| B10 | Screen profitability and growth. | ROE, ROCE, five-year operating/net margins, revenue consistency and CAGR, EPS growth and earnings consistency available with periods and missingness; client-approved rules applied. |
| B11 | Screen strength, cash flow, valuation and ownership. | Operating/free cash flow, debt/equity, interest coverage, P/E, PEG, promoter and institutional ownership sourced or computed with basis and unavailable status; approved thresholds applied. |
| B12 | Combine eligibility and timing in a live opportunity view. | Explicit configurable fundamental eligibility and technical/volume conditions produce explainable, timestamped opportunities without implying predictions. |

Nonfunctional criteria: no fabrication, look-ahead, undisclosed stale or missing data, secrets in source/logs, order placement or guaranteed outcomes; deterministic calculations, provenance and reproducibility; Windows 11 commodity CPU, 16 GB target, no mandatory GPU; measurable performance targets proposed in 18, not verified. User and dataset acceptance thresholds and publication-time availability must be agreed. See 03 for exclusions and 21 for decisions.

The 19 expanded functional requirement groups (FR-01–FR-19) are proposed additional scope unless they are needed to meet B01–B12. Their overlap and acceptance evidence are mapped in 04. All M0 requirements in the source, including 20 gates, are tracked in acceptance_gates.json; M0 is documentation and feasibility, not implementation.
