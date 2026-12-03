"""Integrated synthetic adversarial workload across ARGUS domain, live, and product layers.

Run as `python -m scripts.integrated_adversarial`.
Existing source DB (`data/closure_demo_500.sqlite`) is read strictly read-only
and backed up into temporary directories; no production or fixture files are mutated.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from time import perf_counter, sleep
from typing import Any

from pydantic import ValidationError

from argus.aggregation import CandleAggregator
from argus.alerts import acknowledge_alert_record, query_alerts
from argus.artifacts import write_json
from argus.config import AppConfig, FundamentalPolicies, RankingConfig
from argus.domain import DataMode, DataProvenance, MarketEvent
from argus.financial_fixtures import SYNTHETIC_SCREENING_POLICIES, synthetic_observations
from argus.fundamental import compute_metrics, strict_screen
from argus.fundamental_service import ingest_financial_observations
from argus.historical import validate_candle
from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
from argus.live_health import read_feed_health, verified_live_health
from argus.live_service import LiveMarketService
from argus.opportunities import evaluate_opportunities, sync_opportunities
from argus.pipeline import run_pipeline
from argus.product import alerts as product_alerts, opportunities as product_opportunities
from argus.providers import AuthorizedFeedEndpoint, FixtureProvider
from argus.scanner import TechnicalScanner
from argus.schema import MarketDataFeed_pb2 as schema
import argus.settings as settings_mod
from argus.settings import projection_status, recompute_technical, save_settings, settings_history
from argus.storage import Store
from argus.technical import TechnicalContext
from argus.technical_repository import TechnicalRepository
from argus.temporal import audit_warmup, expected_intervals, fixture_calendar


_TIMEFRAMES = ('5m', '15m', '60m', '1d')
_HASHED_RECORD_KINDS = (
    'technical_state',
    'technical_history',
    'fundamental_snapshot',
    'fundamental_history',
    'opportunity_state',
    'opportunity_history',
    'alert_event',
    'alert_ack',
    'settings',
    'settings_version',
    'settings_history',
)


class _FakeProvider:
    """Offline Upstox auth stub returning redacted one-use synthetic endpoints."""

    def __init__(self) -> None:
        self.calls = 0

    def authorize_market_feed(self, *, operator_authorized: bool = False) -> AuthorizedFeedEndpoint:
        if operator_authorized is not True:
            raise PermissionError('operator authorization required')
        self.calls += 1
        return AuthorizedFeedEndpoint('wss://example.upstox.com/synthetic-feed')


class _ScriptedSocket:
    """Offline WebSocket transport replaying scripted protobuf frames and errors."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.sent: list[bytes] = []
        self.closed = False

    def send(self, value: bytes) -> None:
        self.sent.append(value)

    def recv(self, timeout: float) -> Any:
        if not self.responses:
            raise ConnectionError('synthetic provider disconnect')
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self) -> None:
        self.closed = True


@contextmanager
def _frozen_settings_clock(fixed_dt: datetime):
    """Temporarily freeze `argus.settings.datetime.now` to a deterministic UTC instant."""
    original_dt = settings_mod.datetime

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_dt if tz is None else fixed_dt.astimezone(tz)

    settings_mod.datetime = _FixedDatetime
    try:
        yield
    finally:
        settings_mod.datetime = original_dt


def _make_protobuf_frame(
    key: str,
    price: float,
    ltt_dt: datetime,
    *,
    current_ts_dt: datetime | None = None,
    ltq: int = 25,
    with_market_ff: bool = False,
) -> bytes:
    """Build an official `MarketDataFeed_pb2.FeedResponse` binary frame."""
    ltt_ms = int(ltt_dt.timestamp() * 1000)
    cur_ms = int((current_ts_dt or ltt_dt).timestamp() * 1000)
    msg = schema.FeedResponse(type=schema.live_feed, currentTs=cur_ms)
    if with_market_ff:
        ff = msg.feeds[key].fullFeed.marketFF
        ff.ltpc.ltp = price
        ff.ltpc.ltt = ltt_ms
        ff.ltpc.ltq = ltq
        ff.vtt = 999999
        bar = ff.marketOHLC.ohlc.add()
        bar.interval = 'I5'
        bar.open = price - 1.0
        bar.high = price + 1.0
        bar.low = price - 1.5
        bar.close = price
        bar.vol = 12000
        bar.ts = ltt_ms
    else:
        ltpc = msg.feeds[key].ltpc
        ltpc.ltp = price
        ltpc.ltt = ltt_ms
        ltpc.ltq = ltq
    return msg.SerializeToString()


def _copy_readonly_db(source: Path, target: Path) -> None:
    """Create a writable backup copy of `source` without mutating `source`."""
    ro_uri = f'file:{source.resolve().as_posix()}?mode=ro'
    with closing(sqlite3.connect(ro_uri, uri=True)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)


def seed_synthetic_fixture(target: Path, *, instrument_count: int = 13) -> None:
    """Seed a deterministic fixture matching `closure_demo_500.sqlite` structure."""
    sessions_2024 = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    as_of = datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc)
    config = AppConfig(
        calendar_policy='fixture_unverified',
        data_mode='SYNTHETIC',
        provider='fixture',
        opportunity_expiry_seconds=259200,
        freshness={'market_seconds': 259200, 'fundamentals_days': 120},
        fundamental_policies=FundamentalPolicies(**SYNTHETIC_SCREENING_POLICIES),
        ranking=RankingConfig(minimum_coverage=Decimal('0.9')),
    )
    variants = (
        'complete', 'missing_cash_flow', 'recent_listing', 'bank', 'nbfc',
        'insurer', 'negative_earnings', 'mixed_basis', 'unknown_availability', 'restated',
    )
    intervals_by_tf = {
        tf: expected_intervals(sessions_2024, tf, 'SYN-FIN-0000')[-201:]
        for tf in _TIMEFRAMES
    }
    provider = FixtureProvider()

    with Store(target) as db:
        with db.transaction():
            for sess in sessions_2024:
                db.put_record('market_session', sess.session_id, sess.model_dump(mode='json'))
            db.put_record('settings', 'current', config.model_dump(mode='json'))
            instrument_ids: list[str] = []
            for idx in range(instrument_count):
                iid = f'SYN-FIN-{idx:04d}'
                instrument_ids.append(iid)
                variant = variants[idx % len(variants)]
                sector = variant if variant in ('bank', 'nbfc', 'insurer') else 'industrial'
                db.put_instrument({
                    'id': iid,
                    'symbol': f'SYNFIN{idx:04d}',
                    'name': f'Synthetic company {iid}',
                    'sector': sector,
                    'data_mode': 'SYNTHETIC',
                })
                db.put_mapping({
                    'id': f'synthetic-map-{iid}',
                    'instrument_id': iid,
                    'provider_key': f'NSE_EQ|{iid}',
                    'data_mode': 'SYNTHETIC',
                })
                obs = synthetic_observations(iid, variant)
                db.put_record('financial_observations', iid, {
                    'instrument_id': iid,
                    'symbol': f'SYNFIN{idx:04d}',
                    'sector': sector,
                    'basis': 'consolidated',
                    'data_mode': 'SYNTHETIC',
                    'updated_at': as_of.isoformat(),
                    'observations': obs,
                })
                snap = compute_metrics(obs, as_of=as_of, sector=sector, basis='consolidated')
                snap.update(
                    instrument_id=iid,
                    symbol=f'SYNFIN{idx:04d}',
                    data_mode='SYNTHETIC',
                    screen=strict_screen(snap, sector_profiles=config.sector_profiles),
                )
                db.put_record('fundamental_snapshot', iid, snap)

                for tf in _TIMEFRAMES:
                    candles = provider.session_candles(iid, tf, intervals_by_tf[tf])
                    for c_idx, candle in enumerate(candles):
                        if c_idx == len(candles) - 1:
                            if idx % 3 == 0:
                                candle.update(open=120, high=120, low=120, close=120, volume=1500)
                            elif idx % 3 == 1:
                                candle.update(open=80, high=80, low=80, close=80, volume=1500)
                            else:
                                candle.update(open=101.0, high=101.0, low=101.0, close=101.0, volume=1000)
                        else:
                            candle.update(open=101.0, high=101.0, low=101.0, close=101.0, volume=1000)
                        candle['available_at'] = '2024-12-31T10:00:00+00:00'
                        db.put_candle(candle)

            db.put_snapshot({'id': 'synthetic-universe', 'observed_at': as_of.isoformat()}, instrument_ids)

        repo = TechnicalRepository(db, sessions_2024, expiry_seconds=259200)
        for iid in instrument_ids:
            for tf in _TIMEFRAMES:
                repo.restore(iid, tf, as_of=as_of)


