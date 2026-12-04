from datetime import datetime, timezone
from decimal import Decimal
import json

import pytest

from argus.config import AppConfig, FundamentalPolicies, RankingConfig, ScreeningConfig, SectorProfile
from argus.financial_fixtures import SYNTHETIC_SCREENING_POLICIES, synthetic_observations
from argus.fundamental import compute_metrics, normalize_financial_observations
from argus.fundamental_service import ingest_financial_observations, recompute_all_fundamentals
from argus.storage import Store


AS_OF = datetime(2025, 1, 1, tzinfo=timezone.utc)


def _raw_row(field, period_end, value, *, unit='crore', frequency='annual', basis='consolidated', **extra):
    row = {
        'field': field,
        'period_end': period_end,
        'frequency': frequency,
        'basis': basis,
        'currency': 'INR',
        'unit': unit,
        'value': value,
        'available_at': '2024-06-01T00:00:00Z',
        'revision': 'r1',
        'semantics_verified': True,
    }
    row.update(extra)
    return row


def test_fiscal_period_parsing_and_ambiguous_rejection():
    rows = [
        _raw_row('sales', '2024-03-31', 100),
        _raw_row('net_income', 'Mar 2024', 20),
        _raw_row('ebit', 'FY24', 30),
        _raw_row('total_assets', 'FY2024', 200),
        _raw_row('current_liabilities', 'FY2023-24', 50),
        _raw_row('operating_profit', 'Feb 2024', 25),
        # Ambiguous / invalid periods must be rejected.
        _raw_row('revenue', 'FY24', 99, frequency='quarterly'),
        _raw_row('revenue', 'Q1 2024', 99, frequency='quarterly'),
        _raw_row('revenue', '2024', 99),
        _raw_row('revenue', 'FY2023-25', 99),
        _raw_row('revenue', '2024-13-01', 99),
    ]
    out = normalize_financial_observations(rows, instrument_id='X', source='provider-fixture')
    assert len(out['observations']) == 6
    assert len(out['rejected']) == 5
    periods = {o['field']: o['period_end'] for o in out['observations']}
    assert periods['revenue'] == '2024-03-31'
    assert periods['net_profit'] == '2024-03-31'
    assert periods['ebit'] == '2024-03-31'
    assert periods['total_assets'] == '2024-03-31'
    assert periods['current_liabilities'] == '2024-03-31'
    assert periods['operating_profit'] == '2024-02-29'


def test_monetary_unit_normalization_and_unscaled_preservation():
    rows = [
        _raw_row('sales', '2024-03-31', '10000000', unit='currency'),
        _raw_row('operating_income', '2024-03-31', '25000', unit='thousand'),
        _raw_row('pat', '2024-03-31', '50', unit='million'),
        _raw_row('ebit', '2024-03-31', '100', unit='lakhs'),
        _raw_row('total_assets', '2024-03-31', '300', unit='crore'),
        _raw_row('cmp', '2024-03-31', '125.50', unit='currency_per_share', frequency='current'),
        _raw_row('promoter_holding', '2024-03-31', '54.25', unit='percent', frequency='quarterly'),
        _raw_row('forecast_eps_growth_percent', '2024-03-31', '15', unit='percent', frequency='current'),
    ]
    out = normalize_financial_observations(
        rows,
        instrument_id='X',
        source='provider-fixture',
        retrieved_at='2024-07-01T00:00:00Z',
    )
    assert out['rejected'] == []
    by_field = {o['field']: o for o in out['observations']}
    assert Decimal(by_field['revenue']['value']) == Decimal('1')
    assert by_field['revenue']['unit'] == 'crore'
    assert by_field['revenue']['source_field'] == 'sales'
    assert Decimal(by_field['operating_profit']['value']) == Decimal('2.5')
    assert Decimal(by_field['net_profit']['value']) == Decimal('5')
    assert Decimal(by_field['ebit']['value']) == Decimal('1')
    assert Decimal(by_field['total_assets']['value']) == Decimal('300')
    assert Decimal(by_field['price_per_share']['value']) == Decimal('125.5')
    assert by_field['price_per_share']['unit'] == 'currency_per_share'
    assert Decimal(by_field['promoter_holding']['value']) == Decimal('54.25')
    assert by_field['promoter_holding']['unit'] == 'percent'


