"""Small product query layer over persistent, explicitly dated fixture data."""
from datetime import datetime, timezone
import json
import hashlib
from argus.fusion import evaluate
from argus.fundamental import strict_screen, rank_quality
from argus.config import AppConfig
from argus.storage import Store
from argus.settings import projection_status
from argus.technical_service import query as technical_query
from argus.live_health import verified_live_health


def fundamentals(path, *, instrument=None, search=None, limit=100, offset=0, evaluation_at=None):
    if not 1<=limit<=500 or offset<0: raise ValueError('invalid pagination')
    now=evaluation_at or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None: raise ValueError('evaluation_at must be timezone aware')
    with Store(path) as db:
        rows=[json.loads(x[0]) for x in db.db.execute("SELECT payload FROM records WHERE kind='fundamental_snapshot' ORDER BY id")]
        settings=db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
    config=AppConfig.model_validate_json(settings[0]) if settings else AppConfig()
    rows=[row for row in rows if datetime.fromisoformat(row['as_of'].replace('Z','+00:00')) <= now]
    if instrument: rows=[r for r in rows if r['instrument_id']==instrument]
    if search: rows=[r for r in rows if search.casefold() in (str(r['instrument_id'])+' '+str(r.get('symbol',''))).casefold()]
    total=len(rows)
    rows=rows[offset:offset+limit]
    thresholds={'roe_min':config.screening.roe_percent_gt,'roce_min':config.screening.roce_percent_gt,
                'revenue_cagr_min':config.screening.revenue_cagr_percent_gt,
                'debt_to_equity_max':config.screening.debt_equity_lt,
                'interest_coverage_min':config.screening.interest_coverage_gt}
    for row in rows:
        if 'metrics' in row and 'trends' in row:
            row['screen']=strict_screen({**row,'as_of':now.isoformat()},thresholds=thresholds,
                                        policies=config.fundamental_policies.model_dump(exclude_none=True))
            row['screen_evaluated_at']=now.isoformat()
            row['configuration_fingerprint']=config.fingerprint()
            weights=config.ranking.model_dump(exclude={'minimum_coverage'})
            row['ranking']=rank_quality({**row,'as_of':now.isoformat()},thresholds=thresholds,
                policies=config.fundamental_policies.model_dump(exclude_none=True),weights=weights,
                minimum_coverage=config.ranking.minimum_coverage)
            row['ranking']['policy_version']=config.fingerprint()
    return {'total':total,'records':rows,
            'limitations':['fundamental thresholds are provisional','source and publication availability require verification']}