def collect_db_digest(db: Store) -> dict[str, Any]:
    """Compute per-table/kind counts and canonical SHA-256 hashes for full equivalence checks."""
    counts: dict[str, int] = {}
    hashes: dict[str, str] = {}
    master = hashlib.sha256()

    for kind in _HASHED_RECORD_KINDS:
        h = hashlib.sha256()
        rows = db.db.execute(
            'SELECT kind, id, payload FROM records WHERE kind=? ORDER BY id',
            (kind,),
        ).fetchall()
        counts[kind] = len(rows)
        for row in rows:
            encoded = json.dumps(row, separators=(',', ':')).encode('utf-8')
            h.update(encoded)
            master.update(encoded)
        hashes[kind] = h.hexdigest()

    candle_h = hashlib.sha256()
    candle_rows = db.db.execute(
        'SELECT instrument_id, timeframe, start, source, revision, available_at, payload '
        'FROM candles ORDER BY instrument_id, timeframe, start, source, revision'
    ).fetchall()
    counts['candles'] = len(candle_rows)
    for row in candle_rows:
        encoded = json.dumps(row, separators=(',', ':')).encode('utf-8')
        candle_h.update(encoded)
        master.update(encoded)
    hashes['candles'] = candle_h.hexdigest()

    rev_h = hashlib.sha256()
    rev_rows = db.db.execute(
        'SELECT instrument_id, timeframe, start, source, revision, payload '
        'FROM candles WHERE revision > 1 ORDER BY instrument_id, timeframe, start, source, revision'
    ).fetchall()
    counts['revised_candles'] = len(rev_rows)
    for row in rev_rows:
        encoded = json.dumps(row, separators=(',', ':')).encode('utf-8')
        rev_h.update(encoded)
        master.update(encoded)
    hashes['revised_candles'] = rev_h.hexdigest()

    return {
        'canonical_hash': master.hexdigest(),
        'counts': counts,
        'hashes': hashes,
    }


def _assert_store_closed(store: Store) -> None:
    try:
        store.db.execute('SELECT 1').fetchone()
    except sqlite3.ProgrammingError:
        return
    raise AssertionError('Store connection remained open after shutdown/close')


def _make_synthetic_candle(
    instrument_id: str,
    timeframe: str,
    interval: dict[str, Any],
    *,
    open_: float = 101.0,
    high: float = 102.0,
    low: float = 100.0,
    close: float = 101.5,
    volume: float | None = 1000,
    available_at: datetime | None = None,
    revision: int = 1,
    finalized: bool = True,
    adjustment_basis: str = 'fixture-unadjusted',
) -> dict[str, Any]:
    avail = (available_at or interval['end']).isoformat()
    return {
        'instrument_id': instrument_id,
        'timeframe': timeframe,
        'session_id': interval['session_id'],
        'start': interval['start'].isoformat(),
        'end': interval['end'].isoformat(),
        'available_at': avail,
        'open': open_,
        'high': high,
        'low': low,
        'close': close,
        'volume': volume,
        'source': 'fixture',
        'data_mode': 'SYNTHETIC',
        'adjustment_basis': adjustment_basis,
        'revision': revision,
        'finalized': finalized,
        'provenance': {
            'source': 'fixture',
            'retrieved_at': avail,
            'data_mode': 'SYNTHETIC',
        },
    }