def test_missing_available_at_and_unverified_fields_never_invented():
    rows = [
        _raw_row('sales', '2024-03-31', 100, available_at=None),
        _raw_row('pat', '2024-03-31', 20, semantics_verified=False),
        _raw_row('ebit', '2024-03-31', 30, revision=None),
        _raw_row('unknown_vendor_col', '2024-03-31', 10),
        _raw_row('revenue', '2024-03-31', 10, available_at='2024-06-01T00:00:00'),  # naive ts rejected
    ]
    out = normalize_financial_observations(rows, instrument_id='X', source='provider-fixture')
    assert len(out['rejected']) == 2
    by_field = {o['field']: o for o in out['observations']}
    assert by_field['revenue']['available_at'] is None
    assert by_field['revenue']['availability_status'] == 'MISSING'
    assert by_field['revenue']['state'] == 'UNVERIFIED'
    assert any('availability time missing' in w for w in out['warnings'])
    assert by_field['net_profit']['state'] == 'UNVERIFIED'
    assert by_field['ebit']['state'] == 'UNVERIFIED'

    snapshot = compute_metrics(out['observations'], as_of=AS_OF, sector='industrial')
    assert snapshot['metrics']['revenue_yoy']['state'] == 'MISSING'
    assert snapshot['metrics']['net_profit_margin']['state'] == 'UNVERIFIED'


