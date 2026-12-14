"""Fixed 72-call Flash Batch run; one job active, durable reservations, no retries."""
import argparse
import fcntl
import json
import math
import random
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
import preflight as pre
from pilot import validate_response

HERE=Path(__file__).resolve().parent
MODEL='gemini-3.8-flash'
CAP=16384
TERMINAL={'JOB_STATE_SUCCEEDED','JOB_STATE_FAILED','JOB_STATE_CANCELLED','JOB_STATE_EXPIRED'}

def now():return datetime.now(timezone.utc).isoformat()

def net(path,data=None):
    key=pre.credential()
    # Host and endpoint are fixed; key is only in the request header.
    if not (path.startswith('batches/') or path=='models/'+MODEL+':batchGenerateContent'):
        raise ValueError('Endpoint not allowed')
    req=urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/'+path,
        data=data,headers={'x-goog-api-key':key,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=300 if data is not None else 60) as r:return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError('HTTP '+str(e.code)+': '+e.read().decode().replace(key,'[REDACTED]')[:2000]) from None
    except Exception as e:raise RuntimeError(str(e).replace(key,'[REDACTED]')) from None

def prepare():
    if (HERE/'formal_protocol.json').exists():raise ValueError('Refusing to overwrite frozen formal protocol')
    plan=json.loads((HERE/'execution_plan.json').read_text())
    pre.verify_prior_spend(HERE,plan)
    assert plan['models']==[MODEL] and plan['formal_calls']==72 and plan['total_limit_cny']==400
    assert pre.sha((HERE/'budget_preflight.json').read_bytes())==plan['budget_report_sha256']
    assert pre.sha((HERE/'manifest.json').read_bytes())==plan['manifest_sha256']
    assert json.loads((HERE/'pilot_complete.json').read_text())['valid']==2
    for f in (HERE/'pilot_responses').glob('*.json'):
        assert json.loads(f.read_text())['validation']['valid']
    manifest=json.loads((HERE/'manifest.json').read_text())
    report=json.loads((HERE/'budget_preflight.json').read_text())
    items=[]
    for x in manifest['items']:
        if x['phase']!='formal':continue
        path=HERE/'contents'/(x['id']+'.json')
        assert pre.sha(path.read_bytes())==x['content_sha256']
        req=json.loads(path.read_text())
        req['generationConfig']={'candidateCount':1,'maxOutputTokens':CAP,'responseMimeType':'application/json','thinkingConfig':{'thinkingLevel':'LOW'}}
        dest=HERE/'formal_requests'/(x['id']+'.json');pre.dump(dest,req)
        count=next(r for r in report['rows'] if r['id']==x['id'] and r['model']==MODEL)
        assert count['reserved_input_tokens']+CAP<=1048576
        reservation=math.ceil((count['reserved_input_tokens']*.375+CAP*1.875)*7.5*1.10)
        items.append(dict(x,formal_request_sha256=pre.sha(dest.read_bytes()),reserved_input_tokens=count['reserved_input_tokens'],reserved_micro_cny=reservation))
    assert len(items)==72 and len({x['id'] for x in items})==72
    total=sum(x['reserved_micro_cny'] for x in items)
    if total>90_000_000:raise ValueError('Formal budget exceeded')
    pilot_reserve=sum(x['reserved_micro_cny'] for x in json.loads((HERE/'pilot_ledger.json').read_text()).values())
    assert 278_000_000+total+pilot_reserve+10_000_000+20_000_000<=400_000_000
    groups={}
    for x in items:groups.setdefault((x['case_id'],x['family']),[]).append(x)
    pairs=[sorted(v,key=lambda x:x['condition']) for k,v in sorted(groups.items())]
    assert all(len(p)==2 and {x['condition'] for x in p}=={'L3','neutral'} for p in pairs)
    random.Random(20261111).shuffle(pairs)
    chunks=[];current=[]
    for pair in pairs:
        candidate=current+pair
        size=sum((HERE/'formal_requests'/(x['id']+'.json')).stat().st_size for x in candidate)
        tokens=sum(x['reserved_input_tokens'] for x in candidate)
        if current and (tokens>2_500_000 or size>15_000_000):
            chunks.append(current);current=[]
        current+=pair
    if current:chunks.append(current)
    batches=[]
    for i,chunk in enumerate(chunks):
        name='falsetrail-flash-20261111-'+str(i).zfill(2)
        entries=[{'request':json.loads((HERE/'formal_requests'/(x['id']+'.json')).read_text()),'metadata':{'key':x['id']}} for x in chunk]
        body={'batch':{'display_name':name,'input_config':{'requests':{'requests':entries}}}}
        dest=HERE/'batch_payloads'/(name+'.json');pre.dump(dest,body)
        assert dest.stat().st_size<20_000_000
        assert sum(x['reserved_input_tokens'] for x in chunk)<=2_500_000
        batches.append({'id':name,'items':[x['id'] for x in chunk],'payload_sha256':pre.sha(dest.read_bytes()),
            'reserved_micro_cny':sum(x['reserved_micro_cny'] for x in chunk),'enqueued_tokens_reserved':sum(x['reserved_input_tokens'] for x in chunk)})
    protocol={'created_utc':now(),'model':MODEL,'formal_calls':72,'incidents':12,'repeats':1,
        'max_output_tokens':CAP,'thinking_level':'LOW','formal_limit_micro_cny':90_000_000,
        'reserved_micro_cny':total,'no_retry':True,'max_active_batches':1,'price_deadline_utc':'2026-11-28',
        'purpose':'Descriptive cross-model supplement; no claim of maximum reasoning capability or equal compute',
        'statistical_plan':'All 72 planned slots; event-level paired L3-neutral differences, 12 incident cluster bootstrap CI; descriptive only. DeepSeek matched subset averages existing 3 repeats. Invalid outputs retained; no significance-based stopping.',
        'quality_gate':'Stop subsequent submissions on any budget/model mismatch, >1 invalid per returned batch, or job failure. Do not gate on attribution outcome.',
        'execution_plan_sha256':pre.sha((HERE/'execution_plan.json').read_bytes()),
        'dependencies_sha256':{n:pre.sha((HERE/n).read_bytes()) for n in ['preflight.py','pilot.py','batch_run.py','analyze.py','analysis_helpers.py']},
        'items':items,'batches':batches}
    pre.dump(HERE/'formal_protocol.json',protocol)
    print(json.dumps({'formal_calls':72,'batches':len(batches),'reserved_cny':total/1e6,'batch_sizes':[len(b['items']) for b in batches]}))