def _run_phase_1_ingestion_and_aggregation(
    db: Store,
    repo: TechnicalRepository,
    sessions: list[Any],
    outcomes: dict[str, Any],
) -> None:
    """Execute Scenarios 1-10 covering aggregation, validation, continuity, and basis checks."""
    jan2_5m = [
        x for x in expected_intervals(sessions, '5m', 'SYN-FIN-0001')
        if x['start'].date() == date(2025, 1, 2)
    ][0]
    jan2_1d = [
        x for x in expected_intervals(sessions, '1d', 'SYN-FIN-0001')
        if x['start'].date() == date(2025, 1, 2)
    ][0]
    jan3_1d = [
        x for x in expected_intervals(sessions, '1d', 'SYN-FIN-0002')
        if x['start'].date() == date(2025, 1, 3)
    ][0]

    # Scenario 1 & 10a: Duplicate market event + out-of-order event in CandleAggregator.
    prov = DataProvenance(
        source='synthetic-feed',
        retrieved_at=jan2_5m['start'],
        data_mode=DataMode.SYNTHETIC,
    )
    agg = CandleAggregator(
        'SYN-FIN-0001', '5m', sessions, source_kind='SAMPLED_PRICE', volume_semantics='UNKNOWN'
    )
    t_late_quote = jan2_5m['start'] + timedelta(minutes=3)
    t_early_quote = jan2_5m['start'] + timedelta(minutes=1)
    ev_late = MarketEvent(
        event_id='agg-evt-2',
        instrument_id='SYN-FIN-0001',
        exchange_event_at=t_late_quote,
        received_at=t_late_quote,
        available_at=t_late_quote,
        provenance=prov,
        price=Decimal('104.5'),
        volume=None,
        volume_semantics='UNKNOWN',
        sequence=2,
    )
    ev_early = MarketEvent(
        event_id='agg-evt-1',
        instrument_id='SYN-FIN-0001',
        exchange_event_at=t_early_quote,
        received_at=t_late_quote,
        available_at=t_late_quote,
        provenance=prov,
        price=Decimal('102.0'),
        volume=None,
        volume_semantics='UNKNOWN',
        sequence=1,
    )
    ev_early_dup = ev_early.model_copy(
        update={
            'received_at': t_late_quote + timedelta(seconds=5),
            'available_at': t_late_quote + timedelta(seconds=5),
        }
    )
    assert agg.push(ev_late) == 'QUEUED'
    assert agg.push(ev_early) == 'QUEUED'
    assert agg.push(ev_early_dup) == 'DUPLICATE'

    # Scenario 4a: Scheduled market closure (holiday 2025-01-01) rejected cleanly by CandleAggregator.
    holiday_ts = datetime(2025, 1, 1, 5, 0, tzinfo=timezone.utc)
    holiday_evt = MarketEvent(
        event_id='holiday-evt-1',
        instrument_id='SYN-FIN-0001',
        exchange_event_at=holiday_ts,
        received_at=t_late_quote,
        available_at=t_late_quote,
        provenance=prov,
        price=Decimal('99.0'),
        volume=None,
        volume_semantics='UNKNOWN',
    )
    try:
        agg.push(holiday_evt)
    except ValueError:
        holiday_agg_rejected = True
    else:
        raise AssertionError('holiday event accepted by CandleAggregator')

    closed_bars = agg.advance(jan2_5m['end'] + timedelta(seconds=1))
    assert len(closed_bars) == 1
    assert closed_bars[0]['open'] == 102.0 and closed_bars[0]['close'] == 104.5
    assert closed_bars[0]['volume'] is None
    agg.finish(jan2_5m['end'] + timedelta(seconds=2))
    outcomes['01_duplicate_market_event'] = {'aggregator_duplicate': True, 'bar_count': len(closed_bars)}
    outcomes['10_out_of_order_event'] = {'reordered_open': closed_bars[0]['open'], 'reordered_close': closed_bars[0]['close']}

    # Scenario 4b: Scheduled market closure / non-trading phase rejected by run_pipeline & TechnicalScanner.
    holiday_candle = {
        'instrument_id': 'SYN-FIN-0004',
        'timeframe': '1d',
        'session_id': 'fixture-all-2025-01-01',
        'start': '2025-01-01T03:45:00+00:00',
        'end': '2025-01-01T10:00:00+00:00',
        'available_at': '2025-01-01T10:00:00+00:00',
        'open': 100.0,
        'high': 101.0,
        'low': 99.0,
        'close': 100.5,
        'volume': 1000,
        'source': 'fixture',
        'data_mode': 'SYNTHETIC',
        'adjustment_basis': 'fixture-unadjusted',
        'revision': 1,
        'finalized': True,
        'provenance': {'source': 'fixture', 'retrieved_at': '2025-01-01T10:00:00+00:00', 'data_mode': 'SYNTHETIC'},
    }
    off_phase_candle = dict(
        holiday_candle,
        session_id='fixture-all-2025-01-02',
        start='2025-01-02T11:00:00+00:00',
        end='2025-01-02T12:00:00+00:00',
        available_at='2025-01-02T12:00:00+00:00',
    )
    valid_jan2 = {(x['session_id'], x['start'].isoformat(), x['end'].isoformat())
                  for x in expected_intervals(sessions, '1d', 'SYN-FIN-0004')}
    closure_res = run_pipeline(
        db,
        lambda *_: [holiday_candle, off_phase_candle],
        lambda x: x,
        [(datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc), datetime(2025, 1, 3, 0, 0, tzinfo=timezone.utc))],
        lambda r: (r['session_id'], r['start'], r['end']) in valid_jan2,
    )
    assert closure_res['rejected'] == 2 and closure_res['inserted'] == 0
    outcomes['04_scheduled_market_closure'] = {
        'aggregator_rejected': holiday_agg_rejected,
        'pipeline_rejected': closure_res['rejected'],
    }

    # Scenario 6: Invalid OHLC (high < low) rejected by validate_candle and run_pipeline.
    bad_ohlc = _make_synthetic_candle('SYN-FIN-0004', '1d', jan2_1d, open_=100.0, high=95.0, low=105.0, close=100.0)
    try:
        validate_candle(bad_ohlc)
    except ValueError:
        invalid_ohlc_caught = True
    else:
        raise AssertionError('invalid OHLC accepted')
    bad_ohlc_res = run_pipeline(
        db,
        lambda *_: [bad_ohlc],
        lambda x: x,
        [(jan2_1d['start'], jan2_1d['end'])],
        lambda r: (r['session_id'], r['start'], r['end']) in valid_jan2,
    )
    assert bad_ohlc_res['rejected'] == 1 and bad_ohlc_res['inserted'] == 0
    outcomes['06_invalid_ohlc'] = {'validate_rejected': invalid_ohlc_caught, 'pipeline_rejected': bad_ohlc_res['rejected']}

    # Scenario 8: Negative volume (validate_candle + negative cumulative volume delta in CandleAggregator).
    neg_vol_candle = _make_synthetic_candle('SYN-FIN-0005', '1d', jan2_1d, volume=-50)
    try:
        validate_candle(neg_vol_candle)
    except ValueError:
        neg_vol_rejected = True
    else:
        raise AssertionError('negative volume accepted')
    neg_vol_res = run_pipeline(
        db,
        lambda *_: [neg_vol_candle],
        lambda x: x,
        [(jan2_1d['start'], jan2_1d['end'])],
        lambda _: True,
    )
    assert neg_vol_res['rejected'] == 1 and neg_vol_res['inserted'] == 0

    cum_agg = CandleAggregator(
        'SYN-FIN-0005',
        '5m',
        sessions,
        source_kind='TRADE_COMPLETE_FIXTURE',
        volume_semantics='CUMULATIVE_SESSION',
        cumulative_baselines={jan2_5m['session_id']: 1000},
    )
    cum_agg.push(MarketEvent(
        event_id='cum-1',
        instrument_id='SYN-FIN-0005',
        exchange_event_at=t_early_quote,
        received_at=t_early_quote,
        available_at=t_early_quote,
        provenance=prov,
        price=Decimal('101.0'),
        volume=Decimal('1200'),
        volume_semantics='CUMULATIVE_SESSION',
    ))
    cum_agg.push(MarketEvent(
        event_id='cum-2',
        instrument_id='SYN-FIN-0005',
        exchange_event_at=t_late_quote,
        received_at=t_late_quote,
        available_at=t_late_quote,
        provenance=prov,
        price=Decimal('102.0'),
        volume=Decimal('1100'),
        volume_semantics='CUMULATIVE_SESSION',
    ))
    cum_bars = cum_agg.advance(jan2_5m['end'] + timedelta(seconds=1))
    assert len(cum_bars) == 1 and cum_bars[0]['volume'] is None
    assert any(issue['code'] == 'NEGATIVE_VOLUME_DELTA' for issue in cum_agg.issues)
    cum_agg.finish(jan2_5m['end'] + timedelta(seconds=2))
    outcomes['08_negative_volume'] = {
        'candle_rejected': neg_vol_rejected and neg_vol_res['rejected'] == 1,
        'cumulative_bar_volume': cum_bars[0]['volume'],
        'negative_delta_issue': True,
    }

    # Scenario 2: Duplicate completed candle in TechnicalRepository (idempotent DUPLICATE).
    c_jan2_0001 = _make_synthetic_candle(
        'SYN-FIN-0001', '1d', jan2_1d, open_=82.0, high=84.0, low=81.0, close=83.0, volume=900,
        available_at=jan2_1d['end'] + timedelta(minutes=1),
    )
    as_of_jan2 = jan2_1d['end'] + timedelta(minutes=1)
    first_proc = repo.process(c_jan2_0001, as_of=as_of_jan2)
    assert first_proc['status'] == 'VALID'
    hist_before_dup = db.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_history'").fetchone()[0]
    candles_before_dup = db.db.execute(
        "SELECT COUNT(*) FROM candles WHERE instrument_id='SYN-FIN-0001' AND timeframe='1d'"
    ).fetchone()[0]
    dup_proc = repo.process(c_jan2_0001, as_of=as_of_jan2)
    assert dup_proc['status'] == 'DUPLICATE'
    assert db.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_history'").fetchone()[0] == hist_before_dup
    assert db.db.execute("SELECT COUNT(*) FROM candles WHERE instrument_id='SYN-FIN-0001' AND timeframe='1d'").fetchone()[0] == candles_before_dup
    outcomes['02_duplicate_completed_candle'] = {'status': dup_proc['status'], 'no_double_count': True}

    # Scenario 10b: Out-of-order finalized candle rejected by TechnicalScanner without corrupting SMA state.
    ooo_scanner = TechnicalScanner(sessions=sessions)
    for row in repo._load_candles('SYN-FIN-0001', '1d', as_of_jan2):
        ooo_scanner.update(row)
    sums_snapshot = dict(ooo_scanner.contexts[('SYN-FIN-0001', '1d')].sums)
    earlier_candle = json.loads(
        db.db.execute(
            "SELECT payload FROM candles WHERE instrument_id='SYN-FIN-0001' AND timeframe='1d' ORDER BY start LIMIT 1"
        ).fetchone()[0]
    )
    try:
        ooo_scanner.update(earlier_candle)
    except ValueError:
        ooo_rejected = True
    else:
        raise AssertionError('out-of-order candle accepted by TechnicalScanner')
    assert ooo_scanner.contexts[('SYN-FIN-0001', '1d')].sums == sums_snapshot
    outcomes['10_out_of_order_event']['scanner_rejected_without_corrupting_sma'] = ooo_rejected

    # Scenario 5: Provisional observation (finalized=False -> PROVISIONAL, no signal confirmation).
    prov_candle = _make_synthetic_candle(
        'SYN-FIN-0004',
        '1d',
        jan2_1d,
        open_=120.0,
        high=125.0,
        low=119.0,
        close=124.0,
        volume=5000,
        available_at=jan2_1d['start'] + timedelta(hours=5),
        finalized=False,
    )
    prov_ctx = TechnicalContext('SYN-FIN-0004', '1d')
    assert prov_ctx.update(prov_candle, contiguous=True)['status'] == 'PROVISIONAL'
    prov_res = repo.process(prov_candle, as_of=jan2_1d['start'] + timedelta(hours=5))
    assert prov_res['status'] == 'PROVISIONAL'
    assert prov_res['projection']['active_opportunities'] == {}
    prov_candles = [
        json.loads(r[0])
        for r in db.db.execute("SELECT payload FROM candles WHERE instrument_id='SYN-FIN-0004' AND timeframe='1d'")
    ]
    prov_audit = audit_warmup('SYN-FIN-0004', '1d', prov_candles, sessions, as_of_jan2)
    assert prov_audit['provisional_interval_count'] == 1
    outcomes['05_provisional_observation'] = {
        'status': prov_res['status'],
        'provisional_interval_count': prov_audit['provisional_interval_count'],
    }

    # Scenario 7: Missing volume (volume=None -> volume_confirmation='UNAVAILABLE' and bar volume None).
    missing_vol_agg = CandleAggregator(
        'SYN-FIN-0005', '5m', sessions, source_kind='TRADE_COMPLETE_FIXTURE', volume_semantics='TRADE_QUANTITY'
    )
    missing_vol_agg.push(MarketEvent(
        event_id='miss-vol-1',
        instrument_id='SYN-FIN-0005',
        exchange_event_at=t_early_quote,
        received_at=t_early_quote,
        available_at=t_early_quote,
        provenance=prov,
        price=Decimal('101.0'),
        volume=None,
        volume_semantics='TRADE_QUANTITY',
    ))
    mv_bars = missing_vol_agg.advance(jan2_5m['end'] + timedelta(seconds=1))
    assert mv_bars[0]['volume'] is None
    assert any(i['code'] == 'MISSING_VOLUME' for i in missing_vol_agg.issues)
    missing_vol_agg.finish(jan2_5m['end'] + timedelta(seconds=2))

    no_vol_candle = _make_synthetic_candle(
        'SYN-FIN-0005', '1d', jan2_1d, open_=120.0, high=122.0, low=119.0, close=121.0, volume=None,
        available_at=as_of_jan2,
    )
    no_vol_res = repo.process(no_vol_candle, as_of=as_of_jan2)
    assert no_vol_res['projection']['snapshot']['volume'] is None
    assert no_vol_res['projection']['snapshot']['volume_confirmation'] == 'UNAVAILABLE'
    assert no_vol_res['projection']['active_opportunities'] == {}
    outcomes['07_missing_volume'] = {
        'volume_confirmation': no_vol_res['projection']['snapshot']['volume_confirmation'],
        'aggregator_bar_volume': mv_bars[0]['volume'],
    }

    # Scenario 9: Incompatible adjustment basis -> INCOMPATIBLE_DATA_BASIS marks active opportunities STALE.
    prior_0012 = repo.active('SYN-FIN-0012', '1d')
    assert prior_0012 and len(prior_0012['active_opportunities']) == 1
    incompat_candle = _make_synthetic_candle(
        'SYN-FIN-0012',
        '1d',
        jan2_1d,
        open_=120.0,
        high=121.0,
        low=119.0,
        close=120.5,
        volume=1200,
        available_at=as_of_jan2,
        adjustment_basis='SPLIT_ADJUSTED',
    )
    incompat_res = repo.process(incompat_candle, as_of=as_of_jan2)
    assert incompat_res['projection']['snapshot']['data_quality_issue']['kind'] == 'INCOMPATIBLE_DATA_BASIS'
    incompat_opps = list(incompat_res['projection']['active_opportunities'].values())
    assert len(incompat_opps) == 1 and incompat_opps[0]['lifecycle_status'] == 'STALE'
    outcomes['09_incompatible_adjustment_basis'] = {
        'issue_kind': incompat_res['projection']['snapshot']['data_quality_issue']['kind'],
        'opportunity_lifecycle': incompat_opps[0]['lifecycle_status'],
    }

    # Scenario 3: Missing eligible interval (skip 2025-01-02 for SYN-FIN-0002 1d, send 2025-01-03 1d).
    as_of_jan3 = jan3_1d['end'] + timedelta(minutes=1)
    c_jan3_0002 = _make_synthetic_candle(
        'SYN-FIN-0002', '1d', jan3_1d, open_=102.0, high=103.0, low=101.0, close=102.5, volume=1100,
        available_at=as_of_jan3,
    )
    gap_issues: list[dict[str, Any]] = []
    gap_scanner = TechnicalScanner(sessions=sessions, gap_recovery=gap_issues.append)
    for row in repo._load_candles('SYN-FIN-0002', '1d', as_of_jan2):
        gap_scanner.update(row)
    gap_scan_out = gap_scanner.update(c_jan3_0002)
    assert len(gap_issues) == 1 and gap_issues[0]['kind'] == 'MISSING_ELIGIBLE_INTERVALS'
    assert gap_scan_out['data_quality_issue']['missing_count'] == 1
    gap_repo_res = repo.process(c_jan3_0002, as_of=as_of_jan3)
    assert gap_repo_res['projection']['snapshot']['data_quality_issue']['kind'] == 'MISSING_ELIGIBLE_INTERVALS'
    audit_0002 = audit_warmup(
        'SYN-FIN-0002',
        '1d',
        [json.loads(r[0]) for r in db.db.execute("SELECT payload FROM candles WHERE instrument_id='SYN-FIN-0002' AND timeframe='1d'")],
        sessions,
        as_of_jan3,
    )
    assert jan2_1d['start'].isoformat() in audit_0002['missing_intervals']
    outcomes['03_missing_eligible_interval'] = {
        'issue_kind': gap_issues[0]['kind'],
        'missing_count': gap_issues[0]['missing_count'],
        'missing_interval': jan2_1d['start'].isoformat(),
    }


