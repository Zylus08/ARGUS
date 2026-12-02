# Synthetic integration and performance

`PYTHONPATH=src ARGUS_SKIP_API_TEST=1 python scripts/synthetic_integration.py` completed one synthetic legacy workload: 500 instruments, 500 matches, 2,000 nominal contexts, 402,000 stored candles, 88.613 s ingestion, 4,537 candles/s, 90.952 s total, 231,112,704-byte SQLite file and 100,737,024-byte peak RSS sampled every 50 ms. Persisted counts were checked on reopen. Raw result: `synthetic/performance_results.json`. HTTP was not exercised. Temporary database was removed after closure.

The separate repeat completed with the same 402,000 stored candles and 500 matches, in 60.474 s ingestion and 62.171 s total, at 6,648 candles/s, with sampled peak RSS 101,007,360 bytes; see `synthetic_run2/performance_results.json`. The two runs are not a controlled performance comparison.

This workload uses arbitrary fixture dates and the old count-only warm-up; 201 rows do not prove session continuity, finality, or comparable history. It does not use the new pipeline or audit per context. No authentic source, exchange latency or full-system throughput is measured. It cannot satisfy R13/R19 as specified. The independent temporal and pipeline fixture tests are documented in 02–03.
