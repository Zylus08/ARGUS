"""Conservative session status derived only from persisted calendar records."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from .domain import MarketSession


def market_session_status(store, *, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('session status requires an aware time')
    matches = []
    rows = store.db.execute("SELECT payload FROM records WHERE kind='market_session'")
    for (payload,) in rows:
        try:
            session = MarketSession.model_validate_json(payload)
        except (ValidationError, ValueError):
            return {'status': 'UNAVAILABLE', 'reason': 'Invalid persisted calendar record'}
        if (session.exchange == 'NSE' and session.instrument_id is None
                and session.trading_date == now.astimezone(ZoneInfo(session.timezone)).date()):
            matches.append(session)
    if not matches:
        return {'status': 'UNAVAILABLE', 'reason': 'No persisted exchange-wide session for this date'}
    if len(matches) != 1:
        return {'status': 'UNAVAILABLE', 'reason': 'Ambiguous persisted exchange-wide sessions'}
    session = matches[0]
    phase = next((p for p in session.phases if p.start <= now < p.end), None)
    return {
        'status': 'OPEN' if phase is not None and phase.trading else 'CLOSED',
        'phase': phase.name if phase else None,
        'exchange': session.exchange,
        'trading_date': session.trading_date.isoformat(),
        'calendar_version': session.calendar_version,
        'data_mode': session.provenance.data_mode.value,
        'verification': session.provenance.verification.value,
        'source': session.provenance.source,
        'observed_at': now.astimezone(timezone.utc).isoformat(),
    }
