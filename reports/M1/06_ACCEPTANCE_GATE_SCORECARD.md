# Acceptance gates

| Gates | Status | Evidence or gap |
|---|---|---|
| G01 M0 preservation | PASS | Existing reports and prototype retained |
| G02 environment | PARTIAL | Package metadata exists; clean install not verified |
| G03–G04 models/config | PARTIAL | Implemented and unit-tested; full integration remains |
| G05–G07 registry/parser/reconciliation | PASS | Offline parser and reconciliation tests; authentic mapping separate |
| G08–G09 fixture/replay | PASS | Offline tests, labelled provenance |
| G10 adapter contracts | PARTIAL | Historical and income contract fixtures; remaining endpoints raw/unverified |
| G11 preflight | PARTIAL | Offline and minimal probe; full-universe audit not implemented |
| G12 financial coverage | PARTIAL | Field-coverage audit exists; no authentic test and several requested details incomplete |
| G13 historical ingestion | PARTIAL | Validation/persistence and partition helpers; no session boundary validation or integrated provider fetching |
| G14 sessions | PARTIAL | Fixture session abstraction and tests; no verified calendar |
| G15 persistence | PARTIAL | Unit-tested SQLite/revisions; full recovery and schema migration coverage incomplete |
| G16 API | BLOCKED | Local asyncio socket-pair creation hangs in sandbox; no successful request |
| G17 mathematical reference | PARTIAL | Original tests pass; expanded missing-candle and duplicate reference suite incomplete |
| G18 synthetic integration | FAIL | Run failed writing coverage artifact; no complete benchmark |
| G19 credential redaction | PARTIAL | Safe preflight design and provider fixture tests; no full security audit |
| G20 reproducible evidence | PARTIAL | Commands and failure captured; full suite and benchmark incomplete |
| G21 authentic reconciliation | BLOCKED | No snapshots obtained |
| G22–G24 authorized sample/history/fundamentals | BLOCKED | Credentials and entitlement unavailable |
| G25 usage rights | BLOCKED | Written provider clearance unavailable |

Original M0 G04–G07 remain unresolved; G08 remains documented but not cleared. G15 engineering improved but external verification remains; G16 full synthetic baseline remains incomplete. The 25 M1 gates are also enumerated in acceptance_gates.json.
