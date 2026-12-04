"""HTTP tests for API filtering, sorting, pagination, coverage, quality, settings history, and sync."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json

from fastapi.testclient import TestClient

from argus.alerts import emit_alert
from argus.api import create_app
from argus.config import AppConfig, FundamentalPolicies, RankingConfig, ScreeningConfig
from argus.financial_fixtures import SYNTHETIC_AS_OF, SYNTHETIC_SCREENING_POLICIES, synthetic_observations
from argus.fundamental import compute_metrics, strict_screen
from argus.fundamental_service import ingest_financial_observations
from argus.live_health import write_feed_health
from argus.live_service import LiveMarketService
from argus.settings import save_settings
from argus.storage import Store


def test_local_financial_import_and_registry_are_visible_in_the_screener(tmp_path):
    db_path = tmp_path / 'operator-data.sqlite'
    now = datetime.now(timezone.utc)
    available_at = (now - timedelta(days=2)).isoformat()
    fiscal_end = date(now.year, 3, 31)
    if fiscal_end >= now.date() - timedelta(days=2):
        fiscal_end = date(now.year - 1, 3, 31)
    period_end = fiscal_end.isoformat()
    with Store(db_path) as store, store.transaction():
        store.put_instrument({'id': 'TST', 'symbol': 'TST', 'name': 'Test Issuer',
                              'sector': 'industrial', 'data_mode': 'HISTORICAL_REPLAY'})
        config = AppConfig.model_validate({'market_cap': {'small_max_crore': 500, 'mid_max_crore': 1000}})
        store.put_record('settings', 'current', config.model_dump(mode='json'))

    base = {'period_end': period_end, 'basis': 'consolidated', 'unit': 'crore', 'currency': 'INR',
            'source': 'Operator test filing', 'revision': 'initial', 'semantics_verified': True,
            'available_at': available_at, 'retrieved_at': now.isoformat()}
    observations = [
        {**base, 'field': 'market_cap_reported', 'value': '200', 'frequency': 'current', 'market_cap_kind': 'total_equity'},
        {**base, 'field': 'revenue', 'value': '30', 'frequency': 'annual'},
        {**base, 'field': 'current_liabilities', 'value': '8', 'frequency': 'annual'},
        *[{**base, 'field': field, 'value': '4', 'frequency': 'annual', 'non_overlapping_components': True}
          for field in ('cash_and_equivalents', 'short_term_marketable_investments', 'eligible_receivables')],
    ]
    with TestClient(create_app(db_path), base_url='http://localhost') as client:
        path = '/api/v1/fundamental/import'
        payload = {'instrument_id': 'TST', 'observations': observations, 'operator_authorized': True}
        for authorization in (False, 1, 'true'):
            assert client.post(path, json={**payload, 'operator_authorized': authorization}).status_code == 422
        rejected = client.post(path, json={**payload, 'observations': [{**observations[0], 'token': 'do-not-echo'}]})
        assert rejected.status_code == 422 and 'do-not-echo' not in rejected.text
        assert client.post(path, json={**payload, 'instrument_id': 'ABSENT'}).status_code == 404
        imported = client.post(path, json=payload)
        assert imported.status_code == 200, imported.text
        assert imported.json()['inserted'] == len(observations)
        assert client.post(path, json=payload).json()['duplicates'] == len(observations)
        registry = client.get('/api/v1/fundamental/metrics').json()
        assert {group['id'] for group in registry['records']} == {f'FR-F{i:02}' for i in range(1, 21)}
        assert registry['sectors'] == ['industrial']
        assert registry['provider_capabilities'][0]['verification'] == 'DOCUMENTED_NOT_RUNTIME_VERIFIED'
        scan = client.get('/api/v1/fundamental/scanner', params={
            'metric': 'market_cap', 'metric_min': 150, 'metric_max': 250, 'metric_state': 'VALID',
            'market_cap_category': 'SMALL', 'sector': 'industrial', 'coverage_min': 0.05, 'freshness': 'FRESH',
        }).json()
        assert scan['total'] == 1
        assert Decimal(scan['records'][0]['metrics']['quick_ratio']['value']) == Decimal('1.5')
        assert client.get('/api/v1/fundamental/scanner', params={'freshness': 'STALE'}).json()['total'] == 0
        assert client.get('/api/v1/fundamental/scanner', params={'coverage_min': -0.1}).status_code == 422
        detail = client.get('/api/v1/fundamental/instruments/TST').json()
        assert detail['snapshot']['data_mode'] == 'HISTORICAL_REPLAY'
        assert {row['source_kind'] for row in detail['financial_observations']['observations']} == {'OPERATOR_IMPORTED'}
        repair = '/api/v1/fundamental/instruments/TST/repair'
        assert client.post(repair, json={'operator_authorized': False}).status_code == 422
        assert client.post(repair, json={'operator_authorized': True}).json()['status'] == 'NO_REPAIR_REQUIRED'


def _seed_api_fixture(db_path):
    now = datetime.now(timezone.utc)
    t_recent = (now - timedelta(seconds=10)).isoformat()
    t_older = (now - timedelta(seconds=40)).isoformat()

    policies = {**SYNTHETIC_SCREENING_POLICIES, 'freshness_max_days': 3650}
    config = AppConfig(
        opportunity_expiry_seconds=300,
        screening=ScreeningConfig(pe_max=30, peg_max=2, promoter_min_percent=10, institutional_min_percent=10),
        fundamental_policies=FundamentalPolicies(**policies),
        ranking=RankingConfig(minimum_coverage=Decimal('0.8')),
    )

    with Store(db_path) as store:
        with store.transaction():
            store.put_record('settings', 'current', config.model_dump(mode='json'))
        save_settings(store, config.model_copy(update={'log_level': 'WARNING'}))
        save_settings(store, config.model_copy(update={'log_level': 'DEBUG'}))
        with store.transaction():
            store.put_instrument({'id': 'AAA', 'symbol': 'ALPHA', 'name': 'Alpha Tech', 'sector': 'technology', 'data_mode': 'SYNTHETIC'})
            store.put_instrument({'id': 'BBB', 'symbol': 'BETA', 'name': 'Beta Bank', 'sector': 'bank', 'data_mode': 'SYNTHETIC'})
            store.put_instrument({'id': 'CCC', 'symbol': 'GAMMA', 'name': 'Gamma Ind', 'sector': 'industrial', 'data_mode': 'SYNTHETIC'})
            store.put_record('demo_strategy', 'current', {'evaluation_at': now.isoformat()})
            store.put_record('watchlist', 'Focus', {'name': 'Focus', 'instruments': ['AAA']})

            # Technical states
            sig_a = {
                'instrument_id': 'AAA',
                'timeframe': '5m',
                'candle_end': t_recent,
                'available_at': t_recent,
                'status': 'VALID',
                'data_mode': 'SYNTHETIC',
                'trend': {'5/20': 'BULLISH', '50/200': 'BULLISH'},
                'volume_confirmation': 'CONFIRMED',
                'rvol': '2.4',
                'opportunity': True,
                'events': [{'pair': '5/20', 'direction': 'BULLISH', 'event_id': 'evt-a'}],
            }
            sig_c = {
                'instrument_id': 'CCC',
                'timeframe': '1d',
                'candle_end': t_older,
                'available_at': t_older,
                'status': 'VALID',
                'data_mode': 'SYNTHETIC',
                'trend': {'5/20': 'BEARISH', '50/200': 'BEARISH'},
                'volume_confirmation': 'UNCONFIRMED',
                'rvol': '0.9',
                'opportunity': False,
                'events': [{'pair': '5/20', 'direction': 'BEARISH', 'event_id': 'evt-c'}],
            }
            store.put_record(
                'technical_state',
                'AAA:5m',
                {
                    'instrument_id': 'AAA',
                    'timeframe': '5m',
                    'as_of': t_recent,
                    'snapshot': sig_a,
                    'active_opportunities': {'opp-a': {'opportunity_id': 'opp-a', 'signal': sig_a, 'lifecycle_status': 'ACTIVE', 'freshness': 'FRESH'}},
                },
            )
            store.put_record(
                'technical_state',
                'CCC:1d',
                {
                    'instrument_id': 'CCC',
                    'timeframe': '1d',
                    'as_of': t_older,
                    'snapshot': sig_c,
                    'active_opportunities': {'opp-c': {'opportunity_id': 'opp-c', 'signal': sig_c, 'lifecycle_status': 'ACTIVE'}},
                },
            )

            # Technical history
            store.put_record(
                'technical_history',
                'th-1',
                {
                    'instrument_id': 'AAA',
                    'timeframe': '5m',
                    'action': 'EMIT',
                    'object_type': 'EVENT',
                    'cause': {'available_at': t_older},
                },
            )
            store.put_record(
                'technical_history',
                'th-2',
                {
                    'instrument_id': 'CCC',
                    'timeframe': '1d',
                    'action': 'RETRACT',
                    'object_type': 'OPPORTUNITY',
                    'cause': {'as_of': t_recent},
                },
            )

            # Fundamental snapshots
            for iid, sector, variant in (('AAA', 'technology', 'complete'), ('BBB', 'bank', 'bank'), ('CCC', 'industrial', 'negative_earnings')):
                obs = synthetic_observations(iid, variant)
                snap = compute_metrics(obs, as_of=SYNTHETIC_AS_OF, sector=sector)
                snap['instrument_id'] = iid
                snap['symbol'] = iid
                snap['data_mode'] = 'SYNTHETIC'
                snap['screen'] = strict_screen(snap, policies=SYNTHETIC_SCREENING_POLICIES)
                store.put_record('fundamental_snapshot', iid, snap)

        # Ingest observations for AAA so fundamental_history & financial_observations exist
        obs_aaa = synthetic_observations('AAA', 'complete')
        ingest_financial_observations(
            store,
            'AAA',
            obs_aaa,
            as_of=SYNTHETIC_AS_OF,
            sector='technology',
            symbol='ALPHA',
            config=config,
        )
        rev_2024 = next(x for x in obs_aaa if x['field'] == 'revenue' and x['period_end'] == '2024-03-31')
        restated = [{
            **rev_2024,
            'value': '999',
            'available_at': '2025-02-01T00:00:00Z',
            'revision': 'r2',
        }]
        ingest_financial_observations(
            store,
            'AAA',
            restated,
            as_of=datetime(2025, 2, 10, tzinfo=timezone.utc),
            sector='technology',
            symbol='ALPHA',
            config=config,
        )

        # Feed health, gap, and issue for data/quality & providers
        write_feed_health(
            store,
            state='STALE',
            verified=False,
            gap_persistence_ok=True,
            heartbeat_at=now,
            valid_until=None,
            provider='upstox',
            subscriptions=['NSE_EQ|AAA'],
            last_error='Simulated gap',
            data_mode='SYNTHETIC',
        )
        with store.transaction():
            store.put_record('feed_gap', json.dumps(['CCC', '1d']), {'instrument_id': 'CCC', 'timeframe': '1d', 'status': 'OPEN'})
            store.put_record('feed_issue', 'issue-1', {'code': 'LATE_FRAME', 'instrument_id': 'CCC'})
        emit_alert(
            store,
            alert_type='PROVIDER_DISCONNECT',
            instrument_id='CCC',
            timeframe='1d',
            source_kind='live_service',
            source_id='ep-1',
            timestamp=now,
            message='Provider disconnected',
        )
    return now


def test_http_filters_sorting_pagination_coverage_quality_and_sync(tmp_path):
    db_path = tmp_path / 'api_filters.sqlite'
    now = _seed_api_fixture(db_path)

    app = create_app(db_path)
    with TestClient(app, base_url='http://localhost') as client:
        assert isinstance(app.state.live_service, LiveMarketService)

        # Providers
        prov = client.get('/api/v1/providers')
        assert prov.status_code == 200
        upstox = next(p for p in prov.json()['providers'] if p['id'] == 'upstox')
        assert upstox['active_gaps'] == 1
        assert upstox['verified_live'] is False
        assert 'capabilities' in upstox

        # Coverage
        cov = client.get('/api/v1/data/coverage')
        assert cov.status_code == 200
        cov_json = cov.json()
        assert cov_json['universe']['instrument_count'] == 3
        assert cov_json['technical']['feed_gap_count'] == 1
        assert cov_json['fundamental']['snapshot_count'] == 3
        assert 'technology' in cov_json['sectors']
        cov_replay = client.get('/api/v1/data/coverage', params={'as_of': now.isoformat()})
        assert cov_replay.status_code == 200
        assert cov_replay.json()['evaluation_mode'] == 'SYNTHETIC_REPLAY'

        # Quality
        qual = client.get('/api/v1/data/quality')
        assert qual.status_code == 200
        qual_json = qual.json()
        assert qual_json['status'] == 'DEGRADED'
        assert qual_json['gap_count'] == 1
        assert qual_json['issue_count'] == 1
        assert qual_json['feed_health']['state'] == 'STALE'

        # Settings history
        sh = client.get('/api/v1/settings/history', params={'limit': 1, 'offset': 0})
        assert sh.status_code == 200
        assert sh.json()['total'] == 2
        assert len(sh.json()['records']) == 1
        assert sh.json()['records'][0]['current_config']['log_level'] == 'DEBUG'

        # Instruments filter + sort + pagination
        inst = client.get('/api/v1/instruments', params={'sector': 'technology', 'order_by': 'symbol'})
        assert inst.status_code == 200
        assert [r['id'] for r in inst.json()['records']] == ['AAA']
        inst_desc = client.get('/api/v1/instruments', params={'order_by': 'name', 'descending': True, 'limit': 2, 'offset': 1})
        assert inst_desc.status_code == 200
        assert inst_desc.json()['total'] == 3
        assert [r['id'] for r in inst_desc.json()['records']] == ['BBB', 'AAA']
        assert client.get('/api/v1/instruments', params={'order_by': 'invalid'}).status_code == 422

        # Technical scanner filters
        ts_dir = client.get('/api/v1/technical/scanner', params={'direction': 'BULLISH', 'volume_confirmation': 'CONFIRMED', 'min_rvol': 2.0, 'opportunity': True})
        assert ts_dir.status_code == 200
        assert ts_dir.json()['total'] == 1
        assert ts_dir.json()['records'][0]['instrument_id'] == 'AAA'

        # Technical history filters & timestamp sorting
        th = client.get('/api/v1/technical/history', params={'order_by': 'timestamp', 'descending': True})
        assert th.status_code == 200
        assert [r['action'] for r in th.json()['records']] == ['RETRACT', 'EMIT']
        th_filtered = client.get('/api/v1/technical/history', params={'action': 'RETRACT', 'object_type': 'OPPORTUNITY', 'search': 'CCC'})
        assert th_filtered.status_code == 200
        assert th_filtered.json()['total'] == 1

        # Fundamental scanner filters + sorting + pagination
        fs_pass = client.get('/api/v1/fundamental/scanner', params={'verdict': 'PASS', 'sector': 'technology'})
        assert fs_pass.status_code == 200
        assert fs_pass.json()['total'] == 1
        assert fs_pass.json()['records'][0]['instrument_id'] == 'AAA'
        metric_result = client.get('/api/v1/fundamental/scanner', params={'metric': 'roe', 'metric_min': 15, 'metric_state': 'VALID'})
        assert metric_result.status_code == 200
        assert metric_result.json()['total'] >= 1
        assert all(float(row['metrics']['roe']['value']) >= 15 for row in metric_result.json()['records'])
        assert client.get('/api/v1/fundamental/scanner', params={'metric_min': 15}).status_code == 422
        assert client.get('/api/v1/fundamental/scanner', params={'metric': 'roe', 'metric_min': 20, 'metric_max': 10}).status_code == 422
        fs_sorted = client.get('/api/v1/fundamental/scanner', params={'order_by': 'score', 'descending': True, 'limit': 2, 'offset': 0})
        assert fs_sorted.status_code == 200
        assert fs_sorted.json()['total'] == 3
        assert fs_sorted.json()['records'][0]['instrument_id'] == 'AAA'

        # Fundamental detail with as_of replay + fundamental_history
        assert client.get('/api/v1/fundamental/instruments/AAA', params={'as_of': '2024-12-01T00:00:00Z'}).status_code == 404
        fd = client.get('/api/v1/fundamental/instruments/AAA', params={'as_of': '2025-02-15T00:00:00Z'})
        assert fd.status_code == 200
        fd_json = fd.json()
        assert fd_json['evaluation_mode'] == 'SYNTHETIC_REPLAY'
        assert len(fd_json['fundamental_history']) == 2
        fd_later = client.get('/api/v1/fundamental/instruments/AAA')
        assert len(fd_later.json()['fundamental_history']) == 2

        # Opportunities filters + watchlist + sorting
        opps_wl = client.get('/api/v1/opportunities', params={'watchlist': 'Focus', 'result': 'MATCH', 'lifecycle': 'ACTIVE'})
        assert opps_wl.status_code == 200
        assert opps_wl.json()['total'] == 1
        assert opps_wl.json()['records'][0]['instrument_id'] == 'AAA'
        filtered = client.get('/api/v1/opportunities', params={
            'search': 'Alpha Tech', 'sector': 'TECHNOLOGY', 'fundamental_verdict': 'PASS',
            'volume_confirmation': 'CONFIRMED', 'min_rvol': 2.0,
            'direction': 'BULLISH', 'trend': 'BULLISH', 'freshness': 'FRESH',
        })
        assert filtered.status_code == 200
        assert filtered.json()['total'] == 1
        record = filtered.json()['records'][0]
        assert record['instrument']['symbol'] == 'ALPHA'
        assert record['instrument']['name'] == 'Alpha Tech'
        assert record['timeframe_states']['5m']['freshness'] == 'FRESH'
        assert client.get('/api/v1/opportunities', params={'sector': 'bank'}).json()['total'] == 0
        assert client.get('/api/v1/opportunities', params={'min_rvol': 2.5}).json()['total'] == 0
        assert client.get('/api/v1/opportunities', params={'direction': 'BEARISH', 'watchlist': 'Focus'}).json()['total'] == 0
        assert client.get('/api/v1/opportunities', params={'min_rvol': -1}).status_code == 422
        assert client.get('/api/v1/opportunities', params={'instrument': 'AAA'}).json()['total'] == 1
        assert client.get('/api/v1/opportunities', params={'instrument': 'AA'}).json()['total'] == 0
        ordered = client.get('/api/v1/opportunities', params={'order_by': 'rvol', 'descending': True}).json()
        pages = [client.get('/api/v1/opportunities', params={'order_by': 'rvol', 'descending': True, 'limit': 1, 'offset': n}).json()['records'][0]['id'] for n in range(ordered['total'])]
        assert pages == [row['id'] for row in ordered['records']]
        added = client.post('/api/v1/watchlists/Focus/instruments', json={'instrument_id': 'CCC'})
        assert added.status_code == 200 and added.json()['instruments'] == ['AAA', 'CCC']
        assert client.post('/api/v1/watchlists/Focus/instruments', json={'instrument_id': 'CCC'}).json()['instruments'] == ['AAA', 'CCC']
        assert client.post('/api/v1/watchlists/Unknown/instruments', json={'instrument_id': 'CCC'}).status_code == 404
        opp_id = opps_wl.json()['records'][0]['id']

        # Before sync, opportunity detail 404s
        assert client.get(f'/api/v1/opportunities/{opp_id}').status_code == 404

        # Sync opportunities -> persisted opportunity_state + opportunity_history + alerts
        sync_resp = client.post('/api/v1/opportunities/sync', params={'mode': 'combined'})
        assert sync_resp.status_code == 200
        assert sync_resp.json()['emitted'] >= 1

        detail = client.get(f'/api/v1/opportunities/{opp_id}')
        assert detail.status_code == 200
        assert detail.json()['opportunity_state']['result'] == 'MATCH'
        assert len(detail.json()['opportunity_history']) >= 1

        # Alerts filtering + acknowledge
        wl_alerts = client.get('/api/v1/alerts', params={'alert_type': 'WATCHLIST_OPPORTUNITY', 'instrument': 'AAA', 'search': 'Focus'})
        assert wl_alerts.status_code == 200
        assert wl_alerts.json()['total'] == 1
        wl_alert_id = wl_alerts.json()['records'][0]['id']
        assert client.post(f'/api/v1/alerts/{wl_alert_id}/acknowledge').status_code == 200
        assert client.get('/api/v1/alerts', params={'acknowledged': True, 'alert_type': 'WATCHLIST_OPPORTUNITY'}).json()['total'] == 1


def test_opportunity_timeframe_context_excludes_future_projection(tmp_path):
    db_path = tmp_path / 'future_context.sqlite'
    now = _seed_api_fixture(db_path)
    future = (now + timedelta(days=1)).isoformat()
    with Store(db_path) as store:
        with store.transaction():
            store.put_record('technical_state', 'AAA:15m', {
                'instrument_id': 'AAA', 'timeframe': '15m', 'as_of': future,
                'snapshot': {'available_at': future, 'trend': {'5/20': 'BEARISH'}},
                'active_opportunities': {},
            })
    with TestClient(create_app(db_path), base_url='http://localhost') as client:
        result = client.get('/api/v1/opportunities', params={'as_of': now.isoformat()})
    assert result.status_code == 200
    record = next(r for r in result.json()['records'] if r['instrument_id'] == 'AAA')
    assert '5m' in record['timeframe_states']
    assert '15m' not in record['timeframe_states']


def test_disabled_timeframe_cannot_produce_fresh_opportunities(tmp_path):
    db_path = tmp_path / 'disabled_context.sqlite'
    _seed_api_fixture(db_path)
    with Store(db_path) as store:
        saved = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()[0]
        config = AppConfig.model_validate_json(saved).model_copy(update={'timeframes': ('1d',)})
        with store.transaction():
            store.db.execute("UPDATE records SET payload=? WHERE kind='settings' AND id='current'", (config.model_dump_json(),))
    with TestClient(create_app(db_path), base_url='http://localhost') as client:
        state = client.get('/api/v1/technical/scanner', params={'instrument': 'AAA'}).json()['records'][0]
        assert state['freshness'] == 'STALE'
        assert client.get('/api/v1/opportunities', params={'instrument': 'AAA'}).json()['total'] == 0
