# ARGUS User Manual

## Starting the local workspace

In PowerShell from the repository root, run `./scripts/setup.ps1` and then `./scripts/start.ps1`. Setup requires Python 3.11–3.13 on PATH; pass `-Python <path-to-python.exe>` to select an interpreter explicitly. Alternatively create `.venv` directly, install dependencies, seed a temporary database with `scripts/seed_demo.py`, set `$env:ARGUS_DB_PATH`, and run `python -m uvicorn argus.api:app --host 127.0.0.1 --port 8000`. Open the local URL printed by the script (`http://127.0.0.1:8000/app/`). Stop the server with `Ctrl+C`.

The startup script creates a synthetic dataset if the chosen database path does not exist, and `seed_demo.py` refuses to overwrite an existing database. Use `-Database <path>` with `start.ps1` to create a separate database. No data in the demonstration is authentic Indian market data.

## Global header and data modes

- **Mode pill**: Indicates the active dataset mode (`SYNTHETIC` or `UNAVAILABLE` / `AUTHENTICATION_REQUIRED` depending on state).
- **Enable synthetic replay**: Appears when a synthetic demonstration dataset is present. Enable it to evaluate the provisional demonstration policy at its historical fixture time (`2025-01-01T00:00:00Z`); disable it to return to present-time evaluation where older fixture data is marked `STALE`.
- **Refresh (`↻`)**: Reloads the active view from the local API.

## Workspace views

1. **Overview**: Summarizes technical contexts, fundamental snapshots, PASS verdicts, active opportunities, unacknowledged alerts, saved watchlists, feed health, and any pending technical projection rebuild notice.
2. **Opportunity Scanner**: Evaluates `combined`, `technical`, or `fundamental` screening or an enabled **Strategy profile**. Filter by timeframe, result (`MATCH`, `NO_MATCH`, `INSUFFICIENT_DATA`), lifecycle (`ACTIVE`, `STALE`, `EXPIRED`, `RETRACTED`, `EXPIRY_POLICY_UNSET`), watchlist, or search text, sort results, and click **Inspect explanation** to review component evidence. Opportunities with an unset expiry policy display `EXPIRY_POLICY_UNSET` and must not be treated as fresh.
3. **Technical Screener**: Displays SMA states (`5/20` short trend, `50/200` long trend), RVOL, volume confirmation, freshness, and status across timeframes (`5m`, `15m`, `60m`, `1d`).
4. **Fundamental Screener**: Displays financial metrics (`ROE`, `ROCE`, margins, `Revenue CAGR`, `EPS growth`, `Debt / equity`, `Interest cover`, cash flows, `P/E`, `PEG`, promoter and institutional holdings), strict screening verdict, and weighted quality score when policy and minimum coverage rules are met. A dash (`—`) denotes an unavailable metric, never zero.
5. **Company Intelligence**: Look up an instrument identifier to inspect its technical projections, signal history, financial observations, fundamental revision history, and add it to a local watchlist.
6. **Watchlists**: Create, open, edit comma-separated instrument identifiers, save, atomically rename, delete watchlists, and jump directly to watchlist-filtered opportunities.
7. **Signal History**: Audit recorded `EMIT`, `REVISE`, and `RETRACT` actions across `EVENT`, `OPPORTUNITY`, and `STATE` records with timestamps and causes.
8. **Alerts**: Review persisted alerts across all 8 categories (`NEW_COMBINED_OPPORTUNITY`, `FRESH_TECHNICAL_CROSSOVER`, `WATCHLIST_OPPORTUNITY`, `STALE_DATA_WARNING`, `PROVIDER_DISCONNECT`, `PROVIDER_RECOVERY`, `EXPIRED_OPPORTUNITY`, `RETRACTED_OPPORTUNITY`), filter by acknowledgement status or type, and click **Acknowledge**. Alerts are local only; external delivery is not implemented.
9. **Replay & Backtesting**: Run a deterministic backtest on finalized stored synthetic candles for an instrument and timeframe with configurable holding bars, cost bps, and slippage bps. Execution uses next-bar-open prices and refuses known gaps or revisions. This is an analytical simulation, not an order system.
10. **Strategy Settings**: Configure screening thresholds, optional `FundamentalPolicies`, ranking coverage, and **Strategy profiles** (mode, entry/confirmation/broader timeframes, crossover pair/direction, freshness/expiry overrides, enable toggle). Review saved configuration history and click **Rebuild technical projections** whenever technical policy changes require calendar-backed recomputation.
11. **System Health**: Inspect provider capability profiles, durable `feed_health` state and heartbeat lease status, audited coverage counts, active `feed_gap` contexts, and `feed_issue` quality warnings.

## Safety and limitations

- The local backend accepts loopback `Host` (`localhost`, `127.0.0.1`, `::1`) and same-origin `Origin` headers only; never expose it to a network.
- No brokerage order placement exists anywhere in ARGUS.
- See `README.md`, `reports/FINAL/SECURITY_REVIEW.md`, `reports/FINAL/CLIENT_ACTIVATION_CHECKLIST.md`, and `reports/FINAL/EXTERNAL_BLOCKERS.md` before any authorized provider probe.