def _run_phase_2_live_protobuf_and_recovery(
    target: Path,
    sessions: list[Any],
    outcomes: dict[str, Any],
    opened_services: list[LiveMarketService],
) -> None:
    """Execute Scenarios 1(live), 4(live), 11-16 using MarketDataFeed_pb2 + LiveMarketService."""
    jan2_5m = [
        x for x in expected_intervals(sessions, '5m', 'SYN-FIN-0007')
        if x['start'].date() == date(2025, 1, 2)
    ][0]
    t0 = jan2_5m['start'] + timedelta(minutes=1)          # 2025-01-02T03:46:00Z
    t_bar_close = jan2_5m['end'] + timedelta(seconds=15)  # 2025-01-02T03:50:15Z
    t_late_recv = jan2_5m['end'] + timedelta(minutes=1)   # 2025-01-02T03:51:00Z
    t_disconnect = jan2_5m['end'] + timedelta(minutes=2)  # 2025-01-02T03:52:00Z
    t_recover = jan2_5m['end'] + timedelta(minutes=2, seconds=5)  # 2025-01-02T03:52:05Z

    key = 'NSE_EQ|SYN-FIN-0007'
    mapping = {key: 'SYN-FIN-0007'}
    clock = [t0]

    frame_valid = _make_protobuf_frame(key, 105.0, t0, current_ts_dt=t0, ltq=40, with_market_ff=True)
    frame_dup = _make_protobuf_frame(key, 105.0, t0, current_ts_dt=t0, ltq=40, with_market_ff=True)
    frame_holiday = _make_protobuf_frame(
        key, 103.0, datetime(2025, 1, 1, 5, 0, tzinfo=timezone.utc), current_ts_dt=t0
    )
    frame_close_bar = _make_protobuf_frame(
        key, 106.0, jan2_5m['end'] + timedelta(seconds=10), current_ts_dt=t_bar_close, with_market_ff=True
    )
    frame_late = _make_protobuf_frame(
        key, 104.0, jan2_5m['start'] + timedelta(minutes=2), current_ts_dt=t_late_recv
    )

    sock1 = _ScriptedSocket([
        frame_valid,
        frame_dup,
        frame_holiday,
        frame_close_bar,
        frame_late,
        ConnectionError('synthetic provider disconnect'),
    ])
    sock2 = _ScriptedSocket([])
    sockets = [sock1, sock2]

    provider = _FakeProvider()
    stream = UpstoxV3Stream(
        provider,
        SuppliedProtobufDecoder(schema),
        connector=lambda *_: sockets.pop(0),
        utcnow=lambda: clock[0],
        max_attempts=1,
    )

    canonical_recovery_bar = FixtureProvider().session_candles('SYN-FIN-0007', '5m', [jan2_5m])[0]
    canonical_recovery_bar.update(open=105.0, high=106.0, low=104.0, close=105.5, volume=1100)
    fetch_calls: list[tuple[Any, ...]] = []

    def historical_fetch(provider_key: str, timeframe: str, start: datetime, end: datetime):
        fetch_calls.append((provider_key, timeframe, start, end))
        return [canonical_recovery_bar]

    svc = LiveMarketService(
        target,
        sessions,
        timeframes=('5m',),
        data_mode='SYNTHETIC',
        lease_seconds=60,
        utcnow=lambda: clock[0],
    )
    opened_services.append(svc)
    started = svc.start(
        stream,
        keys=[key],
        mapping=mapping,
        historical_fetch=historical_fetch,
        operator_authorized=True,
    )
    assert started['state'] == 'CONNECTED' and started['verified_live'] is True

    # Step 1: valid protobuf fullFeed.marketFF frame -> QUEUED, 1 event.
    s1 = svc.step(as_of=t0)
    assert s1['poll_status'] == 'QUEUED' and s1['events_pushed'] == 1

    # Step 2: duplicate protobuf quote -> DUPLICATE in aggregator, 0 new events pushed.
    s2 = svc.step(as_of=t0 + timedelta(seconds=5))
    assert s2['poll_status'] == 'QUEUED' and s2['events_pushed'] == 0
    outcomes['01_duplicate_market_event']['live_protobuf_duplicate_events_pushed'] = s2['events_pushed']

    # Step 3: holiday protobuf frame -> AGGREGATOR_EVENT_REJECTED persisted as feed_issue.
    s3 = svc.step(as_of=t0 + timedelta(seconds=10))
    assert any(i['code'] == 'AGGREGATOR_EVENT_REJECTED' for i in s3['issues'])
    outcomes['04_scheduled_market_closure']['live_protobuf_issue_recorded'] = True

    # Step 4: advance past 5m bar end -> sampled bar rendered with volume=None & STALE scanner status.
    clock[0] = t_bar_close
    s4 = svc.step(as_of=t_bar_close)
    assert len(s4['sampled_bars']) == 1 and s4['sampled_bars'][0]['volume'] is None
    assert s4['scanner_outputs'][0]['status'] == 'STALE' and s4['scanner_outputs'][0]['opportunity'] is False

    # Step 5: Scenario 11 - Late event after watermark -> LATE_REJECTED + LATE_EVENT feed_issue.
    clock[0] = t_late_recv
    s5 = svc.step(as_of=t_late_recv)
    assert s5['events_pushed'] == 0
    assert any(i['code'] == 'LATE_EVENT' for i in s5['issues'])
    outcomes['11_late_event'] = {'events_pushed': s5['events_pushed'], 'issue_code': 'LATE_EVENT'}

    # Step 6: Scenario 12 - Provider disconnect -> feed_gap, verified=False, deduplicated alerts.
    clock[0] = t_disconnect
    s6 = svc.step(as_of=t_disconnect)
    assert s6['poll_status'] == 'FEED_ERROR'
    assert s6['health']['state'] == 'STALE' and s6['health']['verified'] is False
    assert s6['health']['verified_live'] is False and s6['health']['active_gaps'] == 1

    s6_repeat = svc.step(as_of=t_disconnect + timedelta(seconds=1))
    assert s6_repeat['health']['state'] == 'STALE'

    with Store(target) as reader:
        disconnect_alerts = [
            json.loads(r[0])
            for r in reader.db.execute("SELECT payload FROM records WHERE kind='alert_event' ORDER BY rowid")
        ]
        alert_types = [a.get('alert_type') for a in disconnect_alerts]
        assert alert_types.count('PROVIDER_DISCONNECT') == 1
        assert alert_types.count('STALE_DATA_WARNING') == 1
        assert not verified_live_health(reader, t_disconnect + timedelta(seconds=1))
    outcomes['12_provider_disconnect'] = {
        'active_gaps': s6['health']['active_gaps'],
        'verified': s6['health']['verified'],
        'provider_disconnect_alerts': 1,
        'stale_data_warning_alerts': 1,
    }

    # Scenario 13: Provider resubscription keeps STALE until backfill completes.
    assert stream.reconnect(operator_authorized=True) is True
    assert stream.state == 'STALE'
    with Store(target) as reader:
        assert not verified_live_health(reader, t_disconnect + timedelta(seconds=2))
    outcomes['13_provider_resubscription'] = {'reconnected': True, 'stream_state': stream.state, 'verified_live': False}

    # Scenario 14: Authoritative gap recovery via LiveMarketService.reconcile_backfill.
    clock[0] = t_recover
    recovered = svc.reconcile_backfill('SYN-FIN-0007', '5m', as_of=t_recover, authorized=True)
    assert recovered['snapshot']['status'] == 'VALID'
    assert len(fetch_calls) == 1

    with Store(target) as reader:
        h_after = read_feed_health(reader, now=t_recover)
        assert h_after['state'] == 'CONNECTED' and h_after['verified_live'] is True and h_after['active_gaps'] == 0
        all_alerts = [
            json.loads(r[0])
            for r in reader.db.execute("SELECT payload FROM records WHERE kind='alert_event' ORDER BY rowid")
        ]
        assert [a.get('alert_type') for a in all_alerts].count('PROVIDER_RECOVERY') == 1

        # Scenario 15: Stale connection health fails closed after lease expiry and for AUTHORIZED_LIVE signals.
        assert verified_live_health(reader, t_recover + timedelta(seconds=30)) is True
        expired_now = t_recover + timedelta(seconds=70)
        assert verified_live_health(reader, expired_now) is False

        with Store(':memory:') as probe:
            with probe.transaction():
                probe.put_record('feed_health', 'current', json.loads(
                    reader.db.execute("SELECT payload FROM records WHERE kind='feed_health' AND id='current'").fetchone()[0]
                ))
                live_sig = {
                    'instrument_id': 'LIVE-PROBE',
                    'timeframe': '5m',
                    'candle_end': t_recover.isoformat(),
                    'available_at': t_recover.isoformat(),
                    'status': 'VALID',
                    'data_mode': 'AUTHORIZED_LIVE',
                    'trend': {'50/200': 'BULLISH'},
                    'volume_confirmation': 'CONFIRMED',
                    'rvol': '2.0',
                    'events': [{'pair': '5/20', 'direction': 'BULLISH', 'event_id': 'live-evt'}],
                }
                probe.put_record('technical_state', 'LIVE-PROBE:5m', {
                    'instrument_id': 'LIVE-PROBE',
                    'timeframe': '5m',
                    'as_of': t_recover.isoformat(),
                    'snapshot': live_sig,
                    'active_opportunities': {'live-opp': {'opportunity_id': 'live-opp', 'signal': live_sig, 'lifecycle_status': 'ACTIVE'}},
                })
            live_eval, _ = evaluate_opportunities(probe, as_of=expired_now, mode='technical')
            assert len(live_eval) == 1
            assert live_eval[0]['lifecycle'] == 'STALE' and live_eval[0]['result'] == 'INSUFFICIENT_DATA'

    outcomes['14_authoritative_gap_recovery'] = {
        'health_state': h_after['state'],
        'active_gaps': h_after['active_gaps'],
        'provider_recovery_alerts': 1,
    }
    outcomes['15_stale_connection_health'] = {
        'expired_lease_verified_live': False,
        'authorized_live_opportunity_lifecycle': live_eval[0]['lifecycle'],
        'authorized_live_opportunity_result': live_eval[0]['result'],
    }

    closed_health = svc.shutdown()
    assert sock2.closed is True and closed_health['state'] == 'DISCONNECTED'

    # Scenario 16: Failed durable gap persistence -> mark_gap_persistence_failure & blocks resubscription.
    with Store(target) as trig_db:
        with trig_db.transaction():
            trig_db.db.execute(
                "CREATE TRIGGER block_gap BEFORE INSERT ON records "
                "WHEN NEW.kind='feed_gap' BEGIN SELECT RAISE(ABORT, 'disk failure'); END"
            )
    t_gap_fail = t_recover + timedelta(minutes=3)
    clock[0] = t_gap_fail
    sock_fail = _ScriptedSocket([ConnectionError('disconnect during disk error')])
    stream_fail = UpstoxV3Stream(
        provider,
        SuppliedProtobufDecoder(schema),
        connector=lambda *_: sock_fail,
        utcnow=lambda: clock[0],
        max_attempts=1,
    )
    svc_fail = LiveMarketService(target, sessions, timeframes=('5m',), utcnow=lambda: clock[0])
    opened_services.append(svc_fail)
    svc_fail.start(stream_fail, keys=[key], mapping=mapping, operator_authorized=True)
    fail_step = svc_fail.step(as_of=t_gap_fail)
    assert fail_step['poll_status'] == 'FEED_ERROR'
    assert stream_fail.recovery_callback_failed is True
    assert stream_fail.reconnect(operator_authorized=True) is False
    assert fail_step['health']['gap_persistence_ok'] is False
    assert fail_step['health']['verified_live'] is False
    svc_fail.shutdown()

    with Store(target) as cleanup_db:
        with cleanup_db.transaction():
            cleanup_db.db.execute('DROP TRIGGER IF EXISTS block_gap')
        issues = [json.loads(r[0]) for r in cleanup_db.db.execute("SELECT payload FROM records WHERE kind='feed_issue'")]
        assert any(i['code'] == 'GAP_PERSISTENCE_FAILURE' for i in issues)
        assert not verified_live_health(cleanup_db, t_gap_fail)
    outcomes['16_failed_durable_gap_persistence'] = {
        'gap_persistence_ok': False,
        'resubscription_blocked': True,
        'gap_persistence_failure_issue': True,
    }


