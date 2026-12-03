"""Offline security control verification: redaction, auth gates, HTTP origin guard, no order routes, SQLi."""
from __future__ import annotations

import json
import re
from argparse import Namespace
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from argus.api import create_app
from argus.config import AppConfig
from argus.feed_recovery import mark_gap, recover_gap
from argus.live import UpstoxV3Stream
from argus.live_coordinator import LiveRecoveryCoordinator
from argus.live_service import LiveMarketService
from argus.providers import AuthorizedFeedEndpoint, ProviderError, UpstoxProvider
from argus.storage import Store
from argus.temporal import expected_intervals, fixture_calendar
from argus.tools import provider_preflight

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_validation_errors_do_not_echo_nested_secrets_or_unknown_keys(tmp_path):
    token = 'SENTINEL_PRIVATE_VALUE'
    unknown_key = 'SENTINEL_PRIVATE_KEY'
    with TestClient(create_app(tmp_path / 'validation.sqlite'), base_url='http://127.0.0.1:8000') as client:
        config = client.get('/api/v1/settings').json()['config']
        config['screening'][unknown_key] = token
        config['rate_limit']['max_concurrency'] = token
        config['screening']['roe_percent_gt'] = 16
        response = client.put('/api/v1/settings', json=config)
        assert response.status_code == 422
        assert token not in response.text and unknown_key not in response.text
        details = response.json()['detail']
        assert all('input' not in entry and 'ctx' not in entry for entry in details)
        numeric = next(e for e in details if e['loc'][-1] == 'roe_percent_gt')
        assert numeric['msg'] == 'Input exceeds the allowed maximum'
        assert any(e['type'] == 'extra_forbidden' and e['loc'][-1] == '<field>' for e in details)
        malformed = client.post('/api/v1/backtest', json={
            'candles': [{'start': token}], 'signals': [],
        })
        assert malformed.status_code == 422 and token not in malformed.text
        missing = client.post('/api/v1/backtest/run', json={'instrument_id': 'A', 'timeframe': '1d'})
        assert missing.status_code == 422 and 'No stored candles for this context.' in missing.text


class _NoWaitLimiter:
    def acquire(self) -> None:
        return None


class _DummyDecoder:
    def decode(self, payload: bytes) -> dict:
        return {'type': 'live_feed', 'feeds': {}}


def _seed_minimal_store(db_path: Path) -> None:
    with Store(db_path) as store, store.transaction():
        store.put_instrument({
            'id': 'EQ-001',
            'symbol': 'EQ001',
            'name': 'Equity One',
            'sector': 'Technology',
            'data_mode': 'SYNTHETIC',
        })
        store.put_instrument({
            'id': 'EQ-002',
            'symbol': 'EQ002',
            'name': 'Equity Two',
            'sector': 'Healthcare',
            'data_mode': 'SYNTHETIC',
        })


