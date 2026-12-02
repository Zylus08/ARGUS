import pytest
from argus.fusion import evaluate


def snapshot():
    return {'available_at':'2024-01-01T10:00:00+00:00','data_mode':'SYNTHETIC','status':'VALID',
            'trend':{'50/200':'BULLISH'},'volume_confirmation':'CONFIRMED',
            'events':[{'pair':'5/20','direction':'BULLISH','event_id':'one'}]}


def test_independent_and_combined_modes():
    t=snapshot(); f={'as_of':'2024-01-01T09:00:00+00:00','verdict':'PASS'}
    assert evaluate(t,f,decision_at='2024-01-01T11:00:00Z')['result']=='MATCH'
    assert evaluate(t,None,decision_at='2024-01-01T11:00:00Z',mode='technical')['result']=='MATCH'
    assert evaluate(t,None,decision_at='2024-01-01T11:00:00Z')['result']=='INSUFFICIENT_DATA'
    assert evaluate(t,dict(f,verdict='FAIL'),decision_at='2024-01-01T11:00:00Z')['result']=='NO_MATCH'


def test_never_use_future_financial_or_technical_data():
    t=snapshot()
    with pytest.raises(ValueError): evaluate(t,{'as_of':'2025-01-01T00:00:00Z','verdict':'PASS'},decision_at='2024-01-01T11:00:00Z')
    with pytest.raises(ValueError): evaluate(t,None,decision_at='2024-01-01T09:00:00Z',mode='technical')


def test_configurable_crossover_pairs_and_bearish_direction():
    bearish_tech = {
        'available_at': '2024-01-01T10:00:00+00:00',
        'data_mode': 'SYNTHETIC',
        'status': 'VALID',
        'trend': {'50/200': 'BEARISH'},
        'volume_confirmation': 'CONFIRMED',
        'events': [{'pair': '50/200', 'direction': 'BEARISH', 'event_id': 'death-cross'}],
    }
    res_match = evaluate(
        bearish_tech,
        None,
        decision_at='2024-01-01T11:00:00Z',
        mode='technical',
        crossover_pair='50/200',
        crossover_direction='BEARISH',
    )
    assert res_match['result'] == 'MATCH'
    assert any(c['condition'] == 'bearish_crossover' and c['state'] == 'PASS' for c in res_match['conditions'])
    assert any(c['condition'] == 'long_trend' and c['state'] == 'PASS' for c in res_match['conditions'])

    res_either = evaluate(
        bearish_tech,
        None,
        decision_at='2024-01-01T11:00:00Z',
        mode='technical',
        crossover_pair='either',
        crossover_direction='BEARISH',
    )
    assert res_either['result'] == 'MATCH'
    assert res_either['id'] != res_match['id']

    # Bearish crossover fails long_trend if 50/200 trend is BULLISH.
    mismatched_trend = {**bearish_tech, 'trend': {'50/200': 'BULLISH'}}
    res_fail = evaluate(
        mismatched_trend,
        None,
        decision_at='2024-01-01T11:00:00Z',
        mode='technical',
        crossover_pair='50/200',
        crossover_direction='BEARISH',
    )
    assert res_fail['result'] == 'NO_MATCH'

    with pytest.raises(ValueError):
        evaluate(bearish_tech, None, decision_at='2024-01-01T11:00:00Z', mode='technical', crossover_pair='10/20')
    with pytest.raises(ValueError):
        evaluate(bearish_tech, None, decision_at='2024-01-01T11:00:00Z', mode='technical', crossover_direction='SIDEWAYS')