def _finish_workload(db, repo, target, contexts_count, outcomes, meta_after_save,
                     vol_emit, first_alert_id, opp_0009_count):
    # Scenario 27 & 23b: Restart/resumption + recompute_technical rebuilds all contexts cleanly.
    meta_recompute = recompute_technical(db)
    assert meta_recompute['technical_projection_status'] == 'CURRENT'
    assert meta_recompute['recomputed_contexts'] == contexts_count
    assert projection_status(db)['technical_projection_status'] == 'CURRENT'
    assert settings_history(db)['total'] == 1
    outcomes['23_configuration_change'] = {
        'after_save_status': meta_after_save['technical_projection_status'],
        'after_recompute_status': meta_recompute['technical_projection_status'],
        'recomputed_contexts': meta_recompute['recomputed_contexts'],
    }

    # Final post-restart volume correction retraction on SYN-FIN-0000 60m + Scenarios 21 & 22.
    t_final_corr = datetime(2025, 1, 3, 10, 15, 0, tzinfo=timezone.utc)
    t_final_sync = datetime(2025, 1, 3, 10, 16, 0, tzinfo=timezone.utc)
    vol_retract_final = dict(
        vol_emit, revision=vol_emit['revision'] + 1, volume=100, available_at=t_final_corr.isoformat()
    )
    r_final = repo.process(vol_retract_final, as_of=t_final_corr)
    assert r_final['status'] == 'REBUILT'
    assert r_final['projection']['snapshot']['volume_confirmation'] == 'UNCONFIRMED'
    assert not r_final['projection']['active_opportunities']

    sync1 = sync_opportunities(db, as_of=t_final_sync, mode='combined')
    assert sync1['retracted'] >= 1
    assert sync1['alerts_emitted'] >= 1
    sync2 = sync_opportunities(db, as_of=t_final_sync, mode='combined')
    assert sync2['retracted'] == 0 and sync2['emitted'] == 0 and sync2['alerts_emitted'] == 0

    retracted_alerts = product_alerts(target, alert_type='RETRACTED_OPPORTUNITY', limit=500)
    assert retracted_alerts['total'] >= 1
    # Search the acknowledged subset instead of assuming a historical alert
    # appears within the newest 500 entries of an expanding full-universe log.
    acknowledged = query_alerts(db, acknowledged=True, limit=500)
    assert any(a['id'] == first_alert_id for a in acknowledged['records'])
    final_opps = product_opportunities(target, mode='combined', limit=500, evaluation_at=t_final_sync)
    assert final_opps['total'] > 0

    opp_0000_60m = [
        json.loads(r[0])
        for r in db.db.execute(
            "SELECT payload FROM records WHERE kind='opportunity_state' "
            "AND json_extract(payload,'$.instrument_id')='SYN-FIN-0000' "
            "AND json_extract(payload,'$.timeframe')='60m'"
        )
    ]
    assert opp_0000_60m and all(o['result'] == 'NO_MATCH' and o['lifecycle'] == 'RETRACTED' for o in opp_0000_60m)
    opp_history_retracts = db.db.execute(
        "SELECT COUNT(*) FROM records WHERE kind='opportunity_history' AND json_extract(payload,'$.action')='RETRACT'"
    ).fetchone()[0]
    assert opp_history_retracts >= 5

    outcomes['21_combined_opportunity_invalidation'] = {
        'syn_fin_0009_retracted': opp_0009_count,
        'syn_fin_0000_60m_retracted': len(opp_0000_60m),
    }
    outcomes['22_opportunity_retraction'] = {
        'opportunity_history_retracts': opp_history_retracts,
        'retracted_alerts_total': retracted_alerts['total'],
        'dedup_repeat_alerts_emitted': sync2['alerts_emitted'],
    }
    outcomes['27_restart_and_resumption'] = {
        'resumed': True,
        'final_opportunities_total': final_opps['total'],
    }

    digest = collect_db_digest(db)
    return {
        'contexts': contexts_count,
        'digest': digest,
        'scenarios': outcomes,
    }


