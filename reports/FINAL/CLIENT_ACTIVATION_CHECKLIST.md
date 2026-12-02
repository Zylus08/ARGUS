# Client-Controlled Activation Checklist

Do not enable authentic market data or client-facing screening until every item below is completed and signed off by the client/account holder.

1. **Client policy & scope approval**: Agree and document target instrument scope, `StrategyProfile` definitions (timeframes, crossover rules, freshness, expiry), `ScreeningConfig` thresholds, `FundamentalPolicies`, `RankingConfig.minimum_coverage`, and `SectorProfile` applicability. Until approved, defaults and demonstration policies remain explicitly provisional.
2. **Provider entitlements & written usage rights**: Obtain brokerage account entitlements and written clarification/permission from the rights owner covering private-client display, local retention, derived screening signals, and any export/distribution.
3. **Close external & runtime blockers**: Resolve all applicable items in `EXTERNAL_BLOCKERS.md` (authentic constituent reconciliation, historical candle & volume semantics, financial statement coverage, and live WebSocket verification). Offline schema (`MarketDataFeed_pb2.py`) and fake-transport tests do not establish authentic feed readiness.
4. **Verify local installation & packaging**: Install the tested dependency set (`requirements-lock-win-py312.txt` plus `pip install -e . --no-deps`, or `pip install -e '.[live]'`) in a Python 3.11–3.13 virtual environment, and run `python -m argus.tools.provider_preflight --provider upstox --mode offline`.
5. **Configure official OAuth credentials safely**: Obtain an access token exclusively via the official Upstox OAuth authorization flow. Export `UPSTOX_ACCESS_TOKEN` only in the operator-controlled process environment; never store tokens, passwords, or OTPs in source files, `.env` committed artifacts, command-line flags, reports, URLs, frontend assets, or chat.
6. **Run local config & bounded read-only probes**:
   - Verify token presence without network calls: `python -m argus.tools.provider_preflight --provider upstox --mode config`.
   - Inspect probe flags: `python -m argus.tools.provider_preflight --help`.
   - Run an authorized single-instrument probe (`--mode minimal --authorized --instrument-key ... --isin ... --start ... --end ...`), then a bounded reconciled-manifest probe (`--mode sample --authorized --universe-file ...`).
7. **Validate live stream & gap recovery in an authorized window**: Confirm live Upstox V3 payloads match the `MarketDataFeed.proto` snapshot, verify `LiveMarketService` durable `feed_health` heartbeat leases and `LiveRecoveryCoordinator` historical backfill semantics, and confirm stale/gap suppression behaves fail-closed.
8. **Final client & operator acceptance**: Confirm official constituent mappings, authentic timestamps, candle/volume semantics, financial metric coverage, security posture (`SECURITY_REVIEW.md`), and written client sign-off before any non-synthetic operation.