def test_secret_redaction_across_provider_recovery_preflight_and_http(tmp_path: Path) -> None:
    """Secrets, tokens, and upstream bodies never leak in repr, ProviderError, recovery, preflight, or HTTP errors."""
    secret_uri = 'wss://ws.upstox.com/v3/feed?auth=SECRET_WS_TOKEN_12345'
    endpoint = AuthorizedFeedEndpoint(secret_uri)
    assert 'SECRET_WS_TOKEN_12345' not in repr(endpoint)
    assert 'SECRET_WS_TOKEN_12345' not in str(endpoint)
    assert repr(endpoint) == '<AuthorizedFeedEndpoint REDACTED>'
    assert endpoint.consume() == secret_uri
    with pytest.raises(ProviderError) as second_use:
        endpoint.consume()
    assert second_use.value.code == 'AUTHENTICATION_REQUIRED'
    assert 'SECRET_WS_TOKEN_12345' not in str(second_use.value)

    err = ProviderError('AUTHENTICATION_FAILED', 'Sanitized failure message')
    assert str(err) == 'Sanitized failure message'
    assert err.code == 'AUTHENTICATION_FAILED'

    token = 'SECRET_UPSTOX_BEARER_TOKEN_98765'
    body_secret = 'SECRET_UPSTREAM_BODY_LEAK_54321'
    for status_code, expected_code in (
        (401, 'AUTHENTICATION_FAILED'),
        (403, 'ENTITLEMENT_REQUIRED'),
        (429, 'RATE_LIMITED'),
        (500, 'ENDPOINT_UNAVAILABLE'),
    ):
        provider = UpstoxProvider(
            token,
            transport=lambda url, tok, sc=status_code: (sc, {'Retry-After': '999'}, body_secret.encode('utf-8')),
            limiter=_NoWaitLimiter(),
            max_retries=0,
        )
        with pytest.raises(ProviderError) as caught:
            provider.get_historical('NSE_EQ|EQ-001', '1d', date(2024, 1, 1), date(2024, 1, 2))
        assert caught.value.code == expected_code
        assert token not in str(caught.value)
        assert token not in repr(caught.value)
        assert body_secret not in str(caught.value)
        assert body_secret not in repr(caught.value)

    def _raising_transport(url: str, tok: str):
        raise RuntimeError(f'internal failure with {token} and {body_secret}')

    failing_provider = UpstoxProvider(
        token,
        transport=_raising_transport,
        limiter=_NoWaitLimiter(),
        max_retries=0,
    )
    with pytest.raises(ProviderError) as exc_caught:
        failing_provider.get_historical('NSE_EQ|EQ-001', '1d', date(2024, 1, 1), date(2024, 1, 2))
    assert exc_caught.value.code == 'ENDPOINT_UNAVAILABLE'
    assert token not in str(exc_caught.value)
    assert body_secret not in str(exc_caught.value)

    sessions = fixture_calendar(date(2024, 1, 2), date(2024, 1, 2))
    interval = expected_intervals(sessions, '5m', 'EQ-001')[0]
    with Store(tmp_path / 'recovery.sqlite') as store:
        mark_gap(store, 'EQ-001', '5m', start=interval['start'], end=interval['end'])

        def _failing_fetch(*_args):
            raise ProviderError('ENDPOINT_UNAVAILABLE', f'leak {token} {body_secret}', retryable=False)

        coord = LiveRecoveryCoordinator(
            store,
            sessions,
            {'NSE_EQ|EQ-001': 'EQ-001'},
            ('5m',),
            bounds=lambda *_a: (interval['start'], interval['end']),
            fetch=_failing_fetch,
            feed_connected=lambda: True,
        )
        with pytest.raises(ProviderError) as rec_exc:
            coord.recover('EQ-001', '5m', as_of=interval['end'], authorized=True)
        assert rec_exc.value.code == 'ENDPOINT_UNAVAILABLE'
        assert token not in str(rec_exc.value)
        assert body_secret not in str(rec_exc.value)

    # provider_preflight config, minimal, and sample must never echo tokens or provider error details.
    cfg_res = provider_preflight.run(
        Namespace(mode='config', authorized=False),
        environ={'UPSTOX_ACCESS_TOKEN': token},
    )
    assert cfg_res['status'] == 'READY_FOR_AUTHORIZED_PROBE'
    assert token not in json.dumps(cfg_res)

    class _ErrProvider:
        def __init__(self, tok: str):
            self._tok = tok

        def get_historical(self, *_a):
            raise ProviderError('AUTHENTICATION_FAILED', f'bad token {token} {body_secret}')

        def get_fundamental(self, *_a):
            raise ProviderError('AUTHENTICATION_FAILED', f'bad token {token} {body_secret}')

    min_res = provider_preflight.run(
        Namespace(
            mode='minimal',
            authorized=True,
            full_universe=False,
            instrument_key='NSE_EQ|EQ-001',
            isin='INE001A01036',
            start='2024-01-01',
            end='2024-01-02',
        ),
        environ={'UPSTOX_ACCESS_TOKEN': token},
        provider_factory=_ErrProvider,
    )
    assert min_res['status'] == 'AUTHENTICATION_FAILED'
    assert token not in json.dumps(min_res)
    assert body_secret not in json.dumps(min_res)

    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps([{'instrument_key': 'NSE_EQ|EQ-001', 'isin': 'INE001A01036'}]), encoding='utf-8')
    sample_res = provider_preflight.run(
        Namespace(
            mode='sample',
            authorized=True,
            full_universe=False,
            universe_file=str(manifest),
            sample_size=1,
            start='2024-01-01',
            end='2024-01-02',
        ),
        environ={'UPSTOX_ACCESS_TOKEN': token},
        provider_factory=lambda _tok: (_ for _ in ()).throw(RuntimeError(f'boom {token}')),
    )
    assert sample_res['status'] == 'MISSING_CONFIGURATION'
    assert token not in json.dumps(sample_res)

    # FastAPI error responses must never expose tracebacks, secrets, or filesystem paths.
    db_path = tmp_path / 'api.sqlite'
    _seed_minimal_store(db_path)
    app = create_app(db_path)
    with TestClient(app, base_url='http://127.0.0.1:8000') as client:
        for method, path, kwargs in (
            ('GET', '/api/v1/instruments/DOES_NOT_EXIST', {}),
            ('GET', '/api/v1/instruments?order_by=bad_col', {}),
            ('GET', '/api/v1/opportunities?as_of=2025-01-01T00:00:00Z', {}),
            ('POST', '/api/v1/settings/recompute', {}),
        ):
            resp = client.request(method, path, **kwargs)
            assert resp.status_code in (403, 404, 409, 422)
            text = resp.text
            assert 'Traceback' not in text
            assert str(tmp_path) not in text
            assert token not in text


