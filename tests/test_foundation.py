import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
import pytest
import httpx
from argus.api import create_app
from argus.coverage import audit, stratified_sample
from argus.historical import ingest, partition_range, validate_candle, warmup_status
from argus.storage import Store


def candle(**overrides):
    data = {'instrument_id':'one', 'timeframe':'5m', 'session_id':'s1', 'start':'2025-01-01T03:45:00+00:00',
            'end':'2025-01-01T03:50:00+00:00', 'available_at':'2025-01-01T03:50:00+00:00',
            'open':10, 'high':12, 'low':9, 'close':11, 'volume':100, 'source':'fixture',
            'data_mode':'SYNTHETIC', 'adjustment_basis':'unadjusted_fixture', 'revision':0, 'finalized':True}
    return {**data, **overrides}


def test_candles_and_warmup():
    assert validate_candle(candle())
    for changes in ({'high':8}, {'volume':-1}, {'close':float('nan')}, {'start':'2025-01-01T00:00:00'}, {'available_at':'2025-01-01T03:49:00+00:00'}):
        with pytest.raises(ValueError): validate_candle(candle(**changes))
    assert not warmup_status(200)['first_50_200_cross']
    assert warmup_status(201)['first_50_200_cross']
    start=datetime(2025,1,1,tzinfo=timezone.utc)
    windows=list(partition_range(start,start+timedelta(days=11),5))
    assert len(windows)==3 and windows[0][1]==windows[1][0] and windows[-1][1]==start+timedelta(days=11)


def test_storage_idempotence_atomicity_restart_revision(tmp_path):
    path=tmp_path/'db.sqlite'
    db=Store(path)
    with db.transaction(): db.put_instrument({'id':'one','data_mode':'SYNTHETIC'})
    assert ingest(db,[candle(),candle()]) == {'inserted':1,'duplicates':1}
    with db.transaction(): db.put_candle(candle(revision=1,close=10))
    with pytest.raises(ValueError):
        with db.transaction():
            db.put_candle(candle(revision=2))
            db.put_candle(candle(revision=0,close=10))
    assert db.count('candles')==2
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction(): db.put_snapshot({'id':'s','observed_at':'2025-01-01T00:00:00Z'}, ['missing'])
    assert db.count('snapshots')==0
    with db.transaction(): db.put_snapshot({'id':'s','observed_at':'2025-01-01T00:00:00Z'}, ['one'])
    with db.transaction(): db.put_instrument({'id':'two','data_mode':'SYNTHETIC'})
    with pytest.raises(ValueError):
        with db.transaction(): db.put_snapshot({'id':'s','observed_at':'2025-01-01T00:00:00Z'}, ['one','two'])
    db.close()
    db=Store(path)
    assert db.count('memberships')==1 and db.count('candles')==2
    db.close()


def test_coverage_is_conservative():
    instruments=[{'id':'a','sector':'bank','mode':'SYNTHETIC','audit_categories':['bank']}]
    obs=[{'instrument_id':'a','field':'revenue','value':100+i,'state':'VALID','frequency':'annual',
          'basis':'consolidated','period_end':f'{2019+i}-03-31','unit':'crore','currency':'INR',
          'available_at':None,'revision':None,'endpoint':'synthetic'} for i in range(6)]
    result=audit(instruments,obs)
    rev=next(x for x in result['rows'] if x['metric']=='revenue_cagr')
    assert rev['six_endpoint_five_year_cagr'] and not rev['point_in_time_eligible']
    assert next(x for x in result['rows'] if x['metric']=='debt_equity')['computability']=='UNSUPPORTED'
    assert stratified_sample(instruments)['bank']=='a'
    assert not audit(instruments,obs[:-1])['rows'][4]['six_endpoint_five_year_cagr']
    assert not audit(instruments,[obs[0],obs[5]])['rows'][4]['six_endpoint_five_year_cagr']


def test_api_fixture_and_routes(tmp_path):
    path=tmp_path/'api.sqlite'
    async def check():
        app=create_app(path)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://localhost') as client:
                assert (await client.get('/health')).json()['data_mode']=='UNAVAILABLE'
                assert (await client.get('/api/v1/system/status')).json()['counts']['instruments']==0
                assert (await client.get('/api/v1/instruments/missing')).status_code==404
                assert (await client.get('/api/v1/universe/coverage')).json()['authentic_reconciliation']=='UNVERIFIED'
                assert (await client.post('/api/v1/orders')).status_code==404
    asyncio.run(check())
