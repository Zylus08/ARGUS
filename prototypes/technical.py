"""M0 synthetic-only reference; not production market-data processing."""
from collections import deque


class SMA:
    def __init__(self, n):
        if n < 1:
            raise ValueError('window must be positive')
        self.n, self.values, self.total = n, deque(), 0.0

    def push(self, value):
        self.values.append(value)
        self.total += value
        if len(self.values) > self.n:
            self.total -= self.values.popleft()
        return self.total / self.n if len(self.values) == self.n else None


def crossover(previous, current):
    if previous is None or current is None or None in previous or None in current:
        return None
    pf, ps = previous
    cf, cs = current
    if pf <= ps and cf > cs:
        return 'bullish'
    if pf >= ps and cf < cs:
        return 'bearish'
    return None


def rvol(current, previous, lookback=20, threshold=1.5):
    if current is None or current < 0 or len(previous) < lookback:
        return None, 'unavailable'
    values = previous[-lookback:]
    if any(x is None or x < 0 for x in values) or sum(values) == 0:
        return None, 'unavailable'
    result = current / (sum(values) / lookback)
    return result, 'confirmed' if result >= threshold else 'unconfirmed'
