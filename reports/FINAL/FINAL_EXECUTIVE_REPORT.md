# ARGUS final engineering evidence

**Verdict: INCOMPLETE.** The local synthetic application runs, but the requested end-to-end product and authentic deployment are not complete. No production release or investment-use claim is supported. See FINAL_ACCEPTANCE_GATES.json for the requirement-by-requirement assessment.

The integrated synthetic dataset contains 500 reconciled instruments, 402,000 candles, 2,000 technical contexts and 500 financial snapshots. HTTP checks returned 668 combined records, with a sampled result of INSUFFICIENT_DATA because approval-dependent policies and lifecycle expiry are unset. The synthetic backtest produced one signal and no completed trades. This does not establish profitable or realistic execution.

Two 20,000-update runs over 500 instruments produced the same canonical state/event hash after an interruption at update 10,005. The uninterrupted run measured 483.15 updates/s, p95 3.057 ms and p99 5.828 ms including SQLite writes, with a 309,796,864-byte database. The workload excludes live transport, market-event aggregation, corrections and retractions; RSS was unavailable. Corrections were separately exercised at smaller scale.

Fundamental calculations and five-year trends preserve missing and unsupported states. In a 500-issuer synthetic audit, 350 screens were INSUFFICIENT and 150 UNSUPPORTED with policies unset. Financial-sector rules and authentic field coverage remain incomplete.

The browser-based static UI, local HTTP server, watchlist, alert acknowledgement, screens and synthetic backtest were exercised. The frontend is buildless JavaScript, not a React/Vite implementation; strategy/ranking and notification workflows remain incomplete. Existing setting changes do not automatically recompute persisted technical projections.

The suite passed 110 tests plus 3 subtests; frontend build and smoke checks passed; local HTTP smoke passed. A Windows/Python 3.12 pinned dependency audit found no known vulnerabilities at its run time. These checks are not a comprehensive security or deployment audit.

External blockers and exact activation prerequisites are in EXTERNAL_BLOCKERS.md and CLIENT_ACTIVATION_CHECKLIST.md. Raw measurements, test accounting, screenshots and a gate-level matrix are adjacent to this report.
