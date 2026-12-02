"""Provider-to-storage historical ingestion with explicit session and availability policy.

This is a synchronous, read-only acquisition orchestration boundary. It does not
assume bars reconstructed from a stream equal a vendor's historical bars. The
caller must supply provider-specific normalization and an independently sourced
calendar resolver; this module never guesses candle boundaries or publication time.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Iterable
import time

from pydantic import ValidationError

from argus.domain import OHLCVCandle
from argus.historical import instant, validate_candle
from argus.providers import ProviderError


def run_pipeline(
    store: Any,
    request: Callable[[datetime, datetime], Any],
    normalize: Callable[[Any], Iterable[dict[str, Any]]],
    windows: Iterable[tuple[datetime, datetime]],
    resolve_session: Callable[[dict[str, Any]], bool],
    *,
    attempts: int = 3,
    backoff_seconds: float = 0.1,
    max_retry_delay: float = 10.0,
    sleep: Callable[[float], None] = time.sleep,
    audit: Callable[[list[dict[str, Any]]], Any] | None = None,
) -> dict[str, Any]:
    """Acquire ordered [start,end) windows and atomically persist each valid batch.

    ``normalize`` produces storage candle dictionaries plus a ``provenance`` object
    matching DataProvenance. Calendar resolution must validate the exact start/end
    and the instrument/session policy; a mere count or always-true callback is not
    evidence of continuity. ``audit`` is optional; absent an audit, completeness
    explicitly remains unknown. Callers are responsible for provider-specific
    inclusive-window translation and filtering. Overlap is accepted idempotently.
    A failed window does not prevent subsequent windows; resuming all windows is
    safe for identical versions. Unexpected database failures propagate.
    """
    if attempts < 1 or attempts > 10 or backoff_seconds < 0 or max_retry_delay < 0:
        raise ValueError('invalid retry policy')
    outcomes: list[dict[str, Any]] = []
    inserted = duplicates = rejected = 0
    accepted: list[dict[str, Any]] = []
    for start, end in windows:
        if start.tzinfo is None or end.tzinfo is None or start >= end:
            raise ValueError('request windows require ordered aware timestamps')
        outcome: dict[str, Any] = {'start': start.isoformat(), 'end': end.isoformat(), 'attempts': 0}
        payload = None
        for attempt in range(attempts):
            outcome['attempts'] += 1
            try:
                payload = request(start, end)
                break
            except ProviderError as exc:
                outcome['error'] = exc.code
                if not exc.retryable or attempt + 1 == attempts:
                    break
                delay = max(backoff_seconds * 2 ** attempt, exc.retry_after or 0)
                if delay > max_retry_delay:
                    outcome['error'] = 'RETRY_DELAY_EXCEEDS_LIMIT'
                    break
                sleep(delay)
            except (TimeoutError, ConnectionError):
                outcome['error'] = 'TRANSIENT'
                if attempt + 1 == attempts:
                    break
                delay = backoff_seconds * 2 ** attempt
                if delay > max_retry_delay:
                    outcome['error'] = 'RETRY_DELAY_EXCEEDS_LIMIT'
                    break
                sleep(delay)
        if payload is None:
            outcome['status'] = 'FAILED'
            outcome.setdefault('error', 'EMPTY_RESPONSE')
            outcomes.append(outcome)
            continue
        try:
            rows = list(normalize(payload))
        except (ProviderError, ValueError, TypeError, KeyError):
            outcome.update(status='FAILED', error='NORMALIZATION_FAILED')
            outcomes.append(outcome)
            continue
        valid = []
        for row in rows:
            try:
                validate_candle(row)
                provenance = row['provenance']
                if provenance['source'] != row['source'] or provenance['data_mode'] != row['data_mode']:
                    raise ValueError('provenance disagrees with candle')
                OHLCVCandle.model_validate({
                    key: row[key] for key in ('instrument_id', 'timeframe', 'session_id', 'start', 'end',
                                             'available_at', 'open', 'high', 'low', 'close', 'volume',
                                             'adjustment_basis', 'provenance', 'finalized', 'revision')
                })
                if not resolve_session(row):
                    raise ValueError('unrecognized candle session or boundaries')
                valid.append(row)
            except (KeyError, TypeError, ValueError, ValidationError):
                rejected += 1
        valid.sort(key=lambda row: (row['instrument_id'], row['timeframe'], instant(row['start']), row['source'], row['revision']))
        window_inserted = window_duplicates = 0
        try:
            with store.transaction():
                for row in valid:
                    if store.put_candle(row):
                        window_inserted += 1
                    else:
                        window_duplicates += 1
        except ValueError:
            outcome.update(status='FAILED', error='REVISION_IDENTITY_CONFLICT', rejected=len(rows)-len(valid))
            outcomes.append(outcome)
            continue
        inserted += window_inserted
        duplicates += window_duplicates
        accepted.extend(valid)
        outcome.update(status='PARTIAL' if len(valid) != len(rows) else 'INGESTED',
                       received=len(rows), inserted=window_inserted, duplicates=window_duplicates,
                       rejected=len(rows)-len(valid))
        outcome.pop('error', None)
        outcomes.append(outcome)
    audit_result = audit(accepted) if audit is not None else None
    return {'windows': outcomes, 'inserted': inserted, 'duplicates': duplicates, 'rejected': rejected,
            'coverage_status': 'UNVERIFIED' if audit_result is None else 'AUDITED',
            'continuity_audit': audit_result,
            'status': 'PARTIAL' if any(o['status'] != 'INGESTED' for o in outcomes) or audit_result is None else 'INGESTED_AUDITED'}
