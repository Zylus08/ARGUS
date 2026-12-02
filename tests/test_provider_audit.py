from argparse import Namespace
import json
from argus.providers import ProviderError, RateLimiter
import pytest
from argus.tools.provider_preflight import run


def args(path, mode='sample', authorized=True, full_universe=False):
    return Namespace(mode=mode,authorized=authorized,full_universe=full_universe,
                     universe_file=str(path),sample_size=1,start='2024-01-01',end='2024-12-31',
                     instrument_key=None,isin=None)


def test_sample_and_full_audit_are_explicit_and_never_promote_mock_to_verified(tmp_path):
    path=tmp_path/'universe.json'
    path.write_text(json.dumps([{'instrument_key':'NSE_EQ|one','isin':'IN0000000001'},
                                {'instrument_key':'NSE_EQ|two','isin':'IN0000000002'}]))
    calls=[]
    class Fake:
        def __init__(self,token): assert token=='SYNTHETIC_SECRET'
        def get_historical(self,*a):
            calls.append('history')
            return [{'provenance':{'data_mode':'UNVERIFIED'}}]
        def get_fundamental(self,isin,endpoint):
            calls.append(endpoint)
            return [{'provenance':{'data_mode':'UNVERIFIED'}}]
    result=run(args(path),{'UPSTOX_ACCESS_TOKEN':'SYNTHETIC_SECRET'},Fake)
    assert result['status']=='PARTIAL_COVERAGE' and result['estimated_max_requests']==7
    assert result['requests_attempted']==7 and result['processed_instruments']==1
    assert result['provider_verification']=='UNVERIFIED' and 'SYNTHETIC_SECRET' not in json.dumps(result)
    calls.clear()
    disabled=run(args(path,mode='full-universe'),{'UPSTOX_ACCESS_TOKEN':'SYNTHETIC_SECRET'},Fake)
    assert disabled['status']=='MISSING_CONFIGURATION' and calls==[]
    full=run(args(path,mode='full-universe',full_universe=True),{'UPSTOX_ACCESS_TOKEN':'SYNTHETIC_SECRET'},Fake)
    assert full['estimated_max_requests']==14 and full['requests_attempted']==14
    assert full['status']=='PARTIAL_COVERAGE' and full['provider_verification']=='UNVERIFIED'


def test_missing_authorization_or_credentials_never_calls_provider(tmp_path):
    path=tmp_path/'universe.json'
    path.write_text(json.dumps([{'instrument_key':'NSE_EQ|x','isin':'IN0000000001'}]))
    def forbidden(*args): raise AssertionError('provider must not be created')
    assert run(args(path,authorized=False),{'UPSTOX_ACCESS_TOKEN':'x'},forbidden)['status']=='MISSING_CONFIGURATION'
    assert run(args(path),{},forbidden)['status']=='AUTHENTICATION_REQUIRED'
    assert run(Namespace(mode='config'),{},forbidden)['status']=='AUTHENTICATION_REQUIRED'


def test_audit_stops_on_rate_limit_without_leaking_error_message(tmp_path):
    path=tmp_path/'universe.json'
    path.write_text(json.dumps([{'instrument_key':'NSE_EQ|x','isin':'IN0000000001'}]))
    class Fake:
        def __init__(self,token): pass
        def get_historical(self,*a): raise ProviderError('RATE_LIMITED','SYNTHETIC_SECRET')
    result=run(args(path),{'UPSTOX_ACCESS_TOKEN':'SYNTHETIC_SECRET'},Fake)
    assert result['stopped_early'] and result['requests_attempted']==1
    assert result['instruments'][0]['endpoints']['historical']['status']=='RATE_LIMITED'
    assert 'SYNTHETIC_SECRET' not in json.dumps(result)


def test_minimal_probe_redacts_provider_exception(tmp_path):
    class Fake:
        def __init__(self,token): pass
        def get_historical(self,*a): raise ProviderError('AUTHENTICATION_FAILED','SYNTHETIC_SECRET')
    request=args(tmp_path/'unused',mode='minimal')
    request.instrument_key='NSE_EQ|x'; request.isin='IN0000000001'
    result=run(request,{'UPSTOX_ACCESS_TOKEN':'SYNTHETIC_SECRET'},Fake)
    assert result['status']=='AUTHENTICATION_FAILED'
    assert 'SYNTHETIC_SECRET' not in json.dumps(result)


def test_local_rate_limiter_never_waits_past_configured_bound():
    limiter=RateLimiter(limits=((1,60),),max_wait_seconds=0)
    limiter.acquire()
    with pytest.raises(ProviderError) as error:
        limiter.acquire()
    assert error.value.code=='RATE_LIMITED' and error.value.retry_after > 0


def test_provider_factory_exception_is_sanitized(tmp_path):
    path=tmp_path/'universe.json'
    path.write_text(json.dumps([{'instrument_key':'NSE_EQ|x','isin':'IN0000000001'}]))
    def fail(token): raise RuntimeError(token)
    result=run(args(path),{'UPSTOX_ACCESS_TOKEN':'SYNTHETIC_SECRET'},fail)
    assert result['status']=='MISSING_CONFIGURATION'
    assert 'SYNTHETIC_SECRET' not in json.dumps(result)