def unpack_inline(raw):
    container=raw.get('response',raw.get('output',raw.get('dest',{})))
    value=container.get('inlinedResponses')
    if isinstance(value,dict):value=value.get('inlinedResponses')
    if not isinstance(value,list):raise ValueError('Inline results unavailable; inspect saved batch output, do not resubmit')
    return value

def status(protocol,ledger):
    rows=[json.loads(p.read_text()) for p in (HERE/'formal_responses').glob('*.json')]
    usd=sum((r.get('response',{}).get('usageMetadata',{}).get('promptTokenCount',0)*.375+
        1.875*(r.get('response',{}).get('usageMetadata',{}).get('candidatesTokenCount',0)+r.get('response',{}).get('usageMetadata',{}).get('thoughtsTokenCount',0)))/1e6 for r in rows)
    out={'updated_utc':now(),'model':MODEL,'planned':72,'recorded':len(rows),'valid':sum(r.get('validation',{}).get('valid',False) for r in rows),
        'submitted_slots':sum(len(b['items']) for b in protocol['batches'] if b['id'] in ledger),
        'formal_reserved_cny':protocol['reserved_micro_cny']/1e6,'observed_usage_cost_usd_no_cache_discount':round(usd,6),
        'observed_usage_cost_cny_at7_5_before_tax':round(usd*7.5,4),
        'active_jobs':[{'id':k,'name':v.get('name'),'state':v.get('state')} for k,v in ledger.items() if v.get('status')!='processed']}
    pre.dump(HERE/'status.json',out)
    return out