def test_ingest_idempotency_pit_revisions_conflicts_and_opportunity_propagation(tmp_path):
    db_path = tmp_path / 'fundamentals.sqlite'
    obs = synthetic_observations('IND-1', 'complete')
    config = AppConfig(
        fundamental_policies=FundamentalPolicies(
            **{
                **SYNTHETIC_SCREENING_POLICIES,
                'reasonable_pe': None,
                'reasonable_peg': None,
                'promoter_ownership': None,
                'institutional_ownership': None,
            }
        ),
        screening=ScreeningConfig(
            pe_max=20,
            peg_max=1,
            promoter_min_percent=10,
            institutional_min_percent=10,
        ),
        ranking=RankingConfig(minimum_coverage=Decimal('0.8')),
    )

    with Store(db_path) as store:
        with store.transaction():
            store.put_instrument({'id': 'IND-1', 'symbol': 'IND1', 'name': 'Industrial 1', 'sector': 'industrial', 'data_mode': 'SYNTHETIC'})
            store.put_record(
                'opportunity_state',
                'opp-combined-1',
                {
                    'instrument_id': 'IND-1',
                    'mode': 'combined',
                    'result': 'MATCH',
                    'lifecycle': 'ACTIVE',
                    'conditions': [
                        {'condition': 'bullish_crossover', 'state': 'PASS', 'reason': 'ok'},
                        {'condition': 'fundamental', 'state': 'PASS', 'reason': 'Fundamental verdict: PASS.'},
                    ],
                    'fundamental_verdict': 'PASS',
                },
            )
            store.put_record(
                'opportunity_state',
                'opp-tech-1',
                {
                    'instrument_id': 'IND-1',
                    'mode': 'technical',
                    'result': 'MATCH',
                    'lifecycle': 'ACTIVE',
                    'conditions': [{'condition': 'bullish_crossover', 'state': 'PASS', 'reason': 'ok'}],
                },
            )

        first = ingest_financial_observations(
            store,
            'IND-1',
            obs,
            as_of=AS_OF,
            sector='industrial',
            symbol='IND1',
            config=config,
        )
        assert first['verdict'] == 'PASS'
        assert first['history_action'] == 'EMIT'
        assert first['inserted'] == len(obs)

        # Exact duplicate ingestion must be idempotent.
        dup = ingest_financial_observations(
            store,
            'IND-1',
            obs,
            as_of=AS_OF,
            sector='industrial',
            symbol='IND1',
            config=config,
        )
        assert dup['inserted'] == 0
        assert dup['duplicates'] == len(obs)
        assert dup['history_action'] is None

        # Restatement at later timestamp causes net_profit in 2024 to turn negative -> FAIL!
        restatement = [
            {
                'instrument_id': 'IND-1',
                'field': 'net_profit',
                'source_field': 'net_profit',
                'period_end': '2024-03-31',
                'frequency': 'annual',
                'basis': 'consolidated',
                'currency': 'INR',
                'unit': 'crore',
                'state': 'VALID',
                'value': '-50',
                'available_at': '2025-02-01T00:00:00Z',
                'revision': 'restated-2',
                'source': 'synthetic fixture; not market data',
                'data_mode': 'SYNTHETIC',
                'semantics_verified': True,
            }
        ]
        later = datetime(2025, 2, 15, tzinfo=timezone.utc)
        res = ingest_financial_observations(store, 'IND-1', restatement, as_of=later, config=config)
        assert res['previous_verdict'] == 'PASS'
        assert res['verdict'] == 'FAIL'
        assert res['history_action'] == 'RETRACT'
        assert res['retracted_opportunities'] == 1
        assert res['observation_count'] == len(obs) + 1  # full revision history preserved

        # Combined opportunity updated to NO_MATCH / RETRACTED; technical opportunity untouched.
        comb = json.loads(store.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' AND id='opp-combined-1'").fetchone()[0])
        tech = json.loads(store.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' AND id='opp-tech-1'").fetchone()[0])
        assert comb['result'] == 'NO_MATCH'
        assert comb['lifecycle'] == 'RETRACTED'
        assert tech['result'] == 'MATCH' and tech['lifecycle'] == 'ACTIVE'

        opp_hist = [json.loads(r[0]) for r in store.db.execute("SELECT payload FROM records WHERE kind='opportunity_history'")]
        alerts = [json.loads(r[0]) for r in store.db.execute("SELECT payload FROM records WHERE kind='alert_event'")]
        assert any(h['action'] == 'RETRACT' and h['opportunity_id'] == 'opp-combined-1' for h in opp_hist)
        assert any(a['event_type'] == 'RETRACTED_OPPORTUNITY' and a['opportunity_id'] == 'opp-combined-1' for a in alerts)

        # Restored financial eligibility cannot revive an opportunity without a
        # current canonical technical projection for this legacy signal.
        recovery = [
            {
                **restatement[0],
                'value': '40',
                'available_at': '2025-03-01T00:00:00Z',
                'revision': 'restated-3',
            }
        ]
        res2 = ingest_financial_observations(store, 'IND-1', recovery, as_of=datetime(2025, 3, 2, tzinfo=timezone.utc), config=config)
        assert res2['verdict'] == 'PASS'
        assert res2['revised_opportunities'] == 1
        comb2 = json.loads(store.db.execute("SELECT payload FROM records WHERE kind='opportunity_state' AND id='opp-combined-1'").fetchone()[0])
        assert comb2['result'] == 'INSUFFICIENT_DATA'
        assert comb2['lifecycle'] == 'RETRACTED'
        alerts2 = [json.loads(r[0]) for r in store.db.execute("SELECT payload FROM records WHERE kind='alert_event'")]
        assert any(a['event_type'] == 'REVISED' for a in alerts2)

        # Conflicting identical-timestamp payload marks metric UNVERIFIED via compute_metrics.
        conflict = [{**recovery[0], 'value': '999', 'revision': 'conflict-3b'}]
        res3 = ingest_financial_observations(store, 'IND-1', conflict, as_of=datetime(2025, 3, 2, tzinfo=timezone.utc), config=config)
        assert len(res3['conflicts']) == 1
        assert res3['snapshot']['metrics']['net_profit_margin']['state'] == 'UNVERIFIED'

        # Naive as_of rejected.
        with pytest.raises(ValueError):
            ingest_financial_observations(store, 'IND-1', [], as_of=datetime(2025, 3, 2))


def test_recompute_all_fundamentals_applies_updated_settings_and_sector_profiles(tmp_path):
    db_path = tmp_path / 'recompute.sqlite'
    base_config = AppConfig(
        fundamental_policies=FundamentalPolicies(**SYNTHETIC_SCREENING_POLICIES),
        ranking=RankingConfig(minimum_coverage=Decimal('0.8')),
    )
    with Store(db_path) as store:
        ingest_financial_observations(
            store,
            'BANK-1',
            synthetic_observations('BANK-1', 'complete'),
            as_of=AS_OF,
            sector='bank',
            config=base_config,
        )
        snap_before = json.loads(store.db.execute("SELECT payload FROM records WHERE kind='fundamental_snapshot' AND id='BANK-1'").fetchone()[0])
        assert snap_before['screen']['verdict'] == 'UNSUPPORTED'

        updated = AppConfig(
            fundamental_policies=FundamentalPolicies(**SYNTHETIC_SCREENING_POLICIES),
            ranking=RankingConfig(minimum_coverage=Decimal('0.1')),
            sector_profiles=[SectorProfile(sector='bank', enabled=True, supported_metrics=('roe', 'net_profit_margin'))],
        )
        summary = recompute_all_fundamentals(store, as_of=AS_OF, config=updated)
        assert summary['recomputed'] == 1
        assert summary['changed'] == 1
        snap_after = json.loads(store.db.execute("SELECT payload FROM records WHERE kind='fundamental_snapshot' AND id='BANK-1'").fetchone()[0])
        assert snap_after['metrics']['roe']['state'] == 'VALID'
        assert snap_after['metrics']['roce']['state'] == 'UNSUPPORTED'
        assert snap_after['ranking']['state'] == 'VALID'
