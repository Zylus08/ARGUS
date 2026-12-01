# Security and reliability model (proposed)

## Trust boundaries and threats

Provider credentials cross from a local secret store into a provider adapter; provider payloads are untrusted; local API and browser exchange potentially sensitive account/configuration and market data; database and backups contain licensed data. Main threats include leaked tokens, unauthorized local access or cross-site requests, malformed source/API inputs, unavailable or duplicated feeds, stale data incorrectly shown as current, corrupted checkpoints, leaked licensed data and compromised dependencies. This is a threat model, not an audit result.

## Controls

- Default to loopback-only binding, deny cross-origin requests except explicitly configured same-origin UI, validate Host and Origin and protect state-changing browser requests from CSRF/DNS rebinding. If remote access is ever approved, design authenticated TLS and authorization separately; loopback itself is not a complete user identity boundary.
- Load credentials from environment or OS-protected secret store as appropriate; no secrets in source, sample environment, logs, URLs, telemetry or crash dumps. Mask tokens and provider account details; redact before logging. Check file permissions and rotate/revoke exposed credentials. Never request user to paste tokens into reports. Avoid storing access tokens in browser storage.
- Validate configuration and inbound API shapes, bounds and sizes; enforce parameterized database queries, safe output rendering, restrictive CSP where applicable, pinned dependencies and vulnerability review. Keep export disabled until rights are established. No order execution, order scopes or trading endpoints.
- Classify data by retention/export/license terms. Restrict database, backups and logs via OS ACLs; encrypt backups where required by client. Never claim encryption at rest simply because filesystem ACLs are configured.
- Fail closed on authentication and invalid configuration; distinguish data failure from empty result. Limit request concurrency and bound queues and memory. Monitor disk free and handle full disk without advancing durable checkpoints. Avoid destructive automatic repair.
- Verify provider capacity and entitlement under authorized account. Apply rate limits and retry policy, heartbeat and stale detection; use subscription restoration and gap recovery per 12. If reconciliation fails mark affected contexts stale or incomplete, suppress confirmed opportunities dependent on those inputs, surface issue and retain data.
- Ordered/revision-aware ingestion uses idempotent keys; stable signals, durable outbox and acknowledgement support at-least-once processing without repeated alerts. Corrections trigger replay and explicit retraction or revision. Out-of-order event watermark/late acceptance policy must be configured and measured, not assumed lossless.
- Graceful shutdown drains with deadline, persists checkpoint and reports any unresolved gap. On crash run integrity check, recover incomplete transactions, reload configuration and rebuild/reconcile state before presenting it as fresh. Use isolated, regularly tested backups as described in 13.

## Observability and response

Expose last source event and receive time, per-instrument freshness, mapped/active/stale counts, candle and signal processing lag, queue utilization/drops, retry and rate-limit counts, connection/auth state, database status, financial age and timestamped data-quality issues. Latency definitions must identify start/end and clock, with provider and network delay separated from local processing. Aggregated health is not a replacement for instrument-level completeness.

On suspected credential compromise: revoke/rotate with provider, stop adapter, inspect sanitized audit logs, review access and notify the authorized owner according to agreed incident process. On persistent gap: flag impacted screens, preserve evidence, restore only when a licensed trusted source verifies continuity. Establish retention, recovery time/data loss objectives and incident contacts with client before release. No operational availability SLA is asserted.

Security acceptance requires dependency review, secret scanning, request validation and origin/CSRF tests, backup/restore, outage and disk-full tests, as well as authorized live provider testing. None is claimed complete by this document.
