from datetime import datetime, timezone
from fastapi.testclient import TestClient

from argus.api import create_app
from argus.storage import Store


def test_named_profile_configuration_and_confirmation_over_http(tmp_path):
    path=tmp_path/'app.sqlite'
    stamp=datetime.now(timezone.utc).isoformat()
    with Store(path) as db:
        with db.transaction():
            for tf in ('5m','1d'):
                snapshot={'instrument_id':'A','timeframe':tf,'candle_end':stamp,'available_at':stamp,
                          'status':'VALID','data_mode':'SYNTHETIC','trend':{'50/200':'BULLISH'},
                          'volume_confirmation':'UNCONFIRMED','events':[]}
                db.put_record('technical_state',tf,{'instrument_id':'A','timeframe':tf,'as_of':stamp,
                                                   'snapshot':snapshot,'active_opportunities':{}})
    with TestClient(create_app(path),base_url='http://localhost') as client:
        config=client.get('/api/v1/settings').json()['config']
        config['strategies']=[{'name':'intraday','mode':'technical','entry_timeframe':'5m',
            'confirmation_timeframe':'1d','require_crossover':False,'require_volume':False,
            'expiry_seconds':300,'enabled':True}]
        response=client.put('/api/v1/settings',json=config)
        assert response.status_code==200
        result=client.get('/api/v1/opportunities',params={'profile':'intraday'}).json()
        assert result['records'][0]['result']=='MATCH'
        assert result['records'][0]['strategy_profile']=='intraday'
        assert client.get('/api/v1/opportunities',params={'profile':'unknown'}).status_code==422
