from argus.product import fundamentals, opportunities
from argus.storage import Store
from argus.config import AppConfig
from argus.financial_fixtures import synthetic_universe, SYNTHETIC_AS_OF
from argus.fundamental import compute_metrics, strict_screen
from datetime import datetime, timezone


def test_opportunity_numeric_sort_and_stable_page_ties(tmp_path, monkeypatch):
    rows = [
        {'id': 'z', 'instrument_id': 'A', 'timeframe': '5m', 'technical': {'rvol': '2'}},
        {'id': 'b', 'instrument_id': 'A', 'timeframe': '5m', 'technical': {'rvol': '10'}},
        {'id': 'a', 'instrument_id': 'A', 'timeframe': '5m', 'technical': {'rvol': '10'}},
        {'id': 'missing', 'instrument_id': 'B', 'timeframe': '1d', 'technical': {}},
    ]
    monkeypatch.setattr('argus.product.evaluate_opportunities', lambda *args, **kwargs: (
        [dict(row) for row in rows], {'config': AppConfig(), 'projection': {'technical_projection_status': 'CURRENT'}}))
    path = tmp_path / 'sort.sqlite'
    ids = [r['id'] for r in opportunities(path, order_by='rvol', descending=True)['records']]
    assert ids == ['a', 'b', 'z', 'missing']
    assert [opportunities(path, order_by='rvol', descending=True, limit=1, offset=n)['records'][0]['id'] for n in range(4)] == ids


def test_product_reads_real_persisted_records_and_never_uses_future(tmp_path):
    path=tmp_path/'product.sqlite'
    technical={'available_at':'2024-01-01T10:00:00Z','status':'VALID','data_mode':'SYNTHETIC',
               'trend':{'50/200':'BULLISH'},'volume_confirmation':'CONFIRMED',
               'events':[{'pair':'5/20','direction':'BULLISH','event_id':'one'}]}
    with Store(path) as db:
        with db.transaction():
            db.put_record('technical_state','A',{'instrument_id':'A','timeframe':'1d','as_of':'2024-01-01T10:01:00Z',
                'snapshot':technical,'active_opportunities':{'x':{'signal':technical,'lifecycle_status':'ACTIVE'}}})
            db.put_record('fundamental_snapshot','A',{'instrument_id':'A','as_of':'2025-01-01T00:00:00Z','screen':{'verdict':'PASS'}})
    assert fundamentals(path)['total']==1
    when=datetime(2024,1,1,10,1,tzinfo=timezone.utc)
    assert opportunities(path,mode='technical',evaluation_at=when)['records'][0]['result']=='MATCH'
    assert opportunities(path,mode='technical')['records'][0]['result']=='INSUFFICIENT_DATA'
    result=opportunities(path,mode='combined',evaluation_at=when)['records'][0]
    assert result['result']=='INSUFFICIENT_DATA'
    assert result['fundamental'] is None


def test_fundamental_screen_uses_saved_configuration(tmp_path):
    path=tmp_path/'config.sqlite'
    case=synthetic_universe(1)[0]
    snapshot=compute_metrics(case['observations'],as_of=SYNTHETIC_AS_OF,sector=case['sector'])
    with Store(path) as db:
        with db.transaction():
            db.put_record('fundamental_snapshot',case['id'],{**snapshot,'instrument_id':case['id'],'screen':strict_screen(snapshot)})
            config=AppConfig()
            config.screening.roce_percent_gt=20
            db.put_record('settings','current',config.model_dump(mode='json'))
    result=fundamentals(path)['records'][0]
    criterion=next(c for c in result['screen']['criteria'] if c['metric']=='roce')
    assert criterion['threshold']=='20.0' and result['configuration_fingerprint']==config.fingerprint()
    assert result['ranking']['state']=='UNAVAILABLE'


