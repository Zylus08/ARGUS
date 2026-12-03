# ARGUS engineering evidence


## 2026-12-03 evidence update

The current matrix is 80 PASS, 4 PARTIAL and 10 BLOCKED. The 500-instrument workload passed on clean source revision `7f65fa3f8131c8ef86c00865cd4abe7f60b31007` with 2,000 contexts and matching interrupted/uninterrupted hashes. Later API error-redaction changes passed 232 tests and three subtests, with one dependency deprecation warning. Automatic live opportunity synchronization is still being completed; this workload will be repeated if that change affects its tested path. See `final_candidate_verification.json` and `EVIDENCE_MANIFEST.json` for revision-specific scope. This paragraph supersedes the older counts and test totals below.

The same 94-gate matrix is now 68 PASS, 16 PARTIAL and 10 BLOCKED. The 500-instrument synthetic integrated workload completed 27 scenario checks and produced matching interrupted/uninterrupted persisted-state hashes across 2,000 contexts. Its interrupted worker is killed after publishing a committed checkpoint, and a fresh process resumes the database and completes the assertions. See `integrated_adversarial_results.json`.

A generation-specific cross-process ownership lock now makes authenticated-live projections stale immediately after owner death or before fallible gap persistence. Actual provider authorization, exchange semantics, entitlements and rights remain unverified. Historical candle availability is no earlier than retrieval. The Python suite passed 198 tests and 3 subtests with one deprecation warning; the original three M0 reference tests and frontend build and smoke tests also passed. The overview's calendar status and screening counts were verified in a browser against backend data.

This update supersedes older performance and capability descriptions below where they conflict; the product and authentic deployment are not yet release-ready.
**Engineering: INCOMPLETE. Offline product: PARTIALLY VERIFIED. Provider: PARTIALLY IMPLEMENTED. Authentic deployment: NOT READY.** No client acceptance or investment-use claim is supported.

A provisional synthetic demonstration now produces 100 fundamental PASS, 50 FAIL, 200 INSUFFICIENT and 150 UNSUPPORTED results across 500 issuers. At the explicit fixture replay time, HTTP returned 136 combined MATCH, 68 NO_MATCH and 464 INSUFFICIENT_DATA records. Present-time fixture results remain stale. This is not authentic market data or an approved strategy. See `closure_demo_http.json` and `FINANCIAL_FIXTURE_EVIDENCE.json`.

Supported RVOL and expiry settings rebuild technical projections when a matching persisted session calendar is available. A real HTTP change rebuilt 80 contexts in 3.49 seconds; on failure or unsupported profiles projections remain stale. Further strategy and recomputation requirements remain incomplete.

In a separate 500-instrument synthetic aggregation test, 16,000 aggregator pushes produced 7,000 bars across four timeframes and two sessions, independently checked against their underlying trade fixtures. A separate correction workload changed 12 contexts and produced 24 retractions; interrupted and uninterrupted runs matched across persisted projections and history. These do not replace the requested single fully integrated adversarial workload.

The official Upstox V3 schema snapshot and generated bindings were tested offline alongside a fake WebSocket transport. Canonical event normalization, operational recovery and authorized runtime testing remain incomplete. Entitlement, authentic market and financial coverage, usage rights and client-approved policy are unresolved.

The complete Python suite passed 127 tests and 3 subtests, with one dependency deprecation warning. Frontend build and smoke tests passed. Actual browser replay verification is captured in `synthetic_replay_opportunities.png`; the full browser acceptance matrix remains incomplete. The isolated wheel build passed.

The 94-gate matrix and open work are in `FINAL_ACCEPTANCE_GATES.json` and `CLOSURE_LEDGER.json`. The earlier report is preserved in Git history.
