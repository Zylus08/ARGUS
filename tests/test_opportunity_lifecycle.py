"""Offline tests for persistent opportunity lifecycle, invalidation, and unified deduplicated alerts."""
from datetime import datetime, timedelta, timezone
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from argus.alerts import (
    ALERT_CATEGORIES,
    acknowledge_alert_record,
    emit_alert,
    query_alerts,
)
from argus.api import create_app
from argus.config import AppConfig, FundamentalPolicies, RankingConfig
from argus.financial_fixtures import SYNTHETIC_AS_OF, SYNTHETIC_SCREENING_POLICIES, synthetic_observations
from argus.fundamental import compute_metrics, strict_screen
from argus.opportunities import invalidate_stale_opportunities, sync_opportunities
from argus.storage import Store


def _make_technical_signal(instrument_id='IND-1', timeframe='1d', *, stamp, cross_id='evt-1'):
    return {
        'instrument_id': instrument_id,
        'timeframe': timeframe,
        'candle_end': stamp,
        'available_at': stamp,
        'status': 'VALID',
        'data_mode': 'SYNTHETIC',
        'trend': {'50/200': 'BULLISH'},
        'volume_confirmation': 'CONFIRMED',
        'rvol': '1.8',
        'events': [{'pair': '5/20', 'direction': 'BULLISH', 'event_id': cross_id}],
    }


def _seed_passing_fundamental(store, instrument_id='IND-1', *, as_of=SYNTHETIC_AS_OF):
    obs = synthetic_observations(instrument_id, 'complete')
    snap = compute_metrics(obs, as_of=as_of, sector='industrial')
    snap['instrument_id'] = instrument_id
    snap['symbol'] = instrument_id
    snap['data_mode'] = 'SYNTHETIC'
    snap['screen'] = strict_screen(snap, policies=SYNTHETIC_SCREENING_POLICIES)
    store.put_record('fundamental_snapshot', instrument_id, snap)


