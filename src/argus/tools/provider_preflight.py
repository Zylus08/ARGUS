"""Safe account-holder preflight. Offline is the default; no secrets are printed.

Use the broker's official interactive OAuth flow and set UPSTOX_ACCESS_TOKEN in
the process environment. This utility does not accept passwords or OTPs and never
builds an authorization URL containing secrets. See `--help` for opt-in flags.
"""
from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
from typing import Any

from argus.providers import ProviderError, UpstoxProvider, normalize_upstox_candles, normalize_upstox_income


def offline_contract() -> dict[str, Any]:
    """Documentation-shaped synthetic values, not a provider observation."""
    candles = {'status': 'success', 'data': {'candles': [['2025-01-02T09:15:00+05:30', 100, 103, 99, 102, 250, 0]]}}
    income = {'status': 'success', 'data': {'type': 'consolidated', 'time_period': 'yearly', 'units_in': 'crore',
                                            'income_statement': [{'category': 'revenue', 'history': [{'value': 100, 'period': 'Mar 2024'}]}]}}
    return {'status': 'READY_FOR_AUTHORIZED_PROBE', 'data_mode': 'SYNTHETIC',
            'contract_checks': {'historical_rows': len(normalize_upstox_candles(candles, 'SYNTHETIC', '5m', data_mode='SYNTHETIC')),
                                'income_observations': len(normalize_upstox_income(income, 'SYNTHETIC', data_mode='SYNTHETIC'))},
            'provider_verification': 'UNVERIFIED',
            'limitation': 'Documentation-shaped synthetic fixtures only; no authentication or entitlement tested.'}


def run(args: argparse.Namespace, environ: dict[str, str] | None = None, provider_factory=UpstoxProvider) -> dict[str, Any]:
    env = os.environ if environ is None else environ
    if args.mode == 'offline':
        return offline_contract()
    if args.mode == 'config':
        return {'status':'READY_FOR_AUTHORIZED_PROBE' if env.get('UPSTOX_ACCESS_TOKEN','').strip() else 'AUTHENTICATION_REQUIRED',
                'provider_verification':'UNVERIFIED','data_mode':'UNAVAILABLE',
                'detail':'Only local token presence was checked; token validity and entitlement were not tested.'}
    if not args.authorized:
        return {'status': 'MISSING_CONFIGURATION', 'provider_verification': 'UNVERIFIED',
                'detail': 'Network requests require --authorized and account-holder permission.'}
    if args.mode == 'full-universe' and not args.full_universe:
        return {'status': 'MISSING_CONFIGURATION', 'provider_verification': 'UNVERIFIED',
                'detail': 'Full-universe operation requires --full-universe; audit execution is not implemented.'}
    if args.mode == 'full-universe' and not getattr(args,'universe_file',None):
        return {'status': 'ENDPOINT_UNAVAILABLE', 'provider_verification': 'UNVERIFIED',
                'detail': 'Provide an authorized, reconciled local universe manifest; no requests were sent.'}
    token = env.get('UPSTOX_ACCESS_TOKEN', '').strip()
    if not token:
        return {'status': 'AUTHENTICATION_REQUIRED', 'provider_verification': 'UNVERIFIED',
                'detail': 'Set UPSTOX_ACCESS_TOKEN through the account holder’s authorized process.'}
    if args.mode in ('sample','full-universe') and getattr(args,'universe_file',None):
        return _audit_manifest(args, token, provider_factory)
    if not args.instrument_key or not args.isin or not args.start or not args.end:
        return {'status': 'MISSING_CONFIGURATION', 'provider_verification': 'UNVERIFIED',
                'detail': 'Provide instrument key, ISIN, start and end dates for a minimal sample.'}
    try:
        start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
        provider = provider_factory(token)
        candles = provider.get_historical(args.instrument_key, '1d', start, end)
        statements = provider.get_fundamental(args.isin)
        verified = (bool(candles) and bool(statements)
                    and all(row.get('provenance', {}).get('data_mode') == 'AUTHORIZED_HISTORICAL'
                            for row in [*candles, *statements]))
        return {'status': 'VERIFIED_SAMPLE_ACCESS' if verified else 'PARTIAL_COVERAGE',
                'provider_verification': 'SAMPLE_ENDPOINTS_OBSERVED' if verified else 'UNVERIFIED',
                'data_mode': 'AUTHORIZED_HISTORICAL' if verified else 'UNVERIFIED',
                'historical_candle_count': len(candles), 'income_observation_count': len(statements),
                'limitation': 'One sample only; no full-universe coverage, licensing, live access or point-in-time history established.'}
    except ProviderError as error:
        code = error.code if error.code in {'AUTHENTICATION_REQUIRED', 'AUTHENTICATION_FAILED', 'ENTITLEMENT_REQUIRED',
                                            'RATE_LIMITED', 'ENDPOINT_UNAVAILABLE'} else 'ENDPOINT_UNAVAILABLE'
        return {'status':code, 'provider_verification':'UNVERIFIED',
                'detail':'Provider request failed; inspect local provider configuration and entitlement.'}
    except (ValueError, TypeError):
        return {'status': 'MISSING_CONFIGURATION', 'provider_verification': 'UNVERIFIED',
                'detail': 'Invalid dates, instrument identity or request bounds.'}


