# ARGUS

ARGUS is a private, local stock-intelligence application under development. The included demonstration uses **synthetic fixtures**, not Indian market observations. Authentic constituent mapping, live/historical provider access, financial coverage and usage rights remain unverified. The product is not certified for deployment or investment use; screening rules are not predictions or guarantees.

## Windows quick start

Python 3.11–3.13 and a dependency source are required. From PowerShell in the repository:

For a one-script synthetic demonstration, run `./scripts/setup.ps1` and then `./scripts/start.ps1`. The startup script creates a separate provisional synthetic strategy when it creates a new database. In the UI, select **Enable synthetic replay** to evaluate it at its fixture time. See [the user manual](USER_MANUAL.md).

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
python scripts/seed_demo.py --db data/my_demo.sqlite --instruments 20
$env:ARGUS_DB_PATH='data/my_demo.sqlite'
python -m uvicorn argus.api:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/app/ in a browser. The seed command refuses to overwrite an existing file; choose a new path when repeating it. Use `--instruments 500` for a larger synthetic workload; this is a workload size, not a claim about the official index count. Data and generated databases are ignored by Git. The application binds locally by the command above; do not expose it to the network. Stop with Ctrl+C.

For the tested Windows/Python 3.12 dependency set, install `requirements-lock-win-py312.txt` first and then install the project with `python -m pip install -e . --no-deps`. This version-pinned file does not contain package hashes and is not a cross-platform lock.

## What is available

The current local UI displays persisted synthetic technical and financial snapshots, combined-screening explanations, signal history, alerts, watchlists, provisional settings and a limited synthetic technical backtest. It indicates unavailable metrics and the synthetic mode. Saved fundamental thresholds are applied when screening snapshots are queried. Supported RVOL and expiry changes rebuild technical projections when the versioned session calendar is stored; otherwise projections are explicitly stale until recovery. Fixed-weight ranking requires explicit policy and coverage settings; scores are screening summaries, not predicted returns. Advanced strategy and notification workflows remain incomplete. Expiry and client policies are not approved, so an opportunity with an unset policy must not be treated as fresh.

The backtest uses finalized stored synthetic candles, a fixture calendar and next-observation execution with configurable costs; it refuses known gaps or revisions. It does not establish exchange-calendar correctness, point-in-time index membership, corporate-action treatment or strategy profitability. Combined historical backtesting is not certified.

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

HTTP and browser tests require working local sockets. A restricted sandbox previously prevented socketpair creation; outside that sandbox the HTTP smoke test and full suite have run. The frontend build validates and copies static assets; it is not a React/Vite build. See [final evidence](reports/FINAL/FINAL_EXECUTIVE_REPORT.md) for actual results and remaining defects.

## Authorized provider activation

Use only data to which the account holder is entitled. Before any authentic use, obtain written clarification covering the intended private-client use, display, retention, derived signals and export. The account holder must use the [official Upstox authorization flow](https://upstox.com/developer/api-documentation/authentication/); never place a brokerage password, OTP or token in a command line, source, report, URL, chat or frontend. `.env.example` lists names and is not an automatic secret loader.

```powershell
python -m argus.tools.provider_preflight --provider upstox --mode offline
python -m argus.tools.provider_preflight --provider upstox --mode config
python -m argus.tools.provider_preflight --help
```

For a real minimal read-only probe, the account holder must set `UPSTOX_ACCESS_TOKEN` securely in the process environment and supply `--mode minimal --authorized` plus a legitimately obtained instrument key, ISIN and date range. Sample and full-universe audit modes require an operator-provided reconciled manifest; full audit additionally requires `--full-universe`. A successful sample is not a license, live-feed validation or full-universe coverage guarantee. A provider schema snapshot and an opt-in WebSocket boundary have offline tests, but live operation, end-to-end event normalization and gap recovery remain unverified or incomplete. `python -m pip install -e '.[live]'` installs the optional feed dependencies. No brokerage order functionality is provided.
