"""Generate compact traceability indexes for M0; reports remain authoritative."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
out = root / 'reports' / 'M0'
baseline = [
    'NIFTY 500 universe', 'Authorized Indian data source', 'Continuous chart-free screening',
    '5m, 15m, 1h and daily candles', 'SMA 5/20 and short-term states', 'Bullish and bearish 5/20 crosses',
    'SMA 50/200 and long-term states', 'Bullish and bearish 50/200 crosses', 'Volume confirmation',
    'Profitability and growth fundamentals', 'Strength, cash flow, valuation and ownership',
    'Fundamental eligibility and technical opportunity display',
]
expansions = ['Instrument universe management', 'Historical market data', 'Live market data',
              'Candle construction', 'Technical indicators', 'Volume confirmation', 'Fundamental acquisition',
              'Fundamental metrics', 'Sector-aware screening', 'Fundamental scoring', 'Fundamental trends',
              'Opportunity fusion', 'Multi-timeframe strategy profiles', 'Explainability', 'Alerting',
              'Dashboard', 'Search filtering and ranking', 'Backtesting and replay', 'Observability']
gates = [
    ('PASS','Workspace audited','01'), ('PASS','Baseline requirements mapped','02,04'),
    ('PASS','Enhancements distinguished','03,04'), ('PARTIAL','Instrument mapping','05,06'),
    ('PARTIAL','Live capacity','05,06'), ('PARTIAL','Historical coverage','05,06'),
    ('BLOCKED','Fundamental coverage','05,06,07'), ('PASS','Cost and licensing assessment','07'),
    ('PASS','Technical mathematics','08'), ('PASS','Metric dictionary','09'),
    ('PASS','Sector exceptions','08,09'), ('PASS','Domain models','11'),
    ('PASS','Architecture and adapters','10,12'), ('PASS','Temporal correctness design','08,15,16'),
    ('PARTIAL','Feasibility prototypes','17'), ('PARTIAL','Full synthetic baseline','18'),
    ('PASS','Security and reliability design','15'), ('PASS','Roadmap','20'),
    ('PASS','Client questionnaire','21'), ('PASS','Evidence-backed verdict','22')]
requirements = {'counting_note':'12 grouped baseline capability groups; 19 overlapping proposed FR groups; see 02 and 04 for detailed acceptance criteria',
                'baseline':[{'id':f'B{i:02}', 'description':v, 'acceptance_reference':'02_CLIENT_REQUIREMENTS_SPECIFICATION.md'} for i,v in enumerate(baseline,1)],
                'expansions':[{'id':f'FR-{i:02}', 'description':v, 'status':'proposed except baseline overlap', 'trace_reference':'04_REQUIREMENTS_TRACEABILITY_MATRIX.md'} for i,v in enumerate(expansions,1)],
                'client_questions':20}
gate_data = {'verdict':'BLOCKED BY DATA ACCESS', 'gates':[{'id':f'G{i:02}', 'status':s, 'description':d, 'report_numbers':r.split(',')} for i,(s,d,r) in enumerate(gates,1)]}
evidence = {'date':'2026-12-02', 'timezone':'Asia/Kolkata', 'source_request':'User attachment; see conversation',
            'workspace_audit':'01_WORKSPACE_AND_ENVIRONMENT_AUDIT.md', 'provider_sources':'provider_evidence.json',
            'provider_research':'05_DATA_PROVIDER_RECONNAISSANCE.md', 'test_command':'python -m unittest discover -s prototypes -p test_*.py -v',
            'test_result':'3 tests passed, 0.001s reported', 'benchmark_command':'python prototypes/benchmark.py',
            'benchmark_result':'18_PERFORMANCE_BASELINE.md', 'limitations':['No authenticated API calls','No live observations','No client acceptance','No actual full-system benchmark','No provider licensing clearance'],
            'git':'Workspace was not a Git repository; no commit created'}
for name, data in [('requirements.json', requirements), ('acceptance_gates.json',gate_data), ('evidence_manifest.json',evidence)]:
    (out/name).write_text(json.dumps(data, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
