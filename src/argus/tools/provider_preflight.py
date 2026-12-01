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
    if not args.authorized:
        return {'status': 'MISSING_CONFIGURATION', 'provider_verification': 'UNVERIFIED',
                'detail': 'Network requests require --authorized and account-holder permission.'}
    if args.mode == 'full-universe' and not args.full_universe:
        return {'status': 'MISSING_CONFIGURATION', 'provider_verification': 'UNVERIFIED',
                'detail': 'Full-universe operation requires --full-universe; audit execution is not implemented.'}
    if args.mode == 'full-universe':
        return {'status': 'ENDPOINT_UNAVAILABLE', 'provider_verification': 'UNVERIFIED',
                'detail': 'Full-universe provider audit is not implemented; no requests were sent.'}
    token = env.get('UPSTOX_ACCESS_TOKEN', '').strip()
    if not token:
        return {'status': 'AUTHENTICATION_REQUIRED', 'provider_verification': 'UNVERIFIED',
                'detail': 'Set UPSTOX_ACCESS_TOKEN through the account holder’s authorized process.'}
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
        return {'status': error.code if error.code in {'AUTHENTICATION_REQUIRED', 'AUTHENTICATION_FAILED', 'ENTITLEMENT_REQUIRED',
                                                       'RATE_LIMITED', 'ENDPOINT_UNAVAILABLE'} else 'ENDPOINT_UNAVAILABLE',
                'provider_verification': 'UNVERIFIED', 'detail': str(error)}
    except (ValueError, TypeError):
        return {'status': 'MISSING_CONFIGURATION', 'provider_verification': 'UNVERIFIED',
                'detail': 'Invalid dates, instrument identity or request bounds.'}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=['upstox'], default='upstox')
    parser.add_argument('--mode', choices=['offline', 'minimal', 'sample', 'full-universe'], default='offline')
    parser.add_argument('--authorized', action='store_true', help='Confirm account-holder authorization for a read-only network probe')
    parser.add_argument('--full-universe', action='store_true', help='Explicit consent to a full audit; not implemented yet')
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
