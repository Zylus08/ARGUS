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


def test_broader_timeframe_and_crossover_pair_direction_over_http(tmp_path):
    path=tmp_path/'broader.sqlite'
    stamp=datetime.now(timezone.utc).isoformat()
    with Store(path) as db:
        with db.transaction():
            db.put_record('technical_state','5m',{
                'instrument_id':'A','timeframe':'5m','as_of':stamp,
                'snapshot':{
                    'instrument_id':'A','timeframe':'5m','candle_end':stamp,'available_at':stamp,
                    'status':'VALID','data_mode':'SYNTHETIC','finalized':True,
                    'trend':{'50/200':'BEARISH'},'volume_confirmation':'CONFIRMED',
                    'events':[{'pair':'50/200','direction':'BEARISH','event_id':'bear-50-200'}],
                },
                'active_opportunities':{},
            })
            db.put_record('technical_state','15m',{
                'instrument_id':'A','timeframe':'15m','as_of':stamp,
                'snapshot':{
                    'instrument_id':'A','timeframe':'15m','candle_end':stamp,'available_at':stamp,
                    'status':'VALID','data_mode':'SYNTHETIC','finalized':True,
                    'trend':{'50/200':'BEARISH'},'volume_confirmation':'CONFIRMED','events':[],
                },
                'active_opportunities':{},
            })
            db.put_record('technical_state','60m',{
                'instrument_id':'A','timeframe':'60m','as_of':stamp,
                'snapshot':{
                    'instrument_id':'A','timeframe':'60m','candle_end':stamp,'available_at':stamp,
                    'status':'VALID','data_mode':'SYNTHETIC','finalized':True,
                    'trend':{'50/200':'BEARISH'},'volume_confirmation':'CONFIRMED','events':[],
                },
                'active_opportunities':{},
            })
    with TestClient(create_app(path),base_url='http://localhost') as client:
        config=client.get('/api/v1/settings').json()['config']
        config['strategies']=[{
            'name':'bear_intraday',
            'mode':'technical',
            'entry_timeframe':'5m',
            'confirmation_timeframe':'15m',
            'broader_timeframe':'60m',
            'crossover_pair':'50/200',
            'crossover_direction':'BEARISH',
            'require_crossover':True,
            'require_volume':True,
            'require_long_trend':True,
            'expiry_seconds':300,
            'enabled':True,
        }]
        assert client.put('/api/v1/settings',json=config).status_code==200
        res=client.get('/api/v1/opportunities',params={'profile':'bear_intraday'}).json()
        assert res['total']==1
        rec=res['records'][0]
        assert rec['result']=='MATCH'
        assert any(c['condition']=='bearish_crossover' and c['state']=='PASS' for c in rec['conditions'])
        assert any(c['condition']=='confirmation_timeframe' and c['state']=='PASS' for c in rec['conditions'])
        assert any(c['condition']=='broader_timeframe' and c['state']=='PASS' for c in rec['conditions'])

        # If broader_timeframe is unfinalized, it must fail closed to INSUFFICIENT_DATA
        with Store(path) as db:
            import json
            with db.transaction():
                row=json.loads(db.db.execute("SELECT payload FROM records WHERE kind='technical_state' AND id='60m'").fetchone()[0])
                row['snapshot']['finalized']=False
                db.db.execute("UPDATE records SET payload=? WHERE kind='technical_state' AND id='60m'",(json.dumps(row),))
        res2=client.get('/api/v1/opportunities',params={'profile':'bear_intraday'}).json()
        assert res2['records'][0]['result']=='INSUFFICIENT_DATA'
