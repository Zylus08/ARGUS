# PROJECT ARGUS
## PERMANENT AUTONOMOUS RELEASE CLOSURE DIRECTIVE

### Repository: E:\ARGUS

### Mission

Complete the existing ARGUS application by systematically resolving its outstanding engineering acceptance gates.

This is a continuation of the original autonomous end-to-end execution directive.

Do not repeat reconnaissance.

Do not redesign the architecture.

Do not generate another implementation roadmap instead of executing it.

Do not stop at intermediate milestones.

Do not expand the agreed product scope.

Do not prioritize increasing test counts over closing actual requirements.

The product already exists. Finish it.

---

## 1. Persist This Directive

Save this directive as:

`AUTONOMOUS_CLOSURE.md`

If the repository already has an appropriate persistent agent instruction file, such as `AGENTS.md`, integrate a concise reference to this directive without overwriting existing legitimate instructions.

Maintain a persistent execution state in:

`reports/FINAL/EXECUTION_STATE.json`

This state must contain:

- Current Git SHA.
- Current acceptance gate counts.
- Outstanding engineering gates.
- External blockers.
- Current work package.
- Completed tasks.
- Actual test evidence.
- Next executable task.

Update it after every meaningful closure step.

Future continuation sessions must resume from this state instead of requesting another detailed milestone prompt.

---

## 2. Authoritative Baseline

Reported branch:

`main`

Reported HEAD:

`0e87405ecba4b5eef15d19b873976bc3bdbabe6e`

Reported working tree:

Clean.

Reported remote relationship:

Three commits ahead of origin/main.

Verify actual repository state.

Acceptance baseline when this directive was written. See the [current gate matrix](reports/FINAL/FINAL_ACCEPTANCE_GATES.json) and [execution state](reports/FINAL/EXECUTION_STATE.json) for later verification.

- PASS: 48.
- PARTIAL: 36.
- BLOCKED: 10.
- FAIL: 0.

Total: 94 gates.

Initial engineering verdict:

INCOMPLETE.

Initial offline product verdict:

PARTIALLY VERIFIED.

Initial provider verdict:

PARTIALLY IMPLEMENTED.

Initial authentic deployment verdict:

NOT READY.

Existing evidence:

- 127 Python tests passed.
- 3 subtests passed.
- Frontend build passed.
- Frontend smoke tests passed.
- Actual local HTTP verification passed in previous executions.
- Actual browser replay verification passed.
- Isolated wheel build passed.
- One dependency deprecation warning.

Synthetic fundamental results:

- 500 issuers.
- 100 PASS.
- 50 FAIL.
- 200 INSUFFICIENT.
- 150 UNSUPPORTED.

Synthetic combined results:

- 136 MATCH.
- 68 NO_MATCH.
- 464 INSUFFICIENT_DATA.

These results were evaluated at an explicitly labelled fixture replay time.

Present-time fixture results remain stale.

Settings evidence:

- Supported RVOL and expiry changes rebuild affected projections.
- A real HTTP RVOL update rebuilt 80 contexts in 3.49 seconds.
- Unsupported reconstruction remains explicitly stale.
- Configuration history is preserved.

Aggregation evidence:

- 500 synthetic instruments.
- 16,000 aggregator pushes.
- 7,000 bars.
- Four timeframes.
- Two synthetic sessions.
- Independent OHLCV verification.

Correction evidence:

- 12 contexts revised.
- 24 retractions.
- Interrupted and uninterrupted persisted-state hashes matched.

Provider evidence:

- Official Upstox V3 protobuf schema snapshot exists.
- Generated Python bindings exist.
- Authorized URL handling exists.
- Bounded WebSocket transport boundary exists.
- Protobuf decoding tested offline.
- Fake WebSocket lifecycle tested offline.
- Canonical event normalization remains incomplete.
- Operational gap recovery remains incomplete.
- Authentic live verification remains blocked.

Do not discard this evidence.

Do not repeat completed work without a demonstrated regression or changed dependency.

---

## 3. Primary Source of Truth

Read:

`reports/FINAL/FINAL_ACCEPTANCE_GATES.json`

`reports/FINAL/CLOSURE_LEDGER.json`

`reports/FINAL/FINAL_EXECUTIVE_REPORT.md`

`reports/FINAL/EXTERNAL_BLOCKERS.md`

`reports/FINAL/CLIENT_ACTIVATION_CHECKLIST.md`

`README.md`

`USER_MANUAL.md`

Inspect actual source code and tests.

Do not rely exclusively on report descriptions.

The existing 94-gate matrix is the authoritative remaining execution backlog.

