from datetime import datetime, timezone
import pytest
from pydantic import ValidationError
from argus.config import AppConfig, SectorProfile, StrategyProfile, provisional_default_strategies
from argus.product import opportunities
from argus.settings import save_settings, projection_status
from argus.storage import Store

NOW=datetime(2025,1,1,12,tzinfo=timezone.utc)


def snapshot(tf, stamp, trend='BULLISH'):
    return {'instrument_id':'A','timeframe':tf,'candle_end':stamp,'available_at':stamp,
            'status':'VALID','data_mode':'SYNTHETIC','trend':{'50/200':trend},
            'volume_confirmation':'UNCONFIRMED','events':[]}


def test_profile_alignment_settings_and_future_confirmation(tmp_path):
    path=tmp_path/'strategies.sqlite'
    entry=snapshot('5m','2025-01-01T11:59:30+00:00')
    confirmation=snapshot('1d','2025-01-01T11:59:00+00:00')
    profile=StrategyProfile(name='intraday',entry_timeframe='5m',confirmation_timeframe='1d',
                            require_crossover=False,require_volume=False,expiry_seconds=300,enabled=True)
    with Store(path) as db:
        with db.transaction():
            for tf, snap in [('5m',entry),('1d',confirmation)]:
                db.put_record('technical_state',tf,{'instrument_id':'A','timeframe':tf,'as_of':snap['available_at'],
                                  'snapshot':snap,'active_opportunities':{}})
        save_settings(db,AppConfig(strategies=[profile]))
        assert projection_status(db)['technical_projection_status']=='CURRENT'
    result=opportunities(path,profile='intraday',evaluation_at=NOW)['records'][0]
    assert result['result']=='MATCH' and result['strategy_profile']=='intraday'
    assert any(c['condition']=='confirmation_timeframe' and c['state']=='PASS' for c in result['conditions'])
    with Store(path) as db:
        import json
        confirmation['available_at']='2025-01-01T12:00:30+00:00'
        with db.transaction():
            row={'instrument_id':'A','timeframe':'1d','as_of':confirmation['available_at'],'snapshot':confirmation,'active_opportunities':{}}
            db.db.execute("UPDATE records SET payload=? WHERE kind='technical_state' AND id='1d'",(json.dumps(row),))
    result=opportunities(path,profile='intraday',evaluation_at=NOW)['records'][0]
    assert result['result']=='INSUFFICIENT_DATA'
    with pytest.raises(ValueError,match='profile'):
        opportunities(path,profile='missing',evaluation_at=NOW)


def test_profile_without_expiry_never_claims_current_match(tmp_path):
    path=tmp_path/'expiry.sqlite'
    s=snapshot('5m','2025-01-01T11:59:30+00:00')
    with Store(path) as db:
        with db.transaction():
            db.put_record('technical_state','x',{'instrument_id':'A','timeframe':'5m','as_of':s['available_at'],'snapshot':s,'active_opportunities':{}})
        save_settings(db,AppConfig(strategies=[StrategyProfile(name='swing',entry_timeframe='5m',require_crossover=False,require_volume=False,enabled=True)]))
    item=opportunities(path,profile='swing',evaluation_at=NOW)['records'][0]
    assert item['lifecycle']=='EXPIRY_POLICY_UNSET' and item['result']=='INSUFFICIENT_DATA'


def test_crossover_profile_does_not_require_unconfigured_volume_or_long_trend(tmp_path):
    path=tmp_path/'cross.sqlite'
    s=snapshot('5m','2025-01-01T11:59:30+00:00',trend='BEARISH')
    s['events']=[{'pair':'5/20','direction':'BULLISH','event_id':'cross'}]
    with Store(path) as db:
        with db.transaction():
            db.put_record('technical_state','x',{'instrument_id':'A','timeframe':'5m','as_of':s['available_at'],'snapshot':s,'active_opportunities':{}})
        save_settings(db,AppConfig(strategies=[StrategyProfile(name='cross',entry_timeframe='5m',require_volume=False,require_long_trend=False,expiry_seconds=300,enabled=True)]))
    item=opportunities(path,profile='cross',evaluation_at=NOW)['records'][0]
    assert item['result']=='MATCH'


@pytest.mark.parametrize('trend,stamp,expected',[
    ('BEARISH','2025-01-01T11:59:00+00:00','NO_MATCH'),
    ('BULLISH','2025-01-01T11:50:00+00:00','INSUFFICIENT_DATA'),
    ('INSUFFICIENT_HISTORY','2025-01-01T11:59:00+00:00','INSUFFICIENT_DATA'),
])
def test_profile_confirmation_is_explicit_and_fails_closed(tmp_path,trend,stamp,expected):
    path=tmp_path/'confirmation.sqlite'
    entry=snapshot('5m','2025-01-01T11:59:30+00:00')
    confirmation=snapshot('1d',stamp,trend)
    with Store(path) as db:
        with db.transaction():
            for tf,s in [('5m',entry),('1d',confirmation)]:
                db.put_record('technical_state',tf,{'instrument_id':'A','timeframe':tf,'as_of':s['available_at'],'snapshot':s,'active_opportunities':{}})
        save_settings(db,AppConfig(strategies=[StrategyProfile(name='p',entry_timeframe='5m',confirmation_timeframe='1d',require_crossover=False,require_volume=False,expiry_seconds=300,enabled=True)]))
    assert opportunities(path,profile='p',evaluation_at=NOW)['records'][0]['result']==expected


def test_broader_timeframe_crossover_options_and_provisional_defaults():
    p = StrategyProfile(
        name='intraday-custom',
        entry_timeframe='5m',
        confirmation_timeframe='15m',
        broader_timeframe='60m',
        crossover_pair='50/200',
        crossover_direction='BEARISH',
    )
    cfg = AppConfig(strategies=[p], sector_profiles=[SectorProfile(sector='bank', enabled=False, supported_metrics=('roe',))])
    assert len(cfg.fingerprint()) == 64

    with pytest.raises(ValidationError):
        StrategyProfile(name='bad1', entry_timeframe='5m', confirmation_timeframe='15m', broader_timeframe='5m')
    with pytest.raises(ValidationError):
        StrategyProfile(name='bad2', entry_timeframe='5m', confirmation_timeframe='15m', broader_timeframe='15m')
    with pytest.raises(ValidationError):
        StrategyProfile(name='bad3', mode='fundamental', entry_timeframe='1d', broader_timeframe='60m')
    with pytest.raises(ValidationError):
        AppConfig(timeframes=('5m', '15m'), strategies=[p])
    with pytest.raises(ValidationError):
        AppConfig(sector_profiles=[SectorProfile(sector='bank'), SectorProfile(sector='Bank')])

    defaults = provisional_default_strategies()
    assert [d.name for d in defaults] == ['intraday', 'swing', 'positional']
    assert all(d.enabled is False for d in defaults)
    assert defaults[0].entry_timeframe == '5m' and defaults[0].confirmation_timeframe == '15m' and defaults[0].broader_timeframe == '60m'
    assert defaults[1].entry_timeframe == '60m' and defaults[1].confirmation_timeframe == '1d'
    assert defaults[2].entry_timeframe == '1d' and defaults[2].fundamental_required is True
    assert AppConfig(strategies=defaults).strategies == defaults
