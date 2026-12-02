"""Verify a running 500-instrument synthetic demonstration over loopback HTTP."""
from collections import Counter
import json
from time import perf_counter
from urllib.parse import urlencode
from urllib.request import urlopen

from argus.artifacts import write_json


def main():
    base='http://127.0.0.1:8766'
    def read(path, params=None):
        start=perf_counter()
        url=base+path+('?' + urlencode(params) if params else '')
        with urlopen(url, timeout=60) as response: value=json.load(response)
        return value, round((perf_counter()-start)*1000, 2)
    system, system_ms=read('/api/v1/system/status')
    assert system['data_mode']=='SYNTHETIC' and system['counts']['instruments']==500
    results={}
    for name,path in [('fundamental','/api/v1/fundamental/scanner'),('combined','/api/v1/opportunities')]:
        records=[]; offset=0; timings=[]
        while True:
            page, latency=read(path,{'as_of':'2025-01-01T00:00:00Z','limit':500,'offset':offset})
            assert page['evaluation_mode']=='SYNTHETIC_REPLAY'
            records.extend(page['records']); timings.append(latency)
            offset+=len(page['records'])
            if offset>=page['total']: break
            if not page['records']: raise AssertionError('pagination failed')
        field=lambda x: x['screen']['verdict'] if name=='fundamental' else x['result']
        results[name]={'total':len(records),'outcomes':dict(Counter(field(row) for row in records)), 'http_page_ms':timings}
    assert results['fundamental']['total']==500
    assert all(results['combined']['outcomes'].get(x,0)>0 for x in ('MATCH','NO_MATCH','INSUFFICIENT_DATA'))
    current,_=read('/api/v1/opportunities',{'limit':500})
    assert all(row['result']!='MATCH' for row in current['records'])
    output={'data_mode':'SYNTHETIC','evaluation_mode':'SYNTHETIC_REPLAY','replay_as_of':'2025-01-01T00:00:00Z',
            'system_counts':system['counts'],'system_http_ms':system_ms,**results,
            'current_first_page_matches':sum(x['result']=='MATCH' for x in current['records']),
            'limitations':['provisional synthetic policies, not approved client policy',
                           'no authentic provider, calendar, historical coverage or feed verification',
                           'current-time first page only checked for matches']}
    write_json('reports/FINAL','closure_demo_http.json',output)
    print(json.dumps(output,indent=2))


if __name__=='__main__': main()