def step():
    with (HERE/'formal.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        protocol=json.loads((HERE/'formal_protocol.json').read_text())
        amendments=json.loads((HERE/'runtime_amendments.json').read_text()) if (HERE/'runtime_amendments.json').exists() else {}
        for n,h in protocol['dependencies_sha256'].items():
            current=pre.sha((HERE/n).read_bytes())
            if current!=h:
                a=amendments.get(n,{})
                assert a.get('original_sha256')==h and a.get('updated_sha256')==current,'Unrecorded runner change after freeze'
        assert pre.sha((HERE/'execution_plan.json').read_bytes())==protocol['execution_plan_sha256']
        assert protocol['model']==MODEL and protocol['formal_calls']==72 and protocol['reserved_micro_cny']<=90_000_000
        if (HERE/'formal_paused.json').exists():return 'paused'
        lp=HERE/'formal_ledger.json';ledger=json.loads(lp.read_text()) if lp.exists() else {}
        items={x['id']:x for x in protocol['items']}
        for b in protocol['batches']:
            bid=b['id']
            if bid in ledger and ledger[bid].get('status')=='processed':continue
            if bid not in ledger:
                if datetime.now(timezone.utc).date().isoformat()>=protocol['price_deadline_utc']:
                    raise ValueError('Pricing deadline: no new submissions')
                payload=HERE/'batch_payloads'/(bid+'.json')
                assert pre.sha(payload.read_bytes())==b['payload_sha256']
                for ident in b['items']:
                    assert pre.sha((HERE/'formal_requests'/(ident+'.json')).read_bytes())==items[ident]['formal_request_sha256']
                assert sum(v['reserved_micro_cny'] for v in ledger.values())+b['reserved_micro_cny']<=90_000_000
                ledger[bid]={'status':'submission_attempted','reserved_micro_cny':b['reserved_micro_cny'],'started_utc':now()}
                pre.dump(lp,ledger) # unknown submission stays reserved; no retry
                try:raw=net('models/'+MODEL+':batchGenerateContent',payload.read_bytes())
                except Exception as e:
                    ledger[bid]['error']=str(e);pre.dump(lp,ledger)
                    pre.dump(HERE/'formal_paused.json',{'reason':'unresolved_batch_submission','batch':bid,'error':str(e)})
                    status(protocol,ledger);return 'paused'
                pre.dump(HERE/'batch_receipts'/(bid+'.json'),raw)
                name=raw.get('name','')
                if not name.startswith('batches/') or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_/-' for c in name):
                    raise ValueError('Unexpected batch name; do not retry submission')
                s=raw.get('metadata',{}).get('state',raw.get('state'))
                ledger[bid].update(name=name,status='accepted',state=s.replace('BATCH_STATE_','JOB_STATE_') if isinstance(s,str) else s)
                pre.dump(lp,ledger);print(json.dumps({'batch_submitted':bid,'slots':len(b['items']),'name':name}),flush=True)
                status(protocol,ledger);return 'running'
            rec=ledger[bid]
            if not rec.get('name'):raise ValueError('Unresolved submission; cannot resubmit')
            raw=net(rec['name']);pre.dump(HERE/'batch_status'/(bid+'.json'),raw)
            state=raw.get('metadata',{}).get('state',raw.get('state'))
            if isinstance(state,str):state=state.replace('BATCH_STATE_','JOB_STATE_')
            if state!=rec.get('state'):print(json.dumps({'batch':bid,'state':state}),flush=True)
            rec['state']=state;pre.dump(lp,ledger)
            if state not in TERMINAL and not raw.get('done'):
                status(protocol,ledger);return 'running'
            if state!='JOB_STATE_SUCCEEDED':
                pre.dump(HERE/'formal_paused.json',{'reason':'batch_failed','batch':bid,'state':state,'error':raw.get('error')})
                status(protocol,ledger);return 'paused'
            results=unpack_inline(raw)
            if len(results)!=len(b['items']):raise ValueError('Response count mismatch, inspect saved output')
            invalid=0;budget_or_model_issue=False
            for ident,response in zip(b['items'],results):
                if response.get('metadata',{}).get('key',ident)!=ident:raise ValueError('Response mapping mismatch')
                x=items[ident];record={k:x[k] for k in ['id','case_id','family','condition','nodes','target_ids','canonical_category','formal_request_sha256']}
                record.update(batch=bid,protocol_sha256=pre.sha((HERE/'formal_protocol.json').read_bytes()))
                if 'response' in response:
                    record['response']=response['response']
                    record['validation']=validate_response(response['response'],x,MODEL,CAP,x['reserved_input_tokens'])
                    budget_or_model_issue |= any('reservation' in e or 'model version' in e for e in record['validation']['errors'])
                else:
                    record['error']=response.get('error',{'message':'missing response'})
                    record['validation']={'valid':False,'errors':['provider error']}
                invalid+=int(not record['validation']['valid'])
                dest=HERE/'formal_responses'/(ident+'.json')
                if dest.exists():assert json.loads(dest.read_text())==record,'Saved response changed'
                else:pre.dump(dest,record)
            rec.update(status='processed',invalid=invalid,finished_utc=now(),result_sha256=pre.sha((HERE/'batch_status'/(bid+'.json')).read_bytes()))
            pre.dump(lp,ledger);s=status(protocol,ledger)
            print(json.dumps({'batch_finished':bid,'recorded':s['recorded'],'valid':s['valid'],'usage_cost_usd':s['observed_usage_cost_usd_no_cache_discount']}),flush=True)
            if invalid>1 or budget_or_model_issue:
                pre.dump(HERE/'formal_paused.json',{'reason':'quality_gate','batch':bid,'invalid':invalid,'budget_or_model_issue':budget_or_model_issue})
                return 'paused'
            return 'running'
        s=status(protocol,ledger)
        assert s['recorded']==72
        pre.dump(HERE/'formal_complete.json',s)
        return 'complete'

def run():
    # Only reads are retried. Submission exceptions are durably paused inside step.
    read_failures=0
    while True:
        try:
            result=step();read_failures=0
        except RuntimeError as e:
            read_failures+=1
            print(json.dumps({'read_error':str(e),'consecutive':read_failures}),flush=True)
            if read_failures>=3:raise
            time.sleep(20);continue
        if result in ['paused','complete']:
            print(json.dumps({'final_state':result}),flush=True)
            if result=='complete':
                from analyze import main as analyze_results
                analyze_results()
            return
        time.sleep(20)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['prepare','step','run']);args=parser.parse_args();globals()[args.action]()
