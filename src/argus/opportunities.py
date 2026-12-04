"""Persistent opportunity evaluation, lifecycle tracking, and stale invalidation."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Any

from argus.alerts import emit_alert
from argus.config import AppConfig
from argus.fundamental_service import read_fundamental_snapshot
from argus.fusion import evaluate
from argus.live_health import verified_live_health
from argus.settings import projection_status
from argus.storage import Store


def _aware_utc(value: Any, label: str = 'as_of') -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f'{label} must be timezone aware')
    return value.astimezone(timezone.utc)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False, default=str)


def _hash(value: Any) -> str:
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _upsert_opportunity(store: Store, opp_id: str, payload: dict[str, Any]) -> None:
    store.db.execute(
        "INSERT INTO records(kind,id,payload) VALUES('opportunity_state',?,?) "
        "ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload",
        (opp_id, _json(payload)),
    )


def evaluate_fundamentals_map(store: Store, *, now: datetime, config: AppConfig, instrument_id: str | None = None) -> dict[str, dict[str, Any]]:
    """Evaluate all non-future fundamental_snapshot rows against current config."""
    rows = [json.loads(x[0]) for x in store.db.execute(
        "SELECT payload FROM records WHERE kind='fundamental_snapshot' AND (? IS NULL OR id=?) ORDER BY id",
        (instrument_id, instrument_id))]
    inst_sectors = {
        row[0]: json.loads(row[1]).get('sector')
        for row in store.db.execute('SELECT id, payload FROM instruments')
    }
    result: dict[str, dict[str, Any]] = {}
    has_benchmark = store.db.execute('SELECT 1 FROM instruments WHERE id=?', (config.beta.benchmark,)).fetchone() is not None
    for row in rows:
        iid = row['instrument_id']
        if not row.get('sector') and inst_sectors.get(iid):
            row['sector'] = inst_sectors[iid]
        snapshot = read_fundamental_snapshot(store, row, now, config, with_market_risk=has_benchmark)
        if snapshot is not None:
            result[iid] = snapshot
    return result


def evaluate_opportunities(
    store: Store,
    *,
    as_of: datetime,
    mode: str = 'combined',
    profile: str | None = None,
    timeframe: str | None = None,
    search: str | None = None,
    instrument_id: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read-only evaluation of technical, fundamental, or combined opportunities at as_of."""
    if mode not in ('technical', 'fundamental', 'combined'):
        raise ValueError('invalid mode')
    now = _aware_utc(as_of, 'evaluation_at')

    states = [
        json.loads(x[0])
        for x in store.db.execute("SELECT payload FROM records WHERE kind='technical_state' "
                                  "AND (? IS NULL OR json_extract(payload,'$.instrument_id')=?) ORDER BY id",
                                  (instrument_id, instrument_id))
    ]
    settings_row = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
    config = AppConfig.model_validate_json(settings_row[0]) if settings_row else AppConfig()
    projection = projection_status(store)
    gaps = {tuple(json.loads(x[0])) for x in store.db.execute("SELECT id FROM records WHERE kind='feed_gap'")}
    pending_financial_sync = {row[0] for row in store.db.execute(
        "SELECT id,payload FROM records WHERE kind='financial_sync_required'"
    ) if _aware_utc(json.loads(row[1])['as_of']) <= now}
    live_healthy = verified_live_health(store, now, require_owner=True)

    selected = None
    effective_mode = mode
    effective_timeframe = timeframe
    if profile is not None:
        selected = next((p for p in config.strategies if p.name == profile and p.enabled), None)
        if selected is None:
            raise ValueError('strategy profile not found or disabled')
        effective_mode = 'combined' if selected.fundamental_required and selected.mode == 'technical' else selected.mode
        if effective_timeframe and effective_timeframe != selected.entry_timeframe:
            raise ValueError('timeframe conflicts with strategy entry timeframe')
        effective_timeframe = selected.entry_timeframe

    by_context = {(s['instrument_id'], s['timeframe']): s for s in states}
    fundamentals_by_id = evaluate_fundamentals_map(store, now=now, config=config, instrument_id=instrument_id)

    results: list[dict[str, Any]] = []
    search_cf = search.casefold() if search else None

    if effective_mode == 'fundamental':
        for iid, f in sorted(fundamentals_by_id.items()):
            if search_cf and search_cf not in f"{iid} {f.get('symbol', '')}".casefold():
                continue
            screen = {
                **f['screen'],
                'as_of': f.get('screen_evaluated_at', f['as_of']),
                'instrument_id': iid,
                'data_mode': f.get('data_mode', 'UNAVAILABLE'),
            }
            item = evaluate(None, screen, decision_at=now, mode='fundamental')
            if iid in pending_financial_sync:
                item.update(result='INSUFFICIENT_DATA', lifecycle='STALE')
            opp_id = _hash({'mode': effective_mode, 'profile': profile, 'instrument_id': iid})
            item['id'] = opp_id
            results.append({
                **item,
                'instrument_id': iid,
                'timeframe': None,
                'fundamental': f,
                'fundamental_verdict': (f.get('screen') or {}).get('verdict'),
                'fundamental_observation_revision': f.get('observation_revision'),
                'fundamental_required': True,
                'strategy_profile': profile,
                'configuration_fingerprint': config.fingerprint(),
            })
        return results, {'mode': effective_mode, 'config': config, 'projection': projection}

    crossover_pair = selected.crossover_pair if selected else '5/20'
    crossover_direction = selected.crossover_direction if selected else 'BULLISH'
    allowed_pairs = ('5/20', '50/200') if crossover_pair == 'either' else (crossover_pair,)
    expected_trend = 'BEARISH' if crossover_direction == 'BEARISH' else 'BULLISH'

    for state in states:
        if state['timeframe'] not in config.timeframes:
            continue
        if effective_timeframe and state['timeframe'] != effective_timeframe:
            continue
        if search_cf and search_cf not in str(state['instrument_id']).casefold():
            continue
        if datetime.fromisoformat(state['as_of'].replace('Z', '+00:00')) > now:
            continue

        raw_active = list(state.get('active_opportunities', {}).values())
        snap = state.get('snapshot')
        if selected and not selected.require_crossover:
            candidates = (
                [{'signal': snap, 'lifecycle_status': 'EXPIRY_POLICY_UNSET', 'opportunity_id': None, 'derived_snapshot': True}]
                if snap
                else []
            )
        elif selected:
            if crossover_pair == '5/20' and crossover_direction == 'BULLISH':
                candidates = list(raw_active)
            else:
                candidates = [
                    opp for opp in raw_active
                    if any(
                        e.get('pair') in allowed_pairs and e.get('direction') == crossover_direction
                        for e in (opp.get('signal') or {}).get('events', [])
                    )
                ]
            if snap:
                has_cross = any(
                    x.get('pair') in allowed_pairs and x.get('direction') == crossover_direction
                    for x in snap.get('events', [])
                )
                existing = {x['signal'].get('candle_end') for x in candidates if x.get('signal')}
                if has_cross and snap.get('candle_end') not in existing:
                    candidates.append({
                        'signal': snap,
                        'lifecycle_status': 'EXPIRY_POLICY_UNSET',
                        'opportunity_id': None,
                        'derived_snapshot': True,
                    })
        else:
            candidates = raw_active

        for opportunity in candidates:
            signal = opportunity['signal']
            signal_at = datetime.fromisoformat(signal['available_at'].replace('Z', '+00:00'))
            if signal_at.tzinfo is None or signal_at.utcoffset() is None:
                raise ValueError('signal availability must be timezone aware')
            if signal_at > now:
                continue

            fundamental = fundamentals_by_id.get(state['instrument_id'])
            decision = now.isoformat()
            screen = (
                {
                    **fundamental['screen'],
                    'as_of': fundamental.get('screen_evaluated_at', fundamental['as_of']),
                    'instrument_id': state['instrument_id'],
                }
                if fundamental
                else None
            )
            try:
                item = evaluate(
                    signal,
                    screen,
                    decision_at=decision,
                    mode=effective_mode,
                    require_volume=selected.require_volume if selected else True,
                    require_crossover=selected.require_crossover if selected else True,
                    require_long_trend=selected.require_long_trend if selected else True,
                    crossover_pair=crossover_pair,
                    crossover_direction=crossover_direction,
                )
            except ValueError:
                fundamental = None
                item = evaluate(
                    signal,
                    None,
                    decision_at=decision,
                    mode=effective_mode,
                    require_volume=selected.require_volume if selected else True,
                    require_crossover=selected.require_crossover if selected else True,
                    require_long_trend=selected.require_long_trend if selected else True,
                    crossover_pair=crossover_pair,
                    crossover_direction=crossover_direction,
                )

            lifecycle = opportunity.get('lifecycle_status', 'EXPIRY_POLICY_UNSET')
            if projection['technical_projection_status'] != 'CURRENT':
                lifecycle = 'STALE'
            expiry = opportunity.get('expires_at')
            if lifecycle == 'ACTIVE' and expiry and now >= datetime.fromisoformat(expiry.replace('Z', '+00:00')):
                lifecycle = 'EXPIRED'
            age = (now - signal_at).total_seconds()
            freshness = selected.freshness_seconds if selected and selected.freshness_seconds else config.freshness.market_seconds
            expiry_seconds = (
                (selected.expiry_seconds or config.opportunity_expiry_seconds)
                if selected
                else config.opportunity_expiry_seconds
            )
            if selected and opportunity.get('derived_snapshot'):
                lifecycle = 'EXPIRY_POLICY_UNSET' if expiry_seconds is None else 'EXPIRED' if age >= expiry_seconds else 'ACTIVE'
            elif expiry_seconds is not None and lifecycle not in ('STALE', 'RETRACTED'):
                lifecycle = 'EXPIRED' if age >= expiry_seconds else 'ACTIVE'
            if (
                projection['technical_projection_status'] != 'CURRENT'
                or (state['instrument_id'], state['timeframe']) in gaps
                or (signal.get('data_mode') == 'AUTHORIZED_LIVE' and not live_healthy)
            ):
                lifecycle = 'STALE'
            if age < 0 or age > freshness:
                lifecycle = 'STALE' if age >= 0 else 'UNAVAILABLE'

            if selected:
                for role, tf_val in (
                    ('confirmation_timeframe', selected.confirmation_timeframe),
                    ('broader_timeframe', selected.broader_timeframe),
                ):
                    if not tf_val:
                        continue
                    other = by_context.get((state['instrument_id'], tf_val))
                    conf_snap = other.get('snapshot') if other else None
                    confirmed = 'UNAVAILABLE'
                    reason = f'{role} observation is unavailable or stale.'
                    if (
                        conf_snap
                        and conf_snap.get('finalized', True) is not False
                        and projection['technical_projection_status'] == 'CURRENT'
                        and not (conf_snap.get('data_mode') == 'AUTHORIZED_LIVE' and not live_healthy)
                        and (state['instrument_id'], tf_val) not in gaps
                        and other.get('as_of')
                        and datetime.fromisoformat(other['as_of'].replace('Z', '+00:00')) <= now
                    ):
                        stamp = datetime.fromisoformat(conf_snap['available_at'].replace('Z', '+00:00'))
                        elapsed = (now - stamp).total_seconds()
                        if 0 <= elapsed <= freshness and conf_snap.get('status') == 'VALID':
                            trend = conf_snap.get('trend', {}).get('50/200')
                            if trend == expected_trend:
                                confirmed = 'PASS'
                            elif trend in ('BULLISH', 'BEARISH', 'NEUTRAL'):
                                confirmed = 'FAIL'
                            else:
                                confirmed = 'UNAVAILABLE'
                            reason = f'{role} ({tf_val}) 50/200 trend: {trend}'
                    item['conditions'].append({'condition': role, 'state': confirmed, 'reason': reason})
                    states_ = [c['state'] for c in item['conditions']]
                    item['result'] = (
                        'NO_MATCH'
                        if 'FAIL' in states_
                        else 'INSUFFICIENT_DATA'
                        if 'UNAVAILABLE' in states_
                        else 'MATCH'
                    )
                    item['explanation'] += f'; {role}: {confirmed}'

            if lifecycle != 'ACTIVE' and item['result'] == 'MATCH':
                item['result'] = 'INSUFFICIENT_DATA'
                item['conditions'].append({
                    'condition': 'lifecycle',
                    'state': 'UNAVAILABLE',
                    'reason': f'Signal lifecycle is {lifecycle}; fresh eligibility is not established.',
                })
                item['explanation'] += '; lifecycle: UNAVAILABLE'

            if state['instrument_id'] in pending_financial_sync and effective_mode == 'combined':
                lifecycle = 'STALE'
                item['result'] = 'INSUFFICIENT_DATA'
                item['conditions'].append({'condition': 'financial_sync', 'state': 'UNAVAILABLE',
                                           'reason': 'Persisted financial screening repair is required.'})

            matching_event = next(
                (
                    e.get('event_id')
                    for e in signal.get('events', [])
                    if e.get('pair') in allowed_pairs and e.get('direction') == crossover_direction
                ),
                None,
            )
            tech_key = (
                opportunity.get('opportunity_id')
                or matching_event
                or signal.get('candle_end')
                or signal.get('available_at')
            )
            opp_id = _hash({
                'mode': effective_mode,
                'profile': profile,
                'instrument_id': state['instrument_id'],
                'timeframe': state['timeframe'],
                'technical_id': tech_key,
            })
            item.update(
                id=opp_id,
                instrument_id=state['instrument_id'],
                timeframe=state['timeframe'],
                technical=signal,
                fundamental=fundamental,
                fundamental_verdict=(fundamental.get('screen') or {}).get('verdict') if fundamental else None,
                fundamental_observation_revision=(fundamental or {}).get('observation_revision') if effective_mode == 'combined' else None,
                fundamental_required=bool(selected.fundamental_required) if selected else (effective_mode == 'combined'),
                lifecycle=lifecycle,
                strategy_profile=profile,
                configuration_fingerprint=config.fingerprint(),
            )
            results.append(item)

    return results, {'mode': effective_mode, 'config': config, 'projection': projection}


