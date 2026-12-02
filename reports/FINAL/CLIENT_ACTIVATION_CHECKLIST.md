# Client-controlled activation checklist

1. Agree and document scope, strategies, thresholds, sector applicability, freshness and expiry.
2. Obtain provider entitlements and written rights for display, retention, signals and distribution.
3. Finish engineering blockers in EXTERNAL_BLOCKERS.md; the checked-in schema and fake transport do not establish live readiness.
4. Use the official Upstox authentication flow. Configure tokens securely in the operator-controlled environment; never put credentials or OTPs in source, reports, command arguments, frontend or chat.
5. Run offline and config preflight; consult `python -m argus.tools.provider_preflight --help` for authorized bounded read-only probes and required manifest.
6. Verify official mappings, historical and financial coverage, authentic timestamps, candle and volume semantics, recovery, rights and client acceptance before deployment.
