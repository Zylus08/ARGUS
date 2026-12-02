"""Exercise financial calculations over a labelled synthetic universe."""
from collections import Counter
from datetime import datetime
import json
import tempfile
import time
from pathlib import Path
from argus.artifacts import write_json
from argus.financial_fixtures import synthetic_universe, SYNTHETIC_AS_OF
from argus.fundamental import compute_metrics, strict_screen
from argus.storage import Store


def main():
    start=time.perf_counter()
    cases=synthetic_universe(500)
    verdicts=Counter(); by_metric={}; stored=0
    with tempfile.TemporaryDirectory(prefix='argus-fin-') as tmp:
        with Store(Path(tmp)/'financial.sqlite') as db:
            for case in cases:
                snapshot=compute_metrics(case['observations'],as_of=SYNTHETIC_AS_OF,sector=case['sector'])
                screen=strict_screen(snapshot)
                verdicts[screen['verdict']]+=1
                for name,result in snapshot['metrics'].items():
                    by_metric.setdefault(name,Counter())[result['state']]+=1
                record={**snapshot,'instrument_id':case['id'],'data_mode':'SYNTHETIC','screen':screen}
                with db.transaction(): db.put_record('fundamental_snapshot',case['id'],record)
                stored+=1
            assert db.db.execute("SELECT COUNT(*) FROM records WHERE kind='fundamental_snapshot'").fetchone()[0]==500
    result={'data_mode':'SYNTHETIC','instruments':len(cases),'stored_snapshots':stored,
            'verdicts':dict(verdicts),'metric_states':{k:dict(v) for k,v in by_metric.items()},
            'elapsed_seconds':round(time.perf_counter()-start,3),
            'limitations':['fixture values are not actual financial data','client policies unset',
                           'no authorized provider coverage','no full product integration or live data']}
    write_json('reports/FINAL','financial_fixture_results.json',result)
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