def _watchlist_map(store: Store) -> dict[str, list[str]]:
    by_instrument: dict[str, list[str]] = {}
    for row in store.db.execute("SELECT payload FROM records WHERE kind='watchlist' ORDER BY id"):
        wl = json.loads(row[0])
        name = wl.get('name')
        for iid in wl.get('instruments') or ():
            by_instrument.setdefault(iid, []).append(name)
    return by_instrument


def _state_signature(opp: dict[str, Any]) -> tuple[Any, ...]:
    return (
        opp.get('result'),
        opp.get('lifecycle'),
        opp.get('conditions'),
        opp.get('fundamental_verdict'),
        opp.get('fundamental_observation_revision'),
        opp.get('configuration_fingerprint'),
    )


def _record_history(store: Store, entry: dict[str, Any]) -> str:
    history_id = _hash(entry)
    store.db.execute(
        "INSERT OR IGNORE INTO records(kind,id,payload) VALUES('opportunity_history',?,?)",
        (history_id, _json(entry)),
    )
    return history_id


def sync_opportunities(
    store: Store,
    *,
    as_of: datetime | str,
    mode: str = 'combined',
    profile: str | None = None,
    instrument_id: str | None = None,
) -> dict[str, Any]:
    """Evaluate opportunities, persist opportunity_state, write history diffs, and emit deduplicated alerts."""
    now = _aware_utc(as_of, 'as_of')
    evaluated, meta = evaluate_opportunities(store, as_of=now, mode=mode, profile=profile, instrument_id=instrument_id)
    resolved_mode = meta['mode']
    watchlists = _watchlist_map(store)

    prior_rows = [
        (row[0], json.loads(row[1]))
        for row in store.db.execute("SELECT id, payload FROM records WHERE kind='opportunity_state' "
                                    "AND (? IS NULL OR json_extract(payload,'$.instrument_id')=?) ORDER BY id",
                                    (instrument_id, instrument_id))
    ]
    prior_for_scope = {
        opp_id: payload
        for opp_id, payload in prior_rows
        if payload.get('mode') == resolved_mode and payload.get('strategy_profile') == profile
        and (instrument_id is None or payload.get('id') == opp_id)
    }
    current_by_id = {item['id']: item for item in evaluated}

    emitted = revised = retracted = expired = stale = alerts_emitted = 0

    def _emit_opportunity_alerts(opp: dict[str, Any], *, action: str) -> None:
        nonlocal alerts_emitted
        opp_id = opp['id']
        iid = opp.get('instrument_id')
        tf = opp.get('timeframe')
        if action in ('EMIT', 'REVISE') and opp.get('result') == 'MATCH' and opp.get('lifecycle') == 'ACTIVE':
            primary_type = 'NEW_COMBINED_OPPORTUNITY' if resolved_mode == 'combined' else 'FRESH_TECHNICAL_CROSSOVER'
            res = emit_alert(
                store,
                alert_type=primary_type,
                instrument_id=iid,
                timeframe=tf,
                source_kind='opportunity_state',
                source_id=opp_id,
                timestamp=now,
                message=f'{primary_type} for {iid} ({tf or "-"})',
                details={'opportunity_id': opp_id, 'mode': resolved_mode, 'profile': profile, 'result': opp.get('result')},
            )
            if res.get('created'):
                alerts_emitted += 1
            if iid in watchlists:
                wl_res = emit_alert(
                    store,
                    alert_type='WATCHLIST_OPPORTUNITY',
                    instrument_id=iid,
                    timeframe=tf,
                    source_kind='opportunity_state',
                    source_id=opp_id,
                    timestamp=now,
                    message=f'Watchlist opportunity for {iid} in {", ".join(watchlists[iid])}',
                    details={'opportunity_id': opp_id, 'watchlists': watchlists[iid], 'mode': resolved_mode},
                )
                if wl_res.get('created'):
                    alerts_emitted += 1
        elif action == 'EXPIRE':
            res = emit_alert(
                store,
                alert_type='EXPIRED_OPPORTUNITY',
                instrument_id=iid,
                timeframe=tf,
                source_kind='opportunity_state',
                source_id=opp_id,
                timestamp=now,
                message=f'Opportunity {opp_id} expired for {iid} ({tf or "-"})',
                details={'opportunity_id': opp_id, 'mode': resolved_mode, 'profile': profile},
            )
            if res.get('created'):
                alerts_emitted += 1
        elif action == 'RETRACT':
            res = emit_alert(
                store,
                alert_type='RETRACTED_OPPORTUNITY',
                instrument_id=iid,
                timeframe=tf,
                source_kind='opportunity_state',
                source_id=opp_id,
                timestamp=now,
                message=f'Opportunity {opp_id} retracted for {iid} ({tf or "-"})',
                details={'opportunity_id': opp_id, 'mode': resolved_mode, 'profile': profile},
            )
            if res.get('created'):
                alerts_emitted += 1
        elif action == 'STALE':
            res = emit_alert(
                store,
                alert_type='STALE_DATA_WARNING',
                instrument_id=iid,
                timeframe=tf,
                source_kind='opportunity_state',
                source_id=opp_id,
                timestamp=now,
                message=f'Opportunity {opp_id} marked STALE for {iid} ({tf or "-"})',
                details={'opportunity_id': opp_id, 'mode': resolved_mode, 'profile': profile},
            )
            if res.get('created'):
                alerts_emitted += 1

    def _run() -> None:
        nonlocal emitted, revised, retracted, expired, stale

        for opp_id, item in current_by_id.items():
            old = prior_for_scope.get(opp_id)
            persisted_payload = {
                **item,
                'updated_at': now.isoformat(),
                'in_watchlists': watchlists.get(item.get('instrument_id'), []),
            }

            if old is None:
                _upsert_opportunity(store, opp_id, persisted_payload)
                new_lifecycle = item.get('lifecycle')
                if new_lifecycle == 'EXPIRED':
                    action = 'EXPIRE'
                    expired += 1
                elif new_lifecycle == 'STALE':
                    action = 'STALE'
                    stale += 1
                elif new_lifecycle == 'RETRACTED':
                    action = 'RETRACT'
                    retracted += 1
                else:
                    action = 'EMIT'
                    emitted += 1

                if item.get('result') == 'MATCH' or action in ('EXPIRE', 'STALE', 'RETRACT'):
                    _record_history(store, {
                        'action': action,
                        'object_type': 'OPPORTUNITY',
                        'opportunity_id': opp_id,
                        'instrument_id': item.get('instrument_id'),
                        'timeframe': item.get('timeframe'),
                        'previous_result': None,
                        'new_result': item.get('result'),
                        'previous_lifecycle': None,
                        'new_lifecycle': new_lifecycle,
                        'fundamental_observation_revision': item.get('fundamental_observation_revision'),
                        'configuration_fingerprint': item.get('configuration_fingerprint'),
                        'as_of': now.isoformat(),
                        'cause': {'type': 'OPPORTUNITY_SYNC', 'as_of': now.isoformat(), 'mode': resolved_mode, 'profile': profile},
                    })
                    _emit_opportunity_alerts(persisted_payload, action=action)
                continue

            if _state_signature(old) == _state_signature(persisted_payload):
                continue

            old_lifecycle = old.get('lifecycle', old.get('lifecycle_status'))
            new_lifecycle = persisted_payload.get('lifecycle')
            old_result = old.get('result')
            new_result = persisted_payload.get('result')
            lost_match = (old_result == 'MATCH' or old_lifecycle == 'ACTIVE') and new_result == 'NO_MATCH'

            if lost_match and persisted_payload.get('fundamental_verdict') == 'FAIL':
                action = 'RETRACT'
                persisted_payload['lifecycle'] = 'RETRACTED'
                retracted += 1
            elif old_lifecycle != 'EXPIRED' and new_lifecycle == 'EXPIRED':
                action = 'EXPIRE'
                expired += 1
            elif old_lifecycle != 'STALE' and new_lifecycle == 'STALE':
                action = 'STALE'
                stale += 1
            elif old_lifecycle != 'RETRACTED' and new_lifecycle == 'RETRACTED':
                action = 'RETRACT'
                retracted += 1
            elif lost_match:
                action = 'RETRACT'
                persisted_payload['lifecycle'] = 'RETRACTED'
                retracted += 1
            else:
                action = 'REVISE'
                revised += 1

            _upsert_opportunity(store, opp_id, persisted_payload)
            _record_history(store, {
                'action': action,
                'object_type': 'OPPORTUNITY',
                'opportunity_id': opp_id,
                'instrument_id': persisted_payload.get('instrument_id'),
                'timeframe': persisted_payload.get('timeframe'),
                'previous_result': old_result,
                'new_result': persisted_payload.get('result'),
                'previous_lifecycle': old_lifecycle,
                'new_lifecycle': persisted_payload.get('lifecycle'),
                'previous_fundamental_observation_revision': old.get('fundamental_observation_revision'),
                'fundamental_observation_revision': persisted_payload.get('fundamental_observation_revision'),
                'previous_configuration_fingerprint': old.get('configuration_fingerprint'),
                'configuration_fingerprint': persisted_payload.get('configuration_fingerprint'),
                'as_of': now.isoformat(),
                'cause': {'type': 'OPPORTUNITY_SYNC', 'as_of': now.isoformat(), 'mode': resolved_mode, 'profile': profile},
            })
            _emit_opportunity_alerts(persisted_payload, action=action)

        for opp_id, old in prior_for_scope.items():
            if opp_id in current_by_id:
                continue
            old_lifecycle = old.get('lifecycle', old.get('lifecycle_status'))
            if old_lifecycle == 'RETRACTED':
                continue
            old_result = old.get('result')
            new_result = 'NO_MATCH' if old_result in ('MATCH', 'INSUFFICIENT_DATA') else old_result
            updated = {
                **old,
                'result': new_result,
                'lifecycle': 'RETRACTED',
                'updated_at': now.isoformat(),
                'explanation': ((old.get('explanation') or '') + '; signal retracted').lstrip('; '),
            }
            if 'lifecycle_status' in old:
                updated['lifecycle_status'] = 'RETRACTED'
            _upsert_opportunity(store, opp_id, updated)
            retracted += 1
            _record_history(store, {
                'action': 'RETRACT',
                'object_type': 'OPPORTUNITY',
                'opportunity_id': opp_id,
                'instrument_id': updated.get('instrument_id'),
                'timeframe': updated.get('timeframe'),
                'previous_result': old_result,
                'new_result': new_result,
                'previous_lifecycle': old_lifecycle,
                'new_lifecycle': 'RETRACTED',
                'fundamental_observation_revision': old.get('fundamental_observation_revision'),
                'configuration_fingerprint': old.get('configuration_fingerprint'),
                'as_of': now.isoformat(),
                'cause': {'type': 'SIGNAL_RETRACTED', 'as_of': now.isoformat(), 'mode': resolved_mode, 'profile': profile},
            })
            _emit_opportunity_alerts(updated, action='RETRACT')

    if store.db.in_transaction:
        _run()
    else:
        with store.transaction():
            _run()

    return {
        'as_of': now.isoformat(),
        'mode': resolved_mode,
        'profile': profile,
        'total_evaluated': len(evaluated),
        'persisted': len(current_by_id),
        'emitted': emitted,
        'revised': revised,
        'retracted': retracted,
        'expired': expired,
        'stale': stale,
        'alerts_emitted': alerts_emitted,
    }


