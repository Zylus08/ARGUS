from datetime import date
import pytest
from argus.providers import FixtureProvider
from argus.scanner import TechnicalScanner
from argus.temporal import fixture_calendar, expected_intervals


def fixture_rows():
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31),holidays=[date(2024,1,26)])
    intervals=expected_intervals(sessions,'1d','A')
    return sessions, FixtureProvider().session_candles('A','1d',intervals)


def test_missing_gap_resets_warmup_and_requests_recovery():
    sessions, rows=fixture_rows()
    requested=[]
    scanner=TechnicalScanner(sessions=sessions,gap_recovery=requested.append)
    for row in rows[:201]: result=scanner.update(row)
    assert result['sma']['200'] is not None
    result=scanner.update(rows[202])
    assert result['sma']['200'] is None and not result['opportunity'] and result['events']==[]
    assert scanner.quality_issues[0]['missing_count']==1 and requested==scanner.quality_issues


def test_scheduled_closure_is_not_a_gap_and_duplicate_is_idempotent():
    sessions,rows=fixture_rows()
    scanner=TechnicalScanner(sessions=sessions)
    # Jan 25 is followed by Jan 29: a fixture holiday and weekend intervene.
    idx=next(i for i,row in enumerate(rows) if row['session_id'].endswith('2024-01-25'))
    scanner.update(rows[idx])
    scanner.update(rows[idx+1])
    assert scanner.quality_issues==[]
    assert scanner.update(rows[idx+1])['status']=='DUPLICATE'
    assert len(scanner.contexts[('A','1d')].prices[5])==2


def test_provisional_revision_and_out_of_order_are_safe():
    sessions,rows=fixture_rows()
    scanner=TechnicalScanner(sessions=sessions)
    scanner.update(rows[0])
    assert scanner.update(dict(rows[1],finalized=False))['status']=='PROVISIONAL'
    assert len(scanner.contexts[('A','1d')].prices[5])==1
    scanner.update(rows[1])
    with pytest.raises(ValueError): scanner.update(rows[0])
    with pytest.raises(ValueError): scanner.update(dict(rows[1],revision=2))
    assert len(scanner.contexts[('A','1d')].prices[5])==2


def test_bad_calendar_provenance_and_adjustment():
    sessions,rows=fixture_rows()
    scanner=TechnicalScanner(sessions=sessions)
    scanner.update(rows[0])
    with pytest.raises(ValueError): scanner.update(dict(rows[1],session_id='wrong'))
    with pytest.raises(ValueError): scanner.update(dict(rows[1],provenance={}))
    with pytest.raises(TypeError): scanner.update(rows[1],contiguous=True)
    result=scanner.update(dict(rows[1],adjustment_basis='new'))
    assert result['sma']['5'] is None and len(scanner.contexts[('A','1d')].prices[5])==1


def test_stale_crossover_never_emits_confirmed_event():
    sessions,rows=fixture_rows()
    scanner=TechnicalScanner(sessions=sessions)
    for row in rows[:200]: scanner.update(row)
    changed=dict(rows[200],open=120,high=120,low=120,close=120,volume=1500)
    result=scanner.update(changed,stale=True)
    assert result['status']=='STALE' and result['events']==[] and not result['opportunity']
    recovered=scanner.update(rows[201])
    assert recovered['sma']['200'] is None and not recovered['opportunity']


def test_duplicate_stale_marks_prior_snapshot_stale():
    sessions,rows=fixture_rows()
    scanner=TechnicalScanner(sessions=sessions)
    scanner.update(rows[0])
    assert scanner.update(rows[0],stale=True)['status']=='STALE'
    assert scanner.query()['rows'][0]['status']=='STALE'


def test_sampled_quote_bar_cannot_be_confirmed():
    sessions,rows=fixture_rows()
    scanner=TechnicalScanner(sessions=sessions)
    for row in rows[:200]: scanner.update(row)
    sampled=dict(rows[200],open=120,high=120,low=120,close=120,volume=1500,
                 construction='SAMPLED_PRICE',ohlc_quality='OBSERVED_UPDATES_NOT_EXCHANGE_OHLC')
    result=scanner.update(sampled)
    assert result['status']=='STALE' and not result['opportunity'] and not result['events']
    assert result['data_quality']=='OBSERVED_UPDATES_NOT_EXCHANGE_OHLC'


def test_failed_recovery_callback_invalidates_previous_snapshot():
    sessions,rows=fixture_rows()
    def fail(issue): raise RuntimeError('fixture recovery failure')
    scanner=TechnicalScanner(sessions=sessions,gap_recovery=fail)
    for row in rows[:201]: scanner.update(row)
    with pytest.raises(RuntimeError): scanner.update(rows[202])
    assert scanner.query()['rows'][0]['status']=='STALE'
    assert scanner.quality_issues[0]['missing_count']==1
    assert len(scanner.contexts[('A','1d')].prices[200])==0
