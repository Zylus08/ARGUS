"""Provider contracts and read-only adapters. No brokerage order interface exists.

Upstox payload examples are documentation-derived, not captured API responses.
No network request is made on construction; authenticated GETs require the caller
to supply a token and explicitly invoke a method.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
import random
import threading
import time
from typing import Any, Callable, Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

UTC = timezone.utc
_HISTORICAL_DOC = 'https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/'
_FUNDAMENTALS_DOC = 'https://upstox.com/developer/api-documentation/get-income-statement/'


class ProviderError(Exception):
    """Safe, typed provider error; never embeds response bodies or credentials."""
    def __init__(self, code: str, message: str, *, retryable: bool = False,
                 retry_after: float | None = None):
        super().__init__(message)
        self.code, self.retryable, self.retry_after = code, retryable, retry_after


class RateLimiter:
    """Process-local, deliberately conservative sliding-window limits.

    Does not coordinate with other processes or applications sharing an account;
    operator must avoid concurrent consumers. The documented limits may change.
    """
    def __init__(self, limits: tuple[tuple[int, float], ...] = ((50, 1), (500, 60), (2000, 1800))):
        self.limits = limits
        self._times: list[float] = []
        self._lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                longest = max(span for _, span in self.limits)
                self._times = [x for x in self._times if now - x < longest]
                waits = [span - (now - active[0]) for count, span in self.limits
                         if len(active := [x for x in self._times if now - x < span]) >= count]
                if not waits:
                    self._times.append(now)
                    return
                wait = max(waits)
            time.sleep(max(wait, 0.001))


class Provider(ABC):
    @abstractmethod
    def capability_profile(self) -> dict[str, Any]: ...

    @abstractmethod
    def health(self) -> dict[str, Any]: ...


class InstrumentProvider(ABC):
    @abstractmethod
    def instruments(self) -> list[dict[str, Any]]: ...


class HistoricalProvider(ABC):
    @abstractmethod
    def historical(self, instrument_id: str, timeframe: str, start: date, end: date) -> list[dict[str, Any]]: ...


class LiveProvider(ABC):
    @abstractmethod
    def live_events(self) -> Iterable[dict[str, Any]]: ...


class FundamentalProvider(ABC):
    @abstractmethod
    def fundamentals(self, instrument_id: str) -> list[dict[str, Any]]: ...


class CorporateActionProvider(ABC):
    @abstractmethod
    def corporate_actions(self, instrument_id: str) -> list[dict[str, Any]]: ...


class FixtureProvider(Provider, InstrumentProvider, HistoricalProvider, FundamentalProvider, LiveProvider, CorporateActionProvider):
    """Deterministic offline data; configurable failures never invoke the network."""
    def __init__(self, seed: int = 0, scenario: str = 'normal'):
        if scenario not in {'normal', 'missing', 'invalid', 'stale', 'error', 'rate_limit', 'disconnect'}:
            raise ValueError('unknown fixture scenario')
        self.seed, self.scenario = seed, scenario

    def _check(self) -> None:
        errors = {'error': ('PROVIDER_ERROR', 'Simulated provider failure', False),
                  'rate_limit': ('RATE_LIMITED', 'Simulated rate limit', True),
                  'disconnect': ('CONNECTION_INTERRUPTED', 'Simulated connection interruption', True)}
        if self.scenario in errors:
            code, message, retry = errors[self.scenario]
            raise ProviderError(code, message, retryable=retry)

    def capability_profile(self) -> dict[str, Any]:
        return {'provider': 'fixture', 'data_mode': 'SYNTHETIC', 'verified_live': False,
                'capabilities': ['instruments', 'historical', 'fundamentals', 'simulated_live', 'corporate_actions']}

    def health(self) -> dict[str, Any]:
        return {'provider': 'fixture', 'data_mode': 'SYNTHETIC', 'status': 'STALE' if self.scenario == 'stale' else 'AVAILABLE',
                'last_update': '2000-01-01T00:00:00+00:00' if self.scenario == 'stale' else None,
                'provider_verification': 'NOT_APPLICABLE'}

    def instruments(self) -> list[dict[str, Any]]:
        self._check()
        return [{'instrument_id': f'SYN-{i:03d}', 'symbol': f'SYN{i:03d}', 'exchange': 'NSE',
                 'provenance': {'provider': 'fixture', 'data_mode': 'SYNTHETIC'}} for i in range(3)]

    def historical(self, instrument_id: str, timeframe: str, start: date, end: date) -> list[dict[str, Any]]:
        self._check()
        if start > end:
            raise ValueError('start must not follow end')
        if timeframe not in {'5m', '15m', '60m', '1d'}:
            raise ProviderError('UNSUPPORTED', 'Unsupported fixture timeframe')
        rng = random.Random(f'{self.seed}:{instrument_id}:{timeframe}')
        result = []
        for i in range((end - start).days + 1):
            price = round(100 + rng.random() * 10, 4)
            result.append({'instrument_id': instrument_id, 'timeframe': timeframe,
                           'timestamp': datetime.combine(start + timedelta(days=i), datetime.min.time(), UTC).isoformat(),
                           'open': price, 'high': price + 1, 'low': price - 1, 'close': price,
                           'volume': None if self.scenario == 'missing' else ( -1 if self.scenario == 'invalid' else 1000),
                           'provenance': {'provider': 'fixture', 'data_mode': 'SYNTHETIC'},
                           'data_status': 'STALE' if self.scenario == 'stale' else ('INVALID' if self.scenario == 'invalid' else 'VALID')})
        return result

    def session_candles(self, instrument_id: str, timeframe: str, intervals: list[dict]) -> list[dict]:
        """Generate deterministic synthetic provider payloads for supplied fixture intervals."""
        self._check()
        rows = []
        for item in intervals:
            rows.append({'instrument_id': instrument_id, 'timeframe': timeframe,
                         'session_id': item['session_id'], 'start': item['start'].isoformat(),
                         'end': item['end'].isoformat(), 'available_at': item['end'].isoformat(),
                         'open': 100.0, 'high': 102.0, 'low': 99.0, 'close': 101.0,
                         'volume': None if self.scenario == 'missing' else (-1 if self.scenario == 'invalid' else 1000),
                         'source': 'fixture', 'data_mode': 'SYNTHETIC', 'adjustment_basis': 'fixture-unadjusted',
                         'revision': 1, 'finalized': True,
                         'provenance': {'source': 'fixture', 'retrieved_at': '2025-12-31T00:00:00+00:00',
                                        'data_mode': 'SYNTHETIC'}})
        return rows

    def fundamentals(self, instrument_id: str) -> list[dict[str, Any]]:
        self._check()
        return [{'instrument_id': instrument_id, 'field': 'revenue', 'period': str(year),
                 'value': None if self.scenario == 'missing' else 100 + year - 2020,
                 'currency': 'INR', 'unit': 'crore', 'basis': 'consolidated',
                 'available_at': f'{year + 1}-06-01T00:00:00+00:00',
                 'provenance': {'provider': 'fixture', 'data_mode': 'SYNTHETIC'}} for year in range(2019, 2025)]

    def live_events(self) -> Iterable[dict[str, Any]]:
        self._check()
        return iter(())  # no fabricated real-time feed

    def corporate_actions(self, instrument_id: str) -> list[dict[str, Any]]:
        self._check()
        return []


def _instant(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timestamps must be timezone-aware')
    return value.astimezone(UTC)


class HistoricalReplayProvider(Provider):
    """Deterministic availability-time replay with an explicit caller clock.

    Original provenance is retained. A record without availability time is rejected:
    event time alone cannot establish when it was safe to use.
    """
    def __init__(self, records: Iterable[dict[str, Any]]):
        self._records = []
        for index, record in enumerate(records):
            item = deepcopy(record)
            event = _instant(item['event_time'])
            available = _instant(item['available_at'])
            if available < event:
                raise ValueError('availability cannot precede event')
            if not item.get('provenance'):
                raise ValueError('original provenance required')
            self._records.append((available, event, str(item.get('id', '')), index, item))
        self._records.sort(key=lambda x: x[:4])
        self._index = 0
        self._clock: datetime | None = None
        self._paused = False

    @classmethod
    def from_jsonl(cls, path: str | Path) -> 'HistoricalReplayProvider':
        """Read locally stored canonical replay records, preserving provenance."""
        with Path(path).open('r', encoding='utf-8') as stream:
            records = [json.loads(line) for line in stream if line.strip()]
        return cls(records)

    def capability_profile(self) -> dict[str, Any]:
        return {'provider': 'historical_replay', 'data_mode': 'HISTORICAL_REPLAY', 'verified_live': False,
                'capabilities': ['replay']}

    def health(self) -> dict[str, Any]:
        return {'provider': 'historical_replay', 'data_mode': 'HISTORICAL_REPLAY', 'status': 'PAUSED' if self._paused else 'AVAILABLE',
                'last_update': self._clock.isoformat() if self._clock else None}

    def pause(self) -> None: self._paused = True
    def resume(self) -> None: self._paused = False
    def reset(self) -> None:
        self._index, self._clock, self._paused = 0, None, False

    def next_until(self, clock: datetime) -> list[dict[str, Any]]:
        clock = _instant(clock)
        if self._clock is not None and clock < self._clock:
            raise ValueError('replay clock cannot move backwards; reset first')
        if self._paused:
            return []
        self._clock = clock
        out = []
        while self._index < len(self._records) and self._records[self._index][0] <= clock:
            record = deepcopy(self._records[self._index][4])
            record['replay_mode'] = 'HISTORICAL_REPLAY'
            out.append(record)
            self._index += 1
        return out


def normalize_upstox_candles(payload: dict[str, Any], instrument_key: str, timeframe: str, *, data_mode: str = 'UNVERIFIED') -> list[dict[str, Any]]:
    """Normalize V3 documented OHLCV arrays without asserting adjustment policy."""
    try:
        if payload['status'] != 'success' or not isinstance(payload['data']['candles'], list):
            raise ValueError
        rows = payload['data']['candles']
        output = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 6:
                raise ValueError
            ts = _instant(row[0])
            prices = [float(x) for x in row[1:5]]
            vol = float(row[5]) if row[5] is not None else None
            o, h, low, close = prices
            if not all(math.isfinite(x) for x in prices) or h < max(o, low, close) or low > min(o, h, close):
                raise ValueError
            if vol is not None and (not math.isfinite(vol) or vol < 0):
                raise ValueError
            output.append({'instrument_key': instrument_key, 'timeframe': timeframe, 'timestamp': ts.isoformat(),
                           'open': o, 'high': h, 'low': low, 'close': close, 'volume': vol,
                           'adjustment_basis': 'UNVERIFIED',
                           'provenance': {'provider': 'upstox', 'endpoint': 'historical-candle-v3',
                                          'data_mode': data_mode, 'source_document': _HISTORICAL_DOC}})
        return sorted(output, key=lambda x: x['timestamp'])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ProviderError('INVALID_RESPONSE', 'Invalid historical candle response') from None


def normalize_upstox_income(payload: dict[str, Any], isin: str, *, data_mode: str = 'UNVERIFIED') -> list[dict[str, Any]]:
    """Map documented category histories; publication and restatement remain unknown."""
    try:
        data = payload['data']
        if payload['status'] != 'success' or data['type'] not in ('consolidated', 'standalone') or data['time_period'] not in ('yearly', 'quarterly') or data['units_in'] != 'crore':
            raise ValueError
        output = []
        for category in data['income_statement']:
            for observation in category['history']:
                value = observation['value']
                if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                    raise ValueError
                output.append({'isin': isin, 'field': category['category'], 'period': observation['period'],
                               'value': value, 'basis': data['type'], 'frequency': data['time_period'],
                               'currency': 'INR', 'unit': 'crore', 'available_at': None, 'revision_id': None,
                               'availability_status': 'UNVERIFIED',
                               'provenance': {'provider': 'upstox', 'endpoint': 'income-statement',
                                              'data_mode': data_mode, 'source_document': _FUNDAMENTALS_DOC}})
        return output
    except (KeyError, TypeError, ValueError):
        raise ProviderError('INVALID_RESPONSE', 'Invalid income statement response') from None


def _url_transport(url: str, token: str) -> tuple[int, dict[str, str], bytes]:
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None  # Never forward a bearer credential to a redirect target.

    request = Request(url, headers={'Accept': 'application/json', 'Authorization': 'Bearer ' + token})
    try:
        with build_opener(NoRedirect()).open(request, timeout=15) as response:
            return response.status, dict(response.headers), response.read(5_000_001)
    except HTTPError as exc:
        return exc.code, dict(exc.headers), b''
    except (URLError, OSError, TimeoutError):
        raise ProviderError('ENDPOINT_UNAVAILABLE', 'Provider connection failed', retryable=True) from None


class UpstoxProvider(Provider):
    """Read-only documented contracts. Live connectivity is not verified.

    An access token is received from the account holder's official OAuth process.
    No token, URL, provider response body or exception content is logged.
    """
    _BASE = 'https://api.upstox.com'
    _FUNDAMENTAL_ENDPOINTS = {'income-statement', 'balance-sheet', 'cash-flow', 'share-holdings', 'key-ratios', 'corporate-actions'}

    def __init__(self, token: str | None = None, *, transport: Callable | None = None,
                 limiter: RateLimiter | None = None, max_retries: int = 2):
        if max_retries < 0 or max_retries > 5:
            raise ValueError('max_retries outside supported range')
        self._token, self._transport = token, transport or _url_transport
        # Injected transports may be fixtures; they cannot establish live evidence.
        self._data_mode = 'AUTHORIZED_HISTORICAL' if transport is None else 'UNVERIFIED'
        self._limiter, self._max_retries = limiter or RateLimiter(), max_retries

    def capability_profile(self) -> dict[str, Any]:
        return {'provider': 'upstox', 'data_mode': 'UNAVAILABLE', 'verification': 'DOCUMENTED_NOT_RUNTIME_VERIFIED',
                'historical': 'DOCUMENTED_CONTRACT', 'income_statement': 'DOCUMENTED_CONTRACT',
                'fundamental_raw_interfaces': sorted(self._FUNDAMENTAL_ENDPOINTS), 'live': 'NOT_IMPLEMENTED',
                'authentication': 'EXTERNAL_OAUTH_TOKEN', 'documentation': [_HISTORICAL_DOC, _FUNDAMENTALS_DOC]}

    def health(self) -> dict[str, Any]:
        return {'provider': 'upstox', 'data_mode': 'UNAVAILABLE',
                'authentication': 'UNVERIFIED' if self._token else 'AUTHENTICATION_REQUIRED',
                'last_update': None, 'provider_verification': 'UNVERIFIED'}

    def _get(self, path: str, query: dict[str, str] | None = None) -> dict[str, Any]:
        if not self._token:
            raise ProviderError('AUTHENTICATION_REQUIRED', 'Configure an authorized access token')
        url = self._BASE + path + ('?' + urlencode(query) if query else '')
        for attempt in range(self._max_retries + 1):
            self._limiter.acquire()
            try:
                status, headers, body = self._transport(url, self._token)
            except ProviderError as exc:
                if exc.retryable and attempt < self._max_retries:
                    time.sleep(min(2 ** attempt, 4))
                    continue
                raise ProviderError(exc.code, 'Provider connection failed', retryable=exc.retryable) from None
            except Exception:
                raise ProviderError('ENDPOINT_UNAVAILABLE', 'Provider connection failed') from None
            if status == 200:
                if len(body) > 5_000_000:
                    raise ProviderError('INVALID_RESPONSE', 'Provider response too large')
                try:
                    obj = json.loads(body)
                    if not isinstance(obj, dict):
                        raise ValueError
                    return obj
                except (ValueError, UnicodeError):
                    raise ProviderError('INVALID_RESPONSE', 'Provider returned invalid JSON') from None
            if status == 429:
                raw = next((v for k, v in headers.items() if k.lower() == 'retry-after'), '')
                try:
                    delay = max(0.0, float(raw))
                except (ValueError, TypeError):
                    delay = 2 ** attempt
                # Never retry earlier than requested; return control for long waits.
                if attempt < self._max_retries and delay <= 10:
                    time.sleep(delay)
                    continue
                raise ProviderError('RATE_LIMITED', 'Provider rate limit reached', retryable=True, retry_after=delay)
            if status == 401:
                raise ProviderError('AUTHENTICATION_FAILED', 'Provider rejected authentication')
            if status == 403:
                raise ProviderError('ENTITLEMENT_REQUIRED', 'Provider denied access; verify entitlement')
            if status >= 500 and attempt < self._max_retries:
                time.sleep(min(2 ** attempt, 4))
                continue
            raise ProviderError('ENDPOINT_UNAVAILABLE', f'Provider request failed with HTTP {status}', retryable=status >= 500)
        raise ProviderError('ENDPOINT_UNAVAILABLE', 'Provider request failed')

    def get_historical(self, instrument_key: str, timeframe: str, start: date, end: date) -> list[dict[str, Any]]:
        mapping = {'5m': ('minutes', 5), '15m': ('minutes', 15), '60m': ('hours', 1), '1d': ('days', 1)}
        if timeframe not in mapping or start > end or not instrument_key:
            raise ValueError('invalid historical request')
        # Caller must partition requests before invoking; conservative calendar-day bounds.
        max_days = {'5m': 27, '15m': 27, '60m': 88, '1d': 3650}[timeframe]
        if (end-start).days > max_days:
            raise ValueError('historical request exceeds conservative single-window bound')
        unit, interval = mapping[timeframe]
        path = f'/v3/historical-candle/{quote(instrument_key, safe="")}/{unit}/{interval}/{end.isoformat()}/{start.isoformat()}'
        rows = normalize_upstox_candles(self._get(path), instrument_key, timeframe, data_mode=self._data_mode)
        retrieved_at = datetime.now(UTC).isoformat()
        for row in rows:
            row['provenance']['retrieved_at'] = retrieved_at
        return rows

    def get_fundamental(self, isin: str, endpoint: str = 'income-statement', *, basis: str = 'consolidated', frequency: str = 'yearly') -> Any:
        if endpoint not in self._FUNDAMENTAL_ENDPOINTS:
            raise ProviderError('UNSUPPORTED', 'Fundamental endpoint not supported')
        if not isin or basis not in {'consolidated', 'standalone'} or frequency not in {'yearly', 'quarterly'}:
            raise ValueError('invalid fundamental request')
        if endpoint in {'balance-sheet', 'cash-flow'} and frequency != 'yearly':
            raise ProviderError('UNSUPPORTED', 'Documented endpoint does not provide a frequency request parameter')
        query = ({'type': basis, 'time_period': frequency} if endpoint == 'income-statement'
                 else {'type': basis} if endpoint in {'balance-sheet', 'cash-flow'} else None)
        payload = self._get(f'/v2/fundamentals/{quote(isin, safe="")}/{endpoint}', query)
        if endpoint == 'income-statement':
            rows = normalize_upstox_income(payload, isin, data_mode=self._data_mode)
            retrieved_at = datetime.now(UTC).isoformat()
            for row in rows:
                row['provenance']['retrieved_at'] = retrieved_at
            return rows
        # Other documented endpoints are exposed as raw read-only contracts; their
        # shape and coverage remain unverified and must not be treated as canonical.
        return {'status': 'UNVERIFIED_RAW_RESPONSE', 'endpoint': endpoint, 'data': payload}


ZERODHA_CAPABILITIES = {'provider': 'zerodha', 'verification': 'DOCUMENTED_NOT_RUNTIME_VERIFIED',
                        'implementation': 'CAPABILITY_PROFILE_ONLY', 'live': 'NOT_IMPLEMENTED',
                        'documentation': 'https://kite.trade/docs/connect/v3/'}
