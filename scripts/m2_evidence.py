"""Create a conservative M2 evidence index; no live verification is implied."""
import json
from pathlib import Path
from argus.artifacts import write_json

p=Path('reports/M2'); p.mkdir(parents=True,exist_ok=True)
names=['Evidence preserved','Technical foundation closure','Historical bootstrap','SMA correctness','Crossover correctness',
       'Volume correctness','Multi-timeframe scanner','Opportunity engine','Event persistence','Correction handling',
       'Replay determinism','Restart recovery','Live adapter contracts','Technical service integration',
       'Full-universe integration','Performance evidence','Technical security','Regression accounting',
       'Carry-forward ledger','Authentic live validation']
states=['PASS','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','BLOCKED',
        'PARTIAL','BLOCKED','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PASS','BLOCKED']
write_json(p,'acceptance_gates.json',{'verdict':'TECHNICAL INTELLIGENCE INCOMPLETE','gates':[{'id':f'T{i:02}','name':n,'status':s} for i,(n,s) in enumerate(zip(names,states),1)]})
write_json(p,'carry_forward_obligations.json',{'M3':['non-income fundamentals normalization','statement compatibility','financial coverage and provider preflight'],
    'release':['actual HTTP transport','clean installation','dependency vulnerability review','cross-module security','authentic full-universe validation'],
    'external':['authorized data access','live subscription testing','written market-data usage rights'],
    'technical':['adversarial ingestion closure','session-aware live candle builder','complete streaming replay','correction and retraction','restart recovery','complete live protocol and decoding','signal service and performance measurement']})
write_json(p,'test_accounting.json',{'command':"python -m pytest -q -k 'not test_api_fixture_and_routes'",'passed':48,'deselected':1,'subtests_passed':3,
    'reason':'API test blocked by previously isolated Windows socketpair and asyncio timeout; complete suite not passed'})
write_json(p,'numerical_correctness.json',{'status':'PARTIAL','tests':'tests/test_technical_engine.py','verified':'incremental SMA versus independent batch random data, equality transitions and RVOL boundaries','limitations':['session continuity is caller-supplied','correction and restart not validated']})
write_json(p,'technical_adversarial_results.json',{'status':'PARTIAL','tests':['tests/test_integrated_adversarial.py','tests/test_technical_engine.py'],'remaining':['revision reconstruction and retractions','complete live-event/candle path','full technical adversarial workload']})
write_json(p,'provider_contract_status.json',{'live':'NOT_IMPLEMENTED','boundary':'injected transport lifecycle only','protobuf':'NOT_IMPLEMENTED','authentic_access':'UNVERIFIED','rights':'UNVERIFIED'})
write_json(p,'replay_run1.json',{'status':'PARTIAL','evidence':'tests/test_technical_replay.py','scope':'201-record synthetic deterministic replay; not full universe'})
write_json(p,'replay_run2.json',{'status':'PARTIAL','evidence':'tests/test_technical_replay.py','scope':'same test independently repeats replay and compares event hash'})
if (p/'run1/result.json').exists():
    result=json.loads((p/'run1/result.json').read_text(encoding='utf-8'))
    write_json(p,'universe_technical_audit.json',result)
    write_json(p,'performance_results.json',result)
    write_json(p,'sample_technical_signals.json',json.loads((p/'run1/sample_technical_signals.json').read_text(encoding='utf-8')))
else:
    write_json(p,'universe_technical_audit.json',{'status':'INCOMPLETE'})
    write_json(p,'performance_results.json',{'status':'INCOMPLETE'})
write_json(p,'evidence_manifest.json',{'gate_scorecard':'acceptance_gates.json','technical_tests':'tests/test_technical_engine.py','replay_tests':'tests/test_technical_replay.py','prior_milestones':'../M1_2/','universe':'run1/result.json'})
