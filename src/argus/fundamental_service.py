"""Transactional fundamental ingestion, revision history, and opportunity propagation."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
import json
from typing import Any

from argus.config import AppConfig
from argus.fundamental import _timestamp, compute_metrics, rank_quality, strict_screen
from argus.financial_screening import apply_metric_criteria, client_metric_coverage, market_cap_category


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _hash(value: Any) -> str:
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _load_config(store, config: AppConfig | None) -> AppConfig:
    if config is not None:
        return config
    row = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
    return AppConfig.model_validate_json(row[0]) if row else AppConfig()


def _screening_args(config: AppConfig) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    thresholds = {
        'roe_min': config.screening.roe_percent_gt,
        'roce_min': config.screening.roce_percent_gt,
        'revenue_cagr_min': config.screening.revenue_cagr_percent_gt,
        'debt_to_equity_max': config.screening.debt_equity_lt,
        'interest_coverage_min': config.screening.interest_coverage_gt,
    }
    policies = config.fundamental_policies.model_dump(exclude_none=True)
    screening_policy_map = {
        'reasonable_pe': config.screening.pe_max,
        'reasonable_peg': config.screening.peg_max,
        'promoter_ownership': config.screening.promoter_min_percent,
        'institutional_ownership': config.screening.institutional_min_percent,
    }
    for policy_key, screening_val in screening_policy_map.items():
        if policy_key not in policies and screening_val is not None:
            policies[policy_key] = screening_val
    weights = config.ranking.model_dump(exclude={'minimum_coverage'})
    return thresholds, policies, weights


def screen_for_config(snapshot: dict[str, Any], config: AppConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    """Evaluate strict or explicitly configured weighted eligibility at one instant."""
    thresholds, policies, weights = _screening_args(config)
    strict = strict_screen(snapshot, thresholds=thresholds, policies=policies,
                           sector_profiles=config.sector_profiles)
    ranking = rank_quality(snapshot, thresholds=thresholds, policies=policies, weights=weights,
                           minimum_coverage=config.ranking.minimum_coverage,
                           sector_profiles=config.sector_profiles)
    ranking['policy_version'] = config.fingerprint()
    if config.screening.mode == 'strict':
        return apply_metric_criteria(snapshot, config, strict), ranking
    threshold = config.screening.weighted_score_min
    if ranking['state'] == 'UNSUPPORTED':
        verdict = 'UNSUPPORTED'
    elif threshold is None or ranking['state'] != 'VALID' or ranking.get('score') is None:
        verdict = 'INSUFFICIENT'
    else:
        from decimal import Decimal
        verdict = 'PASS' if Decimal(ranking['score']) >= threshold else 'FAIL'
    screen = {**strict, 'verdict': verdict, 'mode': 'weighted',
              'weighted_score': ranking.get('score'),
              'weighted_score_min': str(threshold) if threshold is not None else None,
              'weighted_coverage': ranking.get('coverage'),
              'reason': ('An explicit weighted score threshold is required.' if threshold is None
                         else ranking.get('reason')),
              'limitation': 'Weighted screening uses configured fixed weights and coverage; it is not a return prediction.'}
    return apply_metric_criteria(snapshot, config, screen), ranking


def _extract_observations(payload: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if payload is None:
        return [], {}
    if isinstance(payload, list):
        return [dict(item) for item in payload], {}
    if isinstance(payload, dict):
        rows = payload.get('observations') or []
        return [dict(item) for item in rows], payload
    raise ValueError('stored financial_observations payload has unsupported type')


def _norm_ts(value: Any) -> str | None:
    if value in (None, ''):
        return None
    try:
        return _timestamp(value).isoformat()
    except ValueError:
        return str(value)


def _conflict_key(obs: dict[str, Any]) -> tuple[Any, ...]:
    return (
        obs.get('field'),
        str(obs.get('period_end')),
        str(obs.get('frequency') or '').lower(),
        obs.get('basis'),
        _norm_ts(obs.get('available_at')),
    )


def _merge_observations(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    instrument_id: str,
    decision: datetime,
) -> tuple[list[dict[str, Any]], int, int, list[dict[str, Any]]]:
    merged = [dict(item) for item in existing]
    seen_canon = {_json({key: value for key, value in item.items() if key != 'ingested_at'}) for item in merged}
    by_slot: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for item in merged:
        if item.get('available_at'):
            by_slot.setdefault(_conflict_key(item), []).append(item)

    inserted = 0
    duplicates = 0
    conflicts: list[dict[str, Any]] = []

    for raw in incoming:
        obs = dict(raw)
        obs.pop('ingested_at', None)
        if obs.get('instrument_id') is None:
            obs['instrument_id'] = instrument_id
        elif obs['instrument_id'] != instrument_id:
            raise ValueError('observation instrument_id does not match target instrument_id')
        canon = _json(obs)
        if canon in seen_canon:
            duplicates += 1
            continue
        seen_canon.add(canon)
        if obs.get('available_at'):
            slot = _conflict_key(obs)
            prior_at_slot = by_slot.get(slot, [])
            if prior_at_slot:
                conflicts.append({
                    'field': obs.get('field'),
                    'period_end': obs.get('period_end'),
                    'available_at': slot[4],
                    'reason': 'Conflicting observation shares identical availability timestamp.',
                })
            by_slot.setdefault(slot, []).append(obs)
        merged.append({**obs, 'ingested_at': decision.isoformat()})
        inserted += 1

    return merged, inserted, duplicates, conflicts


def _upsert_record(store, kind: str, identity: str, payload: dict[str, Any]) -> None:
    store.db.execute(
        'INSERT INTO records(kind,id,payload) VALUES(?,?,?) '
        'ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload',
        (kind, identity, _json(payload)),
    )


def _snapshot_signature(snapshot: dict[str, Any] | None) -> tuple[Any, ...] | None:
    if snapshot is None:
        return None
    screen = snapshot.get('screen') or {}
    ranking = snapshot.get('ranking') or {}
    return (screen.get('verdict'), screen.get('criteria'), ranking.get('state'), ranking.get('score'),
            observation_revision(snapshot), snapshot.get('configuration_fingerprint'))


def observation_revision(snapshot):
    if snapshot.get('observation_revision'):
        return snapshot['observation_revision']
    evaluation_fields = {'computation_time', 'computed_at', 'age_seconds'}
    metrics = {key: {field: value for field, value in metric.items() if field not in evaluation_fields}
               for key, metric in (snapshot.get('metrics') or {}).items()}
    financial_history = {
        period: {**section, 'series': {
            field: [{key: value for key, value in row.items() if key != 'computed_at'} for row in rows]
            for field, rows in section.get('series', {}).items()
        }} for period, section in (snapshot.get('financial_history') or {}).items()
    }
    return _hash((
        snapshot.get('sector'),
        snapshot.get('basis'),
        snapshot.get('latest_annual_period'),
        metrics,
        snapshot.get('ownership_trends') or {},
        financial_history,
        snapshot.get('data_mode'),
    ))


def decorate_client_snapshot(snapshot, config):
    """Expose coverage and the configured market-cap classification consistently."""
    snapshot['client_metric_coverage'] = client_metric_coverage(snapshot)
    snapshot['market_cap_category'] = market_cap_category(snapshot, config)
    return snapshot


def _publish_freshness(snapshot, decision, config):
    history = snapshot.get('financial_history') or {}
    published = [_timestamp(item['available_at']) for section in history.values()
                 for rows in section.get('series', {}).values() for row in rows
                 if row.get('state') == 'VALID' for item in row.get('inputs', []) if item.get('available_at')]
    latest = max((instant for instant in published if instant <= decision), default=None)
    snapshot['freshness_at'] = latest.isoformat() if latest else None
    snapshot['freshness'] = ('UNAVAILABLE' if latest is None else
                             'FRESH' if decision - latest <= timedelta(days=config.freshness.fundamentals_days) else 'STALE')
    for metric in snapshot.get('metrics', {}).values():
        if 'freshness' in metric:
            continue
        available = _timestamp(metric['available_at']) if metric.get('available_at') else None
        age = decision - available if available is not None else None
        metric['age_seconds'] = age.total_seconds() if age is not None else None
        metric['freshness'] = ('UNAVAILABLE' if age is None or age < timedelta(0) else
                               'FRESH' if age <= timedelta(days=config.freshness.fundamentals_days) else 'STALE')


def refresh_market_risk(store, snapshot, config, decision):
    """Refresh risk only when the daily input versions, date or policy change."""
    from argus.market_risk import compute_market_risk

    instrument = snapshot.get('instrument_id')
    if not instrument:
        return snapshot
    policy = config.beta.model_dump(mode='json')
    version = store.db.execute(
        "SELECT COALESCE(MAX(rowid),0) FROM candles WHERE timeframe='1d' AND instrument_id IN (?,?) "
        "AND julianday(available_at)<=julianday(?)",
        (instrument, config.beta.benchmark, decision.isoformat())).fetchone()[0]
    from argus.temporal import IST

    calendar_version = store.db.execute(
        "SELECT COALESCE(MAX(rowid),0) FROM records WHERE kind='market_session' "
        "AND (json_extract(payload,'$.instrument_id') IS NULL OR json_extract(payload,'$.instrument_id') IN (?,?))",
        (instrument, config.beta.benchmark)).fetchone()[0]
    key = {'policy': policy, 'price_revision': version, 'calendar_revision': calendar_version,
           'evaluation_date': decision.astimezone(IST).date().isoformat()}
    if snapshot.get('market_risk_version') == key:
        return snapshot
    risks = compute_market_risk(store, instrument, as_of=decision, **policy)
    snapshot['metrics'] = {**snapshot.get('metrics', {}), **risks}
    snapshot['market_risk_version'] = key
    return snapshot


def snapshot_at(store, row, decision):
    """Recover a superseded evaluation for a replay before a later restatement."""
    if _timestamp(row['as_of']) <= decision:
        return row
    version = store.db.execute(
        "SELECT payload FROM records WHERE kind='fundamental_version' "
        "AND json_extract(payload,'$.instrument_id')=? AND julianday(json_extract(payload,'$.as_of'))<=julianday(?) "
        "ORDER BY julianday(json_extract(payload,'$.as_of')) DESC, rowid DESC LIMIT 1",
        (row['instrument_id'], decision.isoformat())).fetchone()
    if version:
        candidate = json.loads(version[0])
        if _timestamp(candidate['as_of']) <= decision:
            return candidate
    return None


def read_fundamental_snapshot(store, row, decision, config, *, with_market_risk=False):
    row = snapshot_at(store, row, decision)
    if row is None:
        return None
    row['observation_revision'] = observation_revision(row)
    if with_market_risk:
        refresh_market_risk(store, row, config, decision)
    decorate_client_snapshot(row, config)
    _publish_freshness(row, decision, config)
    if 'metrics' in row and 'trends' in row:
        dated = {**row, 'as_of': decision.isoformat()}
        row['screen'], row['ranking'] = screen_for_config(dated, config)
        row['screen_evaluated_at'] = decision.isoformat()
        row['configuration_fingerprint'] = config.fingerprint()
    return row


def _fundamental_verdict_state(verdict: str | None) -> str:
    if verdict in ('PASS', 'ELIGIBLE'):
        return 'PASS'
    if verdict in ('FAIL', 'INELIGIBLE'):
        return 'FAIL'
    return 'UNAVAILABLE'


def _propagate_opportunities(
    store,
    instrument_id: str,
    prior_verdict: str | None,
    new_verdict: str,
    decision: datetime,
    *,
    cause_type: str,
) -> tuple[int, int, int]:
    rows = store.db.execute(
        "SELECT id, payload FROM records WHERE kind='opportunity_state' "
        "AND json_extract(payload,'$.instrument_id')=? ORDER BY id",
        (instrument_id,),
    ).fetchall()
    propagated = 0
    retracted = 0
    revised = 0
    new_fund_state = _fundamental_verdict_state(new_verdict)

    for opp_id, raw_payload in rows:
        opp = json.loads(raw_payload)
        if opp.get('id') == opp_id:
            continue
        mode = opp.get('mode')
        if mode not in ('combined', 'fundamental') and not opp.get('fundamental_required'):
            continue

        old_result = opp.get('result')
        old_lifecycle = opp.get('lifecycle', opp.get('lifecycle_status'))
        old_fund_verdict = opp.get('fundamental_verdict')
        if old_fund_verdict is None and isinstance(opp.get('fundamental'), dict):
            old_fund_verdict = (opp['fundamental'].get('screen') or {}).get('verdict') or opp['fundamental'].get('verdict')
        if old_fund_verdict is None:
            old_fund_verdict = prior_verdict

        conditions = [dict(c) for c in (opp.get('conditions') or [])]
        updated_cond = {
            'condition': 'fundamental',
            'state': new_fund_state,
            'reason': f'Fundamental verdict: {new_verdict}.',
        }
        fund_idx = next((idx for idx, c in enumerate(conditions) if c.get('condition') == 'fundamental'), None)
        if fund_idx is not None:
            conditions[fund_idx] = updated_cond
        else:
            conditions.append(updated_cond)

        states = [c.get('state') for c in conditions]
        new_result = 'MATCH' if all(s == 'PASS' for s in states) else 'NO_MATCH' if any(s == 'FAIL' for s in states) else 'INSUFFICIENT_DATA'

        if old_fund_verdict == new_verdict and old_result == new_result:
            continue

        if new_result == 'MATCH':
            # A financial revision alone cannot restore current technical authority.
            # The canonical evaluator can subsequently confirm a fresh candidate.
            new_lifecycle = 'ACTIVE' if old_lifecycle == 'ACTIVE' else old_lifecycle or 'STALE'
            if new_lifecycle != 'ACTIVE':
                new_result = 'INSUFFICIENT_DATA'
            history_action = 'REVISE'
            alert_type = 'REVISED'
            revised += 1
        elif new_result == 'NO_MATCH':
            new_lifecycle = 'RETRACTED'
            history_action = 'RETRACT' if (old_result == 'MATCH' or old_lifecycle == 'ACTIVE') else 'REVISE'
            alert_type = 'RETRACTED_OPPORTUNITY' if history_action == 'RETRACT' else 'REVISED'
            if history_action == 'RETRACT':
                retracted += 1
            else:
                revised += 1
        else:
            new_lifecycle = 'STALE'
            history_action = 'RETRACT' if (old_result == 'MATCH' or old_lifecycle == 'ACTIVE') else 'REVISE'
            alert_type = 'RETRACTED_OPPORTUNITY' if history_action == 'RETRACT' else 'REVISED'
            if history_action == 'RETRACT':
                retracted += 1
            else:
                revised += 1

        updated_opp = {
            **opp,
            'conditions': conditions,
            'result': new_result,
            'lifecycle': new_lifecycle,
            'fundamental_verdict': new_verdict,
            'fundamental_as_of': decision.isoformat(),
            'updated_at': decision.isoformat(),
            'explanation': '; '.join(f"{c['condition']}: {c['state']}" for c in conditions),
        }
        if 'lifecycle_status' in opp:
            updated_opp['lifecycle_status'] = new_lifecycle

        _upsert_record(store, 'opportunity_state', opp_id, updated_opp)

        history_entry = {
            'action': history_action,
            'object_type': 'OPPORTUNITY',
            'opportunity_id': opp_id,
            'instrument_id': instrument_id,
            'previous_result': old_result,
            'new_result': new_result,
            'previous_lifecycle': old_lifecycle,
            'new_lifecycle': new_lifecycle,
            'previous_fundamental_verdict': old_fund_verdict,
            'new_fundamental_verdict': new_verdict,
            'as_of': decision.isoformat(),
            'cause': {'type': cause_type, 'as_of': decision.isoformat()},
        }
        store.put_record('opportunity_history', _hash(history_entry), history_entry)

        alert_entry = {
            'event_type': alert_type,
            'opportunity_id': opp_id,
            'instrument_id': instrument_id,
            'as_of': decision.isoformat(),
            'previous_result': old_result,
            'new_result': new_result,
            'previous_verdict': old_fund_verdict,
            'new_verdict': new_verdict,
            'message': f'Opportunity {opp_id} updated from {old_result} to {new_result} after fundamental verdict change ({old_fund_verdict} -> {new_verdict}).',
        }
        store.put_record('alert_event', _hash(alert_entry), alert_entry)
        propagated += 1

    return propagated, retracted, revised


def _evaluate_and_persist_instrument(
    store,
    instrument_id: str,
    merged_observations: list[dict[str, Any]],
    *,
    decision: datetime,
    sector: str,
    symbol: str,
    basis: str,
    data_mode: str,
    config: AppConfig,
    prior_snapshot: dict[str, Any] | None,
    cause: dict[str, Any],
    persist_observations: bool = True,
) -> dict[str, Any]:
    if merged_observations or prior_snapshot is None:
        metrics = compute_metrics(
            merged_observations,
            as_of=decision,
            sector=sector,
            basis=basis,
            sector_profiles=config.sector_profiles,
        )
    else:
        metrics = {**prior_snapshot, 'as_of': decision.isoformat(), 'sector': sector, 'basis': basis}

    metrics['instrument_id'] = instrument_id
    if store.db.execute('SELECT 1 FROM instruments WHERE id=?', (config.beta.benchmark,)).fetchone():
        refresh_market_risk(store, metrics, config, decision)
    metrics = decorate_client_snapshot(metrics, config)
    screen, ranking = screen_for_config(metrics, config)

    snapshot_record = {
        **metrics,
        'instrument_id': instrument_id,
        'symbol': symbol,
        'data_mode': data_mode,
        'screen': screen,
        'ranking': ranking,
        'screen_evaluated_at': decision.isoformat(),
        'configuration_fingerprint': config.fingerprint(),
    }
    snapshot_record.pop('observation_revision', None)
    snapshot_record['observation_revision'] = observation_revision(snapshot_record)

    if persist_observations:
        obs_record = {
            'instrument_id': instrument_id,
            'symbol': symbol,
            'sector': sector,
            'basis': basis,
            'data_mode': data_mode,
            'updated_at': decision.isoformat(),
            'observations': merged_observations,
        }
        _upsert_record(store, 'financial_observations', instrument_id, obs_record)

    prior_verdict = (prior_snapshot.get('screen') or {}).get('verdict') if prior_snapshot else None
    new_verdict = screen['verdict']
    history_action = None
    if _snapshot_signature(prior_snapshot) != _snapshot_signature(snapshot_record):
        _upsert_record(store, 'fundamental_snapshot', instrument_id, snapshot_record)
        if prior_snapshot is not None:
            store.put_record('fundamental_version', _hash(prior_snapshot), prior_snapshot)
        if prior_snapshot is None:
            history_action = 'EMIT'
        elif prior_verdict == 'PASS' and new_verdict != 'PASS':
            history_action = 'RETRACT'
        else:
            history_action = 'REVISE'
        history_entry = {
            'action': history_action,
            'object_type': 'FUNDAMENTAL_SNAPSHOT',
            'instrument_id': instrument_id,
            'as_of': decision.isoformat(),
            'previous_verdict': prior_verdict,
            'new_verdict': new_verdict,
            'previous_latest_period': prior_snapshot.get('latest_annual_period') if prior_snapshot else None,
            'new_latest_period': snapshot_record.get('latest_annual_period'),
            'configuration_fingerprint': config.fingerprint(),
            'snapshot_revision': observation_revision(snapshot_record),
            'previous_snapshot_revision': observation_revision(prior_snapshot) if prior_snapshot else None,
            'cause': cause,
        }
        store.put_record('fundamental_history', _hash(history_entry), history_entry)
    else:
        snapshot_record = prior_snapshot

    propagated = retracted = revised = 0
    if prior_snapshot is not None and prior_verdict != new_verdict:
        propagated, retracted, revised = _propagate_opportunities(
            store,
            instrument_id,
            prior_verdict,
            new_verdict,
            decision,
            cause_type=cause.get('type', 'FUNDAMENTAL_REVISION'),
        )

    return {
        'snapshot': snapshot_record,
        'prior_verdict': prior_verdict,
        'new_verdict': new_verdict,
        'history_action': history_action,
        'propagated_opportunities': propagated,
        'retracted_opportunities': retracted,
        'revised_opportunities': revised,
    }


@contextmanager
def _financial_write(store):
    if not store.db.in_transaction:
        with store.transaction():
            store.db.execute('BEGIN IMMEDIATE')
            yield
        return
    store.db.execute('SAVEPOINT argus_financial_write')
    try:
        yield
    except BaseException:
        store.db.execute('ROLLBACK TO SAVEPOINT argus_financial_write')
        raise
    finally:
        store.db.execute('RELEASE SAVEPOINT argus_financial_write')


def ingest_financial_observations(
    store,
    instrument_id: str,
    observations,
    *,
    as_of,
    sector: str = 'unknown',
    symbol: str = '',
    basis: str = 'consolidated',
    data_mode: str = 'SYNTHETIC',
    config: AppConfig | None = None,
) -> dict[str, Any]:
    """Merge financial observations idempotently, recompute snapshot, and propagate revisions."""
    if not isinstance(instrument_id, str) or not instrument_id.strip():
        raise ValueError('instrument_id must be a nonempty string')
    if basis not in ('consolidated', 'standalone'):
        raise ValueError('basis must be consolidated or standalone')
    decision = _timestamp(as_of)
    incoming = [dict(item) for item in observations]
    with _financial_write(store):
        return _ingest_financial_observations(store, instrument_id, incoming, decision, sector, symbol,
                                              basis, data_mode, _load_config(store, config))


def _ingest_financial_observations(store, instrument_id, incoming, decision, sector, symbol,
                                  basis, data_mode, effective_config):

    obs_row = store.db.execute(
        "SELECT payload FROM records WHERE kind='financial_observations' AND id=?",
        (instrument_id,),
    ).fetchone()
    existing_obs, obs_meta = _extract_observations(json.loads(obs_row[0]) if obs_row else None)

    snap_row = store.db.execute(
        "SELECT payload FROM records WHERE kind='fundamental_snapshot' AND id=?",
        (instrument_id,),
    ).fetchone()
    prior_snapshot = json.loads(snap_row[0]) if snap_row else None

    effective_sector = sector
    if effective_sector == 'unknown':
        effective_sector = (
            obs_meta.get('sector')
            or (prior_snapshot.get('sector') if prior_snapshot else None)
            or 'unknown'
        )
        if effective_sector == 'unknown':
            inst_row = store.db.execute('SELECT payload FROM instruments WHERE id=?', (instrument_id,)).fetchone()
            if inst_row:
                effective_sector = json.loads(inst_row[0]).get('sector') or 'unknown'

    effective_symbol = symbol or obs_meta.get('symbol') or (prior_snapshot.get('symbol') if prior_snapshot else '') or ''

    merged, inserted, duplicates, conflicts = _merge_observations(existing_obs, incoming, instrument_id, decision)

    cause = {
        'type': 'FINANCIAL_INGESTION',
        'as_of': decision.isoformat(),
        'inserted': inserted,
        'duplicates': duplicates,
        'conflicts': len(conflicts),
    }

    if prior_snapshot and _timestamp(prior_snapshot['as_of']) > decision:
        raise ValueError('Financial ingestion cannot precede the persisted evaluation')

    outcome = _evaluate_and_persist_instrument(
        store,
        instrument_id,
        merged,
        decision=decision,
        sector=effective_sector,
        symbol=effective_symbol,
        basis=basis,
        data_mode=data_mode,
        config=effective_config,
        prior_snapshot=prior_snapshot,
        cause=cause,
        persist_observations=True,
    )
    sync_status = None
    pending = store.db.execute("SELECT 1 FROM records WHERE kind='financial_sync_required' AND id=?",
                               (instrument_id,)).fetchone()
    if pending:
        sync_status = 'RECOMPUTATION_REQUIRED'
    elif outcome['history_action'] and store.db.execute(
        "SELECT 1 FROM records WHERE (kind='technical_state' OR (kind='opportunity_state' AND "
        "json_extract(payload,'$.id')=id)) AND json_extract(payload,'$.instrument_id')=? LIMIT 1",
        (instrument_id,)).fetchone():
        from argus.opportunities import invalidate_stale_opportunities, sync_configured_opportunities

        try:
            scopes = sync_configured_opportunities(store, as_of=decision, config=effective_config,
                                                   instrument_id=instrument_id, financial_only=True)
            outcome['propagated_opportunities'] += sum(scope['emitted'] + scope['revised'] + scope['retracted'] +
                                                       scope['expired'] + scope['stale'] for scope in scopes)
            outcome['retracted_opportunities'] += sum(scope['retracted'] for scope in scopes)
            outcome['revised_opportunities'] += sum(scope['revised'] for scope in scopes)
            sync_status = 'CURRENT'
        except Exception:
            # The shared savepoint has rolled back all scope writes. Keep the
            # accepted financial revision but withhold confirmation until repair.
            invalidate_stale_opportunities(store, as_of=decision, instrument_id=instrument_id, financial_only=True,
                                           reason='Financial opportunity synchronization failed')
            _upsert_record(store, 'financial_sync_required', instrument_id,
                           {'instrument_id': instrument_id, 'as_of': decision.isoformat(),
                            'reason': 'Financial opportunity synchronization failed'})
            sync_status = 'RECOMPUTATION_REQUIRED'

    return {
        'instrument_id': instrument_id,
        'as_of': decision.isoformat(),
        'inserted': inserted,
        'duplicates': duplicates,
        'conflicts': conflicts,
        'observation_count': len(merged),
        'verdict': outcome['new_verdict'],
        'previous_verdict': outcome['prior_verdict'],
        'history_action': outcome['history_action'],
        'propagated_opportunities': outcome['propagated_opportunities'],
        'retracted_opportunities': outcome['retracted_opportunities'],
        'revised_opportunities': outcome['revised_opportunities'],
        'snapshot': outcome['snapshot'],
        'opportunity_sync_status': sync_status,
    }


def repair_financial_screening(store, instrument_id, *, as_of, operator_authorized=False):
    """Retry a recorded financial synchronization failure in one savepoint."""
    if operator_authorized is not True:
        raise ValueError('Explicit operator authorization required')
    from argus.opportunities import sync_configured_opportunities

    decision = _timestamp(as_of)
    if not store.db.execute("SELECT 1 FROM records WHERE kind='financial_sync_required' AND id=?",
                            (instrument_id,)).fetchone():
        return {'status': 'NO_REPAIR_REQUIRED', 'instrument_id': instrument_id}
    config = _load_config(store, None)
    store.db.execute('SAVEPOINT argus_financial_repair')
    try:
        store.db.execute("DELETE FROM records WHERE kind='financial_sync_required' AND id=?", (instrument_id,))
        synced = sync_configured_opportunities(store, as_of=decision, config=config, instrument_id=instrument_id,
                                              financial_only=True)
        store.db.execute('RELEASE SAVEPOINT argus_financial_repair')
    except Exception:
        store.db.execute('ROLLBACK TO SAVEPOINT argus_financial_repair')
        store.db.execute('RELEASE SAVEPOINT argus_financial_repair')
        raise
    return {'status': 'CURRENT', 'instrument_id': instrument_id, 'synchronized_scopes': len(synced)}


def recompute_all_fundamentals(
    store,
    *,
    as_of,
    config: AppConfig | None = None,
) -> dict[str, Any]:
    """Re-evaluate all persisted fundamental snapshots against current or supplied settings."""
    decision = _timestamp(as_of)
    effective_config = _load_config(store, config)

    snap_rows = {
        row[0]: json.loads(row[1])
        for row in store.db.execute("SELECT id, payload FROM records WHERE kind='fundamental_snapshot' ORDER BY id")
    }
    obs_rows = {
        row[0]: json.loads(row[1])
        for row in store.db.execute("SELECT id, payload FROM records WHERE kind='financial_observations' ORDER BY id")
    }
    instrument_ids = sorted(snap_rows.keys() | obs_rows.keys())

    recomputed = changed = propagated_total = retracted_total = revised_total = 0

    with store.transaction():
        for iid in instrument_ids:
            prior_snapshot = snap_rows.get(iid)
            obs_list, obs_meta = _extract_observations(obs_rows.get(iid))
            sector = (prior_snapshot or {}).get('sector') or obs_meta.get('sector') or 'unknown'
            symbol = (prior_snapshot or {}).get('symbol') or obs_meta.get('symbol') or ''
            basis = (prior_snapshot or {}).get('basis') or obs_meta.get('basis') or 'consolidated'
            data_mode = (prior_snapshot or {}).get('data_mode') or obs_meta.get('data_mode') or 'SYNTHETIC'

            outcome = _evaluate_and_persist_instrument(
                store,
                iid,
                obs_list,
                decision=decision,
                sector=sector,
                symbol=symbol,
                basis=basis,
                data_mode=data_mode,
                config=effective_config,
                prior_snapshot=prior_snapshot,
                cause={
                    'type': 'SETTINGS_RECOMPUTE',
                    'as_of': decision.isoformat(),
                    'configuration_fingerprint': effective_config.fingerprint(),
                },
                persist_observations=False,
            )
            recomputed += 1
            if outcome['history_action'] is not None:
                changed += 1
            propagated_total += outcome['propagated_opportunities']
            retracted_total += outcome['retracted_opportunities']
            revised_total += outcome['revised_opportunities']

    return {
        'as_of': decision.isoformat(),
        'configuration_fingerprint': effective_config.fingerprint(),
        'recomputed': recomputed,
        'changed': changed,
        'propagated_opportunities': propagated_total,
        'retracted_opportunities': retracted_total,
        'revised_opportunities': revised_total,
    }
