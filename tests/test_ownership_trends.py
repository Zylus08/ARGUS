from datetime import datetime, timezone

from argus.fundamental import compute_metrics
from argus.fundamental_service import ingest_financial_observations
from argus.financial_fixtures import synthetic_observations
from argus.storage import Store


def observation(period, value, *, available, field='promoter_holding', revision='original', **extra):
    return {'instrument_id': 'A', 'field': field, 'period_end': period, 'frequency': 'quarterly',
            'basis': 'consolidated', 'currency': 'INR', 'unit': 'percent', 'state': 'VALID',
            'value': value, 'available_at': available, 'revision': revision, 'source': 'synthetic fixture',
            'semantics_verified': True, 'category_definition': 'promoter group',
            'denominator_type': 'total_outstanding_shares', **extra}


def test_ownership_trends_preserve_observed_periods_and_point_in_time_revisions():
    rows = [
        observation('2018-03-31', 51, available='2018-05-01T00:00:00Z'),
        observation('2019-03-31', 50, available='2019-05-01T00:00:00Z'),
        observation('2021-06-30', 48, available='2021-08-01T00:00:00Z'),
        observation('2023-03-31', 46, available='2023-05-01T00:00:00Z'),
        observation('2023-03-31', 47, available='2024-05-01T00:00:00Z', revision='restated'),
        observation('2024-03-31', 45, available='2025-01-01T00:00:00Z'),
    ]
    first = compute_metrics(rows, as_of=datetime(2024, 1, 1, tzinfo=timezone.utc))['ownership_trends']
    promoter = first['promoter_holding']
    assert [x['period_end'] for x in promoter] == ['2019-03-31', '2021-06-30', '2023-03-31']
    assert [x['value'] for x in promoter] == ['50', '48', '46']
    assert first['institutional_ownership'] == []
    later = compute_metrics(rows, as_of=datetime(2025, 2, 1, tzinfo=timezone.utc))['ownership_trends']['promoter_holding']
    assert [x['period_end'] for x in later] == ['2021-06-30', '2023-03-31', '2024-03-31']
    assert [x['value'] for x in later] == ['48', '47', '45']
    assert later[1]['inputs'][0]['revision'] == 'restated'


def test_ownership_trends_do_not_treat_unverified_or_invalid_percentages_as_values():
    rows = [observation('2023-03-31', 45, available='2023-05-01T00:00:00Z',
                        denominator_type='unknown'),
            observation('2024-03-31', 101, available='2024-05-01T00:00:00Z')]
    # Override the first observation's denominator explicitly, without changing the other period.
    rows[0]['denominator_type'] = 'unknown'
    trend = compute_metrics(rows, as_of=datetime(2025, 1, 1, tzinfo=timezone.utc))['ownership_trends']['promoter_holding']
    assert [(x['state'], x['value']) for x in trend] == [('UNVERIFIED', None), ('INVALID', None)]


def test_historical_ownership_revision_is_recorded_without_changing_latest_metric(tmp_path):
    observations = synthetic_observations('A')
    latest = next(x for x in observations if x['field'] == 'promoter_holding')
    historical = dict(latest, period_end='2023-03-31', value='44',
                      available_at='2023-06-01T00:00:00Z', revision='historical')
    revised = dict(historical, value='45', available_at='2024-10-01T00:00:00Z', revision='corrected')
    with Store(tmp_path / 'ownership.sqlite') as store:
        with store.transaction():
            store.put_instrument({'id': 'A', 'data_mode': 'SYNTHETIC'})
        first = ingest_financial_observations(store, 'A', observations + [historical],
                                              as_of=datetime(2024, 9, 1, tzinfo=timezone.utc), sector='industrial')
        second = ingest_financial_observations(store, 'A', [revised],
                                               as_of=datetime(2025, 1, 1, tzinfo=timezone.utc), sector='industrial')
        assert first['history_action'] == 'EMIT'
        assert second['history_action'] == 'REVISE'
        import json
        snapshot = json.loads(store.db.execute("SELECT payload FROM records WHERE kind='fundamental_snapshot' AND id='A'").fetchone()[0])
        assert snapshot['metrics']['promoter_holding']['value'] == '48'
        assert snapshot['ownership_trends']['promoter_holding'][0]['value'] == '45'