def run_workload(
    source: Path | None,
    target: Path,
    *,
    interrupt: bool = False,
    instrument_count: int = 500,
    checkpoint_path: Path | None = None,
) -> dict[str, Any]:
    """Execute the full 27-scenario integrated workload on `target`."""
    if source is not None:
        _copy_readonly_db(source, target)
    else:
        seed_synthetic_fixture(target, instrument_count=instrument_count)

    sessions = fixture_calendar(date(2024, 1, 1), date(2025, 1, 10), holidays=[date(2025, 1, 1)])
    outcomes: dict[str, Any] = {}
    opened_stores: list[Store] = []
    opened_services: list[LiveMarketService] = []

    def open_store() -> Store:
        s = Store(target)
        opened_stores.append(s)
        return s

    try:
        t_setup_fund = datetime(2025, 1, 1, 0, 0, 30, tzinfo=timezone.utc)
        t_setup_sync = datetime(2025, 1, 1, 0, 1, 0, tzinfo=timezone.utc)

        db = open_store()
        assert db.count('instruments') >= instrument_count
        contexts_count = db.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_state'").fetchone()[0]
        assert contexts_count >= instrument_count * 4

        with db.transaction():
            for sess in sessions:
                if sess.trading_date >= date(2025, 1, 1):
                    db.put_record('market_session', sess.session_id, sess.model_dump(mode='json'))
            db.put_record('watchlist', 'CoreWatchlist', {
                'name': 'CoreWatchlist',
                'instruments': ['SYN-FIN-0000', 'SYN-FIN-0009'],
            })

        for iid in ('SYN-FIN-0000', 'SYN-FIN-0009'):
            res_f = ingest_financial_observations(db, iid, [], as_of=t_setup_fund)
            assert res_f['verdict'] == 'PASS'

        initial_sync = sync_opportunities(db, as_of=t_setup_sync, mode='combined')
        assert initial_sync['emitted'] > 0
        assert initial_sync['alerts_emitted'] > 0
        initial_matches = product_opportunities(
            target, mode='combined', result_filter='MATCH', limit=500, evaluation_at=t_setup_sync
        )
        assert initial_matches['total'] > 0

        repo = TechnicalRepository(db, sessions, expiry_seconds=259200)
        _run_phase_1_ingestion_and_aggregation(db, repo, sessions, outcomes)
        db.close()
        _assert_store_closed(db)

        # Phase 2: LiveMarketService + UpstoxV3Stream + MarketDataFeed_pb2.
        _run_phase_2_live_protobuf_and_recovery(target, sessions, outcomes, opened_services)

        # Phase 3: Historical corrections, financial revisions, alerts, settings, tx rollback.
        db = open_store()
        repo = TechnicalRepository(db, sessions, expiry_seconds=259200)

        # Scenario 17: Historical price correction (revision=2) on SYN-FIN-0000 (5m, 15m).
        t_corr_price = datetime(2025, 1, 3, 10, 5, 0, tzinfo=timezone.utc)
        retracted_price_contexts = 0
        for tf in ('5m', '15m'):
            prior = repo.active('SYN-FIN-0000', tf)
            assert prior and len(prior['active_opportunities']) == 1
            start = next(iter(prior['active_opportunities'].values()))['signal']['candle_start']
            old = json.loads(
                db.db.execute(
                    'SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? AND start=? ORDER BY revision DESC LIMIT 1',
                    ('SYN-FIN-0000', tf, start),
                ).fetchone()[0]
            )
            corrected = dict(
                old,
                revision=old['revision'] + 1,
                available_at=t_corr_price.isoformat(),
                open=100.0,
                high=100.0,
                low=100.0,
                close=100.0,
            )
            res = repo.process(corrected, as_of=t_corr_price)
            assert res['status'] == 'REBUILT' and not res['projection']['active_opportunities']
            assert repo.process(corrected, as_of=t_corr_price)['status'] == 'DUPLICATE'
            retracted_price_contexts += 1
        outcomes['17_historical_price_correction'] = {'rebuilt_contexts': retracted_price_contexts, 'duplicate_suppressed': True}

        # Scenario 18 (parts 1 & 2): Volume correction retracts (rev=2) then emits (rev=3) on SYN-FIN-0000 60m.
        t_corr_vol_retract = datetime(2025, 1, 3, 10, 6, 0, tzinfo=timezone.utc)
        t_corr_vol_emit = datetime(2025, 1, 3, 10, 7, 0, tzinfo=timezone.utc)
        prior_60m = repo.active('SYN-FIN-0000', '60m')
        assert prior_60m and len(prior_60m['active_opportunities']) == 1
        start_60m = next(iter(prior_60m['active_opportunities'].values()))['signal']['candle_start']
        old_60m = json.loads(
            db.db.execute(
                'SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? AND start=? ORDER BY revision DESC LIMIT 1',
                ('SYN-FIN-0000', '60m', start_60m),
            ).fetchone()[0]
        )
        vol_retract = dict(old_60m, revision=old_60m['revision'] + 1, volume=100, available_at=t_corr_vol_retract.isoformat())
        r_vol_ret = repo.process(vol_retract, as_of=t_corr_vol_retract)
        assert r_vol_ret['status'] == 'REBUILT'
        assert r_vol_ret['projection']['snapshot']['volume_confirmation'] == 'UNCONFIRMED'
        assert not r_vol_ret['projection']['active_opportunities']

        vol_emit = dict(vol_retract, revision=vol_retract['revision'] + 1, volume=3000, available_at=t_corr_vol_emit.isoformat())
        r_vol_emit = repo.process(vol_emit, as_of=t_corr_vol_emit)
        assert r_vol_emit['status'] == 'REBUILT'
        assert r_vol_emit['projection']['snapshot']['volume_confirmation'] == 'CONFIRMED'
        assert len(r_vol_emit['projection']['active_opportunities']) == 1
        outcomes['18_volume_correction'] = {
            'retracted_confirmation': r_vol_ret['projection']['snapshot']['volume_confirmation'],
            'reemitted_confirmation': r_vol_emit['projection']['snapshot']['volume_confirmation'],
        }

        # Scenarios 19 & 20: Financial statement revision & fundamental reevaluation (PASS -> FAIL) on SYN-FIN-0009.
        t_fund_rev = datetime(2025, 1, 3, 10, 8, 0, tzinfo=timezone.utc)
        base_obs_0009 = json.loads(
            db.db.execute("SELECT payload FROM records WHERE kind='financial_observations' AND id='SYN-FIN-0009'").fetchone()[0]
        )['observations']
        restated_obs: list[dict[str, Any]] = []
        for field, new_val in (('net_profit', '-15'), ('net_income_common', '-15'), ('revenue', '80')):
            orig = next(x for x in base_obs_0009 if x['field'] == field and x['period_end'] == '2024-03-31')
            restated_obs.append(dict(
                orig,
                value=new_val,
                available_at=t_fund_rev.isoformat(),
                revision='synthetic-restatement-2025-01-03',
            ))
        fund_outcome = ingest_financial_observations(db, 'SYN-FIN-0009', restated_obs, as_of=t_fund_rev)
        assert fund_outcome['previous_verdict'] == 'PASS'
        assert fund_outcome['verdict'] == 'FAIL'
        assert fund_outcome['history_action'] == 'RETRACT'
        assert fund_outcome['retracted_opportunities'] >= 1
        fund_hist = [
            json.loads(r[0])
            for r in db.db.execute("SELECT payload FROM records WHERE kind='fundamental_history'")
            if json.loads(r[0])['instrument_id'] == 'SYN-FIN-0009'
        ]
        assert any(h['action'] == 'RETRACT' and h['new_verdict'] == 'FAIL' for h in fund_hist)
        opp_0009 = [
            json.loads(r[0])
            for r in db.db.execute(
                "SELECT payload FROM records WHERE kind='opportunity_state' AND json_extract(payload,'$.instrument_id')='SYN-FIN-0009'"
            )
        ]
        assert opp_0009 and all(o['result'] == 'NO_MATCH' and o['lifecycle'] == 'RETRACTED' for o in opp_0009)
        outcomes['19_financial_statement_revision'] = {
            'inserted': fund_outcome['inserted'],
            'previous_verdict': fund_outcome['previous_verdict'],
            'new_verdict': fund_outcome['verdict'],
        }
        outcomes['20_fundamental_reevaluation'] = {
            'history_action': fund_outcome['history_action'],
            'retracted_opportunities': fund_outcome['retracted_opportunities'],
        }

        # Alert acknowledgement persisted before interruption.
        first_alert_id = db.db.execute("SELECT id FROM records WHERE kind='alert_event' ORDER BY id LIMIT 1").fetchone()[0]
        ack_res = acknowledge_alert_record(db, first_alert_id)
        assert ack_res['acknowledged'] is True

        # Ensure max technical_state as_of reaches T_SETTINGS so recompute_technical sync sees all updates.
        t_settings = datetime(2025, 1, 3, 10, 10, 0, tzinfo=timezone.utc)
        repo.advance_clock('SYN-FIN-0000', '1d', as_of=t_settings)

        # Scenario 25: Persistence transaction failure rolls back cleanly.
        records_before_tx = db.count('records')
        try:
            with db.transaction():
                db.put_record('acceptance_probe', 'rollback', {'data_mode': 'SYNTHETIC'})
                raise RuntimeError('synthetic forced transaction failure')
        except RuntimeError:
            pass
        assert db.count('records') == records_before_tx
        outcomes['25_persistence_transaction_failure'] = {'rolled_back': True, 'records_unchanged': True}

        # Scenario 24: Failed configuration update does not mutate saved settings.
        current_cfg = AppConfig.model_validate_json(
            db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()[0]
        )
        for bad_kwargs in ({'rvol_threshold': -1}, {'data_mode': 'AUTHORIZED_LIVE', 'provider': 'fixture'}):
            try:
                AppConfig(**bad_kwargs)
            except (ValidationError, ValueError):
                pass
            else:
                raise AssertionError(f'invalid AppConfig accepted: {bad_kwargs}')
        after_bad_cfg = AppConfig.model_validate_json(
            db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()[0]
        )
        assert after_bad_cfg.fingerprint() == current_cfg.fingerprint()
        outcomes['24_failed_configuration_update'] = {'rejected_count': 2, 'settings_unchanged': True}

        # Scenario 23a: Configuration change -> RECOMPUTATION_REQUIRED + stale projections.
        new_cfg = current_cfg.model_copy(update={'rvol_threshold': 1.25})
        with _frozen_settings_clock(t_settings):
            meta_after_save = save_settings(db, new_cfg)
        assert meta_after_save['technical_projection_status'] == 'RECOMPUTATION_REQUIRED'
        stale_tech_opps = product_opportunities(target, mode='technical', limit=500, evaluation_at=t_settings)
        assert not any(r['result'] == 'MATCH' for r in stale_tech_opps['records'])

        # Scenario 26: Process interruption (tear down Store and TechnicalRepository when interrupt=True).
        if interrupt:
            repo = None  # type: ignore[assignment]
            db.close()
            _assert_store_closed(db)
            db = open_store()
            repo = TechnicalRepository(db, sessions, expiry_seconds=259200, rvol_threshold=1.25)
            assert projection_status(db)['technical_projection_status'] == 'RECOMPUTATION_REQUIRED'
            assert db.db.execute("SELECT 1 FROM records WHERE kind='alert_ack' AND id=?", (first_alert_id,)).fetchone()
        else:
            repo = TechnicalRepository(db, sessions, expiry_seconds=259200, rvol_threshold=1.25)

        outcomes['26_process_interruption'] = {'interrupted': interrupt, 'state_preserved': True}

        if checkpoint_path is not None:
            # Publish the checkpoint only after all SQLite transactions commit.
            # The coordinator kills this process while its database handle is open.
            checkpoint = {
                'contexts_count': contexts_count, 'outcomes': outcomes,
                'meta_after_save': meta_after_save, 'vol_emit': vol_emit,
                'first_alert_id': first_alert_id, 'opp_0009_count': len(opp_0009),
            }
            temporary = checkpoint_path.with_suffix('.tmp')
            temporary.write_text(json.dumps(checkpoint), encoding='utf-8')
            os.replace(temporary, checkpoint_path)
            while True:
                sleep(1)

        return _finish_workload(db, repo, target, contexts_count, outcomes, meta_after_save,
                                vol_emit, first_alert_id, len(opp_0009))

    finally:
        # Release all runtime and SQLite handles even when an assertion fails.
        for service in opened_services:
            if service.stream is not None:
                try: service.stream.close()
                except Exception: pass
            if service._owner_lock is not None:
                try: service._owner_lock.close()
                except Exception: pass
            if service.store is not None:
                try: service.store.close()
                except Exception: pass
                service.store = None
        for handle in opened_stores:
            try: handle.close()
            except Exception: pass


