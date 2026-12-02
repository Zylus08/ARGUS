from datetime import datetime, timedelta, timezone
from decimal import Decimal
import random
import pytest
from argus.technical import TechnicalContext
from argus.scanner import TechnicalScanner
from argus.storage import Store
from argus.temporal import fixture_calendar, expected_intervals
from argus.providers import FixtureProvider
from datetime import date


def bar(i,close=100,volume=100,**updates):
    begin=datetime(2024,1,1,tzinfo=timezone.utc)+timedelta(days=i)
    end=begin+timedelta(hours=1)
    row={'instrument_id':'A','timeframe':'1d','session_id':f's{i}','start':begin.isoformat(),'end':end.isoformat(),
         'available_at':end.isoformat(),'open':close,'high':close,'low':close,'close':close,'volume':volume,
         'source':'fixture','data_mode':'SYNTHETIC','adjustment_basis':'fixture','revision':1,'finalized':True}
    row.update(updates)
    return row


def test_incremental_against_independent_batch_and_warmup():
    rng=random.Random(41); data=[rng.randint(1,10000) for _ in range(240)]
    engine=TechnicalContext('A','1d')
    for i,price in enumerate(data):
        result=engine.update(bar(i,price),contiguous=True)
        for n in (5,20,50,200):
            expected=Decimal(sum(data[i-n+1:i+1]))/n if i+1>=n else None
            assert (Decimal(result['sma'][str(n)]) if result['sma'][str(n)] is not None else None)==expected


def test_equal_to_bullish_and_bearish_no_repeated_event():
    engine=TechnicalContext('A','1d')
    for i in range(200): result=engine.update(bar(i),contiguous=True)
    assert result['trend']['5/20']=='NEUTRAL'
    result=engine.update(bar(200,120,150),contiguous=True)
    assert {e['pair'] for e in result['events']} == {'5/20','50/200'}
    assert all(e['direction']=='BULLISH' for e in result['events'])
    assert result['volume_confirmation']=='CONFIRMED' and result['opportunity']
    assert engine.update(bar(201,120),contiguous=True)['events']==[]
    result=engine.update(bar(202,1),contiguous=True)
    assert any(e['direction']=='BEARISH' and e['pair']=='5/20' for e in result['events'])


def test_duplicate_provisional_gap_and_correction():
    engine=TechnicalContext('A','1d')
    for i in range(201): last=engine.update(bar(i),contiguous=True)
    assert engine.update(bar(200),contiguous=True)['status']=='DUPLICATE'
    assert engine.update(bar(201,finalized=False),contiguous=True)['status']=='PROVISIONAL'
    with pytest.raises(ValueError): engine.update(bar(200,revision=2),contiguous=True)
    assert engine.update(bar(202),contiguous=False)['sma']['200'] is None


def test_volume_unavailable_and_exact_threshold():
    e=TechnicalContext('A','1d')
    for i in range(20): e.update(bar(i,volume=100),contiguous=True)
    assert e.update(bar(20,volume=150),contiguous=True)['rvol']=='1.5'
    assert e.update(bar(21,volume=None),contiguous=True)['volume_confirmation']=='UNAVAILABLE'
    z=TechnicalContext('A','1d')
    for i in range(20): z.update(bar(i,volume=0),contiguous=True)
    assert z.update(bar(20,volume=0),contiguous=True)['volume_confirmation']=='UNAVAILABLE'


def test_scanner_filters():
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31))
    rows=FixtureProvider().session_candles('A','1d',expected_intervals(sessions,'1d','A'))
    scanner=TechnicalScanner(sessions=sessions)
    for row in rows[:21]: scanner.update(row)
    assert scanner.query(timeframe='1d',trend='NEUTRAL')['total']==1
    assert scanner.query(timeframe='5m')['total']==0


def test_event_identity_persists_and_replay_is_idempotent(tmp_path):
    path=tmp_path/'signals.sqlite'
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31))
    rows=FixtureProvider().session_candles('A','1d',expected_intervals(sessions,'1d','A'))[:201]
    rows[-1].update(open=120,high=120,low=120,close=120)
    with Store(path) as store:
        scanner=TechnicalScanner(store,sessions=sessions)
        for row in rows: scanner.update(row)
        count=store.db.execute("select count(*) from records where kind='technical_event'").fetchone()[0]
        assert count==2
    with Store(path) as store:
        rebuilt=TechnicalScanner(store,sessions=sessions)
        for row in rows: rebuilt.update(row)
        assert store.db.execute("select count(*) from records where kind='technical_event'").fetchone()[0]==count
