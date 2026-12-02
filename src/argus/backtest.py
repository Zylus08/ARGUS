"""Small, explicit technical-only historical evaluator; never submits orders."""
from decimal import Decimal, InvalidOperation
from argus.historical import instant, validate_candle


def evaluate(candles, signals, *, holding_bars=5, cost_bps='10', slippage_bps='5'):
    """Enter at the next completed-bar open and exit at a later bar close.

    Inputs must represent one instrument/timeframe and a prevalidated continuous
    session calendar. Financial and current-universe filters are not applied.
    Observations with unknown historical availability cannot be evaluated.
    """
    if type(holding_bars) is not int or holding_bars<1: raise ValueError('holding_bars must be positive')
    try: cost,slippage=Decimal(str(cost_bps)),Decimal(str(slippage_bps))
    except InvalidOperation: raise ValueError('invalid costs') from None
    if not cost.is_finite() or not slippage.is_finite() or cost<0 or slippage<0 or cost+slippage>=10000:
        raise ValueError('invalid costs')
    bars=sorted(candles,key=lambda b:instant(b['start']))
    context=None
    for i,bar in enumerate(bars):
        validate_candle(bar)
        if not bar['finalized']: raise ValueError('completed bars required')
        signature=(bar['instrument_id'],bar['timeframe'],bar['source'],bar['adjustment_basis'])
        if context is None: context=signature
        if signature!=context: raise ValueError('incompatible context or price basis')
        if i and instant(bar['start'])<=instant(bars[i-1]['start']): raise ValueError('duplicates or revisions require prior reconciliation')
    trades=[]
    skipped=[]
    ordered=sorted(signals,key=lambda s:(instant(s['available_at']),s['event_id']))
    seen=set()
    for signal in ordered:
        if signal['event_id'] in seen: continue
        seen.add(signal['event_id'])
        available=instant(signal['available_at'])
        if context and (signal['instrument_id'],signal['timeframe']) != context[:2]: raise ValueError('signal context mismatch')
        # Opening price is only realistically usable when the next bar starts
        # strictly after the signal became available.
        entry=next((i for i,b in enumerate(bars) if instant(b['start'])>available),None)
        if entry is None or entry+holding_bars-1>=len(bars):
            skipped.append({'signal_id':signal['event_id'],'reason':'insufficient_future_bars'})
            continue
        exit_index=entry+holding_bars-1
        entry_price=Decimal(str(bars[entry]['open']))
        exit_price=Decimal(str(bars[exit_index]['close']))
        gross=exit_price/entry_price-1
        net=(exit_price*(1-(cost+slippage)/10000))/(entry_price*(1+(cost+slippage)/10000))-1
        trades.append({'signal_id':signal['event_id'],'signal_available_at':signal['available_at'],
                       'entry_time':bars[entry]['start'],'exit_time':bars[exit_index]['end'],
                       'entry_price':str(entry_price),'exit_price':str(exit_price),
                       'gross_return':str(gross),'net_return':str(net),'holding_bars':holding_bars})
    returns=[Decimal(t['net_return']) for t in trades]
    gross_returns=[Decimal(t['gross_return']) for t in trades]
    equity=Decimal(1); peak=Decimal(1); drawdown=Decimal(0)
    for value in returns:
        equity*=1+value; peak=max(peak,equity); drawdown=min(drawdown,equity/peak-1)
    gain=sum((x for x in returns if x>0),Decimal(0))
    loss=-sum((x for x in returns if x<0),Decimal(0))
    gross_equity=Decimal(1)
    for value in gross_returns: gross_equity*=1+value
    return {'data_mode':'HISTORICAL_REPLAY','signal_count':len(seen),'trade_count':len(trades),'trades':trades,
            'skipped_signals':skipped,
            'win_rate':str(Decimal(sum(x>0 for x in returns))/len(returns)) if returns else None,
            'profit_factor':str(gain/loss) if loss else None,
            'profit_factor_status':'UNDEFINED_NO_TRADES' if not returns else ('DEFINED' if loss else 'UNDEFINED_NO_LOSSES'),
            'gross_compounded_return':str(gross_equity-1) if returns else None,
            'net_compounded_return':str(equity-1) if returns else None,
            'max_drawdown':str(drawdown) if returns else None,
            'assumptions':{'entry':'first bar open strictly after signal availability','exit':'holding period close',
                           'cost_bps_each_side':str(cost),'slippage_bps_each_side':str(slippage),
                           'overlap':'independent signals; compounded in signal order, not a portfolio simulation',
                           'profit_factor':'sum of positive net trade returns / absolute sum of negative net trade returns; equal notional assumption'},
            'limitations':['technical only','session continuity must be validated by caller',
                           'no point-in-time index membership or corporate-action certification','not an order execution system']}