def resume_interrupted_workload(target: Path, checkpoint_path: Path) -> dict[str, Any]:
    checkpoint = json.loads(checkpoint_path.read_text(encoding='utf-8'))
    sessions = fixture_calendar(date(2024, 1, 1), date(2025, 1, 10), holidays=[date(2025, 1, 1)])
    with Store(target) as db:
        assert projection_status(db)['technical_projection_status'] == 'RECOMPUTATION_REQUIRED'
        assert db.db.execute("SELECT 1 FROM records WHERE kind='alert_ack' AND id=?",
                             (checkpoint['first_alert_id'],)).fetchone()
        repo = TechnicalRepository(db, sessions, expiry_seconds=259200, rvol_threshold=1.25)
        return _finish_workload(db, repo, target, checkpoint['contexts_count'], checkpoint['outcomes'],
                                checkpoint['meta_after_save'], checkpoint['vol_emit'],
                                checkpoint['first_alert_id'], checkpoint['opp_0009_count'])


def run_with_process_interruption(source: Path | None, target: Path, checkpoint: Path,
                                  instrument_count: int = 500) -> dict[str, Any]:
    args = [sys.executable, '-m', 'scripts.integrated_adversarial', '--checkpoint-worker',
            str(target), str(checkpoint), str(instrument_count), str(source) if source else '']
    log_path = checkpoint.with_suffix('.log')
    with log_path.open('w', encoding='utf-8') as log:
        process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
        deadline = perf_counter() + 900
        try:
            while not checkpoint.exists():
                if process.poll() is not None:
                    detail = log_path.read_text(encoding='utf-8', errors='replace')[-4000:]
                    raise RuntimeError(f'interruption worker exited {process.returncode}: {detail}')
                if perf_counter() >= deadline:
                    raise TimeoutError(f'interruption worker did not reach checkpoint; see {log_path}')
                sleep(0.2)
            process.kill()
            process.wait(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=30)
    result_path = checkpoint.with_suffix('.result.json')
    completed = subprocess.run(
        [sys.executable, '-m', 'scripts.integrated_adversarial', '--resume-worker',
         str(target), str(checkpoint), str(result_path)],
        capture_output=True, text=True, timeout=900,
    )
    if completed.returncode:
        raise RuntimeError(f'resumption worker exited {completed.returncode}: {completed.stderr[-4000:]}')
    return json.loads(result_path.read_text(encoding='utf-8'))


