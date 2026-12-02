# Client activation checklist

1. Agree the supported universe, point-in-time data requirements, strategies, sector rules, freshness and expiry policies.
2. Obtain documented provider entitlement and written usage rights for all intended uses and data retention.
3. Complete the missing engineering and security work listed in EXTERNAL_BLOCKERS.md; do not activate live operation while the adapter is incomplete.
4. Use the provider's official account authorization flow. Supply a token only through a secure operator-controlled environment; never place it in source, logs, reports, browser, shell arguments or chat.
5. Run `python -m argus.tools.provider_preflight --provider upstox --mode offline`, then `--mode config`; inspect `--help` for explicitly authorized bounded read-only checks. Supply a legitimately obtained manifest and keys only after the rights and scope are approved.
6. Verify official constituent mapping, data timestamps, volume/candle semantics, historical and financial coverage and failure recovery; record evidence, then obtain client acceptance before deployment.
