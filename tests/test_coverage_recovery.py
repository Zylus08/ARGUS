from argus.coverage import audit


def observation(field, value, year=2024, **extra):
    return {'instrument_id':'x','field':field,'value':value,'state':'VALID','frequency':'annual',
            'basis':'consolidated','period_end':f'{year}-03-31','unit':'INR crore','currency':'INR',
            'available_at':None,'revision':0,'endpoint':'fixture','semantics_verified':True, **extra}


def row(metric, observations, sector='industrial'):
    result=audit([{'id':'x','sector':sector,'mode':'SYNTHETIC'}], observations)
    return next(r for r in result['rows'] if r['metric']==metric)


def test_margin_valid_negative_earnings_and_invalid_denominator():
    assert row('net_margin',[observation('net_profit',-2), observation('revenue',10)])['computability']=='COMPUTABLE'
    assert row('net_margin',[observation('net_profit',2), observation('revenue',0)])['computability']=='INVALID_INPUTS'


def test_five_observations_not_six_and_nonpositive_cagr():
    five=[observation('revenue',100,y) for y in range(2020,2025)]
    assert row('revenue_cagr',five)['computability']=='INSUFFICIENT_HISTORY'
    six=[observation('revenue',100,y) for y in range(2019,2025)]
    assert row('revenue_cagr',six)['computability']=='COMPUTABLE'
    six[0]['value']=-1
    assert row('revenue_cagr',six)['computability']=='INVALID_INPUTS'


def test_basis_revision_and_pit():
    mixed=[observation('net_profit',2),observation('revenue',10,basis='standalone')]
    assert row('net_margin',mixed)['computability']=='INCOMPATIBLE_BASIS'
    revised=[observation('revenue',10),observation('revenue',11,revision=1)]
    assert row('revenue_cagr',revised)['point_in_time_eligible'] is False
    values=[observation('net_profit',2),observation('revenue',10),observation('revenue',11,revision=1)]
    assert row('net_margin',values)['computability']=='UNVERIFIED_SEMANTICS'


def test_sector_and_unknown_semantics():
    obs=[observation('net_profit',2),observation('revenue',10)]
    assert row('net_margin',obs,sector='bank')['computability']=='UNSUPPORTED'
    obs[0]['semantics_verified']=False
    assert row('net_margin',obs)['computability']=='UNVERIFIED_SEMANTICS'
    assert row('roe',[observation('net_profit',2),observation('equity',10)])['computability']=='UNVERIFIED_SEMANTICS'


def test_missing_and_invalid_inputs():
    assert row('free_cash_flow',[observation('operating_cash_flow',10)])['computability']=='MISSING_INPUTS'
    assert row('pe',[observation('pe',-4)])['computability']=='INVALID_INPUTS'
    assert row('promoter_holding',[observation('promoter_holding',101)])['computability']=='INVALID_INPUTS'
    assert row('revenue_cagr',[observation('revenue',3,period_end='not-a-date')])['computability']=='INVALID_INPUTS'
