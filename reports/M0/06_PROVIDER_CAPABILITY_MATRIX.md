# Provider capability matrix

Evidence date 2026-12-02. Status key: **VERIFIED** means both current official documentation and successful authorized runtime evidence; **DOCUMENTED** means official documentation inspected but no runtime test; **PARTIAL** means documented with material limitations; **UNSUPPORTED** means confirmed unavailable; **UNKNOWN** means insufficient evidence. No capability in this report is VERIFIED. Provider-wide absence cannot be inferred from lack of documentation.

| Requirement | Upstox | Zerodha Kite Connect | Official NSE Indices / other | Evidence / qualification |
|---|---|---|---|---|
| Current universe | UNKNOWN | UNKNOWN | DOCUMENTED | [Constituent download](https://www.niftyindices.com/indices/equity/broad-based-indices/NIFTY-500); no full mapping test |
| Historical universe and point-in-time membership | UNKNOWN | UNKNOWN | UNKNOWN | Archive/licence and completeness unestablished |
| NSE/BSE identifiers, ISIN mapping | DOCUMENTED | PARTIAL | DOCUMENTED | [Upstox master](https://upstox.com/developer/api-documentation/instruments/), [Kite master](https://kite.trade/docs/connect/v3/market-quotes/); matching accuracy untested |
| Auth/token | DOCUMENTED | DOCUMENTED | N/A | [Upstox OAuth](https://upstox.com/developer/api-documentation/authentication/), [Kite auth](https://kite.trade/docs/connect/v3/user/) |
| Live market feed for ~500 | DOCUMENTED | DOCUMENTED | UNKNOWN | Published caps ≥500; real delivery, rights and performance untested. See [Upstox V3](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/), [Kite WebSocket](https://kite.trade/docs/connect/v3/websocket/) |
| Volume semantics and complete trades | PARTIAL | PARTIAL | UNKNOWN | Upstox `vtt` is volume traded today; `ltq` last trade quantity. Do not sum quote updates. Candle reconciliation untested |
| Provider/network latency SLA | UNKNOWN | UNKNOWN | UNKNOWN | No contractual measurement found |
| 1m/5m/15m/60m/daily candles | DOCUMENTED | DOCUMENTED | UNKNOWN | [Upstox historical V3](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/), [Kite historical](https://kite.trade/docs/connect/v3/historical/); actual individual history and session alignment untested |
| Retention / request range | PARTIAL | UNKNOWN | UNKNOWN | Upstox dates and windows documented in report 05; Kite precise coverage/window not established |
| API throttles | DOCUMENTED | DOCUMENTED | UNKNOWN | [Upstox](https://upstox.com/developer/api-documentation/rate-limiting/), [Kite](https://kite.trade/docs/connect/v3/exceptions/) |
| Historical income/balance/cash flow | DOCUMENTED | UNKNOWN | UNKNOWN | Upstox endpoint references in report 05; completeness, all sectors and 5/6-year depth untested |
| Annual and quarterly statements | PARTIAL | UNKNOWN | UNKNOWN | Upstox income endpoint documents both; full balance statement is annual, cash flow does not document a period selector |
| Revenue history | DOCUMENTED | UNKNOWN | UNKNOWN | Upstox income endpoint; coverage unknown |
| EPS history | UNKNOWN | UNKNOWN | UNKNOWN | Do not infer EPS from revenue or profit |
| Current ROE/ROCE/P/E | DOCUMENTED | UNKNOWN | UNKNOWN | [Upstox key ratios](https://upstox.com/developer/api-documentation/get-key-ratios/); definitions and historical availability require verification |
| Five-year ratios, PEG and capex needed for FCF | UNKNOWN | UNKNOWN | UNKNOWN | Independently derive only from adequate compatible source fields |
| Promoter/FII/DII holdings | DOCUMENTED | UNKNOWN | UNKNOWN | [Holdings endpoint](https://upstox.com/developer/api-documentation/get-share-holdings/) category mapping and depth untested |
| Pledging and sector-specific ratios | UNKNOWN | UNKNOWN | UNKNOWN | Explicitly unavailable to screening until evidenced |
| Corporate actions | DOCUMENTED | UNKNOWN | UNKNOWN | [Upstox corporate actions](https://upstox.com/developer/api-documentation/get-corporate-actions/); coverage and adjustment policy untested |
| Actual publication timestamps and as-reported restatements | UNKNOWN | UNKNOWN | UNKNOWN | A reporting period is not an availability timestamp |
| Private local market use | DOCUMENTED | UNKNOWN | UNKNOWN | [Upstox policy](https://upstox.com/developer/api-documentation/api-usage-policy/); confirm exact client scenario |
| Market data displayed to other platform users | UNSUPPORTED | UNKNOWN | UNKNOWN | Upstox policy explicitly prohibits. Licensing of derived signals/export also requires written confirmation |
| Export and commercial redistribution | UNKNOWN | UNKNOWN | UNKNOWN | Upstox forbids market-data redistribution; private CSV scope and financial-data rights not separately established |

N/A means the column is not a provider option for that specific row. A successful authenticated experiment is still required to upgrade documentation to VERIFIED, and a sample must not be represented as complete NIFTY 500 coverage.
