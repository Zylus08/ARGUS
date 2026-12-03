"""Explicit operator-driven, bounded Upstox runtime; never starts by default."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from argus.domain import MarketSession
from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
from argus.live_service import LiveMarketService
from argus.providers import UpstoxProvider
from argus.schema import MarketDataFeed_pb2
from argus.storage import Store


def load_runtime_inputs(path, instruments, *, now=None):
    """Load only explicitly selected, non-synthetic mapping/calendar records."""
    if not Path(path).is_file():
        raise ValueError('an existing database is required')
    selected = set(instruments)
    if not selected or len(selected) != len(instruments):
        raise ValueError('unique explicit instruments are required')
    with Store(path) as store:
        sessions = [MarketSession.model_validate_json(row[0]) for row in store.db.execute(
            "SELECT payload FROM records WHERE kind='market_session' ORDER BY id")]
        mappings = [json.loads(row[0]) for row in store.db.execute('SELECT payload FROM mappings')]
        registry = {row[0]: json.loads(row[1]) for row in store.db.execute('SELECT id,payload FROM instruments')}
    if not sessions or any(s.provenance.data_mode.value not in ('AUTHORIZED_HISTORICAL', 'AUTHORIZED_LIVE')
                           or s.provenance.verification.value != 'VALID' for s in sessions):
        raise ValueError('a verified, authorized exchange calendar is required')
    checked_at = now or datetime.now(timezone.utc)
    if checked_at.tzinfo is None or checked_at.utcoffset() is None:
        raise ValueError('mapping validation requires an aware timestamp')
    checked_at = checked_at.astimezone(timezone.utc)
    identities = [(s.exchange, s.instrument_id, s.trading_date) for s in sessions]
    if (len(identities) != len(set(identities)) or len({s.calendar_version for s in sessions}) != 1
            or len({s.exchange for s in sessions}) != 1):
        raise ValueError('calendar contains ambiguous sessions or versions')
    for iid in selected:
        relevant = [(s.exchange, s.trading_date) for s in sessions if s.instrument_id in (None, iid)]
        if len(relevant) != len(set(relevant)):
            raise ValueError('calendar contains overlapping exchange and instrument sessions')
    today = checked_at.astimezone(ZoneInfo('Asia/Kolkata')).date()
    if not any(s.trading_date == today for s in sessions):
        raise ValueError('calendar does not cover the current exchange date')
    result = {}
    for iid in selected:
        inst = registry.get(iid) or {}
        if inst.get('data_mode') not in ('AUTHORIZED_HISTORICAL', 'AUTHORIZED_LIVE'):
            raise ValueError('selected instruments require authorized non-synthetic provenance')
        def valid_mapping(m):
            provenance = m.get('provenance') or {}
            if (m.get('instrument_id') != iid or str(m.get('provider') or '').lower() != 'upstox'
                    or m.get('status') != 'VALID' or not isinstance(provenance, dict)
                    or provenance.get('data_mode') not in ('AUTHORIZED_HISTORICAL', 'AUTHORIZED_LIVE')
                    or provenance.get('verification') != 'VALID' or not m.get('valid_from')):
                return False
            try:
                start = datetime.fromisoformat(m['valid_from'].replace('Z', '+00:00')) if m.get('valid_from') else None
                end = datetime.fromisoformat(m['valid_to'].replace('Z', '+00:00')) if m.get('valid_to') else None
                if any(v is not None and (v.tzinfo is None or v.utcoffset() is None) for v in (start, end)):
                    return False
                return (start is None or start <= checked_at) and (end is None or checked_at < end)
            except (TypeError, ValueError, AttributeError):
                return False
        candidates = [m for m in mappings if valid_mapping(m)]
        if len(candidates) != 1 or not isinstance(candidates[0].get('provider_key'), str):
            raise ValueError('each instrument requires one authorized provider mapping')
        key = candidates[0]['provider_key']
        if not key or key in result:
            raise ValueError('provider mappings must be nonempty and unambiguous')
        result[key] = iid
    return sessions, result


def main(argv=None):
    parser = argparse.ArgumentParser(description='Run a bounded, explicitly authorized read-only Upstox feed')
    parser.add_argument('--authorized', action='store_true', help='Confirm operator authorization and entitlement')
    parser.add_argument('--repair-screening', action='store_true', help='Repair durable screening synchronization locally without networking')
    parser.add_argument('--database', required=True)
    parser.add_argument('--instrument', action='append')
    parser.add_argument('--max-steps', type=int)
    parser.add_argument('--timeframe', action='append', choices=('5m', '15m', '60m', '1d'))
    args = parser.parse_args(argv)
    if not args.authorized:
        parser.error('explicit --authorized is required; no network request was made')
    if args.repair_screening:
        if not Path(args.database).is_file():
            parser.error('an existing database is required')
        service = LiveMarketService(args.database)
        try:
            service.repair_screening(operator_authorized=True)
        except Exception as exc:
            parser.exit(1, f'Screening repair failed ({type(exc).__name__}); results remain stale.\n')
        finally:
            service.shutdown()
        print('Screening repair completed locally; authenticate and reconnect separately if required.')
        return
    if not args.instrument or not args.timeframe or args.max_steps is None:
        parser.error('--instrument, --timeframe and --max-steps are required for live operation')
    token = os.environ.get('UPSTOX_ACCESS_TOKEN')
    if not token:
        parser.error('UPSTOX_ACCESS_TOKEN must be supplied in the process environment')
    if not 1 <= args.max_steps <= 10000:
        parser.error('--max-steps must be between 1 and 10000')
    try:
        sessions, mapping = load_runtime_inputs(args.database, args.instrument)
        provider = UpstoxProvider(token)
        stream = UpstoxV3Stream(provider, SuppliedProtobufDecoder(MarketDataFeed_pb2), data_mode='AUTHORIZED_LIVE')
        service = LiveMarketService(args.database, sessions, timeframes=tuple(args.timeframe), data_mode='AUTHORIZED_LIVE')
        zone = ZoneInfo('Asia/Kolkata')
        def fetch(key, tf, start, end):
            return provider.get_historical(key, tf, start.astimezone(zone).date(), end.astimezone(zone).date())
        service.run(stream, sorted(mapping), mapping=mapping, historical_fetch=fetch,
                    operator_authorized=True, max_steps=args.max_steps)
    except Exception as exc:
        # Do not display provider exceptions, credential values, or feed URLs.
        parser.exit(1, f'Live session failed ({type(exc).__name__}); check local configuration and provider access.\n')
    print('Bounded live session ended. Authentic feed semantics remain unverified.')


if __name__ == '__main__':
    main()
