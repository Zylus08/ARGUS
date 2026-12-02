"""Write compact evidence for actual runs, retaining unresolved gate states."""
import json
from pathlib import Path
from argus.artifacts import write_json

p=Path('reports/M1_2')
load=lambda f:json.loads((p/f).read_text(encoding='utf-8'))
one,two=load('run1/result.json'),load('run2/result.json')
a,b=load('run1/warmup_audit.json'),load('run2/warmup_audit.json')
assert a==b
assert all(one[k]==two[k] for k in ('instruments','contexts','ready_contexts','inserted','rejected','duplicates','reconciliation_counts'))
write_json(p,'integrated_run1.json',one)
write_json(p,'integrated_run2.json',two)
write_json(p,'warmup_audit.json',{'data_mode':'SYNTHETIC','calendar':'fixture-v1, unverified','identical_across_runs':True,'contexts':a['contexts']})
write_json(p,'financial_coverage.json',{'status':'PARTIAL','synthetic_run': 'empty input observations; all actual company coverage unknown', 'details':'run1/financial_coverage.json'})
write_json(p,'adversarial_results.json',{'status':'PARTIAL','automated_tests':2,'command':'python -m pytest -q tests/test_integrated_adversarial.py','tested':['duplicate','missing eligible bar','invalid OHLC','provisional revision','provider interruption'], 'remaining':['missing and negative volume','incompatible adjustment','invalid session','mapping ambiguity','mixed financial basis','artifact and persistence failure through integrated path']})
names=['Historical evidence preserved','Canonical integration path','Session-aware dataset','Continuity audit all contexts','Two complete provider-integrated runs','Adversarial integration','Financial contracts and coverage','Preflight paths','Mathematical reference','Resource and security','Full regression and performance','API and clean install']
states=['PASS','PARTIAL','PASS','PASS','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','BLOCKED']
write_json(p,'acceptance_gates.json',{'verdict':'ENGINEERING FOUNDATION INCOMPLETE','gates':[{'id':f'C{i:02}','name':n,'status':s} for i,(n,s) in enumerate(zip(names,states),1)]})
write_json(p,'original_gate_reconciliation.json',{'m1':'../M1_1/original_m1_gates.json','m1_1':'../M1_1/recovery_gates.json','note':'Original matrices preserved; C03 and C04 now pass, other historical obligations require independent reassessment and are not automatically closed.'})
write_json(p,'test_accounting.json',{'m0_reference_passed':3,'pytest_passed':40,'pytest_deselected':1,'subtests_passed':3,'deselection':'API test blocked by independent socketpair and asyncio timeouts in M1.1', 'command':"python -m pytest -q -k 'not test_api_fixture_and_routes'",'full_suite_passed':False})
write_json(p,'external_blockers.json',{'api_transport':'independent socketpair and asyncio timeouts in M1.1','clean_install':'offline cache contained no FastAPI wheel; clean environment not validated','authentic_data':'no authorized calls; credentials, coverage and rights unverified'})
write_json(p,'evidence_manifest.json',{'run1':'run1/result.json','run2':'run2/result.json','audits':'warmup_audit.json','tests':'test_accounting.json','prior':'../M1_1/','financial':'financial_coverage.json'})
