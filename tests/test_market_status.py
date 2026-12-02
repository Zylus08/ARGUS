from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from argus.api import create_app
from argus.market_status import market_session_status
from argus.storage import Store
from argus.temporal import fixture_calendar


def test_market_status_uses_calendar_and_rejects_ambiguity(tmp_path):
    path = tmp_path / 'calendar.sqlite'
    day = date(2024, 1, 2)
    session = fixture_calendar(day, day)[0]
    opened = datetime(2024, 1, 2, 10, 0, tzinfo=ZoneInfo('Asia/Kolkata'))
    closed = datetime(2024, 1, 2, 16, 0, tzinfo=ZoneInfo('Asia/Kolkata'))
    with Store(path) as store:
        assert market_session_status(store, now=opened)['status'] == 'UNAVAILABLE'
        with store.transaction():
            store.put_record('market_session', session.session_id, session.model_dump(mode='json'))
        active = market_session_status(store, now=opened)
        assert (active['status'], active['data_mode'], active['verification']) == ('OPEN', 'SYNTHETIC', 'UNVERIFIED')
        assert market_session_status(store, now=closed)['status'] == 'CLOSED'
        with store.transaction():
            store.put_record('market_session', 'conflicting', session.model_dump(mode='json'))
        assert market_session_status(store, now=opened)['reason'].startswith('Ambiguous')


def test_session_status_is_exposed_through_system_http(tmp_path):
    path = tmp_path / 'http.sqlite'
    local_day = datetime.now(timezone.utc).astimezone(ZoneInfo('Asia/Kolkata')).date()
    session = fixture_calendar(local_day, local_day)[0]
    with Store(path) as store:
        with store.transaction():
            store.put_record('market_session', session.session_id, session.model_dump(mode='json'))
    with TestClient(create_app(path), base_url='http://127.0.0.1:8000') as client:
        result = client.get('/api/v1/system/status')
    assert result.status_code == 200
    status = result.json()['market_session']
    assert status['status'] in ('OPEN', 'CLOSED')
    assert status['data_mode'] == 'SYNTHETIC' and status['verification'] == 'UNVERIFIED'
