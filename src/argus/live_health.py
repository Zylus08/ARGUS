"""Fail-closed connection-health gate for authenticated live projections."""
from datetime import datetime, timezone
import hashlib
import json


def _aware_utc(value, label='timestamp'):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f'aware {label} required')
    return value.astimezone(timezone.utc)


def _upsert_health(store, payload):
    encoded = store._json(payload)
    sql = (
        "INSERT INTO records(kind,id,payload) VALUES('feed_health','current',?) "
        "ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload"
    )
    if store.db.in_transaction:
        store.db.execute(sql, (encoded,))
    else:
        with store.transaction():
            store.db.execute(sql, (encoded,))


def verified_live_health(store, now=None, *, require_owner=False):
    """Return false unless current durable health has explicit verification.

    A missing/unreadable marker, active feed_gap, failed callback, expired lease,
    or future heartbeat must never authorize a current live signal. This helper does
    not assert connection health; the runtime owner must supply verified evidence.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('aware evaluation time required')
    gap_row = store.db.execute("SELECT 1 FROM records WHERE kind='feed_gap' LIMIT 1").fetchone()
    if gap_row is not None:
        return False
    row = store.db.execute("SELECT payload FROM records WHERE kind='feed_health' AND id='current'").fetchone()
    if not row:
        return False
    try:
        data = json.loads(row[0])
        heartbeat = datetime.fromisoformat(data['heartbeat_at'].replace('Z', '+00:00'))
        until = datetime.fromisoformat(data['valid_until'].replace('Z', '+00:00'))
        if heartbeat.tzinfo is None or until.tzinfo is None:
            return False
        if require_owner:
            from argus.live_owner import owner_is_running
            if (data.get('data_mode') != 'AUTHORIZED_LIVE' or not data.get('owner_token')
                    or not owner_is_running(store.path,data['owner_token'])):
                return False
        return (
            data.get('state') == 'CONNECTED'
            and data.get('verified') is True
            and data.get('gap_persistence_ok') is True
            and 0 < (until - heartbeat).total_seconds() <= 120
            and heartbeat <= now < until
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def write_feed_health(
    store,
    *,
    state,
    verified,
    gap_persistence_ok,
    heartbeat_at,
    valid_until=None,
    provider='upstox',
    subscriptions=(),
    last_event_at=None,
    last_error=None,
    data_mode='UNAVAILABLE',
):
    """Atomically persist the current durable feed_health record."""
    if not isinstance(state, str) or not state.strip():
        raise ValueError('health state is required')
    if type(verified) is not bool or type(gap_persistence_ok) is not bool:
        raise ValueError('verified and gap_persistence_ok must be booleans')
    heartbeat = _aware_utc(heartbeat_at, 'heartbeat_at')
    until = _aware_utc(valid_until, 'valid_until') if valid_until is not None else None
    if until is not None and until <= heartbeat:
        raise ValueError('valid_until must follow heartbeat_at')
    event_ts = _aware_utc(last_event_at, 'last_event_at') if last_event_at is not None else None
    payload = {
        'state': state,
        'verified': verified,
        'gap_persistence_ok': gap_persistence_ok,
        'heartbeat_at': heartbeat.isoformat(),
        'valid_until': until.isoformat() if until is not None else None,
        'provider': str(provider or 'upstox'),
        'subscriptions': list(subscriptions),
        'last_event_at': event_ts.isoformat() if event_ts is not None else None,
        'last_error': str(last_error) if last_error is not None else None,
        'data_mode': str(data_mode or 'UNAVAILABLE'),
        'owner_token': getattr(store,'live_owner_token',None),
    }
    _upsert_health(store, payload)
    return payload


def mark_gap_persistence_failure(store, *, reason='Gap persistence failed', now=None):
    """Persist fail-closed stale health and a durable feed_issue on gap storage error."""
    ts = _aware_utc(now or datetime.now(timezone.utc), 'timestamp')
    existing = {}
    row = store.db.execute("SELECT payload FROM records WHERE kind='feed_health' AND id='current'").fetchone()
    if row:
        try:
            parsed = json.loads(row[0])
            if isinstance(parsed, dict):
                existing = parsed
        except (ValueError, TypeError):
            existing = {}

    health_payload = {
        'state': 'STALE',
        'verified': False,
        'gap_persistence_ok': False,
        'heartbeat_at': ts.isoformat(),
        'valid_until': None,
        'provider': str(existing.get('provider') or 'upstox'),
        'subscriptions': list(existing.get('subscriptions') or ()),
        'last_event_at': existing.get('last_event_at'),
        'last_error': str(reason or 'Gap persistence failed'),
        'data_mode': str(existing.get('data_mode') or 'UNAVAILABLE'),
    }
    issue_payload = {
        'code': 'GAP_PERSISTENCE_FAILURE',
        'reason': str(reason or 'Gap persistence failed'),
        'observed_at': ts.isoformat(),
        'provider': health_payload['provider'],
    }
    issue_id = hashlib.sha256(store._json(issue_payload).encode('utf-8')).hexdigest()

    def _write():
        _upsert_health(store, health_payload)
        store.put_record('feed_issue', issue_id, issue_payload)

    if store.db.in_transaction:
        _write()
    else:
        with store.transaction():
            _write()
    return health_payload


def read_feed_health(store, now=None):
    """Return durable feed health status together with verified_live and gap counts."""
    eval_now = _aware_utc(now or datetime.now(timezone.utc), 'evaluation time')
    active_gaps = store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]
    row = store.db.execute("SELECT payload FROM records WHERE kind='feed_health' AND id='current'").fetchone()
    if not row:
        return {
            'state': 'DISCONNECTED',
            'verified': False,
            'verified_live': False,
            'active_gaps': active_gaps,
            'gap_persistence_ok': False,
            'heartbeat_at': None,
            'valid_until': None,
            'provider': 'upstox',
            'subscriptions': [],
            'last_event_at': None,
            'last_error': None,
            'data_mode': 'UNAVAILABLE',
        }
    try:
        data = json.loads(row[0])
        if not isinstance(data, dict):
            raise ValueError('invalid feed_health payload')
    except (ValueError, TypeError):
        return {
            'state': 'STALE',
            'verified': False,
            'verified_live': False,
            'active_gaps': active_gaps,
            'gap_persistence_ok': False,
            'heartbeat_at': None,
            'valid_until': None,
            'provider': 'upstox',
            'subscriptions': [],
            'last_event_at': None,
            'last_error': 'Unreadable feed_health record',
            'data_mode': 'UNAVAILABLE',
        }
    verified_live = verified_live_health(store, eval_now, require_owner=data.get('data_mode')=='AUTHORIZED_LIVE')
    return {
        **{key:value for key,value in data.items() if key != 'owner_token'},
        'verified_live': verified_live,
        'active_gaps': active_gaps,
        'gap_persistence_ok': data.get('gap_persistence_ok') is True,
    }