def opportunities(path, *, mode='combined', timeframe=None, search=None, limit=100, offset=0, evaluation_at=None, profile=None):
    if mode not in ('technical','fundamental','combined'): raise ValueError('invalid mode')
    if not 1<=limit<=500 or offset<0: raise ValueError('invalid pagination')
    now=evaluation_at or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None: raise ValueError('evaluation_at must be timezone aware')
    with Store(path) as db:
        states=[json.loads(x[0]) for x in db.db.execute("SELECT payload FROM records WHERE kind='technical_state' ORDER BY id")]
        settings=db.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        projection=projection_status(db)
        gaps={tuple(json.loads(x[0])) for x in db.db.execute("SELECT id FROM records WHERE kind='feed_gap'")}
        live_healthy=verified_live_health(db,now)
    config=AppConfig.model_validate_json(settings[0]) if settings else AppConfig()
    selected=None
    if profile is not None:
        selected=next((p for p in config.strategies if p.name==profile and p.enabled),None)
        if selected is None: raise ValueError('strategy profile not found or disabled')
        mode='combined' if selected.fundamental_required and selected.mode=='technical' else selected.mode
        if timeframe and timeframe!=selected.entry_timeframe: raise ValueError('timeframe conflicts with strategy entry timeframe')
        timeframe=selected.entry_timeframe
    by_context={(s['instrument_id'],s['timeframe']):s for s in states}
    # Apply the same validated policy used by the fundamental screen.
    with Store(path) as db:
        total=db.db.execute("SELECT COUNT(*) FROM records WHERE kind='fundamental_snapshot'").fetchone()[0]
    fundamentals_by_id={}
    for offset_ in range(0,total,500):
        for row in fundamentals(path,limit=500,offset=offset_,evaluation_at=now)['records']:
            fundamentals_by_id[row['instrument_id']]=row
    results=[]
    if mode=='fundamental':
        for iid, f in sorted(fundamentals_by_id.items()):
            if search and search.casefold() not in iid.casefold(): continue
            if datetime.fromisoformat(f['as_of'].replace('Z','+00:00')) > now: continue
            screen={**f['screen'],'as_of':f.get('screen_evaluated_at',f['as_of']),'instrument_id':iid,'data_mode':f.get('data_mode','UNAVAILABLE')}
            result=evaluate(None,screen,decision_at=now,mode='fundamental')
            identity={'mode':mode,'profile':profile,'instrument_id':iid,'snapshot_as_of':f['as_of'],
                      'configuration':config.fingerprint(),'criteria':f['screen'].get('criteria')}
            result['id']=hashlib.sha256(json.dumps(identity,sort_keys=True,default=str).encode()).hexdigest()
            results.append({**result,'instrument_id':iid,'fundamental':f,'strategy_profile':profile,
                            'configuration_fingerprint':config.fingerprint()})
    else:
        for state in states:
            if timeframe and state['timeframe']!=timeframe: continue
            if search and search.casefold() not in state['instrument_id'].casefold(): continue
            if datetime.fromisoformat(state['as_of'].replace('Z','+00:00')) > now: continue
            candidates=list(state.get('active_opportunities',{}).values())
            if selected and not selected.require_crossover:
                snap=state.get('snapshot')
                candidates=[{'signal':snap,'lifecycle_status':'EXPIRY_POLICY_UNSET','opportunity_id':None,'derived_snapshot':True}] if snap else []
            elif selected and state.get('snapshot'):
                snap=state['snapshot']
                has_cross=any(x.get('pair')=='5/20' and x.get('direction')=='BULLISH' for x in snap.get('events',[]))
                existing={x['signal'].get('candle_end') for x in candidates}
                if has_cross and snap.get('candle_end') not in existing:
                    candidates.append({'signal':snap,'lifecycle_status':'EXPIRY_POLICY_UNSET',
                                       'opportunity_id':None,'derived_snapshot':True})
            for opportunity in candidates:
                signal=opportunity['signal']
                signal_at=datetime.fromisoformat(signal['available_at'].replace('Z','+00:00'))
                if signal_at.tzinfo is None or signal_at.utcoffset() is None: raise ValueError('signal availability must be timezone aware')
                if signal_at>now: continue
                fundamental=fundamentals_by_id.get(state['instrument_id'])
                decision=now.isoformat()
                screen=({**fundamental['screen'],'as_of':fundamental.get('screen_evaluated_at',fundamental['as_of']),
                         'instrument_id':state['instrument_id']} if fundamental else None)
                try:
                    item=evaluate(signal,screen,decision_at=decision,mode=mode,
                                  require_volume=selected.require_volume if selected else True,
                                  require_crossover=selected.require_crossover if selected else True,
                                  require_long_trend=selected.require_long_trend if selected else True)
                except ValueError:
                    # A snapshot published later than the decision is unavailable,
                    # not an excuse to use future information.
                    fundamental=None
                    item=evaluate(signal,None,decision_at=decision,mode=mode,
                                  require_volume=selected.require_volume if selected else True,
                                  require_crossover=selected.require_crossover if selected else True,
                                  require_long_trend=selected.require_long_trend if selected else True)
                lifecycle=opportunity.get('lifecycle_status','EXPIRY_POLICY_UNSET')
                if projection['technical_projection_status'] != 'CURRENT':
                    lifecycle='STALE'
                expiry=opportunity.get('expires_at')
                if lifecycle=='ACTIVE' and expiry and now >= datetime.fromisoformat(expiry.replace('Z','+00:00')):
                    lifecycle='EXPIRED'
                available=datetime.fromisoformat(signal['available_at'].replace('Z','+00:00'))
                if available.tzinfo is None: raise ValueError('signal availability must be timezone aware')
                age=(now-available).total_seconds()
                freshness=selected.freshness_seconds if selected and selected.freshness_seconds else config.freshness.market_seconds
                expiry_seconds=(selected.expiry_seconds or config.opportunity_expiry_seconds) if selected else None
                if selected and opportunity.get('derived_snapshot'):
                    lifecycle='EXPIRY_POLICY_UNSET' if expiry_seconds is None else 'EXPIRED' if age>=expiry_seconds else 'ACTIVE'
                elif expiry_seconds is not None and lifecycle not in ('STALE','RETRACTED'):
                    lifecycle='EXPIRED' if age>=expiry_seconds else 'ACTIVE'
                if (projection['technical_projection_status'] != 'CURRENT' or (state['instrument_id'],state['timeframe']) in gaps
                    or (signal.get('data_mode')=='AUTHORIZED_LIVE' and not live_healthy)): lifecycle='STALE'
                if age < 0 or age > freshness:
                    lifecycle='STALE' if age>=0 else 'UNAVAILABLE'
                if selected and selected.confirmation_timeframe:
                    other=by_context.get((state['instrument_id'],selected.confirmation_timeframe))
                    confirmation=other.get('snapshot') if other else None
                    confirmed='UNAVAILABLE'; reason='Confirmation observation is unavailable or stale.'
                    if confirmation and not (confirmation.get('data_mode')=='AUTHORIZED_LIVE' and not live_healthy) and (state['instrument_id'],selected.confirmation_timeframe) not in gaps and other.get('as_of') and datetime.fromisoformat(other['as_of'].replace('Z','+00:00')) <= now:
                        stamp=datetime.fromisoformat(confirmation['available_at'].replace('Z','+00:00'))
                        elapsed=(now-stamp).total_seconds()
                        if 0<=elapsed<=freshness and confirmation.get('status')=='VALID':
                            trend=confirmation.get('trend',{}).get('50/200')
                            confirmed='PASS' if trend=='BULLISH' else 'FAIL' if trend in ('BEARISH','NEUTRAL') else 'UNAVAILABLE'
                            reason='Confirmation timeframe 50/200 trend: '+str(trend)
                    item['conditions'].append({'condition':'confirmation_timeframe','state':confirmed,'reason':reason})
                    states_=[c['state'] for c in item['conditions']]
                    item['result']='NO_MATCH' if 'FAIL' in states_ else 'INSUFFICIENT_DATA' if 'UNAVAILABLE' in states_ else 'MATCH'
                    item['explanation']+='; confirmation_timeframe: '+confirmed
                if lifecycle != 'ACTIVE' and item['result']=='MATCH':
                    item['result']='INSUFFICIENT_DATA'
                    item['conditions'].append({'condition':'lifecycle','state':'UNAVAILABLE','reason':f'Signal lifecycle is {lifecycle}; fresh eligibility is not established.'})
                    item['explanation']+='; lifecycle: UNAVAILABLE'
                item.update(instrument_id=state['instrument_id'],timeframe=state['timeframe'],
                            technical=signal,fundamental=fundamental,
                            lifecycle=lifecycle,strategy_profile=profile,configuration_fingerprint=config.fingerprint())
                identity={'mode':mode,'profile':profile,'instrument_id':state['instrument_id'],'timeframe':state['timeframe'],
                          'technical_id':opportunity.get('opportunity_id') or signal.get('events') or signal.get('candle_end'),
                          'configuration':config.fingerprint(),
                          'fundamental_snapshot':fundamental.get('as_of') if fundamental and mode=='combined' else None,
                          'fundamental_criteria':fundamental.get('screen',{}).get('criteria') if fundamental and mode=='combined' else None}
                item['id']=hashlib.sha256(json.dumps(identity,sort_keys=True,default=str).encode()).hexdigest()
                results.append(item)
    return {'total':len(results),'records':results[offset:offset+limit],
            'limitations':['No authentic provider validation','Signals are screening observations, not predictions',
                           'Unapproved expiry is displayed explicitly']}


def alerts(path, *, acknowledged=None, limit=100, offset=0):
    if not 1<=limit<=500 or offset<0: raise ValueError('invalid pagination')
    with Store(path) as db:
        acknowledgements={x[0] for x in db.db.execute("SELECT id FROM records WHERE kind='alert_ack'")}
        entries=[(row[0],json.loads(row[1])) for row in db.db.execute(
                 "SELECT id,payload FROM records WHERE kind='technical_history' ORDER BY rowid DESC")]
    items=[]
    for identity,entry in entries:
        if entry.get('action') not in ('EMIT','RETRACT'): continue
        is_ack=identity in acknowledgements
        if acknowledged is not None and is_ack != acknowledged: continue
        items.append({'id':identity,'instrument_id':entry.get('instrument_id'),'timeframe':entry.get('timeframe'),
                      'action':entry.get('action'),'object_type':entry.get('object_type'),
                      'timestamp':(entry.get('cause') or {}).get('available_at') or (entry.get('cause') or {}).get('as_of'),
                      'acknowledged':is_ack,'details':entry})
    return {'total':len(items),'records':items[offset:offset+limit],
            'limitations':['Alerts are derived from persisted technical event history','No external notification delivery']}
