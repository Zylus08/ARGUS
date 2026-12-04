# ARGUS offline release verification

**OFFLINE PRODUCT VERIFIED; AUTHENTIC DEPLOYMENT BLOCKED**

The original acceptance matrix moved from 80 PASS, 4 PARTIAL and 10 BLOCKED to **84 PASS, 0 PARTIAL, 10 BLOCKED and 0 FAIL**. Gates A03, I01, J10 and K04 closed on local evidence. The December 3 addendum has **20 of 20 mandatory groups verified offline**. Application source `5e276c22a129f6e75dd66bc973b8c7c09486a3ff` was tested from a clean checkout. Later evidence commits record that revision.

## Release verdicts

| Area | Verdict |
| --- | --- |
| Original engineering | Complete for offline acceptance |
| December 3 engineering | All twenty mandatory financial and risk groups verified offline |
| Offline application | Verified through local HTTP, Chromium and installed-wheel checks |
| Provider implementation | Service-owned Upstox V3 pipeline and recovery verified offline |
| Authentic fundamental data | Blocked on entitlement, financial coverage, publication and revision evidence |
| Authentic historical data | Blocked on authorized coverage, market calendar, volume and adjustment validation |
| Authentic live-market use | Blocked on account-holder OAuth, authentic connectivity and recovery validation |
| Authorized deployment | Blocked on written usage rights, client policy approval and authentic verification |

## Financial intelligence

The company view and screener expose the 20 groups with point-in-time observations, validity and provenance. Six annual and quarterly series retain fiscal dates and missing slots for revenue, net profit and interest-bearing debt. Market-cap classification and eligibility criteria use saved policies. Sector-relative P/E requires comparable dates and methodology. Quick ratio uses documented non-overlapping components. Promoter pledge calculations retain separate promoter-held and outstanding-share denominators. Beta uses aligned adjusted daily returns and a configurable benchmark, lookback and minimum observation count.

Chromium verified all 20 groups for a complete synthetic issuer, with 17 scalar values matching HTTP and 18 valid fiscal history points. A separate issuer preserved a missing quarterly debt value in both the API and chart. The addendum records supplementary scope and deferred optional calculations. [Client acceptance](CLIENT_REQUIREMENTS_ACCEPTANCE.json) · [Metric dictionary](FUNDAMENTAL_METRIC_DICTIONARY.json) · [Browser acceptance](browser_acceptance_5e276c2.json)

## Canonical pipeline and restart

The 500-issuer, 2,000-context workload passed all 39 independently asserted scenarios in 1605.474 seconds. It covered the original 27 scenarios and 12 added financial scenarios. The checkpoint worker terminated with exit code `1`. A fresh process reopened the committed state, completed recovery and repair, and matched the uninterrupted reference across canonical and per-kind hashes. Temporary workload resources were cleaned. The canonical SHA-256 is `d3ddeb69b889ee2a13f1cd4faa2a6b38dbb75cc3ae415b9130596ad455ba7698`. [Integrated workload](integrated_adversarial_results.json)

The provider tests exercised official V3 protobuf fixtures with injected transports, normalized sampled observations, durable feed health, resubscription, authoritative completed-bar recovery, technical-state reconstruction and combined opportunity synchronization. Authentic provider credentials, production feed semantics and live recovery remain externally gated. [Provider implementation](PROVIDER_CAPABILITY_STATUS.json) · [Authentic activation requirements](EXTERNAL_BLOCKERS.md)

## Regression, HTTP, browser and packaging

The Python suite passed 277 tests and three subtests, with one Starlette TestClient deprecation warning. Five mathematical and reference tests passed separately. Frontend build and smoke passed. The installed wheel served 500 issuers and 2,000 contexts over loopback. Chromium passed 12 workflow groups without unexpected network or browser errors. The pinned Windows install, isolated wheel install, fresh startup, existing-database restart and graceful shutdown passed. [Test accounting](TEST_ACCOUNTING.json) · [Installed-wheel HTTP](integration_results.json) · [Security review](SECURITY_REVIEW.md) · [Evidence manifest](EVIDENCE_MANIFEST.json)
