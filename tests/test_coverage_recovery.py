from datetime import datetime, timezone
import pytest
from argus.coverage import audit, audit_store_coverage
from argus.storage import Store


def observation(field, value, year=2024, **extra):
    return {'instrument_id':'x','field':field,'value':value,'state':'VALID','frequency':'annual',
            'basis':'consolidated','period_end':f'{year}-03-31','unit':'INR crore','currency':'INR',
            'available_at':None,'revision':0,'endpoint':'fixture','semantics_verified':True, **extra}


def row(metric, observations, sector='industrial'):
    result=audit([{'id':'x','sector':sector,'mode':'SYNTHETIC'}], observations)
    return next(r for r in result['rows'] if r['metric']==metric)


def test_margin_valid_negative_earnings_and_invalid_denominator():
    assert row('net_margin',[observation('net_profit',-2), observation('revenue',10)])['computability']=='COMPUTABLE'
    assert row('net_margin',[observation('net_profit',2), observation('revenue',0)])['computability']=='INVALID_INPUTS'


def test_five_observations_not_six_and_nonpositive_cagr():
    five=[observation('revenue',100,y) for y in range(2020,2025)]
    assert row('revenue_cagr',five)['computability']=='INSUFFICIENT_HISTORY'
    six=[observation('revenue',100,y) for y in range(2019,2025)]
    assert row('revenue_cagr',six)['computability']=='COMPUTABLE'
    six[0]['value']=-1
    assert row('revenue_cagr',six)['computability']=='INVALID_INPUTS'


def test_basis_revision_and_pit():
    mixed=[observation('net_profit',2),observation('revenue',10,basis='standalone')]
    assert row('net_margin',mixed)['computability']=='INCOMPATIBLE_BASIS'
    revised=[observation('revenue',10),observation('revenue',11,revision=1)]
    assert row('revenue_cagr',revised)['point_in_time_eligible'] is False
    values=[observation('net_profit',2),observation('revenue',10),observation('revenue',11,revision=1)]
    assert row('net_margin',values)['computability']=='UNVERIFIED_SEMANTICS'


def test_sector_and_unknown_semantics():
    obs=[observation('net_profit',2),observation('revenue',10)]
    assert row('net_margin',obs,sector='bank')['computability']=='UNSUPPORTED'
    obs[0]['semantics_verified']=False
    assert row('net_margin',obs)['computability']=='UNVERIFIED_SEMANTICS'
    assert row('roe',[observation('net_profit',2),observation('equity',10)])['computability']=='UNVERIFIED_SEMANTICS'


def test_missing_and_invalid_inputs():
    assert row('free_cash_flow',[observation('operating_cash_flow',10)])['computability']=='MISSING_INPUTS'
    assert row('pe',[observation('pe',-4)])['computability']=='INVALID_INPUTS'
    assert row('promoter_holding',[observation('promoter_holding',101)])['computability']=='INVALID_INPUTS'
    assert row('revenue_cagr',[observation('revenue',3,period_end='not-a-date')])['computability']=='INVALID_INPUTS'


def test_audit_store_coverage_empty_and_populated(tmp_path):
    empty_db = tmp_path / 'empty.sqlite'
    with Store(empty_db) as store:
        empty_report = audit_store_coverage(store)
        assert empty_report['status'] == 'EMPTY'
        assert empty_report['universe']['instrument_count'] == 0

    db_path = tmp_path / 'cov.sqlite'
    with Store(db_path) as store:
        with store.transaction():
            store.put_instrument({'id': 'A', 'sector': 'industrial', 'data_mode': 'SYNTHETIC'})
            store.put_instrument({'id': 'B', 'sector': 'bank', 'data_mode': 'SYNTHETIC'})
            store.put_mapping({'id': 'm1', 'instrument_id': 'A', 'provider_key': 'NSE_EQ|A', 'data_mode': 'SYNTHETIC'})
            store.put_candle({
                'instrument_id': 'A', 'timeframe': '1d', 'session_id': 's1',
                'start': '2024-01-01T03:45:00Z', 'end': '2024-01-01T10:00:00Z',
                'available_at': '2024-01-01T10:00:00Z', 'open': 10, 'high': 12,
                'low': 9, 'close': 11, 'volume': 100, 'volume_state': 'VALID',
                'adjustment_basis': 'unadjusted', 'finalized': True, 'revision': 1,
                'source': 'fixture', 'data_mode': 'SYNTHETIC',
            })
            store.put_record('technical_state', 'A-1d', {
                'instrument_id': 'A', 'timeframe': '1d', 'as_of': '2024-01-01T10:00:00Z',
                'snapshot': {'status': 'VALID'},
            })
            store.put_record('fundamental_snapshot', 'A', {
                'instrument_id': 'A', 'sector': 'industrial', 'as_of': '2024-06-01T00:00:00Z',
                'data_mode': 'SYNTHETIC', 'screen': {'verdict': 'PASS'},
                'metrics': {'roe': {'state': 'VALID'}},
            })
            store.put_record('fundamental_snapshot', 'B', {
                'instrument_id': 'B', 'sector': 'bank', 'as_of': '2025-06-01T00:00:00Z',
                'data_mode': 'SYNTHETIC', 'screen': {'verdict': 'UNSUPPORTED'},
                'metrics': {'roe': {'state': 'UNSUPPORTED'}},
            })
            store.put_record('financial_observations', 'A', {
                'instrument_id': 'A',
                'observations': [{'field': 'revenue', 'available_at': None}],
            })
            store.put_record('feed_gap', '["B","1d"]', {'instrument_id': 'B', 'timeframe': '1d'})

        report = audit_store_coverage(store)
        assert report['status'] == 'SYNTHETIC_AUDITED'
        assert report['universe']['instrument_count'] == 2
        assert report['universe']['mapped_instruments'] == 1
        assert report['missing_counts']['unmapped_instruments'] == 1
        assert report['missing_counts']['missing_candles_instruments'] == 1
        assert report['missing_counts']['missing_financial_observations_instruments'] == 1
        assert report['missing_counts']['missing_availability_observations'] == 1
        assert report['missing_counts']['feed_gaps'] == 1
        assert report['technical']['valid_technical_states'] == 1
        assert report['fundamental']['verdict_counts'] == {'PASS': 1, 'UNSUPPORTED': 1}
        assert 'bank' in report['sectors'] and 'industrial' in report['sectors']

        pit_report = audit_store_coverage(store, as_of=datetime(2025, 1, 1, tzinfo=timezone.utc))
        assert pit_report['fundamental']['instruments_with_snapshots'] == 1
        assert pit_report['fundamental']['verdict_counts'] == {'PASS': 1}

        with pytest.raises(ValueError):
            audit_store_coverage(store, as_of=datetime(2025, 1, 1))
