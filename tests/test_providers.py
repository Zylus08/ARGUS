"""Offline provider contracts: documented shapes and synthetic data only."""
from argparse import Namespace
from datetime import date, datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from argus.providers import (FixtureProvider, HistoricalReplayProvider, ProviderError, UpstoxProvider,
                             normalize_upstox_candles, normalize_upstox_income)
from argus.tools.provider_preflight import offline_contract, run


class _NoWait:
    def acquire(self): pass


class ProviderTests(unittest.TestCase):
    def test_fixture_is_repeatable_and_labelled(self):
        p = FixtureProvider(17)
        args = ('SYN-001', '5m', date(2024, 1, 1), date(2024, 1, 2))
        self.assertEqual(p.historical(*args), p.historical(*args))
        self.assertEqual(p.historical(*args)[0]['provenance']['data_mode'], 'SYNTHETIC')
        self.assertIsNone(FixtureProvider(scenario='missing').historical(*args)[0]['volume'])
        self.assertEqual(FixtureProvider(scenario='invalid').historical(*args)[0]['data_status'], 'INVALID')
        self.assertEqual(FixtureProvider(scenario='stale').health()['status'], 'STALE')

    def test_fixture_failures(self):
        for scenario, code in [('error', 'PROVIDER_ERROR'), ('rate_limit', 'RATE_LIMITED'), ('disconnect', 'CONNECTION_INTERRUPTED')]:
            with self.subTest(scenario=scenario), self.assertRaises(ProviderError) as caught:
                FixtureProvider(scenario=scenario).instruments()
            self.assertEqual(caught.exception.code, code)

    def test_replay_availability_and_reset(self):
        event = {'id': 'x', 'event_time': '2024-01-01T00:00:00Z', 'available_at': '2024-01-03T00:00:00Z',
                 'provenance': {'provider': 'fixture', 'data_mode': 'SYNTHETIC'}}
        replay = HistoricalReplayProvider([event])
        self.assertEqual(replay.next_until(datetime(2024, 1, 2, tzinfo=timezone.utc)), [])
        replay.pause()
        self.assertEqual(replay.next_until(datetime(2024, 1, 4, tzinfo=timezone.utc)), [])
        replay.resume()
        first = replay.next_until(datetime(2024, 1, 4, tzinfo=timezone.utc))
        self.assertEqual(first[0]['provenance'], event['provenance'])
        self.assertEqual(first[0]['replay_mode'], 'HISTORICAL_REPLAY')
        replay.reset()
        self.assertEqual(first, replay.next_until(datetime(2024, 1, 4, tzinfo=timezone.utc)))
        with self.assertRaises(ValueError): replay.next_until(datetime(2024, 1, 3, tzinfo=timezone.utc))
        with self.assertRaises((KeyError, ValueError)): HistoricalReplayProvider([{'event_time': event['event_time']}])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'replay.jsonl'
            path.write_text(json.dumps(event) + '\n', encoding='utf-8')
            stored = HistoricalReplayProvider.from_jsonl(path)
            self.assertEqual(first, stored.next_until(datetime(2024, 1, 4, tzinfo=timezone.utc)))

    def test_documented_shapes_and_malformed(self):
        self.assertEqual(offline_contract()['contract_checks'], {'historical_rows': 1, 'income_observations': 1})
        fixture = {'status': 'success', 'data': {'candles': [['2024-01-01T00:00:00Z', 1, 1, 1, 1, 1]]}}
        self.assertEqual(normalize_upstox_candles(fixture, 'x', '1d')[0]['provenance']['data_mode'], 'UNVERIFIED')
        self.assertEqual(normalize_upstox_candles(fixture, 'x', '1d', data_mode='SYNTHETIC')[0]['provenance']['data_mode'], 'SYNTHETIC')
        with self.assertRaises(ProviderError):
            normalize_upstox_candles({'status':'success', 'data':{'candles':[['2024-01-01T00:00:00Z', 1, 0, 1, 1, 1]]}}, 'x', '1d')
        with self.assertRaises(ProviderError): normalize_upstox_income({'status': 'success', 'data': {}}, 'x')

    def test_auth_and_errors_are_redacted(self):
        with self.assertRaises(ProviderError) as e:
            UpstoxProvider().get_historical('x', '1d', date(2024, 1, 1), date(2024, 1, 2))
        self.assertEqual(e.exception.code, 'AUTHENTICATION_REQUIRED')
        for status, expected in [(401,'AUTHENTICATION_FAILED'), (403,'ENTITLEMENT_REQUIRED'), (429,'RATE_LIMITED'), (503,'ENDPOINT_UNAVAILABLE')]:
            secret = 'private-token-test'
            provider = UpstoxProvider(secret, transport=lambda *x: (status, {'Retry-After':'999'}, secret.encode()), limiter=_NoWait(), max_retries=0)
            with self.assertRaises(ProviderError) as caught:
                provider.get_historical('x', '1d', date(2024,1,1), date(2024,1,2))
            self.assertEqual(caught.exception.code, expected)
            self.assertNotIn(secret, str(caught.exception))

    def test_request_and_normalization(self):
        seen = []
        body = {'status':'success','data':{'candles':[['2024-01-02T09:15:00+05:30', 10, 12, 9, 11, 100, 0]]}}
        def transport(url, token):
            seen.append((url, token))
            return 200, {}, json.dumps(body).encode()
        p = UpstoxProvider('secret', transport=transport, limiter=_NoWait())
        rows = p.get_historical('NSE_EQ|x', '5m', date(2024,1,1), date(2024,1,2))
        self.assertIn('NSE_EQ%7Cx/minutes/5/2024-01-02/2024-01-01', seen[0][0])
        self.assertEqual(rows[0]['timestamp'], '2024-01-02T03:45:00+00:00')
        self.assertEqual(rows[0]['adjustment_basis'], 'UNVERIFIED')
        self.assertEqual(rows[0]['provenance']['data_mode'], 'UNVERIFIED')
        with self.assertRaises(ValueError): p.get_historical('x', '5m', date(2024,1,1), date(2024,4,1))

    def test_preflight_no_token_and_explicit_full_flag(self):
        args = Namespace(mode='minimal', authorized=True, full_universe=False, instrument_key='x', isin='x', start='2024-01-01', end='2024-01-02')
        self.assertEqual(run(args, {})['status'], 'AUTHENTICATION_REQUIRED')
        args.mode = 'full-universe'
        self.assertEqual(run(args, {})['status'], 'MISSING_CONFIGURATION')
        args.full_universe = True
        self.assertEqual(run(args, {})['status'], 'ENDPOINT_UNAVAILABLE')


if __name__ == '__main__': unittest.main()
