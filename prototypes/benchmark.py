"""Synthetic in-process SMA update microbenchmark, excludes I/O and other engines."""
import json
import platform
import time
import tracemalloc
from technical import SMA

tracemalloc.start()
start = time.perf_counter()
states = [[SMA(n) for n in (5, 20, 50, 200)] for _ in range(500 * 4)]
for step in range(220):
    for index, context in enumerate(states):
        price = 100.0 + (index % 31) + (step % 13) * 0.1
        for sma in context:
            sma.push(price)
elapsed = time.perf_counter() - start
current, peak = tracemalloc.get_traced_memory()
updates = 500 * 4 * 220 * 4
print(json.dumps({'python': platform.python_version(), 'contexts': len(states), 'sma_states': len(states)*4,
                  'candles_per_context': 220, 'sma_updates': updates, 'elapsed_seconds': round(elapsed, 3),
                  'updates_per_second': round(updates/elapsed), 'tracemalloc_peak_bytes': peak,
                  'note': 'synthetic only; tracemalloc enabled; no I/O, market feed, UI, or process RSS'}))