def test_fundamental_only_identity_and_decision_time_are_instrument_specific(tmp_path):
    path=tmp_path/'identities.sqlite'
    with Store(path) as db:
        with db.transaction():
            for name in ('A','B'):
                db.put_record('fundamental_snapshot',name,{'instrument_id':name,
                    'as_of':'2024-01-01T00:00:00Z','screen':{'verdict':'PASS'}})
    when=datetime(2024,2,1,tzinfo=timezone.utc)
    records=opportunities(path,mode='fundamental',evaluation_at=when)['records']
    assert len({row['id'] for row in records})==2
    assert all(row['decision_at']==when.isoformat() for row in records)
    later=opportunities(path,mode='fundamental',evaluation_at=datetime(2024,2,2,tzinfo=timezone.utc))['records']
    assert [row['id'] for row in later]==[row['id'] for row in records]


def test_screening_config_policies_priority_sector_profiles_and_sorting(tmp_path):
    from decimal import Decimal
    from argus.config import FundamentalPolicies, RankingConfig, ScreeningConfig, SectorProfile
    from argus.financial_fixtures import SYNTHETIC_SCREENING_POLICIES, synthetic_observations

    path=tmp_path/'screening_sort.sqlite'
    obs_a=synthetic_observations('IND-A','complete')
    obs_b=synthetic_observations('IND-B','negative_earnings')
    obs_bank=synthetic_observations('BNK-1','bank')
    snap_a=compute_metrics(obs_a,as_of=SYNTHETIC_AS_OF,sector='industrial')
    snap_b=compute_metrics(obs_b,as_of=SYNTHETIC_AS_OF,sector='industrial')
    snap_bank=compute_metrics(obs_bank,as_of=SYNTHETIC_AS_OF,sector='bank')

    # ScreeningConfig sets pe_max=5 (would fail pe=10), while explicit fundamental_policies sets reasonable_pe=20 (takes priority)
    policies=dict(SYNTHETIC_SCREENING_POLICIES)
    config=AppConfig(
        screening=ScreeningConfig(pe_max=5,peg_max=2,promoter_min_percent=10,institutional_min_percent=10),
        fundamental_policies=FundamentalPolicies(**policies),
        ranking=RankingConfig(minimum_coverage=Decimal('0.8')),
        sector_profiles=[SectorProfile(sector='bank',enabled=False,supported_metrics=('roe',))],
    )
    with Store(path) as db:
        with db.transaction():
            db.put_record('fundamental_snapshot','IND-A',{**snap_a,'instrument_id':'IND-A','symbol':'INDA'})
            db.put_record('fundamental_snapshot','IND-B',{**snap_b,'instrument_id':'IND-B','symbol':'INDB'})
            db.put_record('fundamental_snapshot','BNK-1',{**snap_bank,'instrument_id':'BNK-1','symbol':'BNK1'})
            db.put_record('settings','current',config.model_dump(mode='json'))

    eval_time=datetime(2025,1,1,0,0,tzinfo=timezone.utc)
    passed=fundamentals(path,verdict='PASS',evaluation_at=eval_time)
    assert [r['instrument_id'] for r in passed['records']]==['IND-A']

    bank_only=fundamentals(path,sector='bank',evaluation_at=eval_time)
    assert bank_only['total']==1
    assert bank_only['records'][0]['screen']['verdict']=='UNSUPPORTED'

    sorted_by_score=fundamentals(path,order_by='score',descending=True,limit=2,offset=0,evaluation_at=eval_time)
    assert sorted_by_score['total']==3
    assert sorted_by_score['records'][0]['instrument_id']=='IND-A'
    assert sorted_by_score['records'][1]['instrument_id']=='IND-B'

    # Now drop explicit reasonable_pe from fundamental_policies so ScreeningConfig.pe_max=5 takes effect -> IND-A fails pe
    policies_no_pe={k:v for k,v in policies.items() if k!='reasonable_pe'}
    config2=AppConfig(
        screening=ScreeningConfig(pe_max=5,peg_max=2,promoter_min_percent=10,institutional_min_percent=10),
        fundamental_policies=FundamentalPolicies(**policies_no_pe),
        ranking=RankingConfig(minimum_coverage=Decimal('0.8')),
    )
    with Store(path) as db:
        with db.transaction():
            db.db.execute("UPDATE records SET payload=? WHERE kind='settings' AND id='current'",(config2.model_dump_json(),))
    assert fundamentals(path,verdict='PASS',evaluation_at=eval_time)['total']==0
