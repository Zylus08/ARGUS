from argus.storage import Store
from argus.technical_service import query


def test_stale_instrument_count_is_distinct_and_independent_of_pagination(tmp_path):
    path = tmp_path / 'contexts.sqlite'
    with Store(path) as store:
        with store.transaction():
            for instrument, timeframe in [('A', '5m'), ('A', '1d'), ('B', '1d')]:
                store.put_record('technical_state', f'{instrument}:{timeframe}', {
                    'instrument_id': instrument, 'timeframe': timeframe,
                    'snapshot': {'available_at': '2020-01-01T00:00:00+00:00'},
                })
    result = query(path, freshness='STALE', limit=1)
    assert result['total'] == 3
    assert result['distinct_instruments'] == 2
    assert len(result['records']) == 1
