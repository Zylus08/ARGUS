"""Conservative Upstox V3 quote normalization; no trade-completeness claim.

Field reference: https://upstox.com/developer/api-documentation/v3/get-market-data-feed/
The official V3 binding is decoded before this boundary. LTQ is a last-trade
quantity, not total volume between feed updates, and is deliberately not used
as candle volume. Unknown/missing fields do not become zero-valued observations.
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json

from argus.domain import DataMode, DataProvenance, DataState, MarketEvent, OHLCVCandle
from argus.historical import instant, validate_candle
from argus.temporal import expected_intervals


def _instant(value):
    if isinstance(value, str):
        value = instant(value)
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('receive time must be timezone aware')
    return value.astimezone(timezone.utc)


def _timestamp(value):
    if isinstance(value, bool):
        return None
    try:
        millis = int(value)
        if millis <= 0:
            raise ValueError
        return datetime.fromtimestamp(millis / 1000, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _extract_quote_and_notes(feed):
    """Extract (ltpc_dict, variant_name, non_authoritative_notes) from a V3 Feed dict."""
    if 'ltpc' in feed:
        ltpc = feed.get('ltpc')
        if not isinstance(ltpc, dict):
            return None, 'ltpc', None
        return ltpc, 'ltpc', None

    if 'fullFeed' in feed:
        full = feed.get('fullFeed')
        if not isinstance(full, dict):
            return None, 'fullFeed', None
        for variant in ('marketFF', 'indexFF'):
            if variant in full:
                sub = full.get(variant)
                if not isinstance(sub, dict):
                    return None, variant, None
                quote = sub.get('ltpc')
                if not isinstance(quote, dict):
                    return None, variant, None
                notes = {}
                if 'vtt' in sub and sub.get('vtt') is not None:
                    notes['vtt'] = str(sub['vtt'])
                if 'marketOHLC' in sub and isinstance(sub.get('marketOHLC'), dict):
                    ohlc_items = sub['marketOHLC'].get('ohlc')
                    notes['has_market_ohlc'] = True
                    if isinstance(ohlc_items, list):
                        notes['market_ohlc_intervals'] = [
                            item.get('interval') for item in ohlc_items
                            if isinstance(item, dict) and item.get('interval') is not None
                        ]
                return quote, variant, (notes or None)
        return None, 'fullFeed', None

    if 'firstLevelWithGreeks' in feed:
        sub = feed.get('firstLevelWithGreeks')
        if not isinstance(sub, dict):
            return None, 'firstLevelWithGreeks', None
        quote = sub.get('ltpc')
        if not isinstance(quote, dict):
            return None, 'firstLevelWithGreeks', None
        notes = {}
        if 'vtt' in sub and sub.get('vtt') is not None:
            notes['vtt'] = str(sub['vtt'])
        return quote, 'firstLevelWithGreeks', (notes or None)

    return None, None, None


def normalize_upstox_frame(frame, mapping, *, received_at, data_mode=DataMode.SYNTHETIC):
    """Return canonical sampled events and explicit per-instrument issues.

    `mapping` must be an already reconciled provider-key -> internal-id map;
    the function never guesses identities. A caller must establish authorization
    before selecting AUTHORIZED_LIVE; normalization itself makes no network call.
    """
    received = _instant(received_at)
    mode = DataMode(data_mode)
    if mode not in (DataMode.SYNTHETIC, DataMode.AUTHORIZED_LIVE):
        raise ValueError('feed normalization requires synthetic or authorized-live mode')
    if not isinstance(frame, dict) or not isinstance(mapping, dict):
        raise ValueError('invalid feed frame or mapping')
    frame_type = frame.get('type')
    if frame_type in ('market_info', 2):
        market_info = frame.get('marketInfo')
        return {
            'events': [],
            'issues': [],
            'kind': 'MARKET_INFO',
            'market_info': market_info if isinstance(market_info, dict) else None,
        }
    if frame_type is not None and frame_type not in ('initial_feed', 'live_feed', 0, 1):
        return {'events': [], 'issues': [{'code': 'UNSUPPORTED_FRAME'}], 'kind': 'UNAVAILABLE'}
    feeds = frame.get('feeds')
    if not isinstance(feeds, dict):
        return {'events': [], 'issues': [{'code': 'UNSUPPORTED_FRAME'}], 'kind': 'UNAVAILABLE'}
    provider_at = _timestamp(frame.get('currentTs'))
    events = []
    issues = []
    notes = []
    for key, feed in sorted(feeds.items()):
        iid = mapping.get(key)
        if not isinstance(iid, str) or not iid:
            issues.append({'code': 'UNMAPPED_INSTRUMENT', 'provider_key': key})
            continue
        if not isinstance(feed, dict):
            issues.append({'code': 'INVALID_FEED', 'provider_key': key})
            continue
        quote, variant, meta = _extract_quote_and_notes(feed)
        if not isinstance(quote, dict):
            issues.append({'code': 'UNSUPPORTED_FEED_VARIANT', 'provider_key': key})
            continue
        event_at = _timestamp(quote.get('ltt'))
        raw_ltp = quote.get('ltp')
        if isinstance(raw_ltp, bool):
            issues.append({'code': 'MISSING_OR_INVALID_PRICE', 'provider_key': key})
            continue
        try:
            price = Decimal(str(raw_ltp))
            if not price.is_finite() or price <= 0:
                raise ValueError
        except (InvalidOperation, ValueError, TypeError):
            issues.append({'code': 'MISSING_OR_INVALID_PRICE', 'provider_key': key})
            continue
        if event_at is None or event_at > received or (provider_at and provider_at > received):
            issues.append({'code': 'INVALID_TIMESTAMP', 'provider_key': key})
            continue
        # Stable quote identity is intentionally scoped to values actually used;
        # repeated snapshots of a last trade are duplicate observations.
        identity = {'provider_key': key, 'last_trade_at': event_at.isoformat(), 'price': str(price)}
        event_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        provenance = DataProvenance(
            source='upstox-v3',
            retrieved_at=received,
            data_mode=mode,
            source_record_id=key,
            schema_version=f'upstox-v3-snapshot:{variant}',
        )
        events.append(MarketEvent(
            event_id=event_id,
            instrument_id=iid,
            exchange_event_at=event_at,
            provider_at=provider_at,
            received_at=received,
            available_at=received,
            provenance=provenance,
            price=price,
            volume=None,
            volume_semantics='UNKNOWN',
        ))
        if meta is not None:
            notes.append({
                'code': 'NON_AUTHORITATIVE_FEED_METADATA',
                'provider_key': key,
                'instrument_id': iid,
                'variant': variant,
                'authoritative': False,
                'used_as_candle_volume': False,
                **meta,
            })
    result = {'events': events, 'issues': issues, 'kind': 'SAMPLED_QUOTES'}
    if notes:
        result['notes'] = notes
    return result


def upstox_candles_to_canonical(
    rows,
    instrument_id,
    sessions,
    timeframe,
    *,
    data_mode='AUTHORIZED_HISTORICAL',
    adjustment_basis='UNVERIFIED',
    source='upstox',
    finalized=True,
    revision=1,
    retrieved_at=None,
):
    """Convert normalize_upstox_candles output dicts into canonical OHLCVCandle dicts.

    Matches every candle strictly to expected_intervals(sessions, timeframe, instrument_id),
    rejecting unaligned or outside-session candles and preserving volume=None when absent.
    """
    if not isinstance(instrument_id, str) or not instrument_id:
        raise ValueError('instrument_id is required')
    if not sessions:
        raise ValueError('a versioned session calendar is required')
    if data_mode not in ('SYNTHETIC', 'HISTORICAL_REPLAY', 'AUTHORIZED_HISTORICAL'):
        raise ValueError('invalid historical candle data_mode')
    if not isinstance(adjustment_basis, str) or not adjustment_basis:
        raise ValueError('adjustment_basis is required')
    if not isinstance(source, str) or not source:
        raise ValueError('source is required')
    if type(finalized) is not bool or type(revision) is not int or revision < 1:
        raise ValueError('invalid finalized or revision flag')
    default_retrieved = _instant(retrieved_at) if retrieved_at is not None else None

    expected = expected_intervals(sessions, timeframe, instrument_id)
    by_start = {item['start']: item for item in expected}
    if not by_start:
        raise ValueError('no eligible intervals for instrument and timeframe')

    canonical = []
    seen_starts = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('candle row must be a dictionary')
        if row.get('timeframe') is not None and row.get('timeframe') != timeframe:
            raise ValueError('candle timeframe mismatch')
        ts_raw = row.get('timestamp')
        if ts_raw is None:
            raise ValueError('candle timestamp is required')
        ts = instant(ts_raw) if isinstance(ts_raw, str) else _instant(ts_raw)
        interval = by_start.get(ts)
        if interval is None:
            raise ValueError('candle is unaligned or outside eligible session intervals')
        if ts in seen_starts:
            raise ValueError('duplicate interval in candle rows')
        seen_starts.add(ts)

        raw_prov = row.get('provenance') if isinstance(row.get('provenance'), dict) else {}
        row_retrieved = default_retrieved or (
            _instant(raw_prov['retrieved_at']) if raw_prov.get('retrieved_at') is not None else None
        )
        if row_retrieved is None:
            raise ValueError('historical candle retrieval time is required')
        available_at=max(interval['end'],row_retrieved)
        provenance = DataProvenance(
            source=source,
            retrieved_at=row_retrieved,
            data_mode=DataMode(data_mode),
            source_uri=raw_prov.get('source_document'),
            source_record_id=row.get('instrument_key'),
            schema_version=str(raw_prov.get('endpoint') or 'upstox-v3-historical'),
            verification=DataState.UNVERIFIED,
        ).model_dump(mode='json')

        vol = row.get('volume')
        candle = {
            'instrument_id': instrument_id,
            'timeframe': timeframe,
            'session_id': interval['session_id'],
            'start': interval['start'].isoformat(),
            'end': interval['end'].isoformat(),
            'available_at': available_at.isoformat(),
            'open': float(row['open']),
            'high': float(row['high']),
            'low': float(row['low']),
            'close': float(row['close']),
            'volume': None if vol is None else float(vol),
            'volume_state': DataState.UNVERIFIED.value,
            'source': source,
            'data_mode': data_mode,
            'adjustment_basis': row.get('adjustment_basis') or adjustment_basis,
            'revision': revision,
            'finalized': finalized,
            'provenance': provenance,
        }
        validate_candle(candle)
        OHLCVCandle.model_validate({
            key: candle[key] for key in (
                'instrument_id', 'timeframe', 'session_id', 'start', 'end',
                'available_at', 'open', 'high', 'low', 'close', 'volume',
                'adjustment_basis', 'provenance', 'finalized', 'revision',
            )
        })
        canonical.append(candle)
    canonical.sort(key=lambda item: instant(item['start']))
    return canonical
