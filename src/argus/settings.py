"""Transactional configuration history and conservative projection invalidation."""
from datetime import datetime, timezone
import hashlib
import json

from argus.config import AppConfig


def _technical_policy(config):
    return (config.timeframes, config.sma_periods, config.warmup_completed_candles,
            config.rvol_lookback, config.rvol_threshold,
            config.opportunity_expiry_seconds,
            tuple(p.model_dump_json() for p in config.strategies))


def save_settings(store, config):
    """Commit a version and invalidate old projections atomically.

    The canonical session calendar is not persisted, so reconstruction cannot be
    safely inferred. Keep old projections and histories, but do not serve them as
    current until an explicit calendar-backed rebuild has been implemented.
    """
    with store.transaction():
        saved = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        previous = AppConfig.model_validate_json(saved[0]) if saved else AppConfig()
        meta_row = store.db.execute("SELECT payload FROM records WHERE kind='settings_meta' AND id='current'").fetchone()
        meta = json.loads(meta_row[0]) if meta_row else {'technical_projection_status':'CURRENT'}
        changed = _technical_policy(previous) != _technical_policy(config)
        if changed:
            meta = {'technical_projection_status':'RECOMPUTATION_REQUIRED',
                    'reason':'Technical policy changed; the versioned session calendar must be supplied for reconstruction.',
                    'invalidated_by':config.fingerprint()}
        config_json = config.model_dump_json()
        for item in (previous, config):
            store.db.execute("INSERT OR IGNORE INTO records(kind,id,payload) VALUES('settings_version',?,?)",
                             (item.fingerprint(), item.model_dump_json()))
        now = datetime.now(timezone.utc).isoformat()
        change = {'previous':previous.fingerprint(),'current':config.fingerprint(),
                  'changed_at':now,'technical_recomputation_required':meta['technical_projection_status'] != 'CURRENT'}
        identity = hashlib.sha256(json.dumps(change,sort_keys=True).encode()).hexdigest()
        store.put_record('settings_history', identity, change)
        store.db.execute("INSERT INTO records(kind,id,payload) VALUES('settings','current',?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload", (config_json,))
        store.db.execute("INSERT INTO records(kind,id,payload) VALUES('settings_meta','current',?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload", (json.dumps(meta),))
    return meta


def projection_status(store):
    row = store.db.execute("SELECT payload FROM records WHERE kind='settings_meta' AND id='current'").fetchone()
    return json.loads(row[0]) if row else {'technical_projection_status':'CURRENT'}


def recompute_technical(store):
    """Rebuild all technical contexts atomically from saved canonical sessions."""
    from argus.domain import MarketSession
    from argus.technical_repository import TechnicalRepository

    with store.transaction():
        saved = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        config = AppConfig.model_validate_json(saved[0]) if saved else AppConfig()
        if config.sma_periods != (5, 20, 50, 200) or config.strategies:
            raise ValueError('Selected SMA periods or strategy profiles are not supported by reconstruction.')
        sessions = [MarketSession.model_validate_json(row[0]) for row in store.db.execute(
            "SELECT payload FROM records WHERE kind='market_session' ORDER BY id")]
        if not sessions:
            raise ValueError('No persisted versioned session calendar; reconstruction is unavailable.')
        states = [json.loads(row[0]) for row in store.db.execute(
            "SELECT payload FROM records WHERE kind='technical_state' ORDER BY id")]
        repository = TechnicalRepository(store, sessions, rvol_lookback=config.rvol_lookback,
                                         rvol_threshold=config.rvol_threshold)
        for prior in states:
            if prior['calendar_version'] != repository.calendar_version:
                raise ValueError('Persisted session calendar does not match projection calendar.')
            repository.expiry_seconds = config.opportunity_expiry_seconds
            as_of = datetime.fromisoformat(prior['as_of'])
            scanner = repository._new_scanner()
            result = repository._projection(scanner, prior['instrument_id'], prior['timeframe'], as_of)
            if prior.get('snapshot') and not result['snapshot']:
                raise ValueError('Canonical candles do not reconstruct an existing technical snapshot.')
            result['effective_config_fingerprint'] = config.fingerprint()
            repository._write_projection(prior, result, {'type':'SETTINGS_REBUILD',
                'as_of':as_of.isoformat(), 'configuration_fingerprint':config.fingerprint()})
        meta = {'technical_projection_status':'CURRENT', 'configuration_fingerprint':config.fingerprint(),
                'recomputed_contexts':len(states)}
        store.db.execute("INSERT INTO records(kind,id,payload) VALUES('settings_meta','current',?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload", (json.dumps(meta),))
    return meta
