"""Resume missing slots without changing frozen requests or inference settings."""
import concurrent.futures
import hashlib
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path
import run_eval as runner

HERE=Path(__file__).resolve().parent


def run(case,repeat,key):
    dest=HERE/'responses'/(case['case_id']+'__r'+str(repeat)+'.json')
    if dest.exists():return json.loads(dest.read_text())
    receipt=HERE/'resume_attempts'/(case['case_id']+'__r'+str(repeat)+'.json')
    if receipt.exists():raise RuntimeError('Unresolved resume attempt requires explicit audit')
    attempt={'case_id':case['case_id'],'repeat':repeat,'started_utc':datetime.now(timezone.utc).isoformat(),
             'request_sha256':case['request_sha256'],'status':'started','phase':'resume_20261107'}
    runner.dump(receipt,attempt)
    result=runner.run_one(case,repeat,key)
    attempt.update(status='response_recorded',finished_utc=datetime.now(timezone.utc).isoformat(),
                   response_file_sha256=hashlib.sha256(dest.read_bytes()).hexdigest())
    runner.dump(receipt,attempt)
    return result


if __name__=='__main__':
    key=sys.stdin.readline().strip()
    if not key:raise SystemExit('API key required on stdin')
    protocol=json.loads((HERE/'protocol.json').read_text())
    frozen=json.loads((HERE/'runner_receipt.json').read_text())
    if hashlib.sha256((HERE/'run_eval.py').read_bytes()).hexdigest()!=frozen['script_sha256']:
        raise RuntimeError('Frozen runner changed')
    if hashlib.sha256((HERE/'protocol.json').read_bytes()).hexdigest()!=frozen['protocol_sha256']:
        raise RuntimeError('Frozen protocol changed')
    jobs=[(c,r) for c in protocol['cases'] for r in range(1,protocol['repeats']+1)]
    random.Random(protocol['execution_order_seed']).shuffle(jobs)
    for offset in range(0,len(jobs),20):
        batch=jobs[offset:offset+20]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda job:run(job[0],job[1],key),batch))
        invalid=sum(not r.get('valid') for r in results)
        print(json.dumps({'block_offset':offset,'block_size':len(results),'invalid':invalid}),flush=True)
        if len(results)==20 and invalid>2:
            runner.dump(HERE/'pause_receipt.json',{'reason':'More than 10% invalid in fixed block','offset':offset,'invalid':invalid})
            break
    runner.summarize()
