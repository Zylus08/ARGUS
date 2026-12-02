from fastapi.testclient import TestClient
from argus.api import create_app


def test_watchlist_create_rename_conflict_and_delete_survive_restart(tmp_path):
    path=tmp_path/'app.sqlite'
    with TestClient(create_app(path),base_url='http://localhost') as client:
        assert client.put('/api/v1/watchlists/Research',json={'instruments':['A','B']}).status_code==200
        assert client.put('/api/v1/watchlists/Other',json={'instruments':['C']}).status_code==200
        assert client.post('/api/v1/watchlists/Research/rename',json={'name':'Other'}).status_code==409
        lists={row['name']:row['instruments'] for row in client.get('/api/v1/watchlists').json()['records']}
        assert lists=={'Research':['A','B'],'Other':['C']}
        assert client.post('/api/v1/watchlists/Research/rename',json={'name':'Long term'}).status_code==200
        assert client.put('/api/v1/watchlists/Long%20term',json={'instruments':['B','D']}).status_code==200
        assert client.delete('/api/v1/watchlists/Other').status_code==200
    with TestClient(create_app(path),base_url='http://localhost') as client:
        assert client.get('/api/v1/watchlists').json()['records']==[{'name':'Long term','instruments':['B','D']}]
