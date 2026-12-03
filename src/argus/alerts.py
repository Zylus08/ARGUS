"""Unified, deduplicated in-app alert persistence and querying."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

from argus.storage import Store
from argus.config import AppConfig

ALERT_CATEGORIES = (
    'NEW_COMBINED_OPPORTUNITY',
    'FRESH_TECHNICAL_CROSSOVER',
    'WATCHLIST_OPPORTUNITY',
    'STALE_DATA_WARNING',
    'PROVIDER_DISCONNECT',
    'PROVIDER_RECOVERY',
    'EXPIRED_OPPORTUNITY',
    'RETRACTED_OPPORTUNITY',
)


def _aware_utc(value: Any, label: str = 'timestamp') -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f'aware {label} required')
    return value.astimezone(timezone.utc)


def _parse_timestamp_sort(value: Any) -> tuple[int, float]:
    if not value:
        return (0, 0.0)
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (1, dt.astimezone(timezone.utc).timestamp())
    except (ValueError, TypeError):
        return (0, 0.0)


def emit_alert(
    store: Store,
    *,
    alert_type: str,
    instrument_id: str | None = None,
    timeframe: str | None = None,
    source_kind: str,
    source_id: str,
    timestamp: datetime | str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically hash alert identity and insert idempotently into records(kind='alert_event')."""
    if alert_type not in ALERT_CATEGORIES:
        raise ValueError(f'unsupported alert_type: {alert_type!r}')
    if not isinstance(source_kind, str) or not source_kind.strip():
        raise ValueError('source_kind must be a nonempty string')
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError('source_id must be a nonempty string')

    ts = _aware_utc(timestamp, 'timestamp')
    identity_payload = {
        'alert_type': alert_type,
        'source_kind': source_kind,
        'source_id': source_id,
        'instrument_id': instrument_id,
        'timeframe': timeframe,
    }
    alert_id = hashlib.sha256(store._json(identity_payload).encode('utf-8')).hexdigest()
    payload = {
        'id': alert_id,
        'alert_id': alert_id,
        'alert_type': alert_type,
        'instrument_id': instrument_id,
        'timeframe': timeframe,
        'source_kind': source_kind,
        'source_id': source_id,
        'timestamp': ts.isoformat(),
        'message': str(message),
        'details': dict(details) if details is not None else {},
    }

    encoded = store._json(payload)

    def _write() -> bool:
        cur = store.db.execute(
            "INSERT OR IGNORE INTO records(kind,id,payload) VALUES('alert_event',?,?)",
            (alert_id, encoded),
        )
        return cur.rowcount > 0

    if store.db.in_transaction:
        created = _write()
    else:
        with store.transaction():
            created = _write()

    if not created:
        row = store.db.execute(
            "SELECT payload FROM records WHERE kind='alert_event' AND id=?",
            (alert_id,),
        ).fetchone()
        existing = json.loads(row[0]) if row else payload
        return {**existing, 'created': False}
    return {**payload, 'created': True}


