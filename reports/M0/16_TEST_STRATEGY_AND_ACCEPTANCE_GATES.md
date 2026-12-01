# Test strategy and acceptance gates (proposed)

This is a planned verification matrix, not a report of executed tests. M0 prototype results and commands belong in 17–18; no synthetic test proves live entitlements, delay, licensing or production readiness. Requirements, assumptions and readiness gates are recorded in 02–04 and 22.

## Test levels and reference oracles

- Unit tests use hand-calculated fixtures and an independently implemented batch reference for rolling averages, crossovers, candle aggregation, volume and ratios. Domain calculations accept no provider dependencies. Include boundary/equality cases, nulls and invalid denominators.
- Property tests verify invariants and equivalence of incremental versus batch calculations across seeded random sequences, chunking, checkpoint/restart and correction replay; seed and failure cases are retained.
- Provider adapter contract tests use sanitized fixtures for timestamp, volume, field, basis, pagination and failure semantics. Authorized integration tests verify actual scope and entitlement separately, within provider limits.
- End-to-end tests exercise ingestion through persistence, API, UI and alert acknowledgement; do not place trades. Local UI tests use synthetic data and explicit clock.
- Temporal simulation advances a deterministic clock and forbids observations whose demonstrable availability is later than evaluation time, including constituent membership and financial restatements. If availability is unknown, mark evaluation restricted rather than inventing a timestamp.

## Matrix

| Area | Required cases / oracle | Proposed acceptance |
|---|---|---|
| SMA and crossings | 5/20/50/200 full warmup, flat prices, prior equals current transitions, bullish/bearish, unchanged established trend, restart and duplicate candles. Compare independent batch arithmetic and exact defined equality. | Exact crossing event identity and direction; numerical tolerance documented; no event before both prior/current windows valid; no duplicate on replay. |
| Candles and volume | Market open/close, exchange holidays/special sessions and breaks, 60-minute partial final interval, empty interval, late/out-of-order event, duplicate, session cumulative-volume reset, zero/missing volumes, zero mean and 20 prior bars. | Reference OHLCV and finality match configured calendar/source semantics; gaps and unverifiable volume stay explicit; no confirmed event from provisional bar. |
| Fundamentals | ROE/ROCE, margins, growth endpoints and denominator signs, six observations for five-year CAGR, cash flows, EPS, P/E and PEG, restatements, currencies, standalone/consolidated and annual/TTM. | Match 08–09 formulas and unit fixtures; missing, invalid and not-applicable are distinct; no future publication, invalid CAGR or attractive negative P/E/PEG. |
| Screening/fusion | Exact threshold boundaries, equal/missing inputs, applicable coverage and weighted score, sector exceptions, technical-only profile, cross-timeframe freshness and signal expiry. | Strict mandatory unknown cannot pass; no missing-data inflation; no accidental all-four-crossing requirement; explanation matches recorded evidence/config. |
| Replay and execution | Point-in-time dated facts, membership, actions, costs/slippage, delayed execution, session limits and benchmark; repeat run. | No use before availability or before subsequent executable observation; reproducible manifest/log; unsupported PIT or membership visibly limits claims. |
| Provider lifecycle | Expired credentials, 429/retry-after, pagination, disconnect, subscription restore, heartbeat, malformed payloads, duplicates and gap backfill. | No secret output; bounded retries and queues, visible stale/gaps, capability/entitlement checked; clear gap only after verified reconciliation. |
| Storage/recovery | Idempotent writes, correction revision/retraction, concurrency, forced process kill, WAL restart, migration, disk full, online backup/restore. | No silent loss or falsely advanced checkpoint; recoverable state and explicit unresolved gaps; restored integrity and reproducible sample. |
| API and frontend | Invalid inputs, pagination, filters, watchlists, config, reconnect/resync, empty, missing, stale, unsupported, errors and keyboard. | Screens show correct evidence/status, accessible controls and timezone; versions guarded, no secrets; licensed export only. |
| Security | Dependency/secret review, malformed input, query injection, Host/Origin/CSRF and default bind tests. | No committed secret; local-only default and rejected unauthorized cross-origin mutation; documented unresolved vulnerabilities. |
| Synthetic scalability | 500 instruments × four contexts × four SMA windows, defined event/burst rates, cold/warm start, 60 s outage, replay load and UI readers. | Record CPU, peak memory, throughput, queue depth and p50/p95/p99 processing latency and errors against 10 targets; label synthetic. |
| Authorized live validation | Account access, 500 mappings/subscriptions, rate limits, actual history and fundamentals/rights, provider/source event timing, reconnect and exchange session. | Record account entitlements and date, observed coverage, gaps and measured delay without storing secrets; obtain data/license and client sign-off before production. |

## Gates and evidence

Each milestone in 20 has test and human acceptance gates. No gate passes based on a design document alone when it requires execution. Record command, timestamp, environment, dependency version, fixture provenance, result, logs and limitations; persist benchmark configuration and raw summary. Repeat failed tests only after correction, preserve failure evidence. Mark PASS only with direct evidence; PARTIAL for incomplete coverage; BLOCKED when access or client decision is missing; FAIL for a tested unmet criterion; NOT APPLICABLE only with rationale. Reports 17–18 state executed tests and measured results; 22 consolidates G01–G20.

## Release prerequisites

Before M8, resolve or explicitly accept all critical data entitlement, licensing, completeness, temporal leakage, security and reliability findings; complete full-universe authorized market-session validation, verified backup restore, dependency and secret review, client acceptance and operational handover. If point-in-time inputs are unavailable, disable corresponding leakage-free claims and retain separate technical-only replay. Set concrete acceptance thresholds with the client; proposed engineering targets are in 10.