def evaluate_saved_fixture(path, instrument_id, timeframe, *, holding_bars=5, cost_bps='10', slippage_bps='5'):
    """Evaluate stored synthetic candles only after fixture-calendar continuity checks."""
    import json
    from zoneinfo import ZoneInfo
    from argus.storage import Store
    from argus.temporal import fixture_calendar, expected_intervals
    with Store(path) as db:
        candles=[json.loads(row[0]) for row in db.db.execute(
            'SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? ORDER BY start,revision',
            (instrument_id,timeframe))]
        history=[json.loads(row[0]) for row in db.db.execute(
            "SELECT payload FROM records WHERE kind='technical_history' ORDER BY rowid")]
    if not candles: raise ValueError('No stored candles for this context.')
    if any(c.get('data_mode')!='SYNTHETIC' for c in candles):
        raise ValueError('Only the synthetic fixture calendar is available for this backtest.')
    if len({c['start'] for c in candles})!=len(candles):
        raise ValueError('Revisions require point-in-time reconciliation before backtesting.')
    zone=ZoneInfo('Asia/Kolkata')
    first=instant(candles[0]['start']).astimezone(zone).date()
    last=instant(candles[-1]['end']).astimezone(zone).date()
    sessions=fixture_calendar(first,last)
    expected=[(x['session_id'],x['start'].isoformat(),x['end'].isoformat()) for x in expected_intervals(sessions,timeframe,instrument_id)]
    actual=[(c['session_id'],instant(c['start']).isoformat(),instant(c['end']).isoformat()) for c in candles]
    try:
        start=expected.index(actual[0]); end=expected.index(actual[-1])+1
    except ValueError:
        raise ValueError('Stored candle is not on the fixture calendar.') from None
    if expected[start:end]!=actual:
        raise ValueError('Stored candles have a missing or incompatible fixture interval.')
    signals=[]
    for entry in history:
        value=entry.get('value') or {}
        if (entry.get('instrument_id')==instrument_id and entry.get('timeframe')==timeframe
            and entry.get('action') in ('RETRACT','REVISE')):
            raise ValueError('Signal corrections require point-in-time replay before backtesting.')
        if (entry.get('instrument_id')==instrument_id and entry.get('timeframe')==timeframe
            and entry.get('action')=='EMIT' and entry.get('object_type')=='EVENT'
            and value.get('pair')=='5/20' and value.get('direction')=='BULLISH'):
            cause=entry.get('cause') or {}
            # A rebuild may have no original publication timestamp; the rebuild
            # as-of is the earliest defensible known-availability time.
            available=cause.get('available_at') or cause.get('as_of')
            if available: signals.append({**value,'available_at':available})
    result=evaluate(candles,signals,holding_bars=holding_bars,cost_bps=cost_bps,slippage_bps=slippage_bps)
    result['source_mode']='SYNTHETIC'
    result['limitations'] += ['Fixture calendar is not verified exchange history','uses stored event history; point-in-time corrections and historical membership not certified']
    return result
