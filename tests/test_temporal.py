from datetime import date, datetime, time, timezone
import pytest
from argus.temporal import fixture_calendar, expected_intervals, audit_warmup


def bars(intervals, tf='1d'):
    return [dict(instrument_id='i', timeframe=tf, session_id=x['session_id'],
                 start=x['start'].isoformat(), end=x['end'].isoformat(), available_at=x['end'].isoformat(),
                 open=10, high=11, low=9, close=10, volume=100, source='fixture', data_mode='SYNTHETIC',
                 adjustment_basis='fixture', revision=0, finalized=True) for x in intervals]


def test_calendar_closures_special_phases_and_hourly_partial():
    calendar=fixture_calendar(date(2024,1,5),date(2024,1,9),holidays={date(2024,1,8)},
                              special={date(2024,1,6): [('special',time(10),time(11,30),True),('auction',time(11,30),time(12),False)]})
    intraday=expected_intervals(calendar,'60m','i')
    assert len(intraday)==16  # Friday 7, Saturday 2, Tuesday 7
    assert (intraday[6]['end']-intraday[6]['start']).seconds==900
    assert (intraday[8]['end']-intraday[8]['start']).seconds==1800
    assert len(expected_intervals(calendar,'1d','i'))==3
    assert all(x['start'].utcoffset().total_seconds()==0 for x in intraday)


def test_201_daily_bars_revisions_gaps_and_compatibility():
    calendar=fixture_calendar(date(2023,1,2),date(2024,1,1))
    intervals=expected_intervals(calendar,'1d','i')[-201:]
    calendar=[s for s in calendar if s.trading_date >= intervals[0]['start'].astimezone(__import__('zoneinfo').ZoneInfo('Asia/Kolkata')).date()]
    rows=bars(intervals)
    asof=datetime(2025,1,1,tzinfo=timezone.utc)
    result=audit_warmup('i','1d',rows,calendar,asof)
    assert result['valid_consecutive_closes']==201 and result['first_50_200_cross'] and result['rvol']
    assert not audit_warmup('i','1d',rows[1:]+[rows[-1]],calendar,asof)['first_50_200_cross']
    changed=[dict(x) for x in rows]; changed[-2]['adjustment_basis']='other'
    assert audit_warmup('i','1d',changed,calendar,asof)['valid_consecutive_closes']==1
    revised=rows+[dict(rows[-1],revision=1,volume=None)]
    result=audit_warmup('i','1d',revised,calendar,asof)
    assert result['first_50_200_cross'] and not result['rvol']
    provisional=rows+[dict(rows[-1],revision=1,finalized=False)]
    assert not audit_warmup('i','1d',provisional,calendar,asof)['sma']['5']


def test_wrong_intervals_and_instrument_specific_policy():
    calendar=fixture_calendar(date(2024,1,1),date(2024,1,1),instrument_id='i')
    assert not expected_intervals(calendar,'5m','other')
    row=bars(expected_intervals(calendar,'5m','i'),'5m')[0]
    row['high']=1
    result=audit_warmup('i','5m',[row],calendar,datetime(2024,1,2,tzinfo=timezone.utc))
    assert result['invalid_records'] and not result['sma']['5']
    with pytest.raises(ValueError): audit_warmup('i','5m',[],calendar,datetime(2024,1,2))
