import pytest
from decimal import Decimal
from argus.backtest import evaluate, evaluate_saved_fixture
from test_technical_engine import bar


def test_no_same_bar_execution_and_costs():
    candles=[bar(i,100+i) for i in range(5)]
    signal={'event_id':'a','instrument_id':'A','timeframe':'1d','available_at':candles[0]['end']}
    result=evaluate(candles,[signal,signal],holding_bars=2,cost_bps=10,slippage_bps=5)
    assert result['trade_count']==1 and result['trades'][0]['entry_time']==candles[1]['start']
    assert result['trades'][0]['exit_time']==candles[2]['end']
    assert Decimal(result['trades'][0]['net_return'])<Decimal(result['trades'][0]['gross_return'])


def test_insufficient_future_and_invalid_input():
    candles=[bar(i,100) for i in range(3)]
    signal={'event_id':'a','instrument_id':'A','timeframe':'1d','available_at':candles[-1]['end']}
    assert evaluate(candles,[signal])['trade_count']==0
    with pytest.raises(ValueError): evaluate(candles+candles[-1:],[signal])
    with pytest.raises(ValueError): evaluate(candles,[signal],cost_bps=-1)


def test_saved_fixture_rejects_gap_and_allows_contiguous_history(tmp_path):
    from datetime import date
    from argus.storage import Store
    from argus.providers import FixtureProvider
    from argus.temporal import fixture_calendar, expected_intervals
    sessions=fixture_calendar(date(2024,1,1),date(2024,1,10))
    intervals=expected_intervals(sessions,'1d','A')[:4]
    rows=FixtureProvider().session_candles('A','1d',intervals)
    path=tmp_path/'saved.sqlite'
    with Store(path) as db:
        with db.transaction():
            db.put_instrument({'id':'A'})
            for row in rows: db.put_candle(row)
            db.put_record('technical_history','e',{'instrument_id':'A','timeframe':'1d','action':'EMIT',
                'object_type':'EVENT','cause':{'available_at':rows[0]['end']},
                'value':{'event_id':'x','instrument_id':'A','timeframe':'1d','pair':'5/20','direction':'BULLISH'}})
    assert evaluate_saved_fixture(path,'A','1d',holding_bars=2)['trade_count']==1
    with Store(path) as db:
        with db.transaction(): db.db.execute('DELETE FROM candles WHERE start=?',(rows[2]['start'],))
    with pytest.raises(ValueError,match='missing'): evaluate_saved_fixture(path,'A','1d')


def test_multiple_winners_losers_profit_factor_drawdown_and_signal_lifecycle():
    candles=[bar(i) for i in range(9)]
    for index, close in [(1,110),(3,90),(5,120),(7,80)]:
        candles[index]=bar(index,close,open=100,high=max(100,close),low=min(100,close))
    signals=[{'event_id':f'e{index}','instrument_id':'A','timeframe':'1d','available_at':candles[index]['end']}
             for index in (0,2,4,6,8)]
    result=evaluate(candles,signals+[signals[0]],holding_bars=1,cost_bps=0,slippage_bps=0)
    assert result['signal_count']==5 and result['trade_count']==4
    assert [Decimal(x['net_return']) for x in result['trades']]==[Decimal('.1'),Decimal('-.1'),Decimal('.2'),Decimal('-.2')]
    assert Decimal(result['win_rate'])==Decimal('.5')
    assert Decimal(result['profit_factor'])==1 and result['profit_factor_status']=='DEFINED'
    assert Decimal(result['net_compounded_return'])==Decimal('-.0496')
    assert Decimal(result['max_drawdown'])==Decimal('-.2')
    assert result['skipped_signals']==[{'signal_id':'e8','reason':'insufficient_future_bars'}]


def test_profit_factor_is_explicitly_undefined_and_costs_apply_on_both_sides():
    candles=[bar(0),bar(1,110,open=100,high=110,low=100)]
    signal={'event_id':'a','instrument_id':'A','timeframe':'1d','available_at':candles[0]['end']}
    result=evaluate(candles,[signal],holding_bars=1,cost_bps=10,slippage_bps=5)
    expected=Decimal(110)*Decimal('.9985')/(Decimal(100)*Decimal('1.0015'))-1
    assert Decimal(result['trades'][0]['net_return'])==expected
    assert result['profit_factor'] is None and result['profit_factor_status']=='UNDEFINED_NO_LOSSES'
    empty=evaluate(candles,[],holding_bars=1)
    assert empty['profit_factor'] is None and empty['profit_factor_status']=='UNDEFINED_NO_TRADES'
    with pytest.raises(ValueError): evaluate(candles,[],holding_bars=True)
