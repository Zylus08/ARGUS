"""Transactional configuration history and conservative projection invalidation."""
from datetime import datetime, timezone
import hashlib
import json

from argus.config import AppConfig


def _technical_policy(config):
    return (config.timeframes, config.sma_periods, config.warmup_completed_candles,
            config.rvol_lookback, config.rvol_threshold,
            config.opportunity_expiry_seconds)


def _screening_policy(config):
    return (config.screening, config.fundamental_policies, config.ranking,
            config.sector_profiles, config.strategies, config.freshness,
            config.data_mode, config.provider, config.calendar_policy, config.beta, config.market_cap)


def save_settings(store, config):
    """Commit a version and invalidate old projections atomically.

    Indicator and expiry changes invalidate projections until calendar-backed
    reconstruction succeeds. Strategy profiles are evaluated from current
    projections at query time and do not change the underlying indicator values.
    """
    from argus.opportunities import invalidate_stale_opportunities

    with store.transaction():
        # Begin before invalidation so its writes cannot commit separately from
        # the new settings version on SQLite's deferred transactions.
        store.db.execute('SAVEPOINT argus_settings_save')
        saved = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        previous = AppConfig.model_validate_json(saved[0]) if saved else AppConfig()
        meta_row = store.db.execute("SELECT payload FROM records WHERE kind='settings_meta' AND id='current'").fetchone()
        meta = json.loads(meta_row[0]) if meta_row else {'technical_projection_status': 'CURRENT'}
        changed = _technical_policy(previous) != _technical_policy(config)
        screening_changed = _screening_policy(previous) != _screening_policy(config)
        now_dt = datetime.now(timezone.utc)
        if changed:
            meta = {'technical_projection_status': 'RECOMPUTATION_REQUIRED',
                    'reason': 'Technical policy changed; the versioned session calendar must be supplied for reconstruction.',
                    'invalidated_by': config.fingerprint(),
                    'opportunity_sync_status': 'RECOMPUTATION_REQUIRED'}
            invalidate_stale_opportunities(store, as_of=now_dt, reason=meta['reason'])
        elif screening_changed:
            meta = {**meta, 'opportunity_sync_status': 'RECOMPUTATION_REQUIRED'}
            meta.pop('opportunity_sync_error', None)
            invalidate_stale_opportunities(store, as_of=now_dt,
                                           reason='Screening or strategy policy changed; reevaluation is required.')
        config_json = config.model_dump_json()
        for item in (previous, config):
            store.db.execute("INSERT OR IGNORE INTO records(kind,id,payload) VALUES('settings_version',?,?)",
                             (item.fingerprint(), item.model_dump_json()))
        now = now_dt.isoformat()
        change = {'previous': previous.fingerprint(), 'current': config.fingerprint(),
                  'changed_at': now, 'technical_recomputation_required': meta['technical_projection_status'] != 'CURRENT'}
        identity = hashlib.sha256(json.dumps(change, sort_keys=True).encode()).hexdigest()
        store.put_record('settings_history', identity, change)
        store.db.execute("INSERT INTO records(kind,id,payload) VALUES('settings','current',?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload", (config_json,))
        store.db.execute("INSERT INTO records(kind,id,payload) VALUES('settings_meta','current',?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload", (json.dumps(meta),))
        store.db.execute('RELEASE SAVEPOINT argus_settings_save')
    if screening_changed and not changed and meta['technical_projection_status'] == 'CURRENT':
        from argus.opportunities import sync_configured_opportunities
        try:
            sync_configured_opportunities(store, as_of=now_dt, config=config)
            meta = {**meta, 'opportunity_sync_status': 'CURRENT'}
        except Exception:
            # Configuration and stale invalidation are already committed. Keep
            # persisted projections stale if reevaluation cannot complete.
            meta = {**meta, 'opportunity_sync_status': 'RECOMPUTATION_REQUIRED',
                    'opportunity_sync_error': 'Opportunity reevaluation failed; persisted results remain stale.'}
        with store.transaction():
            store.db.execute("UPDATE records SET payload=? WHERE kind='settings_meta' AND id='current'",
                             (json.dumps(meta),))
    return meta


def projection_status(store):
    row = store.db.execute("SELECT payload FROM records WHERE kind='settings_meta' AND id='current'").fetchone()
    return json.loads(row[0]) if row else {'technical_projection_status': 'CURRENT'}


