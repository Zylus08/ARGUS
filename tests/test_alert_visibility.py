from datetime import datetime, timezone
import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from argus.alerts import acknowledge_alert_record, emit_alert, query_alerts
from argus.api import create_app
from argus.config import AppConfig
from argus.settings import save_settings
from argus.storage import Store


def test_visibility_settings_preserve_alert_history_and_acknowledgements(tmp_path):
    with Store(tmp_path / 'alerts.sqlite') as store:
        now = datetime.now(timezone.utc)
        persisted = emit_alert(store, alert_type='PROVIDER_DISCONNECT', source_kind='feed',
                               source_id='episode-1', timestamp=now, message='Disconnected')
        with store.transaction():
            store.put_record('technical_history', 'history-1', {
                'action': 'EMIT', 'object_type': 'EVENT', 'instrument_id': 'A',
                'timeframe': '1d', 'cause': {'as_of': now.isoformat()},
            })
        assert query_alerts(store)['total'] == 2
        config = AppConfig(hidden_alert_categories=['PROVIDER_DISCONNECT', 'FRESH_TECHNICAL_CROSSOVER'])
        save_settings(store, config)
        assert query_alerts(store)['total'] == 0
        assert query_alerts(store, alert_type='PROVIDER_DISCONNECT')['total'] == 0
        acknowledge_alert_record(store, persisted['id'])
        assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='alert_event'").fetchone()[0] == 1
        save_settings(store, AppConfig())
        restored = query_alerts(store)
        assert restored['total'] == 2
        assert next(r for r in restored['records'] if r['id'] == persisted['id'])['acknowledged']


def test_visibility_validation_and_default_fingerprint_compatibility():
    with pytest.raises(ValidationError):
        AppConfig(hidden_alert_categories=['NOT_AN_ALERT'])
    with pytest.raises(ValidationError):
        AppConfig(hidden_alert_categories=['PROVIDER_RECOVERY', 'PROVIDER_RECOVERY'])
    cfg = AppConfig()
    payload = cfg.model_dump(mode='json')
    del payload['hidden_alert_categories']
    del payload['screening']['weighted_score_min']
    del payload['screening']['metric_criteria']
    del payload['beta']
    del payload['market_cap']
    old = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()
    assert cfg.fingerprint() == old
    assert AppConfig(hidden_alert_categories=['PROVIDER_RECOVERY']).fingerprint() != old


def test_http_settings_hide_and_restore_persisted_alerts(tmp_path):
    path = tmp_path / 'http.sqlite'
    with Store(path) as store:
        alert = emit_alert(store, alert_type='PROVIDER_RECOVERY', source_kind='feed',
                           source_id='episode-2', timestamp=datetime.now(timezone.utc), message='Recovered')
    with TestClient(create_app(path), base_url='http://127.0.0.1:8000') as client:
        config = client.get('/api/v1/settings').json()['config']
        config['hidden_alert_categories'] = ['PROVIDER_RECOVERY']
        assert client.put('/api/v1/settings', json=config).status_code == 200
        assert client.get('/api/v1/alerts').json()['total'] == 0
        config['hidden_alert_categories'] = []
        assert client.put('/api/v1/settings', json=config).status_code == 200
        assert any(r['id'] == alert['id'] for r in client.get('/api/v1/alerts').json()['records'])
