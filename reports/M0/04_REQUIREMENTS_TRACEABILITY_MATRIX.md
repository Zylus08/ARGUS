# Requirements traceability

Baseline IDs and their concrete acceptance tests are in 02; cross-cutting temporal, data, license and security gates are in 16. FR-01–FR-19 are 19 expansion groups; rows below distinguish baseline overlap from enhancements, and map proposed implementation and verification. None are implemented except explicitly scoped numerical reference prototypes.

| Source | Baseline overlap and proposed scope | Design / verification |
|---|---|---|
| FR-01 | B01 registry; snapshots, corporate mapping enhancement | 11–13; reconcile official universe, identity changes and missing mappings |
| FR-02 | B04/B05/B07 necessary warm-up; replay/corporate action extensions | 08, 12–13, 16; compare provider bars, session gaps and revisions |
| FR-03 | B02/B03 live; recovery and monitoring extensions | 10, 12, 15–16; authorized feed/load and outage tests |
| FR-04 | B04 candles | 08, 12, 16; session boundaries, provisional/final, late events and reconciliation |
| FR-05 | B05–B08 indicator states/crosses | 08, 17; independent sums, equality, warm-up, duplicate event tests |
| FR-06 | B09 volume; time-of-day strategy enhancement | 08, 17; RVOL denominator, unavailable and validated feed semantics |
| FR-07 | B10–B11 statements; quarterly/restatement/history expansions | 05–09; provider coverage and accounting basis test |
| FR-08 | B10–B11 ratios; additional metrics enhancement | 09, 16; independent calculations, zero/negative denominators |
| FR-09 | B10–B11 sector correctness; sector profiles enhancement | 08–09, 16; N/A versus unsupported, no general-corporate pass |
| FR-10 | B12 strict eligibility; weighted score enhancement | 08, 16; pass/fail/insufficient and missing-score tests |
| FR-11 | B10 five-year margin/earnings history; classifications enhancement | 08–09; dated trends and rule tests |
| FR-12 | B12 fusion; optional modes/expiry enhancement | 08, 10, 16; policy truth table and stale data |
| FR-13 | Optional multi-timeframe profiles | 08, default_strategy_profiles.json; no mandatory simultaneous crosses |
| FR-14 | B12 requires understandable results; extended explanation enhancement | 08, 11, 14; reconstruct all output from inputs |
| FR-15 | Proposed in-app/external alerts | 10–11, 15–16; restart deduplication and acknowledgement |
| FR-16 | B03/B12 opportunity display; remaining dashboard pages enhancement | 14, 16; filters, freshness, responsive/error views |
| FR-17 | Filtering needed for B03; advanced search/export enhancement | 14, 16; filter/pagination tests; license export gate |
| FR-18 | Proposed replay/backtesting | 08, 16; execution chronology, costs, as-of and survivorship disclosure |
| FR-19 | Operational health supports B03; detailed health dashboard enhancement | 10, 15–16; stale and recovery monitoring |
