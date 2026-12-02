"""Point-in-time, provider-independent fundamental metrics and strict screening.

Values are computed only from explicitly verified, compatible observations.
This module does not access a provider, guess missing fields or forecast returns.
The provisional definitions live in reports/M0/09_FUNDAMENTAL_METRIC_DICTIONARY.md.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext

FINANCIAL_SECTORS = {'bank', 'banking', 'banks', 'nbfc', 'insurer', 'insurance'}
FINANCIAL_UNSUPPORTED = {'roe', 'roce', 'operating_profit_margin', 'net_profit_margin',
                         'revenue_cagr', 'eps_growth', 'debt_to_equity',
                         'interest_coverage', 'operating_cash_flow', 'free_cash_flow', 'debt',
                         'revenue_yoy', 'eps_cagr', 'cash_conversion', 'capital_expenditure'}
METRICS = ('roe', 'roce', 'operating_profit_margin', 'net_profit_margin', 'revenue_cagr',
           'eps_growth', 'operating_cash_flow', 'debt_to_equity', 'interest_coverage',
           'free_cash_flow', 'pe', 'peg', 'promoter_holding', 'institutional_ownership', 'debt',
           'revenue_yoy', 'eps_cagr', 'cash_conversion', 'capital_expenditure',
           'fii_holding', 'dii_holding', 'mutual_fund_ownership', 'promoter_pledging')
_RATIOS = {'roe', 'roce', 'operating_profit_margin', 'net_profit_margin', 'revenue_cagr',
           'eps_growth', 'promoter_holding', 'institutional_ownership', 'revenue_yoy', 'eps_cagr',
           'fii_holding', 'dii_holding', 'mutual_fund_ownership', 'promoter_pledging'}
_CASH = {'operating_cash_flow', 'free_cash_flow', 'debt', 'capital_expenditure'}
_OWNERSHIP = {'promoter_holding','institutional_ownership','fii_holding','dii_holding','mutual_fund_ownership','promoter_pledging'}


def _requires_financial_policy(sector):
    """Conservatively flag known and broad financial labels for manual policy."""
    label=str(sector or '').strip().casefold()
    if label in ('', 'unknown', 'unverified'):
        return True
    return any(fragment in label for fragment in ('bank', 'nbfc', 'financial', 'finance', 'insur'))


def _timestamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('aware information-availability timestamp required')
    return value.astimezone(timezone.utc)


def _number(value):
    if isinstance(value, bool) or value is None:
        raise ValueError('finite number required')
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError('finite number required') from None
    if not number.is_finite():
        raise ValueError('finite number required')
    return number


def _date(value):
    if isinstance(value, datetime):
        raise ValueError('period_end must be a fiscal date')
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


class _Unavailable(Exception):
    def __init__(self, state, reason):
        super().__init__(reason)
        self.state = state


def _result(name, state, *, value=None, period=None, unit=None, inputs=(), reason=''):
    return {'metric': name, 'state': state, 'value': str(value) if value is not None else None,
            'unit': unit or ('percent' if name in _RATIOS else 'currency' if name in _CASH else 'ratio'),
            'period_end': period.isoformat() if period else None,
            'inputs': [dict(field=o['field'], period_end=_date(o['period_end']).isoformat(),
                            available_at=_timestamp(o['available_at']).isoformat(),
                            revision=o.get('revision'), source=o.get('source'),
                            source_field=o.get('source_field', o['field']),
                            basis=o.get('basis'), currency=o.get('currency'), unit=o.get('unit'),
                            frequency=o.get('frequency'),category_definition=o.get('category_definition'),
                            denominator_type=o.get('denominator_type')) for o in inputs],
            'reason': reason}


def _compatible(items, *, dimensions=('basis', 'currency', 'unit', 'frequency')):
    for dim in dimensions:
        values = {item.get(dim) for item in items}
        if None in values or '' in values or len(values) != 1:
            raise _Unavailable('INCOMPATIBLE_BASIS', f'Inputs have missing or incompatible {dim}.')


def _select(observations, as_of):
    """Select the latest eligible publication for each field/period/frequency.

    Missing availability never becomes an implicit filing date. Identically timed
    conflicting revisions are rejected rather than selected using an opaque ID.
    """
    groups = defaultdict(list)
    warnings = []
    for item in observations:
        try:
            field = item['field']
            period = _date(item['period_end'])
            frequency = str(item['frequency']).lower()
            if not field or frequency not in ('annual', 'quarterly', 'ttm', 'current'):
                raise ValueError('invalid observation identity')
            if not item.get('available_at'):
                warnings.append(f'{field}: availability time missing')
                continue
            available = _timestamp(item['available_at'])
            if period > available.date() and field != 'forecast_eps_growth_percent':
                warnings.append(f'{field}: period ends after reported availability')
                continue
            if available > as_of:
                continue
            groups[(field, period, frequency, item.get('basis'))].append((available, item))
        except (KeyError, ValueError, TypeError):
            warnings.append('invalid observation identity or timestamp')
    selected = {}
    for key, candidates in groups.items():
        latest = max(x[0] for x in candidates)
        versions = [item for when, item in candidates if when == latest]
        if len(versions) > 1 and any(item != versions[0] for item in versions[1:]):
            selected[key] = _Unavailable('UNVERIFIED', 'Conflicting observations share the latest availability time.')
        else:
            selected[key] = versions[0]
    return selected, warnings


def compute_metrics(observations, *, as_of, sector='unknown', basis='consolidated'):
    """Compute an as-of fundamental snapshot from normalized observation dicts.

    Monetary amounts must already have matching currency/scale and consolidated
    basis. Observations require explicit verified semantics, source, publication
    timestamp and revision identity. EPS growth uses split-adjusted diluted EPS;
    capital expenditure must be a positive-outflow field. No stale fallback.
    """
    observations = list(observations)
    identifiers = {item.get('instrument_id') for item in observations}
    if len(identifiers) > 1:
        raise ValueError('observations must belong to one instrument and use consistent identity metadata')
    instrument_id = next(iter(identifiers), None)
    if instrument_id is not None and (not isinstance(instrument_id, str) or not instrument_id.strip()):
        raise ValueError('instrument_id must be a nonempty string')
    decision = _timestamp(as_of)
    if basis not in ('consolidated', 'standalone'):
        raise ValueError('basis must be consolidated or standalone')
    selected, warnings = _select(observations, decision)
    annual_dates = sorted({period for field, period, freq, scope in selected if freq == 'annual' and scope == basis})
    latest = annual_dates[-1] if annual_dates else None
    financial = _requires_financial_policy(sector)

    def get(field, period=None, frequency='annual'):
        if period is None:
            dates = sorted(p for f, p, freq, scope in selected if f == field and freq == frequency and scope == basis)
            if not dates:
                raise _Unavailable('MISSING', f'{field} is unavailable.')
            period = dates[-1]
        item = selected.get((field, period, frequency, basis))
        if item is None:
            if any(f == field and p == period and freq == frequency for f,p,freq,_ in selected):
                raise _Unavailable('INCOMPATIBLE_BASIS', f'{field} exists only on another reporting basis.')
            raise _Unavailable('MISSING', f'{field} missing for {period}.')
        if isinstance(item, _Unavailable):
            raise item
        if item.get('state') != 'VALID':
            raise _Unavailable('INVALID', f'{field} is not marked valid.')
        if item.get('semantics_verified') is not True or not item.get('source') or item.get('revision') is None:
            raise _Unavailable('UNVERIFIED', f'{field} semantics, source or revision is unverified.')
        try:
            value = _number(item.get('value'))
        except ValueError as exc:
            raise _Unavailable('INVALID', f'{field}: {exc}') from None
        return value, item

    def require_period():
        if latest is None:
            raise _Unavailable('INSUFFICIENT_HISTORY', 'No available annual fiscal period.')
        return latest

    def previous(period, years=1):
        try:
            return period.replace(year=period.year-years)
        except ValueError:
            raise _Unavailable('INSUFFICIENT_HISTORY', 'Comparable fiscal endpoint not available.') from None

    def inputs_for(fields, period, frequency='annual'):
        pairs = [get(field, period, frequency) for field in fields]
        _compatible([x[1] for x in pairs])
        return [x[0] for x in pairs], [x[1] for x in pairs]

    def ratio(numerator, denominator, multiplier=Decimal(1)):
        if denominator <= 0:
            raise _Unavailable('INVALID', 'Denominator must be positive.')
        return multiplier * numerator / denominator

    def calculate(name, period):
        percent = Decimal(100)
        if name in ('roe', 'roce'):
            prior = previous(period)
            if name == 'roe':
                (income, eq_end), end_rows = inputs_for(('net_income_common', 'common_equity'), period)
                eq_start, opening = get('common_equity', prior)
                _compatible(end_rows + [opening])
                return ratio(income, (eq_start + eq_end)/2, percent), end_rows + [opening]
            (ebit, assets_end, liabilities_end), end_rows = inputs_for(('ebit','total_assets','current_liabilities'), period)
            (assets_start, liabilities_start), opening = inputs_for(('total_assets','current_liabilities'), prior)
            _compatible(end_rows + opening)
            return ratio(ebit, ((assets_start-liabilities_start)+(assets_end-liabilities_end))/2, percent), end_rows+opening
        if name in ('operating_profit_margin','net_profit_margin'):
            numerator = 'operating_profit' if name == 'operating_profit_margin' else 'net_profit'
            (profit,revenue), rows = inputs_for((numerator,'revenue'), period)
            return ratio(profit,revenue,percent), rows
        if name in ('revenue_cagr','eps_growth','revenue_yoy','eps_cagr'):
            field = 'revenue' if name in ('revenue_cagr','revenue_yoy') else 'adjusted_diluted_eps'
            years = 5 if name in ('revenue_cagr','eps_cagr') else 1
            periods = [previous(period, n) for n in range(years,-1,-1)]
            pairs = [get(field,p) for p in periods]
            _compatible([x[1] for x in pairs])
            beginning, end = pairs[0][0], pairs[-1][0]
            if beginning <= 0 or (years > 1 and end <= 0):
                raise _Unavailable('INVALID', 'Growth requires a positive base and CAGR requires positive endpoints.')
            with localcontext() as ctx:
                ctx.prec = 34
                value = ((end/beginning) ** (Decimal(1)/years)-1)*percent if years > 1 else ((end-beginning)/beginning)*percent
            return value,[x[1] for x in pairs]
        if name == 'operating_cash_flow':
            value,row=get('operating_cash_flow',period)
            _compatible([row])
            return value,[row]
        if name == 'capital_expenditure':
            value,row=get('capital_expenditure_outflow',period)
            if value < 0: raise _Unavailable('INVALID','Capital expenditure outflow must be nonnegative.')
            return value,[row]
        if name == 'cash_conversion':
            (cash,profit),rows=inputs_for(('operating_cash_flow','net_profit'),period)
            return ratio(cash,profit),rows
        if name in ('debt_to_equity','debt'):
            fields=('short_term_borrowings','long_term_borrowings','current_maturities')
            if name == 'debt_to_equity': fields += ('total_equity',)
            amounts,rows=inputs_for(fields,period)
            short,long,current=amounts[:3]
            if min(short,long,current) < 0:
                raise _Unavailable('INVALID', 'Borrowing components must be nonnegative.')
            if any(not o.get('non_overlapping_components') for o in rows[:3]):
                raise _Unavailable('UNVERIFIED', 'Borrowing component overlap is unresolved.')
            debt=short+long+current
            return (ratio(debt,amounts[3]) if name=='debt_to_equity' else debt),rows
        if name == 'interest_coverage':
            (ebit,interest),rows=inputs_for(('ebit','interest_expense'),period)
            return ratio(ebit,interest),rows
        if name == 'free_cash_flow':
            (ocf,capex),rows=inputs_for(('operating_cash_flow','capital_expenditure_outflow'),period)
            if capex < 0:
                raise _Unavailable('INVALID', 'Capital expenditure outflow must be nonnegative.')
            return ocf-capex,rows
        if name == 'pe':
            price,price_row=get('price_per_share',frequency='current')
            eps,eps_row=get('diluted_ttm_eps',frequency='ttm')
            _compatible([price_row,eps_row], dimensions=('basis','currency','unit'))
            if price <= 0: raise _Unavailable('INVALID', 'Price must be positive.')
            return ratio(price,eps),[price_row,eps_row]
        if name == 'peg':
            pe,pe_rows=calculate('pe',period)
            growth,growth_row=get('forecast_eps_growth_percent',frequency='current')
            if pe <= 0 or growth <= 0: raise _Unavailable('INVALID', 'PEG requires positive P/E and forecast growth.')
            if growth_row.get('unit') != 'percent' or not growth_row.get('forecast_horizon'):
                raise _Unavailable('UNVERIFIED','Forecast growth unit or horizon is not established.')
            return pe/growth,pe_rows+[growth_row]
        if name in _OWNERSHIP:
            value,row=get(name,frequency='quarterly')
            if row.get('unit') != 'percent' or not 0 <= value <= 100:
                raise _Unavailable('INVALID', 'Ownership must be a percentage between 0 and 100.')
            denominator = 'promoter_shares' if name == 'promoter_pledging' else 'total_outstanding_shares'
            if not row.get('category_definition') or row.get('denominator_type') != denominator:
                raise _Unavailable('UNVERIFIED', f'Ownership category and denominator ({denominator}) must be explicit.')
            return value,[row]
        raise _Unavailable('UNSUPPORTED','Metric not supported.')

    def build(name, period):
        if financial and name in FINANCIAL_UNSUPPORTED:
            return _result(name,'UNSUPPORTED',period=period,reason='Vetted financial-sector policy is not configured.')
        try:
            if period is None and name not in ({'pe','peg'} | _OWNERSHIP):
                require_period()
            value,rows = calculate(name,period)
            unit = (rows[0].get('unit') if name in _CASH else None)
            effective_period = _date(rows[0]['period_end']) if name in ({'pe','peg'} | _OWNERSHIP) else period
            return _result(name,'VALID',value=value,period=effective_period,unit=unit,inputs=rows)
        except _Unavailable as exc:
            return _result(name,exc.state,period=period,reason=str(exc))
    metrics={name:build(name,latest) for name in METRICS}
    trend_fields=('revenue','net_profit','adjusted_diluted_eps','operating_cash_flow')
    trends={}
    periods = [previous(latest,n) for n in range(4,-1,-1)] if latest else []
    for field in trend_fields:
        rows=[]
        for period in periods:
            try:
                value,item=get(field,period)
                rows.append(_result(field,'VALID',value=value,period=period,unit=item.get('unit'),inputs=[item]))
            except _Unavailable as exc:
                rows.append(_result(field,exc.state,period=period,reason=str(exc)))
        trends[field]=rows
    for name in ('operating_profit_margin','net_profit_margin','roe','roce','free_cash_flow','debt','debt_to_equity'):
        trends[name]=[build(name,period) for period in periods]
    return {'instrument_id':instrument_id,'as_of':decision.isoformat(),'sector':sector,'basis':basis,'latest_annual_period':latest.isoformat() if latest else None,
            'metrics':metrics,'trends':trends,'warnings':warnings,
            'limitations':['Source field definitions and verified semantics must be established before ingestion.',
                           'No point-in-time claim where availability or revision history is incomplete.',
                           'Thresholds are provisional screening rules, not predicted returns.']}


def strict_screen(snapshot, thresholds=None, policies=None):
    """Conservative screening; a PASS requires explicit complete client policies.

    Policies: revenue_consistency='strictly_increasing'; earnings_consistency is
    'positive' or 'strictly_increasing'; margin_consistency and eps_growth_policy
    are strict minimum percentages; reasonable_pe/peg are strict ratio maxima;
    promoter_ownership/institutional_ownership are strict percentage minima;
    operating_cash_flow_policy is a strict currency minimum; freshness_max_days
    is the maximum permitted age of the newest input to each evaluated metric.
    No missing value, undefined policy or financial-sector exception can pass.
    """
    defaults={'roe_min':Decimal('15'),'roce_min':Decimal('15'),'revenue_cagr_min':Decimal('10'),
              'debt_to_equity_max':Decimal('1'),'interest_coverage_min':Decimal('3'),
              'free_cash_flow_min':Decimal('0')}
    if thresholds:
        unknown=set(thresholds)-set(defaults)
        if unknown: raise ValueError('unknown threshold: '+', '.join(sorted(unknown)))
        defaults.update({k:_number(v) for k,v in thresholds.items()})
    if (defaults['roe_min'] != 15 or defaults['free_cash_flow_min'] != 0
        or not 15 <= defaults['roce_min'] <= 20
        or not 10 <= defaults['revenue_cagr_min'] <= 15
        or not Decimal('0.5') <= defaults['debt_to_equity_max'] <= 1
        or not 3 <= defaults['interest_coverage_min'] <= 5):
        raise ValueError('threshold outside agreed provisional client ranges')
    limits={'roe':('gt','roe_min'),'roce':('gt','roce_min'),'revenue_cagr':('gt','revenue_cagr_min'),
            'debt_to_equity':('lt','debt_to_equity_max'),'interest_coverage':('gt','interest_coverage_min'),
            'free_cash_flow':('gt','free_cash_flow_min')}
    criteria=[]
    for metric,(comparison,threshold) in limits.items():
        item=snapshot['metrics'][metric]
        state=item['state']
        passed=None
        if state == 'VALID':
            value=_number(item['value']); bound=defaults[threshold]
            passed=value>bound if comparison=='gt' else value<bound
        criteria.append({'metric':metric,'state':state,'passed':passed,'operator':comparison,
                         'threshold':str(defaults[threshold]),'value':item['value'],'reason':item['reason']})
    # These client requirements need an approved policy before a strict pass.
    policy_names=['revenue_consistency','earnings_consistency','eps_growth_policy','margin_consistency',
           'reasonable_pe','reasonable_peg','promoter_ownership','institutional_ownership',
           'operating_cash_flow_policy','freshness_max_days']
    policies = policies or {}
    unknown=set(policies)-set(policy_names)
    if unknown: raise ValueError('unknown policy: '+', '.join(sorted(unknown)))
    unset=[name for name in policy_names if name not in policies or policies[name] is None]
    decision=_timestamp(snapshot['as_of'])
    age_days = _number(policies['freshness_max_days']) if 'freshness_max_days' not in unset else None
    if age_days is not None and age_days <= 0:
        raise ValueError('freshness_max_days must be positive')

    def is_fresh(items):
        if age_days is None: return False
        if any(not item.get('inputs') for item in items): return False
        # Historical trend and opening-balance inputs are intentionally old.
        # Check the latest fiscal observation per input field, rather than
        # treating the oldest required history as a stale current filing.
        newest = {}
        for item in items:
            for entry in item['inputs']:
                key=entry['field']
                rank=(_date(entry['period_end']),_timestamp(entry['available_at']))
                if key not in newest or rank > newest[key]:
                    newest[key]=rank
        for _, available in newest.values():
            if Decimal(str((decision-available).total_seconds())) > age_days * 86400:
                return False
        return True

    def append_policy(name, items, mode, bound=None):
        states=[item['state'] for item in items]
        reason=''
        verdict=None
        if any(state!='VALID' for state in states):
            state='UNSUPPORTED' if 'UNSUPPORTED' in states else 'UNAVAILABLE'
            reason='One or more inputs are unavailable or unsupported.'
        elif not is_fresh(items):
            state='STALE_OR_UNVERIFIED'
            reason='Freshness policy unset or input age exceeds its limit.'
        else:
            refs=[i for row in items for i in row.get('inputs',[])]
            if len(items)>1 and any(len({r.get(k) for r in refs})!=1 or refs[0].get(k) is None for k in ('basis','unit','currency','frequency')):
                state='INCOMPATIBLE_BASIS'
                reason='Trend observations have incompatible dimensions.'
            else:
                numbers=[_number(item['value']) for item in items]
                state='VALID'
                if mode=='increasing': verdict=all(b>a for a,b in zip(numbers,numbers[1:]))
                elif mode=='all_gt': verdict=all(v>bound for v in numbers)
                elif mode=='lt': verdict=numbers[0]<bound
                else: verdict=numbers[0]>bound
        criteria.append({'metric':name,'state':state,'passed':verdict,'operator':mode,
                         'threshold':str(bound) if bound is not None else None,
                         'value':items[-1]['value'] if items else None,'reason':reason})

    trend_specs={'revenue_consistency':('revenue',('strictly_increasing',)),
                 'earnings_consistency':('net_profit',('positive','strictly_increasing'))}
    for name,(metric,allowed) in trend_specs.items():
        if name in unset: continue
        if policies[name] not in allowed: raise ValueError('unsupported '+name+' policy')
        items=snapshot['trends'][metric]
        if len(items)!=5:
            criteria.append({'metric':name,'state':'INSUFFICIENT_HISTORY','passed':None,'operator':policies[name],
                             'threshold':None,'value':None,'reason':'Five comparable annual observations required.'})
        else:
            append_policy(name,items,'increasing' if policies[name]=='strictly_increasing' else 'all_gt',Decimal(0))
    if 'margin_consistency' not in unset:
        bound=_number(policies['margin_consistency'])
        for margin in ('operating_profit_margin','net_profit_margin'):
            items=snapshot['trends'][margin]
            if len(items)!=5:
                criteria.append({'metric':margin+'_trend','state':'INSUFFICIENT_HISTORY','passed':None,
                                 'operator':'all_gt','threshold':str(bound),'value':None,
                                 'reason':'Five comparable annual observations required.'})
            else: append_policy(margin+'_trend',items,'all_gt',bound)
    metric_specs={'eps_growth_policy':('eps_growth','gt'),'reasonable_pe':('pe','lt'),
                  'reasonable_peg':('peg','lt'),'promoter_ownership':('promoter_holding','gt'),
                  'institutional_ownership':('institutional_ownership','gt'),
                  'operating_cash_flow_policy':('operating_cash_flow','gt')}
    for policy,(metric,mode) in metric_specs.items():
        if policy not in unset:
            append_policy(policy,[snapshot['metrics'][metric]],mode,_number(policies[policy]))
    # Configured threshold metrics must also be fresh; a stale passing value
    # cannot satisfy eligibility.
    for criterion in criteria[:len(limits)]:
        item=snapshot['metrics'][criterion['metric']]
        if criterion['passed'] is not None and not is_fresh([item]):
            criterion.update(state='STALE_OR_UNVERIFIED',passed=None,reason='Freshness policy unset or exceeded.')
    valid=sum(c['passed'] is not None for c in criteria)
    if any(c['passed'] is False for c in criteria): verdict='FAIL'
    elif any(c['state']=='UNSUPPORTED' for c in criteria): verdict='UNSUPPORTED'
    elif unset or any(c['passed'] is None for c in criteria): verdict='INSUFFICIENT'
    else: verdict='PASS'
    return {'verdict':verdict,'criteria':criteria,'policy_unset':unset,'evaluated_criteria':valid,
            'total_configured_criteria':len(criteria),'limitation':'Policies are configurable assumptions, not return predictions.'}


def rank_quality(snapshot, *, thresholds=None, policies=None, weights=None, minimum_coverage=None):
    """Transparent proposed weighted score, with no per-company reweighting.

    Missing or invalid criteria contribute zero to a conservative lower-bound
    score; applicable coverage is reported separately. No score is available
    until all criterion policies and an explicit minimum coverage are supplied.
    Scores are not probabilities or calibrated evidence of investment returns.
    """
    categories={
        'profitability':('roe','roce','operating_profit_margin_trend','net_profit_margin_trend'),
        'growth':('revenue_cagr','revenue_consistency','earnings_consistency','eps_growth_policy'),
        'strength':('debt_to_equity','interest_coverage','free_cash_flow','operating_cash_flow_policy'),
        'valuation':('reasonable_pe','reasonable_peg'),
        'ownership':('promoter_ownership','institutional_ownership'),
    }
    configured={'profitability':Decimal('0.25'),'growth':Decimal('0.25'),
                'strength':Decimal('0.25'),'valuation':Decimal('0.15'),'ownership':Decimal('0.10')}
    if weights is not None:
        if set(weights)!=set(categories): raise ValueError('all five category weights are required')
        configured={k:_number(v) for k,v in weights.items()}
    if any(x<=0 for x in configured.values()) or sum(configured.values())!=1:
        raise ValueError('positive category weights must sum exactly to one')
    if minimum_coverage is None:
        return {'state':'UNAVAILABLE','score':None,'coverage':None,'data_completeness':None,
                'eligibility':None,'reason':'An explicit minimum coverage policy is required.',
                'weights':{k:str(v) for k,v in configured.items()}}
    minimum=_number(minimum_coverage)
    if not 0 < minimum <= 1: raise ValueError('minimum coverage must be in (0, 1]')
    result=strict_screen(snapshot,thresholds=thresholds,policies=policies)
    if result['policy_unset']:
        return {'state':'UNAVAILABLE','score':None,'coverage':None,'data_completeness':None,
                'eligibility':result['verdict'],'policy_unset':result['policy_unset'],
                'reason':'All scoring and freshness policies must be explicitly configured.',
                'weights':{k:str(v) for k,v in configured.items()}}
    if (_requires_financial_policy(snapshot.get('sector'))
        or any(item['state']=='UNSUPPORTED' for item in result['criteria'])):
        return {'state':'UNSUPPORTED','score':None,'coverage':None,'data_completeness':None,
                'eligibility':'UNSUPPORTED','reason':'No approved sector-specific scoring profile.',
                'weights':{k:str(v) for k,v in configured.items()}}
    criteria={x['metric']:x for x in result['criteria']}
    score=Decimal(0); covered=Decimal(0); observed=0; details=[]
    for category, names in categories.items():
        per_criterion=configured[category]/len(names)
        for name in names:
            criterion=criteria.get(name)
            verdict=criterion.get('passed') if criterion else None
            if verdict is not None:
                covered+=per_criterion
                observed+=1
                if verdict: score+=per_criterion
            details.append({'category':category,'criterion':name,'weight':str(per_criterion),
                            'state':criterion.get('state') if criterion else 'UNAVAILABLE',
                            'passed':verdict})
    state='VALID' if covered >= minimum else 'INSUFFICIENT'
    return {'state':state,'score':str(score*100) if state=='VALID' else None,
            'coverage':str(covered),'data_completeness':str(Decimal(observed)/len(details)),
            'eligibility':result['verdict'],'minimum_coverage':str(minimum),
            'weights':{k:str(v) for k,v in configured.items()},'criteria':details,
            'reason':'Fixed-weight lower bound; missing criteria contribute zero; not a probability.'}
