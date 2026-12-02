"""Compact evidence for M2.1, with unexecuted requirements left open."""
import json
from pathlib import Path
from argus.artifacts import write_json

p=Path('reports/M2_1')
read=lambda name:json.loads((p/name).read_text(encoding='utf-8'))
one,two=read('run1/streaming.json'),read('run2/streaming.json')
assert one['output_hash']==two['output_hash'] and one['streaming_updates']==two['streaming_updates']==20000
names=['Numerical engine and references','Automatic continuity','Session-aware streaming aggregation','Signal persistence','Corrections and retractions','Restart recovery','Scanner and CLI','Full-universe bootstrap','Full-universe streaming','Adversarial streaming','Replay and interrupted equivalence','Regression performance security']
states=['PASS','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PASS','PARTIAL','PARTIAL','PARTIAL','PARTIAL']
write_json(p,'acceptance_gates.json',{'verdict':'TECHNICAL INTELLIGENCE INCOMPLETE','gates':[{'id':f'A{i:02}','name':n,'status':s} for i,(n,s) in enumerate(zip(names,states),1)]})
write_json(p,'streaming_run1.json',one); write_json(p,'streaming_run2.json',two)
write_json(p,'performance_results.json',{'run1':one,'run2':two,'measurement':'repo.process wall time includes SQLite persistence; concurrent processes; not exchange or network latency'})
write_json(p,'restart_equivalence.json',{'status':'PARTIAL','full_universe':'database reopened and row counts checked; interrupted vs uninterrupted equivalence NOT TESTED','targeted':'tests/test_technical_repository.py tests restart reconstruction, idempotence and corrections'})
write_json(p,'adversarial_results.json',{'status':'PARTIAL','tests':['tests/test_scanner_continuity.py','tests/test_aggregation.py','tests/test_technical_repository.py','tests/test_integrated_adversarial.py'],'full_universe_adversarial_workload':'NOT EXECUTED','correction_demo':{'data_mode':'SYNTHETIC','status':'REBUILT','retractions':3,'active_opportunities':0}})
write_json(p,'test_accounting.json',{'command':"python -m pytest -q -k 'not test_api_fixture_and_routes'",'passed':70,'deselected':1,'subtests_passed':3,'deselection':'prior independently reproduced socketpair/asyncio restriction','m0_reference_tests_passed':3,'full_suite_passed':False})
write_json(p,'external_qualifications.json',{'E01':'PARTIAL: injected lifecycle boundary; no official protobuf decoder or complete Upstox WebSocket','E02':'BLOCKED: no authorized live test','E03':'BLOCKED: socketpair restriction','E04':'BLOCKED: clean installation not verified','E05':'BLOCKED: usage rights not cleared'})
write_json(p,'generated_signal_examples.json',read('run1/examples.json'))
