"""Provider-to-storage historical ingestion with explicit session and availability policy.

This is a synchronous, read-only acquisition orchestration boundary. It does not
assume bars reconstructed from a stream equal a vendor's historical bars. The
caller must supply provider-specific normalization and an independently sourced
calendar resolver; this module never guesses candle boundaries or publication time.
"""
from __future__ import annotations

from datetime import datetime, timezone
import inspect
import json
from typing import Any, Callable, Iterable
import time

from pydantic import ValidationError

from argus.domain import OHLCVCandle
from argus.historical import instant, validate_candle
from argus.live_normalization import upstox_candles_to_canonical
from argus.providers import ProviderError, normalize_upstox_candles
from argus.technical_repository import TechnicalRepository
from argus.temporal import audit_warmup, expected_intervals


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


def reconcile_historical_backfill(
    store: Any,
    sessions: list[Any],
    instrument_id: str,
    timeframe: str,
    fetch: Callable[..., Any],
    windows: Iterable[tuple[datetime, datetime]],
    *,
    as_of: datetime,
    rvol_lookback: int = 20,
    rvol_threshold: float = 1.5,
    expiry_seconds: int | None = None,
) -> dict[str, Any]:
    """Ingest historical windows, audit continuity-aware warm-up, and restore technical state."""
    if not sessions:
        raise ValueError('a versioned session calendar is required')
    if not isinstance(instrument_id, str) or not instrument_id:
        raise ValueError('instrument_id is required')
    if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError('as_of must be an aware datetime')
    if not callable(fetch):
        raise ValueError('fetch must be callable')
    now = as_of.astimezone(timezone.utc)

    expected = expected_intervals(sessions, timeframe, instrument_id)
    expected_keys = {(item['session_id'], item['start'], item['end']) for item in expected}

    sig = inspect.signature(fetch)
    positional = [
        p for p in sig.parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())

    def request(start: datetime, end: datetime) -> Any:
        if not has_varargs and len(positional) == 4:
            return fetch(instrument_id, timeframe, start, end)
        return fetch(start, end)

    def normalize(payload: Any) -> list[dict[str, Any]]:
        if isinstance(payload, dict) and payload.get('status') == 'success' and isinstance(payload.get('data'), dict):
            raw_rows = normalize_upstox_candles(payload, instrument_id, timeframe, data_mode='AUTHORIZED_HISTORICAL')
            return upstox_candles_to_canonical(raw_rows, instrument_id, sessions, timeframe, data_mode='AUTHORIZED_HISTORICAL',retrieved_at=now)
        items = list(payload)
        out: list[dict[str, Any]] = []
        for item in items:
            if isinstance(item, dict) and 'timestamp' in item and 'start' not in item:
                prov = item.get('provenance') if isinstance(item.get('provenance'), dict) else {}
                mode = prov.get('data_mode')
                if mode not in ('SYNTHETIC', 'HISTORICAL_REPLAY', 'AUTHORIZED_HISTORICAL'):
                    mode = 'AUTHORIZED_HISTORICAL'
                out.extend(upstox_candles_to_canonical(
                    [item],
                    instrument_id,
                    sessions,
                    timeframe,
                    data_mode=mode,
                    adjustment_basis=item.get('adjustment_basis') or 'UNVERIFIED',
                    revision=item.get('revision', 1),
                    finalized=item.get('finalized', True),
                    retrieved_at=now,
                ))
            else:
                out.append(item)
        return out

    def resolve_session(row: dict[str, Any]) -> bool:
        if row.get('instrument_id') != instrument_id or row.get('timeframe') != timeframe:
            return False
        key = (row['session_id'], instant(row['start']), instant(row['end']))
        return key in expected_keys

    pipeline_result = run_pipeline(
        store,
        request,
        normalize,
        windows,
        resolve_session,
        audit=lambda accepted: audit_warmup(instrument_id, timeframe, accepted, sessions, now, rvol_lookback=rvol_lookback),
    )

    stored_candles = [
        json.loads(row[0])
        for row in store.db.execute(
            'SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? ORDER BY start, revision',
            (instrument_id, timeframe),
        )
    ]
    warmup_audit = audit_warmup(instrument_id, timeframe, stored_candles, sessions, now, rvol_lookback=rvol_lookback)
    repository = TechnicalRepository(
        store,
        sessions,
        expiry_seconds=expiry_seconds,
        rvol_lookback=rvol_lookback,
        rvol_threshold=rvol_threshold,
    )
    projection = repository.restore(instrument_id, timeframe, as_of=now)
    return {
        'pipeline': pipeline_result,
        'warmup_audit': warmup_audit,
        'projection': projection,
        'warmup_ready': (
            warmup_audit['valid_consecutive_closes'] >= 200
            and bool(warmup_audit['rvol'])
            and not warmup_audit['missing_intervals']
            and not warmup_audit['invalid_records']
        ),
    }
