# Remaining Engineering and External Blockers

## Offline engineering capabilities completed (synthetic / fake-transport verified)

The following engineering components are implemented and verified offline with synthetic fixtures, generated Upstox V3 protobuf bindings (`argus.schema.MarketDataFeed_pb2`), and injected fake transports:
- Canonical live quote normalization (`normalize_upstox_frame`), sampled-price aggregation (`CandleAggregator`), fail-closed `STALE` scanner handling (`volume=None`, `volume_semantics='UNKNOWN'`), `LiveRecoveryCoordinator`, and `LiveMarketService` with durable `feed_health` heartbeat leases.
- Configurable `StrategyProfile` and `SectorProfile` settings with calendar-backed technical recomputation and configuration history.
- Persistent opportunities (`MATCH`/`NO_MATCH`/`INSUFFICIENT_DATA`, lifecycle states `ACTIVE`/`STALE`/`EXPIRED`/`RETRACTED`/`EXPIRY_POLICY_UNSET`), local watchlists (create/save/rename/delete), and 8 deduplicated in-app alert categories.
- Automated security controls (`tests/test_security_controls.py`), isolated wheel packaging and serving (`tests/test_packaging_e2e.py`), and `pip_audit` verification on `requirements-lock-win-py312.txt`.

## Remaining blockers before authentic operation

- **External / Data Owner (K01, K03, K06)**: Authentic official constituent reconciliation, authentic historical market candle coverage, and verification of authentic exchange volume and candle adjustment/finalization semantics remain unverified without authorized provider access.
- **External / Provider Auth & Live Feed (K02, K04/K05)**: Authorized Upstox OAuth credentials, live TLS/WebSocket connection against authentic Upstox V3 endpoints, live `MarketDataFeed.proto` compatibility verification, and live-triggered end-to-end historical backfill have not been executed against real provider servers.
- **External / Fundamental Coverage (K07, K08)**: Authentic financial statement coverage, point-in-time publication/restatement timestamps, and real-world metric computability across the target universe remain unverified.
- **External / Legal & Rights (K09, K10)**: Provider API entitlement and written usage-rights clearance for display, retention, derived signals, and export are unresolved.
- **External / Client Approval (K11)**: Client sign-off on scope, strategy profiles, screening thresholds, fundamental policies, freshness bounds, expiry policy, and sector rules is pending; current defaults and synthetic policies are explicitly provisional.
- **Host / Operator Setup Caveat**: `scripts/setup.ps1` uses `python` on PATH by default and accepts `-Python <path-to-python.exe>` for a specific Python 3.11–3.13 interpreter. Windows Python launcher registrations can be stale; if setup cannot find a supported interpreter, select a valid executable explicitly. A successful synthetic setup does not establish provider entitlement or authentic market access.