The [December 3 client requirements addendum](reports/FINAL/CLIENT_REQUIREMENTS_2026_12_03.json) defines the required financial and market-risk parameters and supplementary metrics. Track it in the [client acceptance record](reports/FINAL/CLIENT_REQUIREMENTS_ACCEPTANCE.json) alongside the original 94 gates. Use the [fundamental metric dictionary](reports/FINAL/FUNDAMENTAL_METRIC_DICTIONARY.json) for calculation and provenance requirements and the [provider coverage record](reports/FINAL/FUNDAMENTAL_PROVIDER_COVERAGE.json) for source availability and verification.

Do not replace it with a smaller gate matrix.

Do not change gate definitions merely to increase the completion percentage.

---

## 4. Mandatory Gate-by-Gate Execution Algorithm

For every PARTIAL or FAIL gate:

1. Read the exact gate requirement.
2. Inspect the existing implementation.
3. Identify the precise missing behavior.
4. Determine dependencies.
5. Identify affected source files.
6. Define an executable acceptance test.
7. Implement the missing functionality.
8. Execute the acceptance test.
9. Repair any failure.
10. Execute affected regression tests.
11. Record evidence.
12. Mark PASS only when the requirement is actually satisfied.
13. Continue immediately to the next actionable gate.

For every BLOCKED gate:

1. Identify the exact external dependency.
2. Determine whether independent engineering work remains.
3. Complete all independent engineering work.
4. Preserve the genuine external blocker.
5. Record the required operator or client action.

Never mark a gate PASS solely because supporting code exists.

Never mark an engineering omission BLOCKED merely because implementing it is inconvenient.

Never count an external authorization failure as proof that deterministic software is defective.

Do not stop after closing one gate.

Do not stop after closing one subsystem.

Do not stop after increasing the number of passing tests.

Continue until no locally achievable mandatory engineering obligations remain.

---

## 5. Work Package A — Complete the Upstox Canonical Live Pipeline

Highest-priority provider engineering task.

Reuse the existing official schema and generated bindings.

Complete the actual pipeline:

Authorized Upstox WebSocket

→ Official protobuf decoder

→ Provider-specific normalized event

→ Canonical market event

→ Session-aware aggregation

→ Candle validation

→ Continuity enforcement

→ Technical scanner

→ Combined opportunity reevaluation

→ Persistent state

→ API and frontend updates.

Implement and test:

- Instrument key extraction.
- Instrument mapping.
- Exchange event timestamps.
- Receive timestamps.
- Price normalization.
- Explicit numeric units.
- Provider provenance.
- Documented feed variants.
- Supported OHLC fields.
- Supported cumulative-volume fields.
- Duplicate delivery.
- Out-of-order delivery.
- Unrecognized messages.
- Malformed payloads.
- Unsupported field combinations.
- Missing prices.
- Missing volume.
- Stale observations.

Do not invent field semantics.

Verify field mappings against official documentation and actual protobuf definitions.

Use generated protobuf messages in tests rather than replacing the entire decoder with arbitrary dictionaries.

Distinguish sampled-price observations from trade-complete observations.

Never claim that sampled quote updates reconstruct exact exchange OHLCV.

Where authoritative completed bars are required for confirmed signals, implement legitimate historical reconciliation and finalization procedures.

Do not allow unverified sampled-price candles to produce falsely confirmed opportunities.

---

## 6. Work Package B — Operational Gap Recovery

Complete the actual recovery orchestration.

A disconnect or missing eligible interval must trigger:

1. Feed health transition.
2. Affected context invalidation.
3. Stale projection marking.
4. Suppression of fresh confirmed opportunities.
5. Identification of the missing historical interval.
6. Legitimate historical recovery request where authorized.
7. Canonical validation of recovered observations.
8. Revision-aware persistence.
9. Technical state reconstruction.
10. Opportunity reevaluation.
11. Recovery health transition.

If recovery cannot complete, remain explicitly stale or unavailable.

Do not continue presenting old opportunities as current.

Implement bounded retries and controlled concurrency.

Verify through an integrated offline transport fixture:

- Normal connection.
- Valid initial events.
- Disconnect.
- Missing intervals.
- Reconnect.
- Resubscription.
- Historical recovery.
- State reconstruction.
- Subsequent streaming.
- Correct final state.

Add an independent reference scenario with uninterrupted input.

Compare final domain outputs.

Do not claim authentic live validation.

---

## 7. Work Package C — Complete Strategy and Configuration Behaviour

Complete remaining strategy-related gates.

Support:

