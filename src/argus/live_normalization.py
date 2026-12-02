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

from argus.domain import DataMode, DataProvenance, MarketEvent


def _instant(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('receive time must be timezone aware')
    return value.astimezone(timezone.utc)


def _timestamp(value):
    try:
        millis=int(value)
        if millis<=0: raise ValueError
        return datetime.fromtimestamp(millis/1000,timezone.utc)
    except (TypeError,ValueError,OverflowError,OSError):
        return None


def normalize_upstox_frame(frame, mapping, *, received_at, data_mode=DataMode.SYNTHETIC):
    """Return canonical sampled events and explicit per-instrument issues.

    `mapping` must be an already reconciled provider-key -> internal-id map;
    the function never guesses identities. A caller must establish authorization
    before selecting AUTHORIZED_LIVE; normalization itself makes no network call.
    """
    received=_instant(received_at)
    mode=DataMode(data_mode)
    if mode not in (DataMode.SYNTHETIC,DataMode.AUTHORIZED_LIVE):
        raise ValueError('feed normalization requires synthetic or authorized-live mode')
    if not isinstance(frame,dict) or not isinstance(mapping,dict): raise ValueError('invalid feed frame or mapping')
    if frame.get('type') == 'market_info':
        return {'events':[],'issues':[],'kind':'MARKET_INFO'}
    feeds=frame.get('feeds')
    if not isinstance(feeds,dict): return {'events':[],'issues':[{'code':'UNSUPPORTED_FRAME'}],'kind':'UNAVAILABLE'}
    provider_at=_timestamp(frame.get('currentTs'))
    events=[]; issues=[]
    for key,feed in sorted(feeds.items()):
        iid=mapping.get(key)
        if not isinstance(iid,str) or not iid:
            issues.append({'code':'UNMAPPED_INSTRUMENT','provider_key':key}); continue
        if not isinstance(feed,dict):
            issues.append({'code':'INVALID_FEED','provider_key':key}); continue
        quote=feed.get('ltpc')
        if quote is None:
            full=feed.get('fullFeed') or {}
            sub=full.get('marketFF') or full.get('indexFF') or feed.get('firstLevelWithGreeks') or {}
            quote=sub.get('ltpc') if isinstance(sub,dict) else None
        if not isinstance(quote,dict):
            issues.append({'code':'UNSUPPORTED_FEED_VARIANT','provider_key':key}); continue
        event_at=_timestamp(quote.get('ltt'))
        try:
            price=Decimal(str(quote.get('ltp')))
            if not price.is_finite() or price<=0: raise ValueError
        except (InvalidOperation,ValueError,TypeError):
            issues.append({'code':'MISSING_OR_INVALID_PRICE','provider_key':key}); continue
        if event_at is None or event_at>received or (provider_at and provider_at>received):
            issues.append({'code':'INVALID_TIMESTAMP','provider_key':key}); continue
        # Stable quote identity is intentionally scoped to values actually used;
        # repeated snapshots of a last trade are duplicate observations.
        identity={'provider_key':key,'last_trade_at':event_at.isoformat(),'price':str(price)}
        event_id=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
        provenance=DataProvenance(source='upstox-v3',retrieved_at=received,data_mode=mode,
                                  source_record_id=key,schema_version='upstox-v3-snapshot')
        events.append(MarketEvent(event_id=event_id,instrument_id=iid,exchange_event_at=event_at,
                                  provider_at=provider_at,received_at=received,available_at=received,
                                  provenance=provenance,price=price,volume=None,volume_semantics='UNKNOWN'))
    return {'events':events,'issues':issues,'kind':'SAMPLED_QUOTES'}
