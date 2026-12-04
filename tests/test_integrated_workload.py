"""Offline tests for the integrated adversarial workload and restart equivalence."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json

import pytest

pytest.importorskip('google.protobuf')

from argus.live import SuppliedProtobufDecoder, UpstoxV3Stream
from argus.live_health import verified_live_health
from argus.live_service import LiveMarketService
from argus.schema import MarketDataFeed_pb2 as schema
from argus.storage import Store
from argus.temporal import fixture_calendar
from scripts.integrated_adversarial import (
    _FakeProvider,
    _ScriptedSocket,
    _make_protobuf_frame,
    collect_db_digest,
    run_workload,
    run_with_process_interruption,
    seed_synthetic_fixture,
)


EXPECTED_SCENARIOS = [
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
    '28_financial_period_gap',
    '29_quarterly_debt_unavailable',
    '30_point_in_time_financial_restatement',
    '31_sector_pe_revision',
    '32_liquidity_revision',
    '33_pledged_percentage_revision',
    '34_beta_revision',
    '35_configured_financial_eligibility',
    '36_multi_scope_opportunity_synchronization',
    '37_cross_scope_savepoint_rollback',
    '38_persisted_financial_sync_failure',
    '39_authorized_financial_repair_after_restart',
]


def test_acknowledged_alert_is_findable_after_first_unfiltered_page(tmp_path):
    from argus.alerts import acknowledge_alert_record, emit_alert, query_alerts
    stamp=datetime(2025,1,1,tzinfo=timezone.utc)
    with Store(tmp_path/'alert-pagination.sqlite') as db:
        old=emit_alert(db,alert_type='NEW_COMBINED_OPPORTUNITY',source_kind='fixture',
                       source_id='old',timestamp=stamp,message='old')
        acknowledge_alert_record(db,old['id'])
        for i in range(501):
            emit_alert(db,alert_type='NEW_COMBINED_OPPORTUNITY',source_kind='fixture',
                       source_id=str(i),timestamp=stamp+timedelta(seconds=i+1),message='new')
        assert not any(row['id']==old['id'] for row in query_alerts(db,limit=500)['records'])
        assert [row['id'] for row in query_alerts(db,acknowledged=True,limit=500)['records']]==[old['id']]


def test_workload_releases_database_handle_after_failure(tmp_path,monkeypatch):
    import scripts.integrated_adversarial as workload
    target=tmp_path/'failed.sqlite'
    def fail(*args,**kwargs): raise RuntimeError('synthetic failure')
    monkeypatch.setattr(workload,'ingest_financial_observations',fail)
    with pytest.raises(RuntimeError,match='synthetic failure'):
        workload.run_workload(None,target,instrument_count=1)
    # Windows rejects deletion while a live SQLite handle is still open.
    target.unlink()
    assert not target.exists()


def test_integrated_scenarios_and_fresh_process_restart_equivalence(tmp_path):
    source = tmp_path / 'fixture.sqlite'
    seed_synthetic_fixture(source, instrument_count=13)
    uninterrupted = run_workload(
        source, tmp_path / 'uninterrupted.sqlite', interrupt=False, instrument_count=13
    )
    interrupted = run_with_process_interruption(
        source, tmp_path / 'interrupted.sqlite', tmp_path / 'checkpoint.json', instrument_count=13
    )

    assert uninterrupted['contexts'] == 52
    assert interrupted['contexts'] == 52
    assert uninterrupted['digest'] == interrupted['digest']

    counts = uninterrupted['digest']['counts']
    for kind in (
        'technical_state',
        'technical_history',
        'financial_observations',
        'fundamental_snapshot',
        'fundamental_history',
        'fundamental_version',
        'opportunity_state',
        'opportunity_history',
        'alert_event',
        'alert_ack',
        'settings',
        'settings_version',
        'settings_history',
        'candles',
        'revised_candles',
    ):
        assert counts[kind] > 0, f'expected persisted rows for {kind}'

    assert sorted(uninterrupted['scenarios'].keys()) == EXPECTED_SCENARIOS
    assert sorted(interrupted['scenarios'].keys()) == EXPECTED_SCENARIOS
    assert uninterrupted['scenarios']['26_process_interruption']['interrupted'] is False
    assert interrupted['scenarios']['26_process_interruption']['interrupted'] is True
    assert interrupted['scenarios']['26_process_interruption']['worker_exit_code'] != 0
    assert interrupted['scenarios']['26_process_interruption']['fresh_resume_process'] is True

    u_without_interrupt = {k: v for k, v in uninterrupted['scenarios'].items() if k != '26_process_interruption'}
    i_without_interrupt = {k: v for k, v in interrupted['scenarios'].items() if k != '26_process_interruption'}
    assert u_without_interrupt == i_without_interrupt

    sc = interrupted['scenarios']
    assert sc['01_duplicate_market_event']['live_protobuf_duplicate_events_pushed'] == 0
    assert sc['03_missing_eligible_interval']['issue_kind'] == 'MISSING_ELIGIBLE_INTERVALS'
    assert sc['04_scheduled_market_closure']['pipeline_rejected'] == 2
    assert sc['05_provisional_observation']['status'] == 'PROVISIONAL'
    assert sc['07_missing_volume']['volume_confirmation'] == 'UNAVAILABLE'
    assert sc['08_negative_volume']['cumulative_bar_volume'] is None
    assert sc['09_incompatible_adjustment_basis']['issue_kind'] == 'INCOMPATIBLE_DATA_BASIS'
    assert sc['11_late_event']['issue_code'] == 'LATE_EVENT'
    assert sc['14_authoritative_gap_recovery']['active_gaps'] == 0
    assert sc['15_stale_connection_health']['authorized_live_opportunity_lifecycle'] == 'STALE'
    assert sc['16_failed_durable_gap_persistence']['resubscription_blocked'] is True
    assert sc['18_volume_correction']['retracted_confirmation'] == 'UNCONFIRMED'
    assert sc['18_volume_correction']['reemitted_confirmation'] == 'CONFIRMED'
    assert sc['19_financial_statement_revision']['previous_verdict'] == 'PASS'
    assert sc['19_financial_statement_revision']['new_verdict'] == 'FAIL'
    assert sc['22_opportunity_retraction']['dedup_repeat_alerts_emitted'] == 0
    assert sc['23_configuration_change']['after_save_status'] == 'RECOMPUTATION_REQUIRED'
    assert sc['23_configuration_change']['after_recompute_status'] == 'CURRENT'
    assert sc['25_persistence_transaction_failure']['rolled_back'] is True
    assert sc['28_financial_period_gap']['missing'] == 'FY2023'
    assert sc['29_quarterly_debt_unavailable']['values'] == ['28', None, '30']
    assert sc['31_sector_pe_revision']['sector_pe']['after'] == '25'
    assert sc['32_liquidity_revision']['quick_ratio']['after'] == '1.35'
    assert sc['33_pledged_percentage_revision']['promoter_pledging_outstanding']['after'] == '2.4'
    assert sc['34_beta_revision']['observations'] == 200
    assert sc['35_configured_financial_eligibility']['after'] == 'NO_MATCH'
    assert len(sc['36_multi_scope_opportunity_synchronization']['matching_scopes']) == 2
    assert sc['37_cross_scope_savepoint_rollback']['discarded_trial_writes'] == {'opportunity_history': 1, 'alert_event': 0}
    assert sc['38_persisted_financial_sync_failure']['accepted_revision_retained'] is True
    assert sc['39_authorized_financial_repair_after_restart']['opportunity_identity_preserved'] is True
    assert counts['financial_sync_required'] == 0


def test_live_service_auth_guard_and_protobuf_issue_isolation(tmp_path):
    db_path = tmp_path / 'live_guard.sqlite'
    seed_synthetic_fixture(db_path, instrument_count=2)
    sessions = fixture_calendar(date(2024, 1, 1), date(2025, 1, 3), holidays=[date(2025, 1, 1)])
    t0 = datetime(2025, 1, 2, 3, 46, 0, tzinfo=timezone.utc)
    provider = _FakeProvider()
    frame_bad = _make_protobuf_frame('NSE_EQ|UNKNOWN', 101.0, t0, current_ts_dt=t0)
    sock = _ScriptedSocket([frame_bad])
    stream = UpstoxV3Stream(
        provider, SuppliedProtobufDecoder(schema), connector=lambda *_: sock, utcnow=lambda: t0, max_attempts=1
    )

    svc = LiveMarketService(db_path, sessions, timeframes=('5m',), utcnow=lambda: t0)
    unauth = svc.start(
        stream, keys=['NSE_EQ|SYN-FIN-0000'], mapping={'NSE_EQ|SYN-FIN-0000': 'SYN-FIN-0000'}, operator_authorized=False
    )
    assert unauth['state'] == 'DISCONNECTED' and unauth['verified_live'] is False
    assert provider.calls == 0

    auth = svc.start(
        stream, keys=['NSE_EQ|SYN-FIN-0000'], mapping={'NSE_EQ|SYN-FIN-0000': 'SYN-FIN-0000'}, operator_authorized=True
    )
    assert auth['state'] == 'CONNECTED' and auth['verified_live'] is True
    step = svc.step(as_of=t0)
    assert any(issue['code'] == 'UNMAPPED_INSTRUMENT' for issue in step['issues'])
    svc.shutdown()
    with Store(db_path) as reader:
        assert not verified_live_health(reader, t0)


def test_collect_db_digest_is_sensitive_to_persisted_changes(tmp_path):
    db_path = tmp_path / 'digest_probe.sqlite'
    seed_synthetic_fixture(db_path, instrument_count=2)
    with Store(db_path) as db:
        before = collect_db_digest(db)
        with db.transaction():
            db.put_record('alert_event', 'probe-alert', {'alert_type': 'STALE_DATA_WARNING', 'message': 'probe'})
        after = collect_db_digest(db)
    assert before['canonical_hash'] != after['canonical_hash']
    assert before['hashes']['alert_event'] != after['hashes']['alert_event']
    assert before['hashes']['technical_state'] == after['hashes']['technical_state']