def _audit_manifest(args, token, provider_factory):
    """Run a sequential authorized read-only audit; per-provider limits apply.

    The manifest is local and must already be legitimately obtained/reconciled.
    Actual financial metric coverage and licensing cannot be inferred from endpoint
    response counts and are deliberately left unresolved.
    """
    try:
        path=Path(args.universe_file)
        if not path.is_file() or path.stat().st_size > 2_000_000:
            raise ValueError
        records=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(records,list) or not 1 <= len(records) <= 5000:
            raise ValueError
        keys=set()
        for item in records:
            if not isinstance(item,dict) or set(item) != {'instrument_key','isin'}:
                raise ValueError
            key, isin=item['instrument_key'],item['isin']
            if not isinstance(key,str) or not 1 <= len(key) <= 128 or not isinstance(isin,str) or len(isin) != 12:
                raise ValueError
            if (key,isin) in keys: raise ValueError
            keys.add((key,isin))
        start,end=date.fromisoformat(args.start),date.fromisoformat(args.end)
        if start > end or (end-start).days > 3650: raise ValueError
        sample_size=getattr(args,'sample_size',10)
        if not isinstance(sample_size,int) or not 1 <= sample_size <= 100: raise ValueError
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError, json.JSONDecodeError):
        return {'status':'MISSING_CONFIGURATION','provider_verification':'UNVERIFIED',
                'detail':'Manifest must be a local JSON array of unique instrument_key and isin objects; valid date bounds are required.'}
    selected=records if args.mode=='full-universe' else sorted(records,key=lambda x:(x['isin'],x['instrument_key']))[:sample_size]
    endpoints=('income-statement','balance-sheet','cash-flow','key-ratios','share-holdings','corporate-actions')
    result={'status':'PARTIAL_COVERAGE','data_mode':'UNVERIFIED','provider_verification':'UNVERIFIED',
            'requested_instruments':len(selected),'estimated_max_requests':len(selected)*(1+len(endpoints)),
            'requests_attempted':0,'instruments':[],
            'limitations':['Endpoint row counts are not metric coverage or evidence of point-in-time availability.',
                           'Full-universe membership and permission for use require separate verification.']}
    try:
        provider=provider_factory(token)
    except Exception:
        return {'status':'MISSING_CONFIGURATION','provider_verification':'UNVERIFIED',
                'detail':'Provider initialization failed; no requests were sent.'}
    stop=False
    safe_codes={'AUTHENTICATION_REQUIRED','AUTHENTICATION_FAILED','ENTITLEMENT_REQUIRED','RATE_LIMITED',
                'ENDPOINT_UNAVAILABLE','INVALID_RESPONSE','UNSUPPORTED'}
    for item in selected:
        output={'instrument_key':item['instrument_key'],'isin':item['isin'],'endpoints':{}}
        for endpoint in ('historical',)+endpoints:
            try:
                result['requests_attempted']+=1
                rows=(provider.get_historical(item['instrument_key'],'1d',start,end) if endpoint=='historical'
                      else provider.get_fundamental(item['isin'],endpoint))
                if not isinstance(rows,list): raise ValueError
                output['endpoints'][endpoint]={'status':'OBSERVED' if rows else 'EMPTY','count':len(rows)}
                if rows and all(row.get('provenance',{}).get('data_mode')=='AUTHORIZED_HISTORICAL' for row in rows):
                    output['endpoints'][endpoint]['verification']='AUTHORIZED_RESPONSE_OBSERVED'
                else:
                    output['endpoints'][endpoint]['verification']='UNVERIFIED'
            except ProviderError as error:
                code=error.code if error.code in safe_codes else 'ENDPOINT_UNAVAILABLE'
                output['endpoints'][endpoint]={'status':code,'count':None}
                if code in ('AUTHENTICATION_FAILED','AUTHENTICATION_REQUIRED','ENTITLEMENT_REQUIRED','RATE_LIMITED'):
                    stop=True
                    break
            except (TypeError, ValueError):
                output['endpoints'][endpoint]={'status':'INVALID_RESPONSE','count':None}
        result['instruments'].append(output)
        if stop: break
    result['processed_instruments']=len(result['instruments'])
    result['stopped_early']=stop
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=['upstox'], default='upstox')
    parser.add_argument('--mode', choices=['offline', 'config', 'minimal', 'sample', 'full-universe'], default='offline')
    parser.add_argument('--authorized', action='store_true', help='Confirm account-holder authorization for a read-only network probe')
    parser.add_argument('--full-universe', action='store_true', help='Explicit consent to a full read-only audit')
    parser.add_argument('--universe-file', help='Legitimately obtained local reconciled JSON manifest')
    parser.add_argument('--sample-size', type=int, default=10, help='Maximum instruments in deterministic sample (1–100)')
    parser.add_argument('--instrument-key', help='Provider instrument key for authorized sample')
    parser.add_argument('--isin', help='ISIN for authorized sample')
    parser.add_argument('--start', help='Start date YYYY-MM-DD')
    parser.add_argument('--end', help='End date YYYY-MM-DD')
    args = parser.parse_args()
    result = run(args)
    print(json.dumps(result, indent=2))
    return 0 if result['status'] in {'READY_FOR_AUTHORIZED_PROBE', 'VERIFIED_SAMPLE_ACCESS'} else 2


if __name__ == '__main__':
    raise SystemExit(main())