def settings_history(store, *, limit=100, offset=0):
    """Return persisted configuration change history enriched with version snapshots."""
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError('invalid pagination')
    versions = {
        row[0]: json.loads(row[1])
        for row in store.db.execute("SELECT id, payload FROM records WHERE kind='settings_version'")
    }
    rows = [
        (row[0], row[1], json.loads(row[2]))
        for row in store.db.execute("SELECT rowid, id, payload FROM records WHERE kind='settings_history' ORDER BY rowid DESC")
    ]
    rows.sort(key=lambda item: (item[2].get('changed_at') or '', item[0]), reverse=True)
    records = []
    for _, identity, entry in rows:
        records.append({
            'id': identity,
            **entry,
            'previous_config': versions.get(entry.get('previous')),
            'current_config': versions.get(entry.get('current')),
        })
    return {
        'total': len(records),
        'limit': limit,
        'offset': offset,
        'records': records[offset:offset + limit],
    }


def recompute_technical(store):
    """Rebuild all technical contexts atomically from saved canonical sessions."""
    from argus.domain import MarketSession
    from argus.fundamental_service import recompute_all_fundamentals
    from argus.opportunities import sync_opportunities
    from argus.technical_repository import TechnicalRepository

    with store.transaction():
        saved = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        config = AppConfig.model_validate_json(saved[0]) if saved else AppConfig()
        if config.sma_periods != (5, 20, 50, 200):
            raise ValueError('Selected SMA periods are not supported by reconstruction.')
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
            repository._write_projection(prior, result, {'type': 'SETTINGS_REBUILD',
                'as_of': as_of.isoformat(), 'configuration_fingerprint': config.fingerprint()})
        meta = {'technical_projection_status': 'CURRENT', 'configuration_fingerprint': config.fingerprint(),
                'recomputed_contexts': len(states), 'opportunity_sync_status': 'RECOMPUTATION_REQUIRED'}
        store.db.execute("INSERT INTO records(kind,id,payload) VALUES('settings_meta','current',?) ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload", (json.dumps(meta),))

    snap_rows = [
        json.loads(r[0])
        for r in store.db.execute("SELECT payload FROM records WHERE kind='fundamental_snapshot' ORDER BY id")
    ]
    obs_count = store.db.execute("SELECT COUNT(*) FROM records WHERE kind='financial_observations'").fetchone()[0]
    has_computable_fundamentals = any(('metrics' in s and 'trends' in s) for s in snap_rows) or obs_count > 0
    if has_computable_fundamentals:
        snap_times = []
        for snap in snap_rows:
            raw_ts = snap.get('as_of')
            if raw_ts:
                try:
                    dt = datetime.fromisoformat(raw_ts.replace('Z', '+00:00'))
                    if dt.tzinfo is not None:
                        snap_times.append(dt.astimezone(timezone.utc))
                except ValueError:
                    pass
        fund_as_of = max(snap_times) if snap_times else datetime.now(timezone.utc)
        recompute_all_fundamentals(store, as_of=fund_as_of, config=config)

    existing_opps = [
        json.loads(r[0])
        for r in store.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' ORDER BY id")
    ]
    enabled_profiles = {p.name for p in config.strategies if p.enabled}
    scopes = set()
    for opp in existing_opps:
        opp_mode = opp.get('mode') or 'combined'
        opp_profile = opp.get('strategy_profile')
        if opp_mode in ('technical', 'fundamental', 'combined') and (opp_profile is None or opp_profile in enabled_profiles):
            scopes.add((opp_mode, opp_profile))
    if states and not scopes:
        scopes.add(('combined', None))
    if scopes:
        tech_times = []
        for st in states:
            raw_ts = st.get('as_of')
            if raw_ts:
                try:
                    dt = datetime.fromisoformat(raw_ts.replace('Z', '+00:00'))
                    if dt.tzinfo is not None:
                        tech_times.append(dt.astimezone(timezone.utc))
                except ValueError:
                    pass
        sync_as_of = max(tech_times) if tech_times else datetime.now(timezone.utc)
        store.db.execute('SAVEPOINT argus_rebuild_sync')
        try:
            for opp_mode, opp_profile in sorted(scopes, key=lambda x: (x[0], x[1] or '')):
                sync_opportunities(store, as_of=sync_as_of, mode=opp_mode, profile=opp_profile)
            store.db.execute('RELEASE SAVEPOINT argus_rebuild_sync')
        except Exception:
            store.db.execute('ROLLBACK TO SAVEPOINT argus_rebuild_sync')
            store.db.execute('RELEASE SAVEPOINT argus_rebuild_sync')
            raise

    meta['opportunity_sync_status'] = 'CURRENT'
    with store.transaction():
        store.db.execute("UPDATE records SET payload=? WHERE kind='settings_meta' AND id='current'", (json.dumps(meta),))
    return meta
