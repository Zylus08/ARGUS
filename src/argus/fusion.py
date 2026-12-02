"""Explainable point-in-time composition of existing independent screenings."""
from datetime import datetime, timezone
import hashlib
import json


def _instant(value):
    if isinstance(value,str): value=datetime.fromisoformat(value.replace('Z','+00:00'))
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('aware decision and availability timestamps required')
    return value.astimezone(timezone.utc)


def evaluate(technical, fundamental, *, decision_at, mode='combined', require_volume=True,
             require_crossover=True, require_long_trend=True):
    if mode not in ('technical','fundamental','combined'): raise ValueError('unsupported strategy mode')
    decision=_instant(decision_at)
    conditions=[]
    def add(name,state,reason):
        conditions.append({'condition':name,'state':state,'reason':reason})
    if mode in ('technical','combined'):
        if not technical:
            add('technical','UNAVAILABLE','No technical snapshot.')
        else:
            if _instant(technical['available_at'])>decision:
                raise ValueError('technical snapshot unavailable at decision time')
            if technical.get('status')!='VALID':
                add('technical_freshness','UNAVAILABLE','Technical data is stale or invalid.')
            else:
                crosses=technical.get('events',[])
                fresh=any(e.get('pair')=='5/20' and e.get('direction')=='BULLISH' for e in crosses)
                if require_crossover:
                    add('bullish_crossover','PASS' if fresh else 'FAIL','Fresh 5/20 bullish crossover.')
                long=technical.get('trend',{}).get('50/200')
                if require_long_trend:
                    add('long_trend','UNAVAILABLE' if long in (None,'INSUFFICIENT_HISTORY') else 'PASS' if long=='BULLISH' else 'FAIL','50/200 trend.')
                if not require_crossover and not require_long_trend and not require_volume:
                    add('technical_validity','PASS','Completed technical observation is valid.')
                if require_volume:
                    status=technical.get('volume_confirmation')
                    add('volume','PASS' if status=='CONFIRMED' else 'FAIL' if status=='UNCONFIRMED' else 'UNAVAILABLE','Completed candle relative volume confirmation.')
    if mode in ('fundamental','combined'):
        if not fundamental:
            add('fundamental','UNAVAILABLE','No dated fundamental screening result.')
        else:
            if _instant(fundamental['as_of'])>decision: raise ValueError('fundamental data unavailable at decision time')
            verdict=fundamental.get('verdict')
            state='PASS' if verdict in ('PASS','ELIGIBLE') else 'FAIL' if verdict in ('FAIL','INELIGIBLE') else 'UNAVAILABLE'
            add('fundamental',state,f'Fundamental verdict: {verdict or "unavailable"}.')
    result='MATCH' if all(x['state']=='PASS' for x in conditions) else 'NO_MATCH' if any(x['state']=='FAIL' for x in conditions) else 'INSUFFICIENT_DATA'
    identity={'mode':mode,'decision_at':decision.isoformat(),'technical_events':[e.get('event_id') for e in (technical or {}).get('events',[])],
              'instrument_id':(technical or {}).get('instrument_id') or (fundamental or {}).get('instrument_id'),
              'fundamental_as_of':(fundamental or {}).get('as_of')}
    signal_id=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    return {'id':signal_id,'mode':mode,'decision_at':decision.isoformat(),'result':result,'conditions':conditions,
            'data_mode':(technical or {}).get('data_mode',(fundamental or {}).get('data_mode','UNAVAILABLE')),'lifecycle':'EXPIRY_POLICY_UNSET',
            'explanation':'; '.join(f"{x['condition']}: {x['state']}" for x in conditions),
            'limitations':['screening conditions are provisional; no forecast or guaranteed return','expiry policy is not approved']}