def test_sync_opportunities_lifecycle_expiry_retraction_and_deduplication(tmp_path):
    db_path = tmp_path / 'opp_lifecycle.sqlite'
    t0 = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)
    t0_iso = t0.isoformat()

    with Store(db_path) as store:
        cfg = AppConfig(
            opportunity_expiry_seconds=120,
            fundamental_policies=FundamentalPolicies(**SYNTHETIC_SCREENING_POLICIES),
            ranking=RankingConfig(minimum_coverage=Decimal('0.8')),
        )
        with store.transaction():
            store.put_record('settings', 'current', cfg.model_dump(mode='json'))
            store.put_instrument({'id': 'IND-1', 'symbol': 'IND1', 'sector': 'industrial', 'data_mode': 'SYNTHETIC'})
            store.put_record('watchlist', 'Core', {'name': 'Core', 'instruments': ['IND-1']})
            _seed_passing_fundamental(store, 'IND-1')
            sig = _make_technical_signal('IND-1', '1d', stamp=t0_iso, cross_id='cross-1')
            store.put_record(
                'technical_state',
                'IND-1:1d',
                {
                    'instrument_id': 'IND-1',
                    'timeframe': '1d',
                    'as_of': t0_iso,
                    'snapshot': sig,
                    'active_opportunities': {
                        'opp-key-1': {
                            'opportunity_id': 'opp-key-1',
                            'signal': sig,
                            'lifecycle_status': 'ACTIVE',
                            'expires_at': (t0 + timedelta(seconds=120)).isoformat(),
                        }
                    },
                },
            )

        # 1. Initial sync -> EMIT + NEW_COMBINED_OPPORTUNITY + WATCHLIST_OPPORTUNITY
        res1 = sync_opportunities(store, as_of=t0 + timedelta(seconds=10), mode='combined')
        assert res1['emitted'] == 1
        assert res1['alerts_emitted'] == 2

        # 2. Idempotent repeat sync -> zero new history or alerts
        res2 = sync_opportunities(store, as_of=t0 + timedelta(seconds=10), mode='combined')
        assert res2['emitted'] == 0
        assert res2['revised'] == 0
        assert res2['alerts_emitted'] == 0

        alerts = query_alerts(store)['records']
        assert {a['alert_type'] for a in alerts} == {'NEW_COMBINED_OPPORTUNITY', 'WATCHLIST_OPPORTUNITY'}

        # 3. Advance clock past freshness/expiry -> EXPIRED + EXPIRED_OPPORTUNITY
        res3 = sync_opportunities(store, as_of=t0 + timedelta(seconds=120), mode='combined')
        assert res3['expired'] == 1
        assert res3['alerts_emitted'] == 1

        opp_rows = [json.loads(r[0]) for r in store.db.execute("SELECT payload FROM records WHERE kind='opportunity_state'")]
        assert len(opp_rows) == 1
        assert opp_rows[0]['lifecycle'] == 'EXPIRED'
        assert opp_rows[0]['result'] == 'INSUFFICIENT_DATA'

        # 4. Signal disappears from active_opportunities -> RETRACTED + RETRACTED_OPPORTUNITY
        with store.transaction():
            updated_state = {
                'instrument_id': 'IND-1',
                'timeframe': '1d',
                'as_of': (t0 + timedelta(seconds=130)).isoformat(),
                'snapshot': sig,
                'active_opportunities': {},
            }
            store.db.execute(
                "UPDATE records SET payload=? WHERE kind='technical_state' AND id='IND-1:1d'",
                (json.dumps(updated_state),),
            )
        res4 = sync_opportunities(store, as_of=t0 + timedelta(seconds=130), mode='combined')
        assert res4['retracted'] == 1
        assert res4['alerts_emitted'] == 1

        opp_rows2 = [json.loads(r[0]) for r in store.db.execute("SELECT payload FROM records WHERE kind='opportunity_state'")]
        assert opp_rows2[0]['lifecycle'] == 'RETRACTED'
        assert opp_rows2[0]['result'] == 'NO_MATCH'

        hist = [json.loads(r[0]) for r in store.db.execute("SELECT payload FROM records WHERE kind='opportunity_history'")]
        assert [h['action'] for h in hist]
        assert {'EMIT', 'EXPIRE', 'RETRACT'}.issubset({h['action'] for h in hist})

        all_alerts = query_alerts(store)['records']
        assert {'NEW_COMBINED_OPPORTUNITY', 'WATCHLIST_OPPORTUNITY', 'EXPIRED_OPPORTUNITY', 'RETRACTED_OPPORTUNITY'}.issubset(
            {a['alert_type'] for a in all_alerts}
        )


def test_invalidate_stale_opportunities_and_technical_alert_emission(tmp_path):
    db_path = tmp_path / 'stale_opp.sqlite'
    t0 = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)
    t0_iso = t0.isoformat()

    with Store(db_path) as store:
        cfg = AppConfig(opportunity_expiry_seconds=300)
        with store.transaction():
            store.put_record('settings', 'current', cfg.model_dump(mode='json'))
            sig = _make_technical_signal('TECH-1', '5m', stamp=t0_iso, cross_id='tech-cross-1')
            store.put_record(
                'technical_state',
                'TECH-1:5m',
                {
                    'instrument_id': 'TECH-1',
                    'timeframe': '5m',
                    'as_of': t0_iso,
                    'snapshot': sig,
                    'active_opportunities': {
                        't-opp-1': {'opportunity_id': 't-opp-1', 'signal': sig, 'lifecycle_status': 'ACTIVE'}
                    },
                },
            )
        sync_res = sync_opportunities(store, as_of=t0 + timedelta(seconds=5), mode='technical')
        assert sync_res['emitted'] == 1
        assert query_alerts(store, alert_type='FRESH_TECHNICAL_CROSSOVER')['total'] == 1

        inv = invalidate_stale_opportunities(store, as_of=t0 + timedelta(seconds=20), reason='Feed gap detected')
        assert inv['invalidated'] == 1
        assert inv['alerts_emitted'] == 1
        # Repeating invalidation must be idempotent
        inv2 = invalidate_stale_opportunities(store, as_of=t0 + timedelta(seconds=25), reason='Feed gap detected')
        assert inv2['invalidated'] == 0
        assert inv2['alerts_emitted'] == 0

        opp = json.loads(store.db.execute("SELECT payload FROM records WHERE kind='opportunity_state'").fetchone()[0])
        assert opp['lifecycle'] == 'STALE'
        assert opp['result'] == 'INSUFFICIENT_DATA'
        assert query_alerts(store, alert_type='STALE_DATA_WARNING')['total'] == 1


