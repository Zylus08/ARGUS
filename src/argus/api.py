"""Read-only local operational API. Synthetic mode is always labelled."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
import sys
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from urllib.parse import urlsplit
from argus.storage import Store
from argus.technical_service import query as query_technical
from argus.product import fundamentals as query_fundamentals, opportunities as query_opportunities, alerts as query_alerts
from argus.config import AppConfig
from argus.settings import save_settings, projection_status, recompute_technical
from argus.backtest import evaluate as evaluate_backtest, evaluate_saved_fixture


class WatchlistInput(BaseModel):
    instruments: list[str] = Field(max_length=1000)


class WatchlistRename(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class BacktestInput(BaseModel):
    candles: list[dict] = Field(max_length=10000)
    signals: list[dict] = Field(max_length=10000)
    holding_bars: int = Field(default=5,ge=1,le=1000)
    cost_bps: float = Field(default=10,ge=0,le=1000)
    slippage_bps: float = Field(default=5,ge=0,le=1000)


class SavedBacktestInput(BaseModel):
    instrument_id: str = Field(min_length=1,max_length=120)
    timeframe: str
    holding_bars: int = Field(default=5,ge=1,le=1000)
    cost_bps: float = Field(default=10,ge=0,le=1000)
    slippage_bps: float = Field(default=5,ge=0,le=1000)


def create_app(path=None):
    db_path = path or os.environ.get('ARGUS_DB_PATH', './data/argus.sqlite3')

    @asynccontextmanager
    async def lifespan(app):
        app.state.db_path = db_path
        store = Store(db_path)
        store.close()
        yield

    app = FastAPI(title='ARGUS Foundation', version='0.1.0', lifespan=lifespan)

    @app.middleware('http')
    async def local_origin_guard(request: Request, call_next):
        # Explicit host checks reduce cross-origin local-service abuse.
        host=request.headers.get('host','')
        try:
            parsed=urlsplit('http://'+host)
            if parsed.hostname not in ('localhost','127.0.0.1','::1') or parsed.username or parsed.password:
                return JSONResponse({'detail':'Local host required'},status_code=403)
            origin=request.headers.get('origin')
            if origin:
                source=urlsplit(origin)
                if source.scheme not in ('http','https') or source.netloc.lower()!=host.lower():
                    return JSONResponse({'detail':'Same-origin requests required'},status_code=403)
        except ValueError:
            return JSONResponse({'detail':'Invalid host'},status_code=403)
        return await call_next(request)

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
        return {'data_mode': mode, 'provenance': 'local database; source details in records; no live feed',
                'last_update': None, 'provider_verification': 'UNVERIFIED',
                'limitations': ['No authenticated provider validation', 'No live data'], **values}

    def synthetic_replay_time(as_of):
        if as_of is None:
            return None
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise HTTPException(422, 'Replay timestamp must be timezone aware')
        with Store(db_path) as store:
            demo=store.db.execute("SELECT 1 FROM records WHERE kind='demo_strategy' AND id='current'").fetchone()
            invalid=store.db.execute("SELECT COUNT(*) FROM instruments WHERE COALESCE(json_extract(payload,'$.data_mode'),'UNAVAILABLE') != 'SYNTHETIC'").fetchone()[0]
            invalid+=store.db.execute("SELECT COUNT(*) FROM candles WHERE COALESCE(json_extract(payload,'$.data_mode'),'UNAVAILABLE') != 'SYNTHETIC'").fetchone()[0]
            invalid+=store.db.execute("SELECT COUNT(*) FROM records WHERE kind='fundamental_snapshot' AND COALESCE(json_extract(payload,'$.data_mode'),'UNAVAILABLE') != 'SYNTHETIC'").fetchone()[0]
        if not demo or invalid:
            raise HTTPException(403, 'Explicit synthetic demonstration dataset required for replay')
        return as_of

    @app.get('/health')
    def health():
        return envelope(status='ok', observed_at=datetime.now(timezone.utc).isoformat())

    @app.get('/api/v1/system/status')
    def status():
        import json
        with Store(db_path) as store:
            demo=store.db.execute("SELECT payload FROM records WHERE kind='demo_strategy' AND id='current'").fetchone()
            gaps=store.db.execute("SELECT COUNT(*) FROM records WHERE kind='feed_gap'").fetchone()[0]
        return envelope(counts=view(),demonstration_strategy=json.loads(demo[0]) if demo else None,
                        feed_recovery={'status':'RECOVERY_REQUIRED' if gaps else 'NO_RECORDED_GAPS',
                                       'affected_contexts':gaps,'live_connection':'UNVERIFIED'})

    @app.get('/api/v1/providers')
    def providers():
        return envelope(providers=[{'id': 'fixture', 'status': 'SYNTHETIC'}, {'id': 'upstox', 'status': 'UNVERIFIED'}])

    @app.get('/api/v1/universe')
    def universe():
        return envelope(counts=view(), warning='membership is snapshot-specific; no historical membership inferred')

    @app.get('/api/v1/universe/coverage')
    def universe_coverage():
        return envelope(counts=view(), authentic_reconciliation='UNVERIFIED')

    @app.get('/api/v1/instruments')
    def instruments(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        import json
        store = Store(db_path)
        try:
            records = [json.loads(r[0]) for r in store.db.execute('SELECT payload FROM instruments ORDER BY id LIMIT ? OFFSET ?', (limit, offset))]
            return envelope(records=records, total=store.count('instruments'))
        finally:
            store.close()

    @app.get('/api/v1/instruments/{instrument_id}')
    def instrument(instrument_id: str):
        import json
        store = Store(db_path)
        try:
            row = store.db.execute('SELECT payload FROM instruments WHERE id=?', (instrument_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Instrument not found')
            return envelope(record=json.loads(row[0]))
        finally:
            store.close()

    @app.get('/api/v1/data/coverage')
    def coverage():
        return envelope(counts=view(), status='UNVERIFIED', missing_data='not audited by API')

    @app.get('/api/v1/data/quality')
    def quality():
        return envelope(status='UNVERIFIED', issues=[], missing_data='quality records not yet exposed')

    @app.get('/api/v1/technical/signals')
    def technical_signals(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
        import json
        store = Store(db_path)
        try:
            total = store.db.execute("SELECT COUNT(*) FROM records WHERE kind='technical_event'").fetchone()[0]
            rows = store.db.execute("SELECT payload FROM records WHERE kind='technical_event' ORDER BY id LIMIT ? OFFSET ?", (limit,offset))
            return envelope(total=total, records=[json.loads(row[0]) for row in rows],
                            warning='Crossover events only; opportunity and revision history are not implemented')
        finally:
            store.close()

    @app.get('/api/v1/technical/scanner')
    def technical_scanner(timeframe: str | None = None, instrument: str | None = None, search: str | None = None,
                          short_trend: str | None = None, long_trend: str | None = None,
                          status: str | None = None, freshness: str | None = None, limit: int = Query(100,ge=1,le=500),
                          offset: int = Query(0,ge=0)):
        return query_technical(db_path,timeframe=timeframe,instrument=instrument,search=search,
                               short_trend=short_trend,long_trend=long_trend,status=status,freshness=freshness,
                               limit=limit,offset=offset)

    @app.get('/api/v1/technical/opportunities')
    def technical_opportunities(limit: int = Query(100,ge=1,le=500), offset: int = Query(0,ge=0)):
        return query_technical(db_path,opportunity=True,limit=limit,offset=offset)

    @app.get('/api/v1/technical/history')
    def technical_history(instrument: str | None = None, timeframe: str | None = None,
                          limit: int = Query(100,ge=1,le=500), offset: int = Query(0,ge=0)):
        return query_technical(db_path,kind='history',instrument=instrument,timeframe=timeframe,limit=limit,offset=offset)

    @app.get('/api/v1/fundamental/scanner')
    def fundamental_scanner(instrument: str | None = None, search: str | None = None, limit: int = Query(100,ge=1,le=500), offset: int = Query(0,ge=0), as_of: datetime | None = None):
        replay=synthetic_replay_time(as_of)
        result=query_fundamentals(db_path,instrument=instrument,search=search,limit=limit,offset=offset,evaluation_at=replay)
        if replay: result.update(evaluation_mode='SYNTHETIC_REPLAY',evaluation_at=replay.isoformat())
        return result

    @app.get('/api/v1/fundamental/instruments/{instrument_id}')
    def fundamental_detail(instrument_id: str):
        import json
        result=query_fundamentals(db_path,instrument=instrument_id,limit=1)
        if not result['records']: raise HTTPException(404,'Fundamental snapshot not found')
        with Store(db_path) as store:
            row=store.db.execute("SELECT payload FROM records WHERE kind='financial_observations' AND id=?",(instrument_id,)).fetchone()
        return {'snapshot':result['records'][0], 'financial_observations':json.loads(row[0]) if row else None,
                'limitations':['Source fields are unavailable where no financial observations were retained.']}

    @app.get('/api/v1/opportunities')
    def opportunities(mode: str = 'combined', timeframe: str | None = None, search: str | None = None,
                      limit: int = Query(100,ge=1,le=500), offset: int = Query(0,ge=0), as_of: datetime | None = None,
                      profile: str | None = None):
        try:
            replay=synthetic_replay_time(as_of)
            result=query_opportunities(db_path,mode=mode,timeframe=timeframe,search=search,limit=limit,offset=offset,evaluation_at=replay,profile=profile)
            if replay: result.update(evaluation_mode='SYNTHETIC_REPLAY',evaluation_at=replay.isoformat())
            return result
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get('/api/v1/settings')
    def get_settings():
        import json
        with Store(db_path) as store:
            row=store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
            projection=projection_status(store)
        config=AppConfig.model_validate_json(row[0]) if row else AppConfig()
        return {'config':config.model_dump(mode='json'),'fingerprint':config.fingerprint(),
                'projection_status':projection,
                'limitations':['Technical policy changes require calendar-backed reconstruction.']}

    @app.put('/api/v1/settings')
    def put_settings(config: AppConfig):
        with Store(db_path) as store:
            projection=save_settings(store,config)
            if projection['technical_projection_status'] == 'RECOMPUTATION_REQUIRED':
                try:
                    projection=recompute_technical(store)
                except ValueError as exc:
                    projection={**projection,'recomputation_error':str(exc)}
                except Exception:
                    # The settings transaction has already marked projections
                    # stale. Never expose internal errors or claim reconstruction.
                    projection={**projection,'recomputation_error':'Reconstruction failed; projections remain stale.'}
        return {'config':config.model_dump(mode='json'),'fingerprint':config.fingerprint(),
                'projection_status':projection,
                'limitations':['Technical policy changes require calendar-backed reconstruction.']}

    @app.post('/api/v1/settings/recompute')
    def recompute_settings():
        try:
            with Store(db_path) as store:
                return recompute_technical(store)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.get('/api/v1/watchlists')
    def get_watchlists():
        import json
        with Store(db_path) as store:
            rows=[json.loads(x[0]) for x in store.db.execute("SELECT payload FROM records WHERE kind='watchlist' ORDER BY id")]
        return {'records':rows,'total':len(rows)}

    @app.put('/api/v1/watchlists/{name}')
    def put_watchlist(name: str, payload: WatchlistInput):
        import json
        if not name.strip() or len(name)>80 or any(len(x)>120 or not x.strip() for x in payload.instruments):
            raise HTTPException(422,'Invalid watchlist name or instrument')
        value={'name':name,'instruments':sorted(set(payload.instruments))}
        with Store(db_path) as store:
            with store.transaction():
                store.db.execute("INSERT INTO records(kind,id,payload) VALUES('watchlist',?,?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload",
                                 (name,json.dumps(value)))
        return value

    @app.delete('/api/v1/watchlists/{name}')
    def delete_watchlist(name: str):
        with Store(db_path) as store:
            with store.transaction():
                deleted=store.db.execute("DELETE FROM records WHERE kind='watchlist' AND id=?",(name,)).rowcount
        if not deleted: raise HTTPException(404,'Watchlist not found')
        return {'deleted':True}

    @app.post('/api/v1/watchlists/{name}/rename')
    def rename_watchlist(name: str, payload: WatchlistRename):
        import json
        new_name=payload.name
        if not new_name.strip(): raise HTTPException(422,'Invalid watchlist name')
        with Store(db_path) as store:
            with store.transaction():
                row=store.db.execute("SELECT payload FROM records WHERE kind='watchlist' AND id=?",(name,)).fetchone()
                if not row: raise HTTPException(404,'Watchlist not found')
                if name != new_name and store.db.execute("SELECT 1 FROM records WHERE kind='watchlist' AND id=?",(new_name,)).fetchone():
                    raise HTTPException(409,'A watchlist with that name already exists')
                value=json.loads(row[0]); value['name']=new_name
                store.db.execute("UPDATE records SET id=?,payload=? WHERE kind='watchlist' AND id=?",
                                 (new_name,json.dumps(value),name))
        return value

    @app.post('/api/v1/backtest')
    def backtest(payload: BacktestInput):
        try:
            return evaluate_backtest(payload.candles,payload.signals,holding_bars=payload.holding_bars,
                                     cost_bps=str(payload.cost_bps),slippage_bps=str(payload.slippage_bps))
        except (ValueError,KeyError,TypeError) as exc:
            raise HTTPException(422,'Invalid backtest inputs: '+str(exc)) from None

    @app.post('/api/v1/backtest/run')
    def saved_backtest(payload: SavedBacktestInput):
        try:
            return evaluate_saved_fixture(db_path,payload.instrument_id,payload.timeframe,
                    holding_bars=payload.holding_bars,cost_bps=str(payload.cost_bps),slippage_bps=str(payload.slippage_bps))
        except (ValueError,KeyError,TypeError) as exc:
            raise HTTPException(422,str(exc)) from None

    @app.get('/api/v1/alerts')
    def alerts(acknowledged: bool | None = None, limit: int = Query(100,ge=1,le=500), offset: int = Query(0,ge=0)):
        return query_alerts(db_path,acknowledged=acknowledged,limit=limit,offset=offset)

    @app.post('/api/v1/alerts/{alert_id}/acknowledge')
    def acknowledge_alert(alert_id: str):
        with Store(db_path) as store:
            with store.transaction():
                exists=store.db.execute("SELECT 1 FROM records WHERE kind='technical_history' AND id=?",(alert_id,)).fetchone()
                if not exists: raise HTTPException(404,'Alert not found')
                store.db.execute("INSERT OR IGNORE INTO records(kind,id,payload) VALUES('alert_ack',?,'{}')",(alert_id,))
        return {'id':alert_id,'acknowledged':True}

    frontend=Path(__file__).resolve().parents[2]/'frontend'
    if not frontend.is_dir():
        frontend=Path(sys.prefix)/'share'/'argus'/'frontend'
    if frontend.is_dir():
        @app.get('/', include_in_schema=False)
        def index():
            return RedirectResponse('/app/')
        app.mount('/app',StaticFiles(directory=frontend,html=True),name='app')

    return app


app = create_app()


