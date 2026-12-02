"""Fail-closed connection-health gate for authenticated live projections."""
from datetime import datetime, timezone
import json


def verified_live_health(store, now=None):
    """Return false unless current durable health has explicit verification.

    A missing/unreadable marker, failed callback, expired lease, or future
    heartbeat must never authorize a current live signal. This helper does not
    assert connection health; the runtime owner must supply verified evidence.
    """
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None: raise ValueError('aware evaluation time required')
    row=store.db.execute("SELECT payload FROM records WHERE kind='feed_health' AND id='current'").fetchone()
    if not row: return False
    try:
        data=json.loads(row[0])
        heartbeat=datetime.fromisoformat(data['heartbeat_at'].replace('Z','+00:00'))
        until=datetime.fromisoformat(data['valid_until'].replace('Z','+00:00'))
        if heartbeat.tzinfo is None or until.tzinfo is None: return False
        return (data.get('state')=='CONNECTED' and data.get('verified') is True
                and data.get('gap_persistence_ok') is True and 0 < (until-heartbeat).total_seconds() <= 120
                and heartbeat<=now<until)
    except (ValueError,KeyError,TypeError,AttributeError):
        return False