def sync_configured_opportunities(store: Store, *, as_of, config: AppConfig, instrument_id: str | None = None,
                                  financial_only: bool = False) -> list[dict[str, Any]]:
    """Synchronize active scopes atomically; disabled profiles remain stale."""
    scopes = [('combined', None)]
    existing = {row[0] for row in store.db.execute(
        "SELECT json_extract(payload,'$.mode') FROM records WHERE kind='opportunity_state' "
        "AND json_extract(payload,'$.strategy_profile') IS NULL")}
    modes = ('fundamental',) if financial_only else ('technical', 'fundamental')
    scopes.extend((mode, None) for mode in modes if mode in existing)
    scopes.extend((profile.mode, profile.name) for profile in config.strategies if profile.enabled and
                  (not financial_only or profile.fundamental_required or profile.mode in ('combined', 'fundamental')))
    store.db.execute('SAVEPOINT argus_opportunity_sync')
    try:
        target = {} if instrument_id is None else {'instrument_id': instrument_id}
        result = [sync_opportunities(store, as_of=as_of, mode=mode, profile=profile, **target)
                  for mode, profile in scopes]
        store.db.execute('RELEASE SAVEPOINT argus_opportunity_sync')
        return result
    except Exception:
        store.db.execute('ROLLBACK TO SAVEPOINT argus_opportunity_sync')
        store.db.execute('RELEASE SAVEPOINT argus_opportunity_sync')
        raise


