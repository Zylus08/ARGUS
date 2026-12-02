from datetime import date
import pytest
from argus.pipeline import run_pipeline
from argus.providers import FixtureProvider, ProviderError
from argus.storage import Store
from argus.temporal import fixture_calendar, expected_intervals, audit_warmup


def test_integrated_missing_duplicate_provisional_revision_and_invalid(tmp_path):
    calendar=fixture_calendar(date(2024,1,1),date(2024,12,31),holidays=[date(2024,1,26)])
    intervals=expected_intervals(calendar,'1d','synthetic')
    provider=FixtureProvider()
    rows=provider.session_candles('synthetic','1d',intervals)
    end=intervals[-1]['end']
    valid={(x['session_id'],x['start'].isoformat(),x['end'].isoformat()) for x in intervals}
    allowed=lambda x:(x['session_id'],x['start'],x['end']) in valid
    with Store(tmp_path/'a.sqlite') as db:
        with db.transaction(): db.put_instrument({'id':'synthetic'})
        # One missing eligible interval and one invalid price: neither is persisted.
        data=rows[:-1]+[dict(rows[-1],high=1),rows[0]]
        result=run_pipeline(db,lambda *_:data,lambda x:x,[(intervals[0]['start'],end)],allowed)
        assert result['rejected']==1 and result['duplicates']==1
        saved=[__import__('json').loads(r[0]) for r in db.db.execute('select payload from candles')]
        check=audit_warmup('synthetic','1d',saved,calendar,end)
        assert not check['first_50_200_cross'] and len(check['missing_intervals'])==1
        # Filling the gap yields a complete sequence; a provisional revision invalidates the tail.
        run_pipeline(db,lambda *_:[rows[-1]],lambda x:x,[(intervals[0]['start'],end)],allowed)
        provisional=dict(rows[-1],revision=2,finalized=False)
        run_pipeline(db,lambda *_:[provisional],lambda x:x,[(intervals[0]['start'],end)],allowed)
        saved=[__import__('json').loads(r[0]) for r in db.db.execute('select payload from candles')]
        check=audit_warmup('synthetic','1d',saved,calendar,end)
        assert not check['first_50_200_cross'] and check['provisional_interval_count']==1


def test_integrated_provider_interruption_is_explicit(tmp_path):
    calendar=fixture_calendar(date(2024,1,1),date(2024,1,2))
    intervals=expected_intervals(calendar,'1d','synthetic')
    with Store(tmp_path/'a.sqlite') as db:
        provider=FixtureProvider(scenario='disconnect')
        result=run_pipeline(db,lambda *_:provider.session_candles('synthetic','1d',intervals),lambda x:x,
                            [(intervals[0]['start'],intervals[-1]['end'])],lambda _:True,attempts=2,sleep=lambda _:None)
        assert result['windows'][0]['status']=='FAILED' and db.count('candles')==0