def test_no_hardcoded_secrets_in_source_or_frontend_assets() -> None:
    """Neither src/argus nor frontend assets contain embedded credentials, keys, or tokens."""
    forbidden_patterns = (
        re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
        re.compile(r'(?i)(api[_-]?key|access[_-]?token|secret[_-]?key|client[_-]?secret|password|otp)\s*[:=]\s*["\'][^"\']{4,}["\']'),
        re.compile(r'Bearer\s+[A-Za-z0-9._-]{12,}'),
        re.compile(r'AKIA[0-9A-Z]{16}'),
        re.compile(r'ghp_[A-Za-z0-9]{20,}'),
    )
    scan_roots = [REPO_ROOT / 'src' / 'argus', REPO_ROOT / 'frontend']
    hits: list[tuple[str, str]] = []
    for root in scan_roots:
        if not root.exists():
            continue
        for file_path in sorted(root.rglob('*')):
            if not file_path.is_file() or file_path.suffix not in {'.py', '.js', '.mjs', '.html', '.css', '.proto', '.txt', '.md'}:
                continue
            content = file_path.read_text(encoding='utf-8', errors='replace')
            for pattern in forbidden_patterns:
                for match in pattern.finditer(content):
                    hits.append((str(file_path.relative_to(REPO_ROOT)), match.group(0)))
    assert hits == []


