# ARGUS

ARGUS is a private, local stock-intelligence application under development. The included demonstration uses **synthetic fixtures**, not Indian market observations. Authentic constituent mapping, live/historical provider access, financial coverage and usage rights remain unverified. The product is not certified for deployment or investment use; screening rules are not predictions or guarantees.

## Windows quick start

Python 3.11–3.13 and a dependency source are required. From PowerShell in the repository:

For a one-script synthetic demonstration, run `./scripts/setup.ps1` and then `./scripts/start.ps1`. Setup uses `python` on PATH; pass `-Python <path-to-python.exe>` if necessary. The interpreter must be Python 3.11–3.13. `scripts/start.ps1` creates a separate provisional synthetic strategy when initializing a new database. In the UI, select **Enable synthetic replay** to evaluate it at its fixture time. See [the user manual](USER_MANUAL.md).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
python scripts/seed_demo.py --db data/my_demo.sqlite --instruments 20 --demonstration-strategy
$env:ARGUS_DB_PATH='data/my_demo.sqlite'
python -m uvicorn argus.api:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/app/ in a browser. The seed command refuses to overwrite an existing file; choose a new path when repeating it. Use `--instruments 500` for a larger synthetic workload; this is a workload size, not a claim about the official index count. Data and generated databases are ignored by Git. The application binds locally by the command above and enforces local `Host`/`Origin` middleware; do not expose it to the network. Stop with Ctrl+C.

For the tested Windows/Python 3.12 dependency set, run `./scripts/setup.ps1 -Locked` with Python 3.12 selected (or use `-Python <path-to-python.exe>` when creating `.venv`). If `.venv` already exists, setup reuses its interpreter and locked setup requires it to be Python 3.12. The command installs the pinned development and live dependencies, including `protobuf==6.33.6` and `websockets==15.0.1`, then installs the project without dependency resolution or build isolation. `-Live` can be combined with `-Locked` but adds nothing. The default setup remains unpinned. The version-pinned file has no package hashes and is not a cross-platform lock.

To build a standalone wheel including the Upstox schema snapshot (`argus/schema/MarketDataFeed.proto`, `MarketDataFeed_pb2.py`, `UPSTOX_LICENSE.txt`) and static frontend assets (`share/argus/frontend/`):

```powershell
python -m pip wheel . --no-deps -w data/wheels
```

## What is available

- **Local UI & API (`/app/`, `/api/v1/*`)**: Eleven workspace pages (`Overview`, `Opportunity Scanner`, `Technical Screener`, `Fundamental Screener`, `Company Intelligence`, `Watchlists`, `Signal History`, `Alerts`, `Replay & Backtesting`, `Strategy Settings`, and `System Health`) indicating operating mode and unavailable metrics (`—`, never coerced to zero).
- **Persistent opportunities & strategy profiles**: Combined, technical, and fundamental evaluation (`MATCH`, `NO_MATCH`, `INSUFFICIENT_DATA`) with lifecycle tracking (`ACTIVE`, `STALE`, `EXPIRED`, `RETRACTED`, `EXPIRY_POLICY_UNSET`), inspectable evidence, and configurable `StrategyProfile` / `SectorProfile` rules with configuration version history (`/api/v1/settings/history`). Supported RVOL and expiry changes rebuild technical projections when the versioned session calendar is stored; otherwise projections remain explicitly stale until recovery.
- **Watchlists & unified in-app alerts**: Local watchlists with create, save, atomic rename, delete, and watchlist-filtered opportunity scanning, plus deduplicated in-app alerts across 8 categories (`NEW_COMBINED_OPPORTUNITY`, `FRESH_TECHNICAL_CROSSOVER`, `WATCHLIST_OPPORTUNITY`, `STALE_DATA_WARNING`, `PROVIDER_DISCONNECT`, `PROVIDER_RECOVERY`, `EXPIRED_OPPORTUNITY`, `RETRACTED_OPPORTUNITY`) with local acknowledgement. No external notification delivery (email/SMS/webhook) is implemented.
- **Technical backtesting**: Simulates finalized stored synthetic candles using a fixture calendar, configurable cost/slippage bps, and next-bar-open execution; refuses known gaps or revisions. It does not establish exchange-calendar correctness, point-in-time index membership, corporate-action treatment, or strategy profitability.
- **Offline live-feed & recovery pipeline**: `LiveMarketService`, `LiveRecoveryCoordinator`, durable `feed_health` heartbeat lease (`verified_live_health`), and `UpstoxV3Stream` decoded with official Upstox V3 protobuf bindings (`MarketDataFeed_pb2.py`) are verified offline against injected fakes. Sampled live quotes preserve `volume=None` (`volume_semantics='UNKNOWN'`), remain `STALE`, and never emit confirmed signals.

