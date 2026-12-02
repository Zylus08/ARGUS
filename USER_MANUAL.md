# ARGUS local demonstration

In PowerShell, run `./scripts/setup.ps1`, then `./scripts/start.ps1`. Open the local URL printed by the script. Stop the server with Ctrl+C. The first start creates a synthetic dataset if the chosen database does not exist. Choose a different path with `-Database` to create another database. No data in this demonstration is authentic market data.

The banner identifies the data mode. Select **Enable synthetic replay** to evaluate the explicitly provisional demonstration policy at its historical fixture time. Select it again to return to present-time screening, where old fixture data is stale. Navigate to Fundamental Screener for individual metrics and eligibility, or Opportunity Scanner for combined results and explanations. A dash indicates an unavailable metric, not zero. Scores are fixed-weight screening summaries, not predicted returns.

Strategy Settings saves validated local configuration. Supported RVOL and expiry changes rebuild technical contexts only when the versioned session calendar is available. If reconstruction cannot run, the interface marks projections stale and requires recovery. Previous signal history is retained. Financial policy values are provisional until agreed; unsupported sectors remain unsupported.

Watchlists and alert acknowledgement are saved locally. Replay & Backtesting simulates technical signals using explicit costs and next-observation execution; it is not an order system. System Health lists available backend states. If the application cannot connect, check that the server is running and that the selected port is free. For installation details and provider limitations see the README and `reports/FINAL/` evidence.
