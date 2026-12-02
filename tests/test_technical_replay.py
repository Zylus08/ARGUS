from datetime import datetime, timedelta, timezone
import hashlib
import json
from argus.providers import HistoricalReplayProvider
from argus.scanner import TechnicalScanner
from datetime import date
from argus.temporal import fixture_calendar, expected_intervals
from argus.providers import FixtureProvider


def test_synthetic_replay_deterministic_and_no_future():
    sessions=fixture_calendar(date(2024,1,1),date(2024,12,31))
    candles=FixtureProvider().session_candles('A','1d',expected_intervals(sessions,'1d','A'))[:201]
    candles[-1].update(open=120,high=120,low=120,close=120,volume=1500)
    events=[{'id':str(i),'event_time':c['end'],'available_at':c['available_at'],
             'provenance':{'data_mode':'SYNTHETIC'},'candle':c} for i,c in enumerate(candles)]
    end=datetime.fromisoformat(candles[-1]['available_at'])
    def replay():
        provider=HistoricalReplayProvider(events); scanner=TechnicalScanner(sessions=sessions)
        delivered=provider.next_until(end-timedelta(days=1))
        assert len(delivered)==200
        output=[]
        for item in delivered+provider.next_until(end):
            out=scanner.update(item['candle'])
            output.extend(out.get('events',[]))
        return hashlib.sha256(json.dumps(output,sort_keys=True).encode()).hexdigest(),output
    first,events1=replay(); second,events2=replay()
    assert first==second and events1==events2 and len(events1)==2