## Financial screening and company history

The Fundamental Screener filters by metric value, validity, freshness, coverage, sector, eligibility, and configured market-cap category. Company Intelligence shows the calculated or reported figures with source evidence, three fiscal years and three fiscal quarters of revenue, net profit and interest-bearing debt, and the available longer-term trends. Strategy Settings controls which metrics affect eligibility and saves each configuration version. The browser shows the supported financial fields using synthetic data when **Enable synthetic replay** is selected.

The default beta policy pairs compatible adjusted stock and NIFTY 50 daily simple returns over 365 days with at least 200 aligned observations. Market-cap classification requires saved small- and mid-cap upper bounds in INR crore. These demonstration settings require client approval before activation. To see the expanded metrics in a fresh demo, choose an unused database path, for example `./scripts/start.ps1 -Database data/client_metrics_demo.sqlite -Instruments 20`.

See the [client requirements](reports/FINAL/CLIENT_REQUIREMENTS_2026_12_03.json), [metric dictionary](reports/FINAL/FUNDAMENTAL_METRIC_DICTIONARY.json), [provider field coverage](reports/FINAL/FUNDAMENTAL_PROVIDER_COVERAGE.json), and [client acceptance evidence](reports/FINAL/CLIENT_REQUIREMENTS_ACCEPTANCE.json).

## Verification and developer tools

```powershell
python -m pytest -q
python -m unittest discover -s prototypes -p 'test_*.py' -v
cd frontend
npm run build
npm test
cd ..
python scripts/http_smoke.py
python -m argus.tools.provider_preflight --provider upstox --mode offline
```

HTTP and browser tests require working local sockets. The frontend build validates and copies static assets; it is not a React/Vite build. See [final evidence](reports/FINAL/FINAL_EXECUTIVE_REPORT.md) and [security review](reports/FINAL/SECURITY_REVIEW.md) for observed verification scope and remaining blockers.

## Authorized provider activation

Use only data to which the account holder is entitled. Before any authentic use, obtain written clarification covering the intended private-client use, display, retention, derived signals, and export. The account holder must use the [official Upstox authorization flow](https://upstox.com/developer/api-documentation/authentication/); never place a brokerage password, OTP, or token in a command line, source, report, URL, chat, or frontend. `.env.example` lists variable names and is not an automatic secret loader.

```powershell
python -m argus.tools.provider_preflight --provider upstox --mode offline
python -m argus.tools.provider_preflight --provider upstox --mode config
python -m argus.tools.provider_preflight --help
```

For a real minimal read-only probe, the account holder must set `UPSTOX_ACCESS_TOKEN` securely in the process environment and supply `--mode minimal --authorized` plus a legitimately obtained instrument key, ISIN, and date range. Sample and full-universe audit modes require an operator-provided reconciled manifest; full audit additionally requires `--full-universe`. A successful sample is not a license, live-feed validation, or full-universe coverage guarantee. No brokerage order functionality exists anywhere in the API or provider layer.

An opt-in bounded read-only live runner is available as `python -m argus.live_cli --help`. It requires explicit `--authorized`, an existing authorized-data database (`--database`), one or more `--instrument` identifiers and `--timeframe` values, and a `--max-steps` bound between 1 and 10000. Its process must receive `UPSTOX_ACCESS_TOKEN` through the environment. The database must contain selected non-synthetic authorized instruments, exactly one currently valid and verified Upstox mapping per instrument, and a verified authorized calendar covering the current exchange date. Offline tests of this runner do not establish authentic connectivity, feed semantics, data rights, client approval, or readiness to deploy it; complete the activation checklist and independently verify those requirements before authorized operation. `scripts/start.ps1` does not start this runner.

For explicitly authorized financial observations, use the loopback JSON import described in the [user manual](USER_MANUAL.md) after completing the [client-controlled activation checklist](reports/FINAL/CLIENT_ACTIVATION_CHECKLIST.md). Review every required field and its permitted use before enabling authentic financial screening.
