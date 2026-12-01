# ARGUS — provider-independent foundation

ARGUS is an early local engineering foundation for Indian equity intelligence. It is **not yet a live screener or investment product**: market and fundamental coverage, client usage rights and authorized provider access have not been verified. The offline fixtures and synthetic workload contain no actual market observations. [M0 history](reports/M0/M0_HANDOFF.md) and [M1 handoff](reports/M1/M1_HANDOFF.md) document scope, evidence and remaining work.

## Setup on Windows

Python 3.11–3.13 is required. In PowerShell from the project root:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
python -m pytest
python -m unittest discover -s prototypes -p 'test_*.py' -v
```

The virtual environment setup requires the specified dependencies to be available from your configured package source; package installation and compatible runtimes are not guaranteed offline. `py -3` must resolve to a supported version; select an installed supported Python explicitly if needed. No broker credentials are required to run the tests.

## Local API and offline inspection

```powershell
python -m uvicorn argus.api:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/docs` for the read-only API. The default database is `./data/argus.sqlite3`; set `ARGUS_DB_PATH` to select another local path. An empty database does not represent an authentic universe or verified data. The API does not implement a dashboard, screening, live ingestion or order placement. Bind to loopback only and stop the server with Ctrl+C. The project has not been certified for network exposure.

```powershell
python -m argus.tools.provider_preflight --provider upstox --mode offline
python -m argus.registry --help
python scripts/synthetic_integration.py
```

The offline preflight checks documentation-shaped synthetic contracts and makes no network request. The registry command reconciles locally supplied CSV and Upstox master snapshots; source, retrieval time and mode are required. Supply only legitimately obtained files; review unmatched and ambiguous rows. The synthetic integration script writes M1 JSON results, creates a temporary database and exercises a labelled artificial workload; it does not verify an exchange calendar, broker capacity or real financial coverage. It can be resource intensive. See [M1 evidence](reports/M1/05_TEST_AND_PERFORMANCE_EVIDENCE.md) for the recorded run and limitations.

The current restricted execution environment blocked an API test at `socketpair` creation, and the complete synthetic integration run was not completed. API startup, end-to-end query and workload recovery therefore remain unverified here.

## Authorized Upstox operator runbook

The account holder must first confirm entitlement and permissible use with the provider. Use the [official interactive authorization flow](https://upstox.com/developer/api-documentation/authentication/) and obtain a short-lived access token through the provider's documented process. The code does not automate login, accept account passwords or OTPs, or establish commercial data rights. Never paste credentials into source, reports, command-line arguments, chat or URLs. Set the token only in the account holder's secure process environment; `.env.example` documents variable names and is not itself an automatic secret loader.

Only after explicit account-holder authorization, set `UPSTOX_ACCESS_TOKEN` in the process environment and run a minimal sample, substituting legitimately obtained instrument key, ISIN and dates:

```powershell
python -m argus.tools.provider_preflight --provider upstox --mode minimal --authorized --instrument-key '<instrument-key>' --isin '<isin>' --start 2025-01-01 --end 2025-01-10
```

The sample sends read-only historical and fundamental requests. A sample success is not full-universe, live-feed or licensing verification. The full-universe preflight path explicitly returns unavailable and sends no requests. Respect provider rate limits and avoid concurrent consumers sharing the same account. Clear the process environment when finished; never include a token in diagnostic evidence. If authentication or entitlement fails, follow the provider's official account-holder process instead of bypassing controls.