def test_authorization_gates_fail_closed_without_explicit_authorization(tmp_path: Path) -> None:
    """All live, provider, recovery, and preflight boundaries fail closed unless explicitly authorized."""
    transport_calls = 0

    def _fail_if_called_transport(*_a):
        nonlocal transport_calls
        transport_calls += 1
        return 200, {}, b'{}'

    provider = UpstoxProvider('test-token', transport=_fail_if_called_transport, limiter=_NoWaitLimiter())
    with pytest.raises(ProviderError) as auth_exc:
        provider.authorize_market_feed()
    assert auth_exc.value.code == 'AUTHENTICATION_REQUIRED'
    with pytest.raises(ProviderError):
        provider.authorize_market_feed(operator_authorized=False)
    assert transport_calls == 0

    connector_calls = 0

    def _fail_if_called_connector(*_a):
        nonlocal connector_calls
        connector_calls += 1
        raise AssertionError('connector should not be called without authorization')

    stream = UpstoxV3Stream(provider, _DummyDecoder(), connector=_fail_if_called_connector)
    for bad_flag in (False, None, 'true', 1):
        with pytest.raises(ProviderError) as conn_exc:
            stream.connect(['NSE_EQ|EQ-001'], operator_authorized=bad_flag)  # type: ignore[arg-type]
        assert conn_exc.value.code == 'AUTHENTICATION_REQUIRED'
        with pytest.raises(ProviderError) as reconn_exc:
            stream.reconnect(operator_authorized=bad_flag)  # type: ignore[arg-type]
        assert reconn_exc.value.code == 'AUTHENTICATION_REQUIRED'
    assert connector_calls == 0
    assert transport_calls == 0

    sessions = fixture_calendar(date(2024, 1, 2), date(2024, 1, 2))
    interval = expected_intervals(sessions, '5m', 'EQ-001')[0]
    fetch_calls = 0

    def _counted_fetch(*_a):
        nonlocal fetch_calls
        fetch_calls += 1
        return []

    db_path = tmp_path / 'auth_gate.sqlite'
    with Store(db_path) as store:
        mark_gap(store, 'EQ-001', '5m', start=interval['start'], end=interval['end'])
        for bad_flag in (False, None, 'true', 1):
            with pytest.raises(ValueError, match='explicit recovery authorization required'):
                recover_gap(
                    store,
                    sessions,
                    'EQ-001',
                    '5m',
                    fetch=_counted_fetch,
                    as_of=interval['end'],
                    authorized=bad_flag,  # type: ignore[arg-type]
                )
        coord = LiveRecoveryCoordinator(
            store,
            sessions,
            {'NSE_EQ|EQ-001': 'EQ-001'},
            ('5m',),
            bounds=lambda *_a: (interval['start'], interval['end']),
            fetch=_counted_fetch,
            feed_connected=lambda: True,
        )
        for bad_flag in (False, None, 'true', 1):
            with pytest.raises(ValueError, match='explicit recovery authorization required'):
                coord.recover('EQ-001', '5m', as_of=interval['end'], authorized=bad_flag)  # type: ignore[arg-type]
    assert fetch_calls == 0

    service = LiveMarketService(db_path, sessions=sessions)
    for bad_flag in (False, 'true', 1):
        health = service.start(
            stream=stream,
            keys=('NSE_EQ|EQ-001',),
            mapping={'NSE_EQ|EQ-001': 'EQ-001'},
            operator_authorized=bad_flag,  # type: ignore[arg-type]
        )
        assert health['state'] == 'DISCONNECTED'
        assert health['verified'] is False
        assert health['verified_live'] is False
        assert health['last_error'] == 'Operator authorization required'
    assert connector_calls == 0

    preflight_factory_calls = 0

    def _counted_factory(tok: str):
        nonlocal preflight_factory_calls
        preflight_factory_calls += 1
        return UpstoxProvider(tok)

    for mode in ('minimal', 'sample', 'full-universe'):
        res = provider_preflight.run(
            Namespace(
                mode=mode,
                authorized=False,
                full_universe=False,
                instrument_key='NSE_EQ|EQ-001',
                isin='INE001A01036',
                start='2024-01-01',
                end='2024-01-02',
            ),
            environ={'UPSTOX_ACCESS_TOKEN': 'SECRET_TOKEN'},
            provider_factory=_counted_factory,
        )
        assert res['status'] == 'MISSING_CONFIGURATION'
        assert res['provider_verification'] == 'UNVERIFIED'
    assert preflight_factory_calls == 0