- Technical-only screening.
- Fundamental-only screening.
- Combined screening.
- Intraday profile.
- Swing profile.
- Positional profile.
- Configurable entry timeframe.
- Configurable confirmation timeframe.
- Configurable long-term trend requirement.
- Configurable crossover requirement.
- Configurable volume confirmation.
- Configurable fundamental requirement.
- Configurable freshness.
- Configurable expiry.

Implement temporal alignment using completed observations available at decision time.

Do not require all four timeframes to agree unless configured.

Do not require simultaneous fresh crossovers in both SMA pairs.

Ensure every supported configuration change:

- Validates input.
- Creates a version.
- Identifies affected projections.
- Marks obsolete projections stale.
- Recomputes when supported.
- Preserves historical configuration versions.
- Reevaluates dependent combined opportunities.
- Refreshes API and UI state.

Where recomputation fails, expose an actionable recovery state.

Do not silently display results computed under obsolete policies.

Test supported strategy changes through actual HTTP requests.

Do not claim client approval of provisional settings.

---

## 8. Work Package D — Complete Fundamental Screening Obligations

Review remaining fundamental acceptance gates.

Complete all mandatory client-requested metric functionality:

- ROE.
- ROCE.
- Operating profit margin.
- Net profit margin.
- Revenue CAGR.
- EPS growth.
- Operating cash flow.
- Debt-to-equity.
- Interest coverage.
- Free cash flow.
- P/E.
- PEG.
- Promoter holding.
- Institutional ownership.

Preserve:

- Missing observations.
- Invalid denominators.
- Insufficient history.
- Unsupported sectors.
- Reporting basis.
- Monetary units.
- Fiscal periods.
- Publication and availability timestamps.
- Restatements.
- Provenance.

Do not fabricate sector-specific metrics.

For banks, NBFCs and insurers:

- Implement supported configurable sector profiles only where defensible definitions and required data exist.
- Explicitly document unavailable fields and unsupported policies.
- Prevent unsupported profiles from silently passing.

Complete transparent weighted ranking where required by the existing acceptance contract.

A score must expose its policy and coverage.

Missing criteria must not inflate the score.

An unavailable score is acceptable when required policies or inputs are genuinely absent.

The implementation must nevertheless be verified using independently specified complete synthetic fixtures.

Verify positive, negative, insufficient, invalid and unsupported results.

Do not tune synthetic data to produce a desired pass percentage.

---

## 9. Work Package E — Complete Frontend Workflows

Inspect the existing working static JavaScript frontend.

Do not migrate frameworks without a demonstrated requirement.

Complete every outstanding frontend gate.

Required user workflows:

1. Open the application.
2. Identify current data mode.
3. Enable and disable synthetic replay.
4. Inspect market overview.
5. Filter technical results by timeframe.
6. Filter bullish and bearish crossovers.
7. Filter volume confirmation.
8. Inspect fundamental metrics.
9. Inspect five-year financial trends.
10. Modify fundamental thresholds.
11. Inspect fundamental ranking and coverage.
12. Configure strategy profiles.
13. Modify RVOL settings.
14. Observe recomputation or explicit stale state.
15. Inspect combined opportunities.
16. Inspect complete signal explanations.
17. Inspect company intelligence.
18. Create a watchlist.
19. Rename a watchlist.
20. Add and remove instruments.
21. Delete a watchlist.
22. Inspect signal history.
23. Inspect correction and retraction history.
24. Inspect alerts.
25. Acknowledge alerts.
26. Execute historical replay or supported backtest.
27. Inspect provider health.
28. Inspect data coverage.
29. Inspect unavailable metrics.
30. Recover gracefully from API failures.

All controls must perform real actions.

All significant data must come from actual application services.

Do not populate production interfaces with hardcoded sample tables.

Use prominent synthetic disclosure.

Do not use misleading LIVE indicators.

Do not present stale historical matches as fresh investment opportunities.

Preserve a professional, consistent and readable financial dashboard.

Add actual browser assertions for each required workflow.

Capture screenshots only from the running application.

---

## 10. Work Package F — Complete Alerts and Opportunity Lifecycle

Complete remaining notification and lifecycle obligations.

Core scope:

In-application notifications.

Do not introduce paid external notification infrastructure.

Implement and verify:

- New combined opportunity.
- Fresh technical crossover.
- Watchlist opportunity.
- Stale-data warning.
- Provider disconnection.
- Recovery notification.
- Expired opportunity.
- Retracted opportunity.
- Alert acknowledgement.
- Deduplication.
- Persistent alert history.
- Restart preservation.

Every alert must reference an actual underlying event.

