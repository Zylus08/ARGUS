# M2.1 handoff

**TECHNICAL INTELLIGENCE INCOMPLETE. Authentic live readiness: BLOCKED.** Offline acceptance requires all A01–A12; most remain partial. The complete scorecard is in acceptance_gates.json. No M3 implementation or live trading was started.

The scanner now requires a versioned session calendar and checks canonical candles, provenance, ordering and eligible intervals; a gap resets readiness and can invoke a recovery callback. A synthetic session-aware market-event aggregator handles provisional/final bars, explicit volume semantics and bounded buffering. Sampled-price OHLC is explicitly not exchange OHLC and is suppressed for confirmed scanning. Late-event issues require external recovery/retraction orchestration. Actual authorized-live canonical candle validation and Upstox WebSocket/protobuf remain incomplete.

TechnicalRepository uses the existing SQLite store to reconstruct a context and record immutable event/opportunity changes; tests cover restart, duplicate handling, correction, retraction, gap and rollback. Its complete versioned calendar and explicit as-of time are mandatory. It must own technical candle writes or explicitly restore after external revisions. The service and CLI query persisted technical state/history. Active opportunities currently lack an approved expiry policy and should not be treated as fresh live recommendations.

Two synthetic candle-streaming runs each processed 500 instruments, 2,000 contexts, 402,000 historical candles and 20,000 subsequent completed candles, producing 3,000 crossover events and 500 opportunities. Their output hashes match: 44ae836cd55c7be812c09e44e45b5fc13610c5ef190bd6bdf9552f4a826d6427. Run 1 and 2 took 66.159/66.424 s bootstrap and 19.777/19.959 s streaming respectively. Processing latency includes SQLite persistence: run 1 mean 0.989 ms, p50 0.881 ms, p95 1.370 ms, p99 2.279 ms, max 15.063 ms; run 2 mean 0.998 ms, p50 0.886 ms, p95 1.391 ms, p99 2.345 ms, max 16.586 ms. Both used 307,757,056-byte SQLite files; RSS unavailable. Runs were concurrent and are not exchange/network benchmarks.

The full runs did not exercise market-event aggregation, adversarial injection, historical corrections or interrupted-vs-uninterrupted equivalence. Database reopen checked record counts only. These are required remaining integration tasks. A smaller actual synthetic correction demo rebuilt one context, recorded three retractions and left zero active opportunities. Fixture provenance carries a synthetic fixed retrieval timestamp; no authentic historical availability conclusion may be drawn.

Regression: python -m pytest -q -k 'not test_api_fixture_and_routes' gave 70 passed, 1 deselected, 3 subtests passed; M0 unittest reference tests: 3 passed. The API test remains blocked by the previously reproduced socketpair/asyncio restriction; full suite and actual HTTP transport have not passed. Clean installation and dependency audit remain unverified.

Example PowerShell commands from repository root after dependency setup:

```powershell
$env:PYTHONPATH='src'
python scripts/technical_demo.py --db data/new_demo.sqlite
python -m argus.cli --db data/new_demo.sqlite technical scan --timeframe 1d
python -m argus.cli --db data/new_demo.sqlite technical opportunities --confirmed-only
python -m argus.cli --db data/new_demo.sqlite technical history
python scripts/technical_correction_demo.py --db data/new_demo.sqlite
python -m argus.cli --db data/new_demo.sqlite technical history
python scripts/technical_streaming.py
python -m pytest -q
python -m uvicorn argus.api:app --host 127.0.0.1 --port 8000
```

The demo refuses to overwrite an existing DB. CLI queries and correction demo were executed on data/m21_demo.sqlite. Actual HTTP testing requires a host with working local sockets. Upstox authorized URL acquisition, documented schema/decoder, feed semantics, entitlement and written usage rights remain unresolved. No real provider operation or orders occurred. Do not proceed automatically to M3 or deploy.