def _read_alerts_from_store(
    db: Store,
    *,
    acknowledged: bool | None = None,
    alert_type: str | None = None,
    instrument: str | None = None,
    search: str | None = None,
    alert_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    acknowledgements = {x[0] for x in db.db.execute("SELECT id FROM records WHERE kind='alert_ack'")}
    alert_events = [
        (row[0], json.loads(row[1]))
        for row in db.db.execute("SELECT id, payload FROM records WHERE kind='alert_event' ORDER BY rowid DESC")
    ]
    tech_entries = [
        (row[0], json.loads(row[1]))
        for row in db.db.execute("SELECT id, payload FROM records WHERE kind='technical_history' ORDER BY rowid DESC")
    ]

    items: list[dict[str, Any]] = []
    represented_sources: set[tuple[str, str]] = set()

    for identity, entry in alert_events:
        resolved_type = entry.get('alert_type') or entry.get('event_type') or 'UNKNOWN'
        resolved_ts = (
            entry.get('timestamp')
            or entry.get('as_of')
            or (entry.get('cause') or {}).get('available_at')
            or (entry.get('cause') or {}).get('as_of')
        )
        src_kind = entry.get('source_kind')
        src_id = entry.get('source_id')
        if src_kind and src_id:
            represented_sources.add((str(src_kind), str(src_id)))
        details = entry.get('details') if isinstance(entry.get('details'), dict) else entry
        if isinstance(details, dict) and details.get('technical_history_id'):
            represented_sources.add(('technical_history', str(details['technical_history_id'])))

        is_ack = identity in acknowledgements
        items.append({
            'id': identity,
            'alert_id': entry.get('alert_id') or identity,
            'alert_type': resolved_type,
            'instrument_id': entry.get('instrument_id'),
            'timeframe': entry.get('timeframe'),
            'source_kind': src_kind or 'alert_event',
            'source_id': src_id or identity,
            'action': entry.get('action') or resolved_type,
            'object_type': entry.get('object_type'),
            'timestamp': resolved_ts,
            'message': entry.get('message') or '',
            'acknowledged': is_ack,
            'details': details,
        })

    tech_type_map = {
        'EMIT': 'FRESH_TECHNICAL_CROSSOVER',
        'RETRACT': 'RETRACTED_OPPORTUNITY',
    }
    for identity, entry in tech_entries:
        action = entry.get('action')
        if action not in tech_type_map:
            continue
        if ('technical_history', identity) in represented_sources:
            continue
        is_ack = identity in acknowledgements
        mapped_type = tech_type_map[action]
        cause = entry.get('cause') or {}
        ts = cause.get('available_at') or cause.get('as_of')
        obj_type = entry.get('object_type')
        iid = entry.get('instrument_id')
        tf = entry.get('timeframe')
        items.append({
            'id': identity,
            'alert_id': identity,
            'alert_type': mapped_type,
            'instrument_id': iid,
            'timeframe': tf,
            'source_kind': 'technical_history',
            'source_id': identity,
            'action': action,
            'object_type': obj_type,
            'timestamp': ts,
            'message': f"{action} {obj_type or 'SIGNAL'} for {iid or 'unknown'} ({tf or '-'})",
            'acknowledged': is_ack,
            'details': entry,
        })

    filtered: list[dict[str, Any]] = []
    saved = db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
    config = AppConfig.model_validate_json(saved[0]) if saved else AppConfig()
    hidden = set(config.hidden_alert_categories)
    search_cf = search.casefold() if search else None
    type_cf = alert_type.casefold() if alert_type else None
    for item in items:
        if alert_id is not None and item['id'] != alert_id:
            continue
        if item.get('alert_type') in hidden:
            continue
        if acknowledged is not None and item['acknowledged'] != acknowledged:
            continue
        if type_cf and str(item.get('alert_type') or '').casefold() != type_cf:
            continue
        if instrument and item.get('instrument_id') != instrument:
            continue
        if search_cf:
            haystack = ' '.join(
                str(part)
                for part in (
                    item.get('instrument_id') or '',
                    item.get('timeframe') or '',
                    item.get('alert_type') or '',
                    item.get('message') or '',
                    item.get('action') or '',
                )
            ).casefold()
            if search_cf not in haystack:
                continue
        filtered.append(item)

    indexed = list(enumerate(filtered))
    indexed.sort(
        key=lambda pair: (*_parse_timestamp_sort(pair[1].get('timestamp')), -pair[0]),
        reverse=True,
    )
    ordered = [pair[1] for pair in indexed]

    return {
        'total': len(ordered),
        'limit': limit,
        'offset': offset,
        'records': ordered[offset:offset + limit],
        'limitations': [
            'Alerts are derived from persisted alert_event and technical_history records',
            'No external notification delivery',
        ],
    }


def query_alerts(
    path: str | Path | Store,
    *,
    acknowledged: bool | None = None,
    alert_type: str | None = None,
    instrument: str | None = None,
    search: str | None = None,
    alert_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Query unified deduplicated alerts from alert_event and technical_history."""
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError('invalid pagination')
    if isinstance(path, Store):
        return _read_alerts_from_store(
            path,
            acknowledged=acknowledged,
            alert_type=alert_type,
            instrument=instrument,
            search=search,
            alert_id=alert_id,
            limit=limit,
            offset=offset,
        )
    with Store(path) as db:
        return _read_alerts_from_store(
            db,
            acknowledged=acknowledged,
            alert_type=alert_type,
            instrument=instrument,
            search=search,
            alert_id=alert_id,
            limit=limit,
            offset=offset,
        )


def acknowledge_alert_record(store: Store, alert_id: str) -> dict[str, Any]:
    """Acknowledge an alert present in alert_event or technical_history idempotently."""
    exists = store.db.execute(
        "SELECT 1 FROM records WHERE kind IN ('alert_event', 'technical_history') AND id=?",
        (alert_id,),
    ).fetchone()
    if not exists:
        raise KeyError(f'Alert not found: {alert_id}')

    def _write() -> None:
        store.db.execute(
            "INSERT OR IGNORE INTO records(kind,id,payload) VALUES('alert_ack',?,'{}')",
            (alert_id,),
        )

    if store.db.in_transaction:
        _write()
    else:
        with store.transaction():
            _write()
    return {'id': alert_id, 'acknowledged': True}
