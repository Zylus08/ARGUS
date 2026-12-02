"""Refresh the resumable closure state from the current gate matrix."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
STATE=ROOT/'reports/FINAL/EXECUTION_STATE.json'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--work',required=True)
    parser.add_argument('--next',required=True)
    parser.add_argument('--completed',action='append',default=[])
    parser.add_argument('--evidence',action='append',default=[])
    args=parser.parse_args()
    gates=json.loads((ROOT/'reports/FINAL/FINAL_ACCEPTANCE_GATES.json').read_text(encoding='utf-8'))['gates']
    old=json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else {}
    state={'current_git_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
           'updated_at':datetime.now(timezone.utc).isoformat(),
           'acceptance_counts':dict(Counter(x['status'] for x in gates)),
           'outstanding_engineering_gates':[{'id':x['id'],'requirement':x['requirement'],'status':x['status']}
                                            for x in gates if x['status'] in ('PARTIAL','FAIL')],
           'external_blockers':[{'id':x['id'],'requirement':x['requirement'],'detail':x['evidence_or_limitation']}
                                for x in gates if x['status']=='BLOCKED'],
           'current_work_package':args.work,
           'completed_tasks':list(dict.fromkeys(old.get('completed_tasks',[])+args.completed)),
           'actual_test_evidence':list(dict.fromkeys(old.get('actual_test_evidence',[])+args.evidence)),
           'next_executable_task':args.next,
           'note':'SHA is HEAD at the time of this state update; inspect git status for uncommitted work.'}
    STATE.write_text(json.dumps(state,indent=2)+'\n',encoding='utf-8')
    print(f"Updated {STATE}: {state['acceptance_counts']}")


if __name__=='__main__': main()
