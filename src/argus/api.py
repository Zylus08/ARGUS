"""Read-only local operational API. Synthetic mode is always labelled."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
from fastapi import FastAPI, HTTPException, Query
from argus.storage import Store


def create_app(path=None):
    db_path = path or os.environ.get('ARGUS_DB_PATH', './data/argus.sqlite3')

    @asynccontextmanager
    async def lifespan(app):
        app.state.db_path = db_path
        store = Store(db_path)
        store.close()
        yield

    app = FastAPI(title='ARGUS Foundation', version='0.1.0', lifespan=lifespan)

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

    @app.get('/health')
    def health():
        return envelope(status='ok', observed_at=datetime.now(timezone.utc).isoformat())

    @app.get('/api/v1/system/status')
    def status():
        return envelope(counts=view())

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

    return app


app = create_app()