def test_all_eight_alert_categories_dedup_ack_merge_and_restart_persistence(tmp_path):
    db_path = tmp_path / 'alerts.sqlite'
    base = datetime(2025, 2, 1, 10, 0, tzinfo=timezone.utc)

    with Store(db_path) as store:
        for idx, category in enumerate(ALERT_CATEGORIES):
            ts = base + timedelta(minutes=idx)
            first = emit_alert(
                store,
                alert_type=category,
                instrument_id=f'INS-{idx}',
                timeframe='1d',
                source_kind='test_suite',
                source_id=f'src-{idx}',
                timestamp=ts,
                message=f'{category} message',
                details={'seq': idx},
            )
            assert first['created'] is True
            # Repeated equivalent input with a later timestamp must not duplicate
            dup = emit_alert(
                store,
                alert_type=category,
                instrument_id=f'INS-{idx}',
                timeframe='1d',
                source_kind='test_suite',
                source_id=f'src-{idx}',
                timestamp=ts + timedelta(seconds=30),
                message=f'{category} duplicate',
            )
            assert dup['created'] is False
            assert dup['alert_id'] == first['alert_id']

        # Also add technical_history EMIT and RETRACT records (legacy + repository compatibility)
        with store.transaction():
            store.put_record(
                'technical_history',
                'legacy-emit-1',
                {
                    'action': 'EMIT',
                    'object_type': 'EVENT',
                    'instrument_id': 'LEGACY-A',
                    'timeframe': '15m',
                    'cause': {'available_at': (base + timedelta(minutes=20)).isoformat()},
                },
            )
            store.put_record(
                'technical_history',
                'legacy-retract-1',
                {
                    'action': 'RETRACT',
                    'object_type': 'OPPORTUNITY',
                    'instrument_id': 'LEGACY-B',
                    'timeframe': '60m',
                    'cause': {'as_of': (base + timedelta(minutes=21)).isoformat()},
                },
            )

        with pytest.raises(ValueError):
            emit_alert(
                store,
                alert_type='INVALID_TYPE',
                source_kind='x',
                source_id='y',
                timestamp=base,
                message='bad',
            )

        with pytest.raises(LookupError):
            acknowledge_alert_record(store, 'does-not-exist')

    # Query across fresh connection / restart
    res = query_alerts(db_path, limit=50, offset=0)
    assert res['total'] == 10
    assert {r['alert_type'] for r in res['records']} == set(ALERT_CATEGORIES)
    # Newest first
    assert res['records'][0]['id'] == 'legacy-retract-1'
    assert res['records'][1]['id'] == 'legacy-emit-1'

    # Acknowledge one alert_event and one technical_history alert via HTTP and verify across app restart
    target_event_id = next(r['id'] for r in res['records'] if r['alert_type'] == 'PROVIDER_RECOVERY')
    with TestClient(create_app(db_path), base_url='http://localhost') as client:
        assert client.post(f'/api/v1/alerts/{target_event_id}/acknowledge').status_code == 200
        assert client.post('/api/v1/alerts/legacy-emit-1/acknowledge').status_code == 200
        assert client.post('/api/v1/alerts/missing-id/acknowledge').status_code == 404

    with TestClient(create_app(db_path), base_url='http://localhost') as client2:
        acked = client2.get('/api/v1/alerts', params={'acknowledged': True}).json()
        assert acked['total'] == 2
        assert {r['id'] for r in acked['records']} == {target_event_id, 'legacy-emit-1'}
        unacked = client2.get('/api/v1/alerts', params={'acknowledged': False}).json()
        assert unacked['total'] == 8
