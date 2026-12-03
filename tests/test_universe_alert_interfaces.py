from datetime import datetime, timezone

from fastapi.testclient import TestClient

from argus.alerts import emit_alert, query_alerts
from argus.api import create_app
from argus.storage import Store


def test_snapshot_members_sectors_and_mappings_are_persisted_and_paginated(tmp_path):
    path = tmp_path / 'universe.sqlite'
    with Store(path) as store:
        with store.transaction():
            store.put_instrument({'id': 'A', 'sector': 'Technology'})
            store.put_instrument({'id': 'B', 'sector': 'Banking'})
            store.put_snapshot({'id': 'one', 'observed_at': '2024-01-01T00:00:00Z'}, ['A'])
            store.put_snapshot({'id': 'two', 'observed_at': '2025-01-01T00:00:00Z'}, ['A', 'B'])
            store.put_mapping({'id': 'm1', 'instrument_id': 'A', 'provider': 'upstox', 'status': 'MATCHED',
                               'provider_key': 'https://example.invalid/?token=SECRET_TEST', 'access_token': 'SECRET_TEST'})
            store.put_mapping({'id': 'm2', 'instrument_id': 'B', 'provider': 'other', 'status': 'UNMATCHED'})
    with TestClient(create_app(path), base_url='http://127.0.0.1:8000') as client:
        snapshots = client.get('/api/v1/universe/snapshots', params={'limit': 1}).json()
        assert snapshots['total'] == 2 and snapshots['records'][0]['id'] == 'two'
        members = client.get('/api/v1/universe/snapshots/two/members', params={'limit': 1, 'offset': 1}).json()
        assert members['total'] == 2 and members['records'][0]['id'] == 'B'
        assert client.get('/api/v1/universe/snapshots/one/members').json()['total'] == 1
        assert client.get('/api/v1/universe/snapshots/missing/members').status_code == 404
        assert client.get('/api/v1/universe/snapshots/two/members?limit=0').status_code == 422
        assert client.get('/api/v1/sectors').json()['records'] == [
            {'sector': 'Banking', 'instrument_count': 1}, {'sector': 'Technology', 'instrument_count': 1}]
        mapped = client.get('/api/v1/mappings', params={'provider': 'UPSTOX', 'status': 'matched'}).json()
        assert mapped['total'] == 1 and mapped['records'][0]['instrument_id'] == 'A'
        assert mapped['records'][0]['provider_key'] is None and 'SECRET_TEST' not in str(mapped)
        assert client.get('/api/v1/mappings?offset=-1').status_code == 422


def test_alert_detail_resolves_older_records_and_respects_visibility(tmp_path):
    path = tmp_path / 'alerts.sqlite'
    now = datetime.now(timezone.utc)
    with Store(path) as store:
        with store.transaction():
            alerts = [emit_alert(store, alert_type='PROVIDER_DISCONNECT', source_kind='feed',
                                 source_id=str(i), timestamp=now, message='Disconnected') for i in range(501)]
    with TestClient(create_app(path), base_url='http://127.0.0.1:8000') as client:
        oldest = alerts[0]['id']
        assert client.get('/api/v1/alerts', params={'limit': 500}).json()['total'] == 501
        assert query_alerts(path, alert_id=None, limit=500) == query_alerts(path, limit=500)
        assert client.get('/api/v1/alerts/' + oldest).json()['record']['id'] == oldest
        assert client.get('/api/v1/alerts/missing').status_code == 404
        config = client.get('/api/v1/settings').json()['config']
        config['hidden_alert_categories'] = ['PROVIDER_DISCONNECT']
        assert client.put('/api/v1/settings', json=config).status_code == 200
        assert client.get('/api/v1/alerts/' + oldest).status_code == 404