Repeated equivalent input must not create repeated duplicate notifications.

A retracted opportunity must not remain active.

An unset expiry policy must remain visible.

Do not treat an indefinitely old signal as current.

---

## 11. Work Package G — Complete Backtesting Verification

Reuse the existing technical backtest.

Complete independent deterministic tests covering:

- Entry.
- Exit.
- Winning simulated trade.
- Losing simulated trade.
- Multiple trades.
- Transaction costs.
- Slippage.
- Holding duration.
- No eligible execution.
- End-of-history behavior.
- Invalid historical observations.
- Missing intervals.
- Corporate-action limitations.
- Undefined metrics.

Verify:

- Signal availability time.
- Execution no earlier than the next eligible observation.
- Position accounting.
- Gross and net return.
- Drawdown.
- Win rate.
- Profit factor.
- Trade logs.

Do not claim profitability.

Do not introduce actual order execution.

Restrict combined historical backtesting where authentic point-in-time fundamentals or historical membership are unavailable.

Expose these restrictions clearly.

---

## 12. Work Package H — Single Integrated Adversarial Acceptance Workload

Previous executions demonstrated aggregation, corrections, restart and streaming separately.

The remaining obligation is one integrated workload exercising the actual application pipeline.

Reuse existing successful workload generators.

Do not unnecessarily regenerate unrelated datasets.

Execute a coherent synthetic workload containing approximately:

- 500 instruments.
- 2,000 technical contexts.
- Session-aware historical initialization.
- Subsequent streaming observations.
- Financial observations.
- Fundamental eligibility decisions.
- Combined opportunities.
- Versioned settings.
- Alert history.

Inject representative controlled scenarios:

- Duplicate event.
- Missing candle.
- Scheduled closure.
- Invalid candle.
- Provisional candle.
- Missing volume.
- Negative volume.
- Out-of-order event.
- Late event.
- Provider disconnect.
- Provider recovery.
- Stale technical state.
- Stale financial state.
- Historical price correction.
- Volume correction.
- Financial statement revision.
- Opportunity retraction.
- Settings change.
- Failed configuration update.
- Failed persistence transaction.
- Restart and resumption.

Define expected outcomes independently.

Execute the actual integrated pipeline.

Do not bypass validation.

Verify:

- Correct candle states.
- Correct indicator states.
- Correct fundamental results.
- Correct combined opportunities.
- Correct lifecycle states.
- Correct alert deduplication.
- Correct correction history.
- Correct retractions.
- Correct restart restoration.
- Correct failure recovery.
- Correct resource cleanup.

Compare interrupted and uninterrupted equivalent execution.

Use canonical output hashes and record-level assertions.

Do not substitute unrelated isolated benchmarks for integrated verification.

---

## 13. Work Package I — Complete Operational Security and Packaging

Perform targeted checks for:

- Credential redaction.
- Secure provider configuration.
- Local-only default binding.
- Validated API input.
- Safe database access.
- Safe configuration updates.
- Bounded queues.
- Bounded retries.
- Resource closure.
- Transaction rollback.
- Dependency compatibility.
- Dependency security findings where verifiable.
- No order execution functionality.
- No secret exposure in frontend bundles.
- No secrets in generated artifacts.
- No secrets in Git history introduced by this execution.

Reuse the existing successful wheel build.

Complete actual fresh-environment installation if available.

Verify:

`./scripts/setup.ps1`

`./scripts/start.ps1`

Test starting a fresh demonstration database.

Test restarting with an existing database.

Test graceful shutdown.

Test actionable failure messages.

Do not overwrite client databases.

Maintain a clear operator procedure for authorized activation.

---

## 14. Work Package J — Final Acceptance Sweep

After completing the work packages, inspect every remaining gate again.

Run:

- Complete Python regression suite.
- Original M0 reference tests.
- Frontend build.
- Frontend tests.
- Actual HTTP acceptance tests.
- Actual browser acceptance tests.
- Integrated adversarial workload.
- Restart equivalence verification.
- Provider offline protocol tests.
- Packaging tests.

Account for every test.

Do not fabricate results.

Do not use arbitrary test-count targets.

Update the actual 94-gate matrix.

For each remaining PARTIAL gate:

- Identify the precise unfulfilled requirement.
- If locally actionable, return to implementation.
- Execute the missing test.
- Repair the defect.
- Reevaluate the gate.

Repeat this closure cycle until no locally achievable mandatory engineering gap remains.

Do not stop just because one complete sweep has been performed.

Do not repeatedly run expensive unchanged benchmarks unnecessarily.

Use targeted regression during repairs and comprehensive verification at meaningful checkpoints.

