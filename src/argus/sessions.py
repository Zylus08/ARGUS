"""Explicit session-phase utilities; no exchange calendar is inferred here."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .domain import MarketSession


def is_trading(session: MarketSession, instant: datetime) -> bool:
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError('instant must have a timezone')
    return any(p.trading and p.start <= instant < p.end for p in session.phases)


def trading_intervals(session: MarketSession, minutes: int) -> list[tuple[datetime, datetime]]:
    """Partition each trading phase independently; gaps and final partial bars retained.

    This is a configurable fixture policy, not a certified provider candle rule.
    """
    if minutes <= 0:
        raise ValueError('minutes must be positive')
    duration = timedelta(minutes=minutes)
    intervals = []
    for phase in session.phases:
        if not phase.trading:
            continue
        cursor = phase.start
        while cursor < phase.end:
            end = min(cursor + duration, phase.end)
            intervals.append((cursor, end))
            cursor = end
    return intervals


def as_exchange_time(session: MarketSession, instant: datetime) -> datetime:
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError('instant must have a timezone')
    return instant.astimezone(ZoneInfo(session.timezone))
