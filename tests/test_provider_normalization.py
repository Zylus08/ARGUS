"""Documentation-shaped synthetic examples; none is an authorized response."""
import json
import pytest
from argus.providers import ProviderError, UpstoxProvider, normalize_upstox_fundamental


@pytest.mark.parametrize(('endpoint','data','expected'), [
    ('balance-sheet', {'type':'consolidated','time_period':'yearly','units_in':'crore',
                       'history':[{'total_asset':100,'total_liability':40,'period':'Mar 2024'}]}, 2),
    ('cash-flow', {'type':'standalone','time_period':'yearly','units_in':'crore',
                   'cash_flow':[{'category':'operating','history':[{'value':12,'period':'Mar 2024'}]}]}, 1),
    ('key-ratios', [{'name':'ROE','company_value':'8.94%','sector_value':'16.46%'}], 2),
    ('share-holdings', [{'category':'promoters','history':[{'period':'Mar 2024','value':50}]}], 1),
    ('corporate-actions', [{'name':'Dividend','expiry_date':'14 Aug 2025','amount':5.5,'ratio':None,
                            'event_details':[{'name':'Announcement date','value':'25 Apr 2025'}]}], 1),
])
def test_documented_shapes_and_availability_remains_unknown(endpoint,data,expected):
    payload={'status':'success','data':data}
    rows=normalize_upstox_fundamental(payload,'SYN-ISIN',endpoint,data_mode='SYNTHETIC')
    assert len(rows)==expected
    assert all(r['available_at'] is None and r['state']=='UNVERIFIED' and r['semantics_verified'] is False for r in rows)
    assert all(r['provenance']['data_mode']=='SYNTHETIC' for r in rows)
    class NoWait:
        def acquire(self): pass
    provider=UpstoxProvider('synthetic-secret',transport=lambda *_:(200,{},json.dumps(payload).encode()),limiter=NoWait())
    assert all(r['provenance']['data_mode']=='UNVERIFIED' for r in provider.get_fundamental('SYN-ISIN',endpoint))


@pytest.mark.parametrize(('endpoint','data'),[
    ('balance-sheet',{'type':'consolidated','time_period':'yearly','units_in':'crore','history':[{'period':'Mar 2024','total_asset':True,'total_liability':1}]}),
    ('cash-flow',{'type':'consolidated','time_period':'quarterly','units_in':'crore','cash_flow':[]}),
    ('key-ratios',[{'name':'ROE','company_value':'not-a-number','sector_value':'2%'}]),
    ('share-holdings',[{'category':'promoters','history':[{'period':'Mar 2024','value':150}]}]),
    ('corporate-actions',[{'name':'Dividend','event_details':[{'name':'bad','value':{'secret':'bad'}}]}]),
])
def test_malformed_provider_data_is_rejected_without_response_body(endpoint,data):
    with pytest.raises(ProviderError) as error:
        normalize_upstox_fundamental({'status':'success','data':data},'SYN-ISIN',endpoint)
    assert error.value.code=='INVALID_RESPONSE'
    assert 'secret' not in str(error.value)
