from argus.product import fundamentals, opportunities
from argus.storage import Store
from argus.config import AppConfig
from argus.financial_fixtures import synthetic_universe, SYNTHETIC_AS_OF
from argus.fundamental import compute_metrics, strict_screen
from datetime import datetime, timezone


def test_product_reads_real_persisted_records_and_never_uses_future(tmp_path):
    path=tmp_path/'product.sqlite'
    technical={'available_at':'2024-01-01T10:00:00Z','status':'VALID','data_mode':'SYNTHETIC',
               'trend':{'50/200':'BULLISH'},'volume_confirmation':'CONFIRMED',
               'events':[{'pair':'5/20','direction':'BULLISH','event_id':'one'}]}
    with Store(path) as db:
        with db.transaction():
            db.put_record('technical_state','A',{'instrument_id':'A','timeframe':'1d','as_of':'2024-01-01T10:01:00Z',
                'snapshot':technical,'active_opportunities':{'x':{'signal':technical,'lifecycle_status':'ACTIVE'}}})
            db.put_record('fundamental_snapshot','A',{'instrument_id':'A','as_of':'2025-01-01T00:00:00Z','screen':{'verdict':'PASS'}})
    assert fundamentals(path)['total']==1
    when=datetime(2024,1,1,10,1,tzinfo=timezone.utc)
    assert opportunities(path,mode='technical',evaluation_at=when)['records'][0]['result']=='MATCH'
    assert opportunities(path,mode='technical')['records'][0]['result']=='INSUFFICIENT_DATA'
    result=opportunities(path,mode='combined',evaluation_at=when)['records'][0]
    assert result['result']=='INSUFFICIENT_DATA'
    assert result['fundamental'] is None


def test_fundamental_screen_uses_saved_configuration(tmp_path):
    path=tmp_path/'config.sqlite'
    case=synthetic_universe(1)[0]
    snapshot=compute_metrics(case['observations'],as_of=SYNTHETIC_AS_OF,sector=case['sector'])
    with Store(path) as db:
        with db.transaction():
            db.put_record('fundamental_snapshot',case['id'],{**snapshot,'instrument_id':case['id'],'screen':strict_screen(snapshot)})
            config=AppConfig()
            config.screening.roce_percent_gt=20
            db.put_record('settings','current',config.model_dump(mode='json'))
    result=fundamentals(path)['records'][0]
    criterion=next(c for c in result['screen']['criteria'] if c['metric']=='roce')
    assert criterion['threshold']=='20.0' and result['configuration_fingerprint']==config.fingerprint()
    assert result['ranking']['state']=='UNAVAILABLE'


def test_fundamental_only_identity_and_decision_time_are_instrument_specific(tmp_path):
    path=tmp_path/'identities.sqlite'
    with Store(path) as db:
        with db.transaction():
            for name in ('A','B'):
                db.put_record('fundamental_snapshot',name,{'instrument_id':name,
                    'as_of':'2024-01-01T00:00:00Z','screen':{'verdict':'PASS'}})
    when=datetime(2024,2,1,tzinfo=timezone.utc)
    records=opportunities(path,mode='fundamental',evaluation_at=when)['records']
    assert len({row['id'] for row in records})==2
    assert all(row['decision_at']==when.isoformat() for row in records)
    later=opportunities(path,mode='fundamental',evaluation_at=datetime(2024,2,2,tzinfo=timezone.utc))['records']
    assert [row['id'] for row in later]==[row['id'] for row in records]