def main() -> None:
    source_revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    source_tree_dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], text=True).strip())
    source = Path('data/closure_demo_500.sqlite')
    source_arg = source if source.exists() else None
    started = perf_counter()

    with tempfile.TemporaryDirectory(prefix='argus-integrated-', dir='data') as directory:
        temp_dir_path = Path(directory)
        uninterrupted = run_workload(source_arg, temp_dir_path / 'uninterrupted.sqlite', interrupt=False)
        interrupted = run_with_process_interruption(
            source_arg, temp_dir_path / 'interrupted.sqlite', temp_dir_path / 'checkpoint.json'
        )

    assert not temp_dir_path.exists()
    assert uninterrupted['digest'] == interrupted['digest']
    assert uninterrupted['contexts'] == interrupted['contexts'] >= 2000

    # Compare all scenarios except the explicit interrupt flag in scenario 26.
    u_scenarios = {k: v for k, v in uninterrupted['scenarios'].items() if k != '26_process_interruption'}
    i_scenarios = {k: v for k, v in interrupted['scenarios'].items() if k != '26_process_interruption'}
    assert u_scenarios == i_scenarios
    assert sorted(uninterrupted['scenarios'].keys()) == sorted(interrupted['scenarios'].keys())
    assert len(uninterrupted['scenarios']) == 27

    result = {
        'status': 'PASS_FOR_TESTED_SYNTHETIC_SCENARIOS',
        'source_revision': source_revision,
        'source_tree_dirty_at_start': source_tree_dirty,
        'data_mode': 'SYNTHETIC',
        'source_database': str(source) if source_arg else 'seeded_synthetic_500',
        'uninterrupted': uninterrupted,
        'interrupted': interrupted,
        'equivalence': {
            'canonical_hash_match': uninterrupted['digest']['canonical_hash'] == interrupted['digest']['canonical_hash'],
            'counts_match': uninterrupted['digest']['counts'] == interrupted['digest']['counts'],
            'per_kind_hashes_match': uninterrupted['digest']['hashes'] == interrupted['digest']['hashes'],
            'scenario_outcomes_match': u_scenarios == i_scenarios,
            'temp_dir_cleaned': not temp_dir_path.exists(),
        },
        'elapsed_seconds': round(perf_counter() - started, 3),
        'scenarios_covered': [
            '01_duplicate_market_event',
            '02_duplicate_completed_candle',
            '03_missing_eligible_interval',
            '04_scheduled_market_closure',
            '05_provisional_observation',
            '06_invalid_ohlc',
            '07_missing_volume',
            '08_negative_volume',
            '09_incompatible_adjustment_basis',
            '10_out_of_order_event',
            '11_late_event',
            '12_provider_disconnect',
            '13_provider_resubscription',
            '14_authoritative_gap_recovery',
            '15_stale_connection_health',
            '16_failed_durable_gap_persistence',
            '17_historical_price_correction',
            '18_volume_correction',
            '19_financial_statement_revision',
            '20_fundamental_reevaluation',
            '21_combined_opportunity_invalidation',
            '22_opportunity_retraction',
            '23_configuration_change',
            '24_failed_configuration_update',
            '25_persistence_transaction_failure',
            '26_process_interruption',
            '27_restart_and_resumption',
        ],
        'limitations': [
            'Synthetic fixture and offline protobuf frames; no authentic provider or exchange verification',
            'Compares canonical persisted domain tables and candles across uninterrupted and interrupted runs',
            'The interrupted worker is killed after publishing a durable checkpoint; a new process resumes from the database',
        ],
    }
    write_json('reports/FINAL', 'integrated_adversarial_results.json', result)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--checkpoint-worker':
        worker_target, worker_checkpoint, worker_count, worker_source = sys.argv[2:]
        run_workload(Path(worker_source) if worker_source else None, Path(worker_target),
                     interrupt=True, instrument_count=int(worker_count), checkpoint_path=Path(worker_checkpoint))
    elif len(sys.argv) > 1 and sys.argv[1] == '--resume-worker':
        worker_target, worker_checkpoint, worker_result = sys.argv[2:]
        result = resume_interrupted_workload(Path(worker_target), Path(worker_checkpoint))
        Path(worker_result).write_text(json.dumps(result), encoding='utf-8')
    else:
        main()
