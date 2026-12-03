# ARGUS User Manual

## Starting the local workspace

In PowerShell from the repository root, run `./scripts/setup.ps1` and then `./scripts/start.ps1`. Setup requires Python 3.11–3.13 on PATH; pass `-Python <path-to-python.exe>` to choose the interpreter when creating `.venv`. If `.venv` already exists, setup reuses its interpreter. Alternatively create `.venv` directly, install dependencies, seed a temporary database with `scripts/seed_demo.py`, set `$env:ARGUS_DB_PATH`, and run `python -m uvicorn argus.api:app --host 127.0.0.1 --port 8000`. Open the local URL printed by the script (`http://127.0.0.1:8000/app/`). Stop the server with `Ctrl+C`.

The startup script creates a synthetic dataset if the chosen database path does not exist, and `seed_demo.py` refuses to overwrite an existing database. Use `./scripts/start.ps1 -Database data/my_demo.sqlite -Instruments 20 -Port 8000` to choose the database, initial fixture size and local port. Starting again with the same path opens the existing database; the instrument count applies only when creating it. Stop with `Ctrl+C` before restarting. No data in the demonstration is authentic Indian market data.

For optional offline protobuf and stream dependencies, use `./scripts/setup.ps1 -Live`; the option installs libraries and does not authorize or connect a broker. On Windows with Python 3.12, `./scripts/setup.ps1 -Locked` installs the pinned development and live dependency set without dependency resolution, installs the editable project without dependency resolution or build isolation, and runs `pip check`. `-Live` may be combined with `-Locked` but is redundant. The lock specifies versions, not package hashes; it is not a cross-platform lock. The default setup remains unpinned.

## Global header and data modes

- **Mode pill**: Indicates the active dataset mode (`SYNTHETIC` or `UNAVAILABLE` / `AUTHENTICATION_REQUIRED` depending on state).
- **Enable synthetic replay**: Appears when a synthetic demonstration dataset is present. Enable it to evaluate the provisional demonstration policy at its historical fixture time (`2025-01-01T00:00:00Z`); disable it to return to present-time evaluation where older fixture data is marked `STALE`.
- **Refresh (`↻`)**: Reloads the active view from the local API.

## Workspace views

1. **Overview**: Summarizes the local universe, mappings, eligible fundamentals, technical and combined match contexts, instruments with stale technical contexts, alerts, watchlists and feed health. Market session status comes only from a persisted exchange-wide calendar and shows its data mode and verification; a missing or ambiguous calendar displays `UNAVAILABLE`. The eligibility and match counts use the selected evaluation time; the stale-context count describes current technical freshness.
2. **Opportunity Scanner**: Evaluates `combined`, `technical`, or `fundamental` screening or an enabled **Strategy profile**. Filter by timeframe, result (`MATCH`, `NO_MATCH`, `INSUFFICIENT_DATA`), lifecycle, watchlist, company or symbol, sector, fundamental verdict, crossover direction, short trend, freshness, volume confirmation and minimum RVOL. Apply filters, use sort and pagination controls, and select **Inspect explanation** to review component evidence. The four timeframe columns show each available context with its freshness; missing or future contexts are unavailable. Signal close is the historical signal's close, not a live price. Opportunities with an unset expiry policy display `EXPIRY_POLICY_UNSET` and must not be treated as fresh.
3. **Technical Screener**: Displays SMA states (`5/20` short trend, `50/200` long trend), RVOL, volume confirmation, freshness, and status across timeframes (`5m`, `15m`, `60m`, `1d`).
4. **Fundamental Screener**: Displays financial metrics (`ROE`, `ROCE`, margins, `Revenue CAGR`, `EPS growth`, `Debt / equity`, `Interest cover`, cash flows, `P/E`, `PEG`, promoter and institutional holdings), strict screening verdict, and weighted quality score when policy and minimum coverage rules are met. A dash (`—`) denotes an unavailable metric, never zero.
5. **Company Intelligence**: Look up an instrument identifier to inspect its technical projections, signal history, financial observations, fundamental revision history, and add it to a local watchlist.
6. **Watchlists**: Create, open, edit comma-separated instrument identifiers, save, atomically rename, delete watchlists, and jump directly to watchlist-filtered opportunities.
7. **Signal History**: Audit recorded `EMIT`, `REVISE`, and `RETRACT` actions across `EVENT`, `OPPORTUNITY`, and `STATE` records with timestamps and causes.
8. **Alerts**: Review persisted alerts across all 8 categories (`NEW_COMBINED_OPPORTUNITY`, `FRESH_TECHNICAL_CROSSOVER`, `WATCHLIST_OPPORTUNITY`, `STALE_DATA_WARNING`, `PROVIDER_DISCONNECT`, `PROVIDER_RECOVERY`, `EXPIRED_OPPORTUNITY`, `RETRACTED_OPPORTUNITY`), filter by acknowledgement status or type, and click **Acknowledge**. Alerts are local only; external delivery is not implemented.
9. **Replay & Backtesting**: Run a deterministic backtest on finalized stored synthetic candles for an instrument and timeframe with configurable holding bars, cost bps, and slippage bps. Execution uses next-bar-open prices and refuses known gaps or revisions. This is an analytical simulation, not an order system.
10. **Strategy Settings**: Configure screening thresholds, optional `FundamentalPolicies`, ranking coverage, and **Strategy profiles** (mode, entry/confirmation/broader timeframes, crossover pair/direction, freshness/expiry overrides, enable toggle). Review saved configuration history. A technical change attempts a calendar-backed rebuild when saved; if it cannot complete, the UI marks projections stale and offers **Rebuild technical projections**. Validation errors identify rejected fields; rejected changes are not saved.
11. **System Health**: Inspect provider capability profiles, durable `feed_health` state and heartbeat lease status, audited coverage counts, active `feed_gap` contexts, and `feed_issue` quality warnings.

## Safety and limitations

- The local backend accepts loopback `Host` (`localhost`, `127.0.0.1`, `::1`) and same-origin `Origin` headers only; never expose it to a network.
- No brokerage order placement exists anywhere in ARGUS.
- Quote samples are not authoritative completed OHLCV candles. The service keeps them stale and requires authorized historical reconciliation before recovery. Automatic recovery refuses to infer bounds without a prior authoritative candle and refuses gaps exceeding 500 intervals; such a gap requires explicit bounded partitions and validation.
- The bundled startup command launches the synthetic workspace. A separate opt-in bounded runner is described in the activation checklist; it has not been validated against an authentic feed and is not evidence of live readiness. Authentic feed, calendar, coverage, rights and approved policies require separate verification.
- See `README.md`, `reports/FINAL/SECURITY_REVIEW.md`, `reports/FINAL/CLIENT_ACTIVATION_CHECKLIST.md`, and `reports/FINAL/EXTERNAL_BLOCKERS.md` before any authorized provider probe.
