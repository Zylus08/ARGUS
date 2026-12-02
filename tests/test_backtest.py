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
