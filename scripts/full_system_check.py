"""Read-only synthetic HTTP integration check against a running local ARGUS demo."""
import json
import time
from urllib.request import Request, urlopen
from argus.artifacts import write_json


def main():
    base='http://127.0.0.1:8765'
    def get(path):
        start=time.perf_counter()
        with urlopen(base+path,timeout=30) as response: data=json.load(response)
        return data,round((time.perf_counter()-start)*1000,2)
    system,sys_ms=get('/api/v1/system/status')
    coverage,_=get('/api/v1/data/coverage')
    fundamental,fund_ms=get('/api/v1/fundamental/scanner?limit=1')
    technical,tech_ms=get('/api/v1/technical/scanner?limit=1')
    combined,comb_ms=get('/api/v1/opportunities?limit=1')
    fund_search,_=get('/api/v1/fundamental/scanner?search=0499')
    tech_search,_=get('/api/v1/technical/scanner?search=0499')
    assert system['data_mode']=='SYNTHETIC'
    assert coverage['universe']['instrument_count']==500 and coverage['technical']['candle_count']==402000
    assert fundamental['total']==500 and technical['total']==2000
    assert fund_search['total']==1 and tech_search['total']==4
    body=json.dumps({'instrument_id':'SYN-FIN-0000','timeframe':'1d','holding_bars':5}).encode()
    request=Request(base+'/api/v1/backtest/run',data=body,headers={'Content-Type':'application/json','Origin':base},method='POST')
    with urlopen(request,timeout=30) as response: backtest=json.load(response)
    assert backtest['source_mode']=='SYNTHETIC'
    result={'data_mode':'SYNTHETIC','system_counts':system['counts'],'fundamental_snapshots':fundamental['total'],
            'technical_contexts':technical['total'],'combined_records':combined['total'],
            'issuer_count':coverage['universe']['instrument_count'],'issuer_candle_count':coverage['technical']['candle_count'],
            'sample_combined_result':combined['records'][0]['result'] if combined['records'] else None,
            'search_0499_fundamental':fund_search['total'],'search_0499_technical':tech_search['total'],
            'backtest_signals':backtest['signal_count'],'backtest_trades':backtest['trade_count'],
            'http_ms':{'system':sys_ms,'fundamental':fund_ms,'technical':tech_ms,'combined':comb_ms},
            'limitations':['one local synthetic run','client policies and expiry unset','not live market or exchange latency',
                           'fixture calendar unverified; no authorized provider data']}
    write_json('reports/FINAL','integration_results.json',result)
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
