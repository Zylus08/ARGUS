"""Summarize observed M1.1 evidence without upgrading unverified gates."""
import json
from pathlib import Path
from argus.artifacts import write_json

p=Path('reports/M1_1')
old=json.loads(Path('reports/M1/acceptance_gates.json').read_text(encoding='utf-8'))
after=['PASS','PARTIAL','PARTIAL','PARTIAL','PASS','PASS','PASS','PASS','PASS','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','BLOCKED','PARTIAL','PARTIAL','PARTIAL','PARTIAL','BLOCKED','BLOCKED','BLOCKED','BLOCKED','BLOCKED']
write_json(p,'original_m1_gates.json',{'gates':[{'id':g['id'],'name':g['name'],'before':g['status'],'after':s} for g,s in zip(old['gates'],after)]})
names=['Baseline preservation','Failure reproduction','Artifact generation','Resource lifecycle','Packaging reproducibility','Temporal calendar','Warm-up integrity','Provider integration','Financial contracts','Financial coverage','Preflight','Numerical references','Clean synthetic integration','Adversarial integration','Restart recovery','API service correctness','API transport','Security','Performance evidence','Git reproducibility']
states=['PASS','PARTIAL','PARTIAL','PARTIAL','BLOCKED','PASS','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','PARTIAL','BLOCKED','PARTIAL','PARTIAL','PARTIAL']
write_json(p,'recovery_gates.json',{'gates':[{'id':f'R{i:02}','name':n,'status':s} for i,(n,s) in enumerate(zip(names,states),1)]})
write_json(p,'test_accounting.json',{'m0_passed':3,'m1_1_passed':36,'m1_1_deselected':1,'subtests_passed':3,'deselection':'API test blocked by independently reproduced socketpair and asyncio timeout','command':"python -m pytest -q -k 'not test_api_fixture_and_routes'",'full_suite':'not passed; transport blocked'})
write_json(p,'external_blockers.json',{'broker_credentials':'not used','authentic_coverage':'unverified','usage_rights':'unresolved','network_or_sockets':'socketpair and asyncio independently timed out','offline_wheels':'no FastAPI wheel found with pip --no-index'})
write_json(p,'warmup_continuity_audit.json',{'status':'PARTIAL','source':'tests/test_temporal.py','full_universe':'not performed','fixture_calendar':'synthetic, unverified'})
write_json(p,'financial_coverage.json',{'status':'PARTIAL','source':'04_PROVIDER_AND_FINANCIAL_COVERAGE.md','real_data':'not tested','point_in_time':'unverified'})
perf=json.loads((p/'synthetic/performance_results.json').read_text(encoding='utf-8'))
write_json(p,'performance_results.json',perf)
write_json(p,'synthetic_integration_results.json',{'status':'PARTIAL','results':perf,'reason':'201 counts are not session-aware, provider pipeline not exercised and HTTP skipped'})
write_json(p,'evidence_manifest.json',{'diagnostics':'environment_diagnostics.json','benchmark':'synthetic/performance_results.json','tests':'test_accounting.json','limitations':'07_ACCEPTANCE_GATES.md','prior_evidence':'../M1/'})