def invalidate_stale_opportunities(
    store: Store,
    *,
    as_of: datetime | str,
    reason: str = 'Settings or feed invalidated projections',
    instrument_id: str | None = None,
    financial_only: bool = False,
) -> dict[str, Any]:
    """Mark active persisted opportunity_state records STALE, record history, and emit STALE_DATA_WARNING."""
    now = _aware_utc(as_of, 'as_of')
    rows = [
        (row[0], json.loads(row[1]))
        for row in store.db.execute("SELECT id, payload FROM records WHERE kind='opportunity_state' "
                                    "AND (? IS NULL OR json_extract(payload,'$.instrument_id')=?) ORDER BY id",
                                    (instrument_id, instrument_id))
    ]
    invalidated = 0
    alerts_emitted = 0

    def _run() -> None:
        nonlocal invalidated, alerts_emitted
        for opp_id, opp in rows:
            if financial_only and opp.get('mode') not in ('combined', 'fundamental') and not opp.get('fundamental_required'):
                continue
            old_lifecycle = opp.get('lifecycle', opp.get('lifecycle_status'))
            if old_lifecycle in ('STALE', 'EXPIRED', 'RETRACTED'):
                continue
            old_result = opp.get('result')
            new_result = 'INSUFFICIENT_DATA' if old_result == 'MATCH' else old_result
            conditions = [dict(c) for c in (opp.get('conditions') or [])]
            if not any(c.get('condition') == 'lifecycle' for c in conditions):
                conditions.append({
                    'condition': 'lifecycle',
                    'state': 'UNAVAILABLE',
                    'reason': reason,
                })
            updated = {
                **opp,
                'result': new_result,
                'lifecycle': 'STALE',
                'conditions': conditions,
                'stale_reason': reason,
                'updated_at': now.isoformat(),
                'explanation': '; '.join(f"{c['condition']}: {c['state']}" for c in conditions) if conditions else reason,
            }
            if 'lifecycle_status' in opp:
                updated['lifecycle_status'] = 'STALE'
            _upsert_opportunity(store, opp_id, updated)
            _record_history(store, {
                'action': 'STALE',
                'object_type': 'OPPORTUNITY',
                'opportunity_id': opp_id,
                'instrument_id': opp.get('instrument_id'),
                'timeframe': opp.get('timeframe'),
                'previous_result': old_result,
                'new_result': new_result,
                'previous_lifecycle': old_lifecycle,
                'new_lifecycle': 'STALE',
                'fundamental_observation_revision': opp.get('fundamental_observation_revision'),
                'configuration_fingerprint': opp.get('configuration_fingerprint'),
                'as_of': now.isoformat(),
                'cause': {'type': 'STALE_INVALIDATION', 'reason': reason, 'as_of': now.isoformat()},
            })
            res = emit_alert(
                store,
                alert_type='STALE_DATA_WARNING',
                instrument_id=opp.get('instrument_id'),
                timeframe=opp.get('timeframe'),
                source_kind='opportunity_state',
                source_id=opp_id,
                timestamp=now,
                message=reason,
                details={'opportunity_id': opp_id, 'reason': reason},
            )
            if res.get('created'):
                alerts_emitted += 1
            invalidated += 1

    if store.db.in_transaction:
        _run()
    else:
        with store.transaction():
            _run()

    return {
        'as_of': now.isoformat(),
        'invalidated': invalidated,
        'alerts_emitted': alerts_emitted,
        'reason': reason,
    }
