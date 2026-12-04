# ARGUS operator handoff

**OFFLINE PRODUCT VERIFIED; AUTHENTIC DEPLOYMENT BLOCKED**

The verified application source is `5e276c22a129f6e75dd66bc973b8c7c09486a3ff`. The 94-gate matrix, 20-group client addendum and workload hashes are linked from the [release verification](FINAL_EXECUTIVE_REPORT.md) and [evidence manifest](EVIDENCE_MANIFEST.json).

## Run the offline workspace

On Windows with Python 3.12, open PowerShell in the repository and run the pinned installer and launcher.

```powershell
.\scripts\setup.ps1 -Locked
.\scripts\start.ps1
```

Open [ARGUS on localhost](http://127.0.0.1:8000/app/) and select **Enable synthetic replay** to use the fixture's evaluation date and provisional policies. Start again with the same database path to reuse settings and watchlists. Ctrl+C initiates graceful shutdown. The [user manual](../../USER_MANUAL.md) covers screening, company history, settings, watchlists, alerts and repair.

## Authentic activation

The account holder and client must approve the instrument scope and policy, obtain provider entitlements and written data rights, and complete official Upstox OAuth. The operator must then validate authentic constituent mappings, historical candles, corporate-action adjustments, exchange calendars, volume semantics, all 20 financial groups, and live resubscription and recovery during a bounded authorized window. [Activation checklist](CLIENT_ACTIVATION_CHECKLIST.md) · [External gate evidence required](EXTERNAL_BLOCKERS.md) · [Provider field coverage](FUNDAMENTAL_PROVIDER_COVERAGE.json)