---

## 15. External Blockers That Must Remain Honest

The following require genuine external evidence:

- Authentic official constituent reconciliation.
- Brokerage account authorization.
- Provider entitlement.
- Historical market coverage.
- Fundamental financial coverage.
- Authentic WebSocket connectivity.
- Actual feed field semantics.
- Actual exchange calendar correctness.
- Corporate-action coverage.
- Historical point-in-time data availability.
- Written usage rights.
- Client-approved screening policies.
- Client-approved expiry policies.
- Client acceptance.

Do not bypass authorization.

Do not fabricate credentials.

Do not fabricate authenticated responses.

Do not scrape restricted endpoints.

Do not redistribute unauthorized financial data.

Do not expose actual access tokens.

Do not execute brokerage orders.

Complete all independent engineering portions.

Record the exact external action required.

---

## 16. Explicit Autonomous Execution Rule

Do not return a user-facing milestone handoff while independent engineering work remains achievable.

When a defect is discovered:

Fix it.

When a test fails:

Diagnose it, repair it and rerun it.

When a gate remains partial:

Implement the missing behavior and execute the required verification.

When external credentials are missing:

Complete the independent implementation and continue with other gates.

When the frontend lacks a required workflow:

Implement and test it.

When a configuration change leaves outdated results:

Repair invalidation or recomputation.

When an integration path is disconnected:

Connect and verify it.

When context becomes constrained:

Update `EXECUTION_STATE.json` and continue from the next unfinished obligation where the environment permits.

Do not restart from M0.

Do not request another ordinary implementation directive.

Do not treat an intermediate commit as project completion.

If execution is forcibly interrupted, preserve an exact continuation state.

---

## 17. Final Acceptance Target

The goal is not an artificially perfect numerical scorecard.

The goal is:

- All original mandatory client-facing offline functionality implemented.
- All locally achievable mandatory acceptance tests passed.
- Zero unresolved critical application-level failures.
- Genuine provider contracts implemented and offline tested to the extent supported by official resources.
- Authentic integration blockers accurately isolated.
- Usable frontend.
- Reliable installation and startup.
- Complete documentation.

If optional enhancements exceed the original commercial scope, identify them explicitly.

Do not silently mark mandatory requirements optional.

Do not claim that the client approved a scope reduction.

---

## 18. Final Evidence and Git Discipline

Update existing reports under:

`reports/FINAL/`

Maintain:

- FINAL_ACCEPTANCE_GATES.json
- CLOSURE_LEDGER.json
- EXECUTION_STATE.json
- FINAL_EXECUTIVE_REPORT.md
- FINAL_HANDOFF.md
- TEST_ACCOUNTING.json
- INTEGRATION_EVIDENCE.json
- PROVIDER_CAPABILITY_STATUS.json
- EXTERNAL_BLOCKERS.md
- CLIENT_ACTIVATION_CHECKLIST.md
- PERFORMANCE_RESULTS.json
- EVIDENCE_MANIFEST.json

Avoid redundant reporting.

Preserve historical evidence in Git.

Use logical local commits.

Do not push.

Do not modify remotes.

Do not rewrite history.

Do not commit generated databases or credentials.

Keep the working tree clean where practical.

Do not create a stable production release tag before authentic deployment requirements are satisfied.

---

## 19. Final Response

Only after completing all locally achievable work, report:

1. Starting and final Git SHAs.
2. Original and final acceptance counts.
3. Every gate closed during this execution.
4. Exact remaining gate IDs.
5. Actual regression results.
6. Provider implementation status.
7. Fundamental and technical verification.
8. Combined screening verification.
9. Frontend browser acceptance.
10. Integrated adversarial evidence.
11. Installation and launch verification.
12. Remaining external dependencies.
13. Exact client/operator activation actions.
14. Final engineering verdict.
15. Final offline product verdict.
16. Final authentic deployment verdict.

Do not claim production readiness without authentic evidence.

Do not claim client acceptance.

Do not confuse a successful synthetic demonstration with actual market operation.

---

# START EXECUTION

Read the existing acceptance matrix and closure ledger.

Identify the 36 partial gates.

Resolve them systematically.

Complete the live-provider canonical event pipeline.

Complete operational recovery.

Complete remaining strategies and fundamental screening.

Complete frontend workflows.

Execute integrated adversarial verification.

Repair failures.

Reevaluate the gate matrix.

Continue automatically.

Do not return another partial milestone report merely because some progress has been achieved.

Finish all locally achievable mandatory engineering obligations.

Preserve genuine external blockers.

The product already exists.

Close it.
