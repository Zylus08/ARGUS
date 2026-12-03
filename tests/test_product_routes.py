"""Tests endpoint functions and schema; these are not HTTP transport tests."""
from argus.api import create_app, WatchlistInput
from argus.config import AppConfig


def test_frontend_response_requires_revalidation(tmp_path):
    from fastapi.testclient import TestClient
    with TestClient(create_app(tmp_path/'cache.sqlite'), base_url='http://127.0.0.1') as client:
        response = client.get('/app/')
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-cache'


def test_local_product_routes_without_http_transport(tmp_path):
    app=create_app(tmp_path/'app.sqlite')
    routes={route.path:route.endpoint for route in app.routes if hasattr(route,'endpoint') and hasattr(route,'methods')}
    # Several methods share a path; identify them by method explicitly.
    def endpoint(path, method):
        return next(r.endpoint for r in app.routes if getattr(r,'path',None)==path and method in getattr(r,'methods',set()))
    put=endpoint('/api/v1/watchlists/{name}','PUT')
    get=endpoint('/api/v1/watchlists','GET')
    assert put('Research',WatchlistInput(instruments=['X','X','Y']))['instruments']==['X','Y']
    assert get()['records'][0]['name']=='Research'
    settings=endpoint('/api/v1/settings','PUT')(AppConfig())
    assert settings['fingerprint']==endpoint('/api/v1/settings','GET')()['fingerprint']
    assert '/api/v1/fundamental/scanner' in app.openapi()['paths']
    assert '/api/v1/opportunities' in app.openapi()['paths']
    from argus.storage import Store
    with Store(tmp_path/'app.sqlite') as db:
        with db.transaction():
            db.put_record('technical_history','alert1',{'action':'EMIT','object_type':'EVENT','instrument_id':'A','timeframe':'1d','cause':{'as_of':'2024-01-01T00:00:00Z'}})
    alerts=endpoint('/api/v1/alerts','GET')
    # Call directly with ordinary values; Query defaults belong to FastAPI's HTTP layer.
    assert alerts(None,100,0)['total']==1
    ack=endpoint('/api/v1/alerts/{alert_id}/acknowledge','POST')
    assert ack('alert1')['acknowledged'] and ack('alert1')['acknowledged']
    assert alerts(True,100,0)['records'][0]['id']=='alert1'
    openapi=app.openapi()['paths']
    for expected in ('/api/v1/opportunities/sync','/api/v1/opportunities/{opportunity_id}',
                     '/api/v1/settings/history','/api/v1/data/coverage','/api/v1/data/quality','/api/v1/providers'):
        assert expected in openapi
