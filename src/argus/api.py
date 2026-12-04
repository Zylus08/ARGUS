"""Read-only local operational API. Synthetic mode is always labelled."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool

from argus.alerts import acknowledge_alert_record, query_alerts as query_unified_alerts
from argus.backtest import evaluate as evaluate_backtest, evaluate_saved_fixture
from argus.config import AppConfig
import argus.config as config_models
from argus.coverage import audit_store_coverage
from argus.financial_import import FinancialImport, ImportedFinancialObservation
from argus.fundamental import normalize_financial_observations
from argus.fundamental_service import ingest_financial_observations, repair_financial_screening
from argus.live_health import read_feed_health
from argus.live_service import LiveMarketService
from argus.metric_registry import HISTORY_METRICS, SCALAR_METRICS, registry as financial_metric_registry
from argus.market_status import market_session_status
from argus.opportunities import sync_opportunities
from argus.product import (
    alerts as query_alerts,
    fundamentals as query_fundamentals,
    opportunities as query_opportunities,
)
from argus.providers import FixtureProvider, UpstoxProvider
from argus.settings import (
    projection_status,
    recompute_technical,
    save_settings,
    settings_history as query_settings_history,
)
from argus.storage import Store
from argus.technical_service import query as query_technical


_SAFE_API_ERRORS = frozenset({
    'invalid pagination', 'unsupported query', 'unsupported order_by', 'invalid mode', 'invalid result filter',
    'evaluation_at must be timezone aware', 'metric is required for metric filters',
    'metric minimum must not exceed maximum', 'strategy profile not found or disabled',
    'timeframe conflicts with strategy entry timeframe', 'signal availability must be timezone aware',
    'holding_bars must be positive', 'invalid costs', 'completed bars required',
    'incompatible context or price basis', 'duplicates or revisions require prior reconciliation',
    'signal context mismatch', 'No stored candles for this context.',
    'Only the synthetic fixture calendar is available for this backtest.',
    'Revisions require point-in-time reconciliation before backtesting.',
    'Stored candle is not on the fixture calendar.', 'Stored candles have a missing or incompatible fixture interval.',
    'Signal corrections require point-in-time replay before backtesting.',
    'Selected SMA periods are not supported by reconstruction.',
    'No persisted versioned session calendar; reconstruction is unavailable.',
    'Persisted session calendar does not match projection calendar.',
    'Canonical candles do not reconstruct an existing technical snapshot.',
})


def _safe_api_error(exc):
    message = str(exc)
    return message if message in _SAFE_API_ERRORS else 'Invalid or unavailable input.'


class WatchlistInput(BaseModel):
    instruments: list[str] = Field(max_length=1000)


class WatchlistRename(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class WatchlistMember(BaseModel):
    instrument_id: str = Field(min_length=1, max_length=120)


class FinancialRepair(BaseModel):
    operator_authorized: StrictBool


class BacktestInput(BaseModel):
    candles: list[dict] = Field(max_length=10000)
    signals: list[dict] = Field(max_length=10000)
    holding_bars: int = Field(default=5, ge=1, le=1000)
    cost_bps: float = Field(default=10, ge=0, le=1000)
    slippage_bps: float = Field(default=5, ge=0, le=1000)


class SavedBacktestInput(BaseModel):
    instrument_id: str = Field(min_length=1, max_length=120)
    timeframe: str
    holding_bars: int = Field(default=5, ge=1, le=1000)
    cost_bps: float = Field(default=10, ge=0, le=1000)
    slippage_bps: float = Field(default=5, ge=0, le=1000)


def create_app(path=None):
    db_path = path or os.environ.get('ARGUS_DB_PATH', './data/argus.sqlite3')

    @asynccontextmanager
    async def lifespan(app):
        app.state.db_path = db_path
        store = Store(db_path)
        store.close()
        app.state.live_service = LiveMarketService(db_path)
        try:
            yield
        finally:
            app.state.live_service.shutdown()

    app = FastAPI(title='ARGUS Foundation', version='0.1.0', lifespan=lifespan)

    # Pydantic errors contain raw input and custom exception context. Never
    # reflect those values: a mistyped credential can otherwise reach the UI.
    safe_fields = {'body', 'query', 'path', 'header'}
    for value in list(vars(config_models).values()) + [WatchlistInput, WatchlistRename, WatchlistMember, BacktestInput, SavedBacktestInput, FinancialImport, ImportedFinancialObservation, FinancialRepair]:
        if isinstance(value, type) and issubclass(value, BaseModel):
            safe_fields.update(value.model_fields)
    messages = {
        'less_than_equal': 'Input exceeds the allowed maximum',
        'less_than': 'Input must be below the allowed maximum',
        'greater_than_equal': 'Input is below the allowed minimum',
        'greater_than': 'Input must exceed the allowed minimum',
        'missing': 'Required field is missing',
        'extra_forbidden': 'Unexpected field',
    }

    @app.exception_handler(RequestValidationError)
    async def sanitized_validation_error(_request: Request, exc: RequestValidationError):
        detail = []
        for error in exc.errors():
            kind = error.get('type', 'invalid')
            loc = [part if isinstance(part, int) or (isinstance(part, str) and part in safe_fields)
                   else '<field>' for part in error.get('loc', ())]
            if kind == 'extra_forbidden' and loc:
                loc[-1] = '<field>'
            detail.append({'type': kind, 'loc': loc, 'msg': messages.get(kind, 'Invalid value')})
        return JSONResponse({'detail': detail}, status_code=422)

    @app.middleware('http')
    async def local_origin_guard(request: Request, call_next):
        # Explicit host checks reduce cross-origin local-service abuse.
        host = request.headers.get('host', '')
        try:
            parsed = urlsplit('http://' + host)
            if parsed.hostname not in ('localhost', '127.0.0.1', '::1') or parsed.username or parsed.password:
                return JSONResponse({'detail': 'Local host required'}, status_code=403)
            origin = request.headers.get('origin')
            if origin:
                source = urlsplit(origin)
                if source.scheme not in ('http', 'https') or source.netloc.lower() != host.lower():
                    return JSONResponse({'detail': 'Same-origin requests required'}, status_code=403)
        except ValueError:
            return JSONResponse({'detail': 'Invalid host'}, status_code=403)
        response = await call_next(request)
        if request.url.path == '/app' or request.url.path.startswith('/app/'):
            response.headers['Cache-Control'] = 'no-cache'
        return response

    def view():
        store = Store(db_path)
        try:
            counts = {x: store.count(x) for x in ('instruments', 'snapshots', 'memberships', 'mappings', 'candles', 'records')}
            return counts
        finally:
            store.close()

    def envelope(**values):
        store = Store(db_path)
        try:
            modes = {r[0] for r in store.db.execute("SELECT DISTINCT COALESCE(json_extract(payload, '$.data_mode'), json_extract(payload, '$.mode'), 'UNAVAILABLE') FROM instruments")}
            modes.update(r[0] for r in store.db.execute("SELECT DISTINCT COALESCE(json_extract(payload, '$.data_mode'), 'UNAVAILABLE') FROM candles"))
        finally:
            store.close()
        mode = 'SYNTHETIC' if modes == {'SYNTHETIC'} else 'UNAVAILABLE'
        return {
            'data_mode': mode,
            'provenance': 'local database; source details in records; no live feed',
            'last_update': None,
            'provider_verification': 'UNVERIFIED',
            'limitations': ['No authenticated provider validation', 'No live data'],
            **values,
        }

    def synthetic_replay_time(as_of):
        if as_of is None:
            return None
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise HTTPException(422, 'Replay timestamp must be timezone aware')
        with Store(db_path) as store:
            demo = store.db.execute("SELECT 1 FROM records WHERE kind='demo_strategy' AND id='current'").fetchone()
            invalid = store.db.execute("SELECT COUNT(*) FROM instruments WHERE COALESCE(json_extract(payload,'$.data_mode'),'UNAVAILABLE') != 'SYNTHETIC'").fetchone()[0]
            invalid += store.db.execute("SELECT COUNT(*) FROM candles WHERE COALESCE(json_extract(payload,'$.data_mode'),'UNAVAILABLE') != 'SYNTHETIC'").fetchone()[0]
            invalid += store.db.execute("SELECT COUNT(*) FROM records WHERE kind='fundamental_snapshot' AND COALESCE(json_extract(payload,'$.data_mode'),'UNAVAILABLE') != 'SYNTHETIC'").fetchone()[0]
        if not demo or invalid:
            raise HTTPException(403, 'Explicit synthetic demonstration dataset required for replay')
        return as_of

    @app.get('/health')
    def health():
        return envelope(status='ok', observed_at=datetime.now(timezone.utc).isoformat())

    @app.get('/api/v1/system/status')
    def status():
        with Store(db_path) as store:
            demo = store.db.execute("SELECT payload FROM records WHERE kind='demo_strategy' AND id='current'").fetchone()
            gaps = store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]
            health_info = read_feed_health(store)
            session_info = market_session_status(store)
        return envelope(
            counts=view(),
            demonstration_strategy=json.loads(demo[0]) if demo else None,
            market_session=session_info,
            feed_recovery={
                'status': 'RECOVERY_REQUIRED' if gaps else 'NO_RECORDED_GAPS',
                'affected_contexts': gaps,
                'live_connection': health_info['state'],
                'verified_live': health_info['verified_live'],
            },
        )

    @app.get('/api/v1/providers')
    def providers():
        with Store(db_path) as store:
            health_info = read_feed_health(store)
            gaps = store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]
        fixture_profile = FixtureProvider().capability_profile()
        upstox_profile = UpstoxProvider().capability_profile()
        return envelope(
            feed_health=health_info,
            providers=[
                {
                    'id': 'fixture',
                    'status': 'SYNTHETIC',
                    'capabilities': fixture_profile,
                },
                {
                    'id': 'upstox',
                    'status': health_info['state'],
                    'verified_live': health_info['verified_live'],
                    'active_gaps': gaps,
                    'health': health_info,
                    'capabilities': upstox_profile,
                },
            ],
        )

    @app.get('/api/v1/universe')
    def universe():
        return envelope(counts=view(), warning='membership is snapshot-specific; no historical membership inferred')

    @app.get('/api/v1/universe/coverage')
    def universe_coverage():
        return envelope(counts=view(), authentic_reconciliation='UNVERIFIED')

    @app.get('/api/v1/universe/snapshots')
    def universe_snapshots(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        with Store(db_path) as store:
            total = store.db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0]
            rows = store.db.execute('SELECT payload FROM snapshots ORDER BY observed_at DESC, id LIMIT ? OFFSET ?',
                                    (limit, offset)).fetchall()
        safe_fields = ('id', 'observed_at', 'data_mode', 'source_hash', 'universe', 'verification')
        records = [{k: value[k] for k in safe_fields if k in value} for value in (json.loads(r[0]) for r in rows)]
        return envelope(records=records, total=total, limit=limit, offset=offset)

    @app.get('/api/v1/universe/snapshots/{snapshot_id}/members')
    def universe_members(snapshot_id: str, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        with Store(db_path) as store:
            if not store.db.execute('SELECT 1 FROM snapshots WHERE id=?', (snapshot_id,)).fetchone():
                raise HTTPException(404, 'Universe snapshot not found')
            total = store.db.execute('SELECT COUNT(*) FROM memberships WHERE snapshot_id=?', (snapshot_id,)).fetchone()[0]
            rows = store.db.execute('SELECT i.payload FROM memberships m JOIN instruments i ON i.id=m.instrument_id '
                                    'WHERE m.snapshot_id=? ORDER BY m.instrument_id LIMIT ? OFFSET ?',
                                    (snapshot_id, limit, offset)).fetchall()
        safe_fields = ('id', 'symbol', 'name', 'sector', 'industry', 'exchange', 'series', 'isin',
                       'listing_status', 'data_mode', 'source_hash')
        records = [{k: value[k] for k in safe_fields if k in value} for value in (json.loads(r[0]) for r in rows)]
        return envelope(snapshot_id=snapshot_id, records=records, total=total,
                        limit=limit, offset=offset, warning='Membership is specific to this snapshot.')

    @app.get('/api/v1/sectors')
    def sectors(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        with Store(db_path) as store:
            instruments = [json.loads(r[0]) for r in store.db.execute('SELECT payload FROM instruments')]
        counts = {}
        for instrument in instruments:
            sector = instrument.get('sector')
            if isinstance(sector, str) and sector.strip():
                counts[sector.strip()] = counts.get(sector.strip(), 0) + 1
        records = [{'sector': name, 'instrument_count': counts[name]} for name in sorted(counts, key=str.casefold)]
        return envelope(records=records[offset:offset + limit], total=len(records), limit=limit, offset=offset)

    @app.get('/api/v1/mappings')
    def mappings(instrument: str | None = None, provider: str | None = None, status: str | None = None,
                 limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        with Store(db_path) as store:
            rows = [json.loads(r[0]) for r in store.db.execute('SELECT payload FROM mappings ORDER BY id')]
        if instrument is not None:
            rows = [r for r in rows if r.get('instrument_id') == instrument]
        if provider is not None:
            rows = [r for r in rows if str(r.get('provider') or '').casefold() == provider.casefold()]
        if status is not None:
            rows = [r for r in rows if str(r.get('status') or '').casefold() == status.casefold()]
        safe_fields = ('id', 'instrument_id', 'provider', 'provider_key', 'status', 'data_mode',
                       'valid_from', 'valid_to', 'source_hash')
        rows = [{k: r[k] for k in safe_fields if k in r} for r in rows]
        for row in rows:
            key = row.get('provider_key')
            if isinstance(key, str) and ('?' in key or '://' in key or 'bearer ' in key.casefold()):
                row['provider_key'] = None
        return envelope(records=rows[offset:offset + limit], total=len(rows), limit=limit, offset=offset)

    @app.get('/api/v1/instruments')
    def instruments(
        search: str | None = None,
        sector: str | None = None,
        order_by: str = 'id',
        descending: bool = False,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ):
        if order_by not in ('id', 'symbol', 'name', 'sector'):
            raise HTTPException(422, 'Unsupported order_by field')
        with Store(db_path) as store:
            rows = [json.loads(r[0]) for r in store.db.execute('SELECT payload FROM instruments ORDER BY id')]
        if search:
            search_cf = search.casefold()
            rows = [
                r for r in rows
                if search_cf in ' '.join(
                    str(r.get(k) or '') for k in ('id', 'symbol', 'name', 'sector')
                ).casefold()
            ]
        if sector:
            sector_cf = sector.strip().casefold()
            rows = [r for r in rows if str(r.get('sector') or '').strip().casefold() == sector_cf]
        rows.sort(key=lambda r: (str(r.get(order_by) or '').casefold(), str(r.get('id') or '')), reverse=descending)
        total = len(rows)
        return envelope(records=rows[offset:offset + limit], total=total, limit=limit, offset=offset)

    @app.get('/api/v1/instruments/{instrument_id}')
    def instrument(instrument_id: str):
        with Store(db_path) as store:
            row = store.db.execute('SELECT payload FROM instruments WHERE id=?', (instrument_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Instrument not found')
        return envelope(record=json.loads(row[0]))

    @app.get('/api/v1/data/coverage')
    def coverage(as_of: datetime | None = None):
        replay = synthetic_replay_time(as_of)
        with Store(db_path) as store:
            report = audit_store_coverage(store, as_of=replay)
        payload = envelope(counts=view(), **report)
        if replay:
            payload.update(evaluation_mode='SYNTHETIC_REPLAY', evaluation_at=replay.isoformat())
        return payload

    @app.get('/api/v1/data/quality')
    def quality():
        with Store(db_path) as store:
            health_info = read_feed_health(store)
            gap_rows = [json.loads(r[0]) for r in store.db.execute("SELECT payload FROM records WHERE kind='feed_gap' ORDER BY id")]
            issue_rows = [json.loads(r[0]) for r in store.db.execute("SELECT payload FROM records WHERE kind='feed_issue' ORDER BY rowid DESC")]
            proj = projection_status(store)
        if gap_rows or issue_rows or proj.get('technical_projection_status') != 'CURRENT' or health_info.get('state') == 'STALE':
            overall_status = 'DEGRADED'
        elif health_info.get('verified_live'):
            overall_status = 'VERIFIED_LIVE'
        else:
            overall_status = 'UNVERIFIED'
        return envelope(
            status=overall_status,
            feed_health=health_info,
            feed_gaps=gap_rows,
            issues=issue_rows,
            feed_issues=issue_rows,
            gap_count=len(gap_rows),
            issue_count=len(issue_rows),
            projection_status=proj,
        )

    @app.get('/api/v1/technical/signals')
    def technical_signals(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        with Store(db_path) as store:
            total = store.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_event'").fetchone()[0]
            rows = store.db.execute("SELECT payload FROM records WHERE kind='technical_event' ORDER BY id LIMIT ? OFFSET ?", (limit, offset))
            records = [json.loads(row[0]) for row in rows]
        return envelope(
            total=total,
            records=records,
            warning='Crossover events only; opportunity and revision history are not implemented',
        )

    @app.get('/api/v1/technical/scanner')
    def technical_scanner(
        timeframe: str | None = None,
        instrument: str | None = None,
        search: str | None = None,
        short_trend: str | None = None,
        long_trend: str | None = None,
        direction: str | None = None,
        volume_confirmation: str | None = None,
        min_rvol: float | None = None,
        opportunity: bool | None = None,
        status: str | None = None,
        freshness: str | None = None,
        order_by: str = 'instrument_id',
        descending: bool = False,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ):
        try:
            return query_technical(
                db_path,
                timeframe=timeframe,
                instrument=instrument,
                search=search,
                short_trend=short_trend,
                long_trend=long_trend,
                direction=direction,
                volume_confirmation=volume_confirmation,
                min_rvol=min_rvol,
                opportunity=opportunity,
                status=status,
                freshness=freshness,
                order_by=order_by,
                descending=descending,
                limit=limit,
                offset=offset,
            )
        except ValueError as exc:
            raise HTTPException(422, _safe_api_error(exc)) from None

    @app.get('/api/v1/technical/opportunities')
    def technical_opportunities(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        return query_technical(db_path, opportunity=True, limit=limit, offset=offset)

    @app.get('/api/v1/technical/history')
    def technical_history(
        instrument: str | None = None,
        timeframe: str | None = None,
        action: str | None = None,
        object_type: str | None = None,
        search: str | None = None,
        order_by: str = 'timestamp',
        descending: bool = True,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ):
        try:
            return query_technical(
                db_path,
                kind='history',
                instrument=instrument,
                timeframe=timeframe,
                action=action,
                object_type=object_type,
                search=search,
                order_by=order_by,
                descending=descending,
                limit=limit,
                offset=offset,
            )
        except ValueError as exc:
            raise HTTPException(422, _safe_api_error(exc)) from None

    @app.get('/api/v1/fundamental/scanner')
    def fundamental_scanner(
        instrument: str | None = None,
        search: str | None = None,
        verdict: str | None = None,
        sector: str | None = None,
        metric: str | None = None,
        metric_min: float | None = Query(None, allow_inf_nan=False),
        metric_max: float | None = Query(None, allow_inf_nan=False),
        metric_state: str | None = None,
        market_cap_category: Literal['SMALL', 'MID', 'LARGE', 'UNAVAILABLE'] | None = None,
        coverage_min: float | None = Query(None, ge=0, le=1, allow_inf_nan=False),
        freshness: Literal['FRESH', 'STALE', 'UNAVAILABLE'] | None = None,
        order_by: str = 'instrument_id',
        descending: bool = False,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
        as_of: datetime | None = None,
    ):
        replay = synthetic_replay_time(as_of)
        try:
            result = query_fundamentals(
                db_path,
                instrument=instrument,
                search=search,
                verdict=verdict,
                sector=sector,
                metric=metric,
                metric_min=metric_min,
                metric_max=metric_max,
                metric_state=metric_state,
                market_cap_category=market_cap_category,
                coverage_min=coverage_min,
                freshness=freshness,
                order_by=order_by,
                descending=descending,
                limit=limit,
                offset=offset,
                evaluation_at=replay,
            )
        except ValueError as exc:
            raise HTTPException(422, _safe_api_error(exc)) from None
        if replay:
            result.update(evaluation_mode='SYNTHETIC_REPLAY', evaluation_at=replay.isoformat())
        return result

    @app.get('/api/v1/fundamental/metrics')
    def fundamental_metrics():
        with Store(db_path) as store:
            saved = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
            sectors = [row[0] for row in store.db.execute(
                "SELECT DISTINCT trim(json_extract(payload,'$.sector')) AS sector FROM instruments "
                "WHERE sector IS NOT NULL AND sector <> '' AND lower(sector) <> 'unknown' ORDER BY lower(sector), sector")]
        config = AppConfig.model_validate_json(saved[0]) if saved else AppConfig()
        return {
            'records': financial_metric_registry(),
            'scalar_metrics': sorted(SCALAR_METRICS),
            'historical_series': sorted(HISTORY_METRICS),
            'sectors': sectors,
            'provider_capabilities': [UpstoxProvider().capability_profile()],
            'market_cap_policy': config.market_cap.model_dump(mode='json') if config.market_cap else None,
            'beta_policy': config.beta.model_dump(mode='json'),
            'authentic_coverage': 'EXTERNAL_VERIFICATION_REQUIRED',
        }

    @app.post('/api/v1/fundamental/import')
    def import_fundamentals(payload: FinancialImport):
        with Store(db_path) as store:
            instrument = store.db.execute('SELECT payload FROM instruments WHERE id=?', (payload.instrument_id,)).fetchone()
            if instrument is None:
                raise HTTPException(404, 'Instrument not found')
            if json.loads(instrument[0]).get('data_mode') == 'SYNTHETIC':
                raise HTTPException(409, 'Use an operator-managed instrument for financial imports.')
            raw = [{**row.model_dump(mode='json', exclude_none=True), 'source_kind': 'OPERATOR_IMPORTED'}
                   for row in payload.observations]
            normalized = normalize_financial_observations(raw, instrument_id=payload.instrument_id,
                                                          source='Operator financial import', data_mode='HISTORICAL_REPLAY')
            if normalized['rejected']:
                raise HTTPException(422, 'Financial import contains unsupported fields, units or reporting periods.')
            try:
                result = ingest_financial_observations(store, payload.instrument_id, normalized['observations'],
                                                       as_of=datetime.now(timezone.utc), basis=payload.basis,
                                                       data_mode='HISTORICAL_REPLAY')
            except (ValueError, TypeError, KeyError) as exc:
                raise HTTPException(422, _safe_api_error(exc)) from None
        return {key: result[key] for key in ('instrument_id', 'inserted', 'duplicates', 'verdict', 'opportunity_sync_status')}

    @app.post('/api/v1/fundamental/instruments/{instrument_id}/repair')
    def repair_fundamental(instrument_id: str, payload: FinancialRepair):
        if payload.operator_authorized is not True:
            raise HTTPException(422, 'Explicit operator authorization required')
        with Store(db_path) as store:
            try:
                return repair_financial_screening(store, instrument_id, as_of=datetime.now(timezone.utc),
                                                  operator_authorized=payload.operator_authorized)
            except Exception:
                raise HTTPException(409, 'Screening repair failed. Results remain stale.') from None

    @app.get('/api/v1/fundamental/instruments/{instrument_id}')
    def fundamental_detail(instrument_id: str, as_of: datetime | None = None):
        replay = synthetic_replay_time(as_of)
        result = query_fundamentals(db_path, instrument=instrument_id, limit=1, evaluation_at=replay)
        if not result['records']:
            raise HTTPException(404, 'Fundamental snapshot not found')
        with Store(db_path) as store:
            row = store.db.execute("SELECT payload FROM records WHERE kind='financial_observations' AND id=?", (instrument_id,)).fetchone()
            hist_rows = [
                json.loads(r[0])
                for r in store.db.execute("SELECT payload FROM records WHERE kind='fundamental_history' ORDER BY rowid DESC")
            ]
        fundamental_history = []
        for entry in hist_rows:
            if entry.get('instrument_id') != instrument_id:
                continue
            if replay is not None and entry.get('as_of'):
                try:
                    entry_ts = datetime.fromisoformat(entry['as_of'].replace('Z', '+00:00'))
                    if entry_ts > replay:
                        continue
                except ValueError:
                    pass
            fundamental_history.append(entry)
        observations = json.loads(row[0]) if row else None
        if replay is not None and observations is not None:
            raw = observations if isinstance(observations, list) else observations.get('observations', [])
            visible = []
            for item in raw:
                try:
                    available = datetime.fromisoformat(str(item['available_at']).replace('Z', '+00:00'))
                    ingested = datetime.fromisoformat(item['ingested_at']) if item.get('ingested_at') else available
                    if available.tzinfo is not None and ingested.tzinfo is not None and max(ingested, available) <= replay:
                        visible.append(item)
                except (ValueError, TypeError, KeyError):
                    continue
            observations = visible if isinstance(observations, list) else {**observations, 'observations': visible}
        payload = {
            'snapshot': result['records'][0],
            'financial_observations': observations,
            'fundamental_history': fundamental_history,
            'limitations': ['Source fields are unavailable where no financial observations were retained.'],
        }
        if replay:
            payload.update(evaluation_mode='SYNTHETIC_REPLAY', evaluation_at=replay.isoformat())
        return payload

    @app.get('/api/v1/opportunities')
    def opportunities(
        mode: str = 'combined',
        timeframe: str | None = None,
        search: str | None = None,
        instrument: str | None = None,
        sector: str | None = None,
        fundamental_verdict: str | None = None,
        volume_confirmation: str | None = None,
        min_rvol: float | None = Query(None, ge=0, le=100000),
        direction: str | None = None,
        trend: str | None = None,
        freshness: str | None = None,
        result: str | None = None,
        lifecycle: str | None = None,
        watchlist: str | None = None,
        order_by: str = 'instrument_id',
        descending: bool = False,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
        as_of: datetime | None = None,
        profile: str | None = None,
    ):
        try:
            replay = synthetic_replay_time(as_of)
            payload = query_opportunities(
                db_path,
                mode=mode,
                timeframe=timeframe,
                search=search,
                instrument=instrument,
                sector=sector,
                fundamental_verdict=fundamental_verdict,
                volume_confirmation=volume_confirmation,
                min_rvol=min_rvol,
                direction=direction,
                trend=trend,
                freshness=freshness,
                result_filter=result,
                lifecycle_filter=lifecycle,
                watchlist=watchlist,
                order_by=order_by,
                descending=descending,
                limit=limit,
                offset=offset,
                evaluation_at=replay,
                profile=profile,
            )
            if replay:
                payload.update(evaluation_mode='SYNTHETIC_REPLAY', evaluation_at=replay.isoformat())
            return payload
        except ValueError as exc:
            raise HTTPException(422, _safe_api_error(exc)) from None

    @app.post('/api/v1/opportunities/sync')
    def sync_opportunities_endpoint(
        mode: str = 'combined',
        profile: str | None = None,
        as_of: datetime | None = None,
    ):
        sync_at = synthetic_replay_time(as_of) if as_of is not None else datetime.now(timezone.utc)
        try:
            with Store(db_path) as store:
                return sync_opportunities(store, as_of=sync_at, mode=mode, profile=profile)
        except ValueError as exc:
            raise HTTPException(422, _safe_api_error(exc)) from None

    @app.get('/api/v1/opportunities/{opportunity_id}')
    def opportunity_detail(opportunity_id: str):
        with Store(db_path) as store:
            state_row = store.db.execute(
                "SELECT payload FROM records WHERE kind='opportunity_state' AND id=?",
                (opportunity_id,),
            ).fetchone()
            hist_rows = [
                json.loads(r[0])
                for r in store.db.execute("SELECT payload FROM records WHERE kind='opportunity_history' ORDER BY rowid DESC")
            ]
        opp_history = [h for h in hist_rows if h.get('opportunity_id') == opportunity_id]
        if not state_row and not opp_history:
            raise HTTPException(404, 'Opportunity not found')
        return {
            'opportunity_id': opportunity_id,
            'opportunity_state': json.loads(state_row[0]) if state_row else None,
            'opportunity_history': opp_history,
        }

    @app.get('/api/v1/settings')
    def get_settings():
        with Store(db_path) as store:
            row = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
            projection = projection_status(store)
        config = AppConfig.model_validate_json(row[0]) if row else AppConfig()
        return {
            'config': config.model_dump(mode='json'),
            'fingerprint': config.fingerprint(),
            'projection_status': projection,
            'limitations': ['Technical policy changes require calendar-backed reconstruction.'],
        }

    @app.get('/api/v1/settings/history')
    def get_settings_history(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        with Store(db_path) as store:
            return query_settings_history(store, limit=limit, offset=offset)

    @app.put('/api/v1/settings')
    def put_settings(config: AppConfig):
        with Store(db_path) as store:
            projection = save_settings(store, config)
            if projection['technical_projection_status'] == 'RECOMPUTATION_REQUIRED':
                try:
                    projection = recompute_technical(store)
                except ValueError as exc:
                    projection = {**projection, 'recomputation_error': _safe_api_error(exc)}
                except Exception:
                    # The settings transaction has already marked projections
                    # stale. Never expose internal errors or claim reconstruction.
                    projection = {**projection, 'recomputation_error': 'Reconstruction failed; projections remain stale.'}
        return {
            'config': config.model_dump(mode='json'),
            'fingerprint': config.fingerprint(),
            'projection_status': projection,
            'limitations': ['Technical policy changes require calendar-backed reconstruction.'],
        }

    @app.post('/api/v1/settings/recompute')
    def recompute_settings():
        try:
            with Store(db_path) as store:
                return recompute_technical(store)
        except ValueError as exc:
            raise HTTPException(409, _safe_api_error(exc)) from None

    @app.get('/api/v1/watchlists')
    def get_watchlists():
        with Store(db_path) as store:
            rows = [json.loads(x[0]) for x in store.db.execute("SELECT payload FROM records WHERE kind='watchlist' ORDER BY id")]
        return {'records': rows, 'total': len(rows)}

    @app.put('/api/v1/watchlists/{name}')
    def put_watchlist(name: str, payload: WatchlistInput):
        if not name.strip() or len(name) > 80 or any(len(x) > 120 or not x.strip() for x in payload.instruments):
            raise HTTPException(422, 'Invalid watchlist name or instrument')
        value = {'name': name, 'instruments': sorted(set(payload.instruments))}
        with Store(db_path) as store:
            with store.transaction():
                store.db.execute(
                    "INSERT INTO records(kind,id,payload) VALUES('watchlist',?,?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload",
                    (name, json.dumps(value)),
                )
        return value

    @app.delete('/api/v1/watchlists/{name}')
    def delete_watchlist(name: str):
        with Store(db_path) as store:
            with store.transaction():
                deleted = store.db.execute("DELETE FROM records WHERE kind='watchlist' AND id=?", (name,)).rowcount
        if not deleted:
            raise HTTPException(404, 'Watchlist not found')
        return {'deleted': True}

    @app.post('/api/v1/watchlists/{name}/instruments')
    def add_watchlist_instrument(name: str, payload: WatchlistMember):
        instrument = payload.instrument_id.strip()
        if not instrument:
            raise HTTPException(422, 'Invalid instrument')
        with Store(db_path) as store:
            store.db.execute('BEGIN IMMEDIATE')
            with store.transaction():
                row = store.db.execute("SELECT payload FROM records WHERE kind='watchlist' AND id=?", (name,)).fetchone()
                if not row:
                    raise HTTPException(404, 'Watchlist not found')
                value = json.loads(row[0])
                members = set(value.get('instruments') or [])
                members.add(instrument)
                if len(members) > 1000:
                    raise HTTPException(422, 'Watchlist is full')
                value['instruments'] = sorted(members)
                store.db.execute("UPDATE records SET payload=? WHERE kind='watchlist' AND id=?", (json.dumps(value), name))
        return value

    @app.post('/api/v1/watchlists/{name}/rename')
    def rename_watchlist(name: str, payload: WatchlistRename):
        new_name = payload.name
        if not new_name.strip():
            raise HTTPException(422, 'Invalid watchlist name')
        with Store(db_path) as store:
            with store.transaction():
                row = store.db.execute("SELECT payload FROM records WHERE kind='watchlist' AND id=?", (name,)).fetchone()
                if not row:
                    raise HTTPException(404, 'Watchlist not found')
                if name != new_name and store.db.execute("SELECT 1 FROM records WHERE kind='watchlist' AND id=?", (new_name,)).fetchone():
                    raise HTTPException(409, 'A watchlist with that name already exists')
                value = json.loads(row[0])
                value['name'] = new_name
                store.db.execute(
                    "UPDATE records SET id=?,payload=? WHERE kind='watchlist' AND id=?",
                    (new_name, json.dumps(value), name),
                )
        return value

    @app.post('/api/v1/backtest')
    def backtest(payload: BacktestInput):
        try:
            return evaluate_backtest(
                payload.candles,
                payload.signals,
                holding_bars=payload.holding_bars,
                cost_bps=str(payload.cost_bps),
                slippage_bps=str(payload.slippage_bps),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(422, 'Invalid backtest inputs: ' + _safe_api_error(exc)) from None

    @app.post('/api/v1/backtest/run')
    def saved_backtest(payload: SavedBacktestInput):
        try:
            return evaluate_saved_fixture(
                db_path,
                payload.instrument_id,
                payload.timeframe,
                holding_bars=payload.holding_bars,
                cost_bps=str(payload.cost_bps),
                slippage_bps=str(payload.slippage_bps),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(422, _safe_api_error(exc)) from None

    @app.get('/api/v1/alerts')
    def alerts(
        acknowledged: bool | None = None,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
        alert_type: str | None = None,
        instrument: str | None = None,
        search: str | None = None,
    ):
        try:
            return query_alerts(
                db_path,
                acknowledged=acknowledged,
                alert_type=alert_type,
                instrument=instrument,
                search=search,
                limit=limit,
                offset=offset,
            )
        except ValueError as exc:
            raise HTTPException(422, _safe_api_error(exc)) from None

    @app.post('/api/v1/alerts/{alert_id}/acknowledge')
    def acknowledge_alert(alert_id: str):
        with Store(db_path) as store:
            try:
                return acknowledge_alert_record(store, alert_id)
            except LookupError:
                raise HTTPException(404, 'Alert not found') from None

    @app.get('/api/v1/alerts/{alert_id}')
    def alert_detail(alert_id: str):
        result = query_unified_alerts(db_path, alert_id=alert_id, limit=1)
        if not result['records']:
            raise HTTPException(404, 'Alert not found')
        return {'record': result['records'][0], 'limitations': result['limitations']}

    frontend = Path(__file__).resolve().parents[2] / 'frontend'
    if not frontend.is_dir():
        frontend = Path(sys.prefix) / 'share' / 'argus' / 'frontend'
    if frontend.is_dir():
        @app.get('/', include_in_schema=False)
        def index():
            return RedirectResponse('/app/')

        app.mount('/app', StaticFiles(directory=frontend, html=True), name='app')

    return app


app = create_app()
