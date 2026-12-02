from argus.storage import Store
from argus.technical_service import query
from datetime import datetime, timezone


def test_filters_sort_and_history_from_persistence(tmp_path):
    path=tmp_path/'db.sqlite'
    with Store(path) as store:
        with store.transaction():
            store.put_record('technical_state','1',{'instrument_id':'A','timeframe':'5m','trend':{'5/20':'BULLISH','50/200':'BULLISH'},'rvol':'1.7','opportunity':True,'status':'VALID','data_mode':'SYNTHETIC','available_at':datetime.now(timezone.utc).isoformat()})
            store.put_record('technical_state','2',{'instrument_id':'B','timeframe':'1d','trend':{'5/20':'BEARISH','50/200':'BULLISH'},'rvol':'0.9','opportunity':False,'status':'STALE','data_mode':'SYNTHETIC'})
            store.put_record('technical_history','3',{'instrument_id':'A','timeframe':'5m','action':'EMIT'})
    assert query(path,timeframe='5m',short_trend='BULLISH',min_rvol='1.5',opportunity=True)['total']==1
    assert query(path,status='STALE')['records'][0]['instrument_id']=='B'
    assert query(path,order_by='rvol',descending=True,limit=1)['records'][0]['instrument_id']=='A'
    assert query(path,kind='history',instrument='A')['total']==1
