"""Execute a full-universe synthetic fundamental screen and ranking audit."""
from collections import Counter
import argparse
import json
import time

from argus.artifacts import write_json
from argus.financial_fixtures import SYNTHETIC_AS_OF, SYNTHETIC_SCREENING_POLICIES, synthetic_universe
from argus.fundamental import compute_metrics, rank_quality, strict_screen


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--count',type=int,default=500)
    parser.add_argument('--output',default='reports/FINAL')
    args=parser.parse_args()
    start=time.perf_counter()
    universe=synthetic_universe(args.count)
    verdicts=Counter(); scores=Counter(); metric_states=Counter(); variants=Counter()
    sample=None
    for instrument in universe:
        snapshot=compute_metrics(instrument['observations'],as_of=SYNTHETIC_AS_OF,sector=instrument['sector'])
        screen=strict_screen(snapshot,policies=SYNTHETIC_SCREENING_POLICIES)
        ranking=rank_quality(snapshot,policies=SYNTHETIC_SCREENING_POLICIES,minimum_coverage='0.9')
        verdicts[screen['verdict']]+=1
        scores[ranking['state']]+=1
        variants[instrument['variant']]+=1
        metric_states.update(f"{name}:{metric['state']}" for name,metric in snapshot['metrics'].items())
        if instrument['variant']=='complete' and sample is None:
            sample={'instrument_id':instrument['instrument_id'],'metrics':snapshot['metrics'],
                    'screen':screen,'ranking':ranking}
    result={'data_mode':'SYNTHETIC','as_of':SYNTHETIC_AS_OF,'instrument_count':len(universe),
            'strict_verdicts':dict(verdicts),'ranking_states':dict(scores),'variants':dict(variants),
            'metric_states':dict(metric_states),'elapsed_seconds':round(time.perf_counter()-start,3),
            'sample':sample,'limitations':['Fixtures and assumptions are synthetic and not client-approved.',
            'No authentic financial data, company coverage, provider access or prediction validity is asserted.',
            'Ranking uses proposed fixed weights and supplied coverage floor, not calibrated probabilities.']}
    write_json(args.output,'FINANCIAL_FIXTURE_EVIDENCE.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='sample'},indent=2))


if __name__=='__main__': main()
