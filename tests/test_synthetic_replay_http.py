"""Replay cannot be requested against an arbitrary or mixed-source database."""
from fastapi.testclient import TestClient

from argus.api import create_app
from argus.storage import Store


def test_replay_requires_explicit_all_synthetic_demo(tmp_path):
    path=tmp_path/'demo.sqlite'
    with Store(path) as store:
        with store.transaction():
            store.put_instrument({'id':'A','data_mode':'SYNTHETIC'})
    with TestClient(create_app(path),base_url='http://localhost') as client:
        url='/api/v1/fundamental/scanner?as_of=2025-01-01T00:00:00Z'
        assert client.get(url).status_code==403
        with Store(path) as store:
            with store.transaction():
                store.put_record('demo_strategy','current',{'evaluation_at':'2025-01-01T00:00:00Z'})
        response=client.get(url)
        assert response.status_code==200 and response.json()['evaluation_mode']=='SYNTHETIC_REPLAY'
        assert client.get('/api/v1/fundamental/scanner?as_of=2025-01-01T00:00:00').status_code==422
        with Store(path) as store:
            with store.transaction():
                store.put_record('fundamental_snapshot','B',{'instrument_id':'B','data_mode':'AUTHORIZED_HISTORICAL'})
        assert client.get(url).status_code==403