def test_local_host_and_origin_middleware(tmp_path: Path) -> None:
    """Host and Origin middleware blocks non-loopback hosts, userinfo hosts, and cross-origin requests."""
    db_path = tmp_path / 'middleware.sqlite'
    _seed_minimal_store(db_path)
    app = create_app(db_path)

    with TestClient(app, base_url='http://127.0.0.1:8000') as client:
        # Allowed loopback hosts without Origin and with matching same-origin Origin.
        for host in ('localhost:8000', '127.0.0.1:8000', '[::1]:8000'):
            assert client.get('/health', headers={'Host': host}).status_code == 200
            assert client.get('/health', headers={'Host': host, 'Origin': f'http://{host}'}).status_code == 200

        # Reject non-loopback hosts.
        for bad_host in ('evil.example.com', '192.168.1.50:8000', '10.0.0.1:8000'):
            resp = client.get('/health', headers={'Host': bad_host})
            assert resp.status_code == 403

        # Reject userinfo in Host header.
        for userinfo_host in ('user@127.0.0.1:8000', 'user:pass@localhost:8000', 'localhost:8000@evil.com'):
            resp = client.get('/health', headers={'Host': userinfo_host})
            assert resp.status_code == 403

        # Reject cross-origin or non-HTTP Origin header.
        for bad_origin in ('https://evil.example.com', 'http://localhost:9999', 'ftp://127.0.0.1:8000', 'http://127.0.0.1:8000.evil.com'):
            resp = client.get('/health', headers={'Host': '127.0.0.1:8000', 'Origin': bad_origin})
            assert resp.status_code == 403

        # Reject cross-origin state-changing POST as well.
        post_resp = client.post(
            '/api/v1/settings/recompute',
            headers={'Host': '127.0.0.1:8000', 'Origin': 'http://evil.example.com'},
        )
        assert post_resp.status_code == 403


def test_no_brokerage_order_execution_routes_or_provider_methods(tmp_path: Path) -> None:
    """OpenAPI paths and provider adapters expose zero brokerage order execution interfaces."""
    app = create_app(tmp_path / 'openapi.sqlite')
    paths = list(app.openapi()['paths'].keys())
    forbidden_fragments = ('/order', '/trade', '/execute', '/buy', '/sell', 'place_order', 'cancel_order', 'broker')
    for path in paths:
        lower = path.lower()
        assert not any(frag in lower for frag in forbidden_fragments), f'Unexpected order-like path: {path}'

    for forbidden_attr in ('place_order', 'modify_order', 'cancel_order', 'orders', 'positions', 'holdings'):
        assert not hasattr(UpstoxProvider, forbidden_attr)


def test_sqlite_injection_inputs_do_not_corrupt_or_drop_tables(tmp_path: Path) -> None:
    """SQLi payloads in search, filter, and path parameters are safely neutralized."""
    db_path = tmp_path / 'sqli.sqlite'
    _seed_minimal_store(db_path)
    with Store(db_path) as store, store.transaction():
        store.put_record('settings', 'current', AppConfig().model_dump(mode='json'))

    payloads = (
        "'; DROP TABLE instruments; --",
        "' OR 1=1 --",
        '"; DELETE FROM records; --',
    )
    app = create_app(db_path)
    with TestClient(app, base_url='http://127.0.0.1:8000') as client:
        for sqli in payloads:
            r1 = client.get('/api/v1/instruments', params={'search': sqli, 'sector': sqli})
            assert r1.status_code == 200 and r1.json()['records'] == []

            r2 = client.get(f'/api/v1/instruments/{sqli}')
            assert r2.status_code in (404, 422)

            r3 = client.get('/api/v1/technical/scanner', params={'search': sqli, 'instrument': sqli})
            assert r3.status_code == 200 and r3.json()['records'] == []

            r4 = client.get('/api/v1/technical/history', params={'search': sqli, 'instrument': sqli})
            assert r4.status_code == 200 and r4.json()['records'] == []

            r5 = client.get('/api/v1/fundamental/scanner', params={'search': sqli, 'instrument': sqli, 'sector': sqli})
            assert r5.status_code == 200 and r5.json()['records'] == []

            r6 = client.get('/api/v1/opportunities', params={'search': sqli, 'watchlist': sqli})
            assert r6.status_code == 200 and r6.json()['records'] == []

            r7 = client.get('/api/v1/alerts', params={'search': sqli, 'instrument': sqli, 'alert_type': sqli})
            assert r7.status_code == 200 and r7.json()['records'] == []

        # Confirm original instruments remain intact and queryable.
        check = client.get('/api/v1/instruments')
        assert check.status_code == 200
        assert check.json()['total'] == 2
        assert {row['id'] for row in check.json()['records']} == {'EQ-001', 'EQ-002'}
