"""At most two Flash technical pilot calls. No formal batch submission capability."""
import fcntl
import importlib.util
import json
import math
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
import preflight as pre

HERE=Path(__file__).resolve().parent
LIMIT_MICRO_CNY=2_000_000

def reserve(ledger, slot, amount):
    if slot in ledger:
        raise ValueError('Already attempted; unresolved requests cannot be resubmitted')
    if not isinstance(amount,int) or amount<=0:
        raise ValueError('Invalid reservation')
    if sum(x['reserved_micro_cny'] for x in ledger.values())+amount>LIMIT_MICRO_CNY:
        raise ValueError('Pilot budget exceeded')
    ledger[slot]={'reserved_micro_cny':amount,'status':'reserved_before_submission'}

def validate_response(raw, item, model, cap, reserved_input):
    spec=importlib.util.spec_from_file_location('baseline',HERE.parent/'deepseek_eval_clean_20261106/run_eval.py')
    baseline=importlib.util.module_from_spec(spec);spec.loader.exec_module(baseline)
    issues=[]
    candidates=raw.get('candidates',[])
    if len(candidates)!=1:
        return {'valid':False,'errors':['expected one candidate']}
    choice=candidates[0]
    text=''.join(p.get('text','') for p in choice.get('content',{}).get('parts',[]) if not p.get('thought'))
    parsed=None
    try:
        parsed=json.loads(text)
        issues.extend(baseline.validate(parsed,item['nodes']))
    except Exception:
        issues.append('invalid JSON or schema')
    if choice.get('finishReason')!='STOP':issues.append('not STOP')
    version=raw.get('modelVersion','')
    if not(version==model or version.startswith(model+'-')):issues.append('unverified or unexpected model version')
    usage=raw.get('usageMetadata',{})
    if not isinstance(usage.get('promptTokenCount'),int):issues.append('missing input usage')
    elif usage['promptTokenCount']>reserved_input:issues.append('input reservation exceeded')
    if not isinstance(usage.get('candidatesTokenCount'),int):issues.append('missing output usage')
    output=usage.get('candidatesTokenCount',0)+usage.get('thoughtsTokenCount',0)
    if output>cap:issues.append('generation token reservation exceeded')
    return {'valid':not issues,'errors':issues,'parsed':parsed,'model_version':version,'generated_tokens_including_thinking':output}

def main():
    # One process, no retry path, preserve reservations even after errors/restarts.
    with (HERE/'pilot.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        report=json.loads((HERE/'budget_preflight.json').read_text())
        plan=json.loads((HERE/'execution_plan.json').read_text())
        pre.verify_prior_spend(HERE,plan)
        assert pre.sha((HERE/'budget_preflight.json').read_bytes())==plan['budget_report_sha256']
        assert pre.sha((HERE/'manifest.json').read_bytes())==plan['manifest_sha256']
        assert plan['models']==['gemini-3.8-flash'] and plan['pilot_calls']==2 and plan['formal_calls']==72
        assert plan['total_limit_cny']==400 and plan['formal_limit_cny']<=90 and plan['pilot_limit_cny']<=2
        if not report['counts_complete']:raise ValueError('All counts required before any pilot spending')
        if datetime.now(timezone.utc).date().isoformat()>='2026-11-30':raise ValueError('Recheck promotional pricing')
        cap=plan['max_output_tokens']
        assert cap==16384
        selected=[r for r in report['rows'] if r['model'] in plan['models']]
        formal_cost=sum((r['reserved_input_tokens']*.375+cap*1.875)/1e6*7.5*1.10 for r in selected if r['phase']=='formal')
        if formal_cost>plan['formal_limit_cny']:raise ValueError('Full design exceeds budget; no pilot spending')
        assert all(r['reserved_input_tokens']+cap<=1048576 for r in selected)
        manifest=json.loads((HERE/'manifest.json').read_text())
        items=[x for x in manifest['items'] if x['phase']=='pilot']
        assert len(items)==2
        jobs=[]
        for model in plan['models']:
            for item in items:
                count=next(x for x in report['rows'] if x['model']==model and x['id']==item['id'])
                content=HERE/'contents'/(item['id']+'.json')
                assert pre.sha(content.read_bytes())==item['content_sha256']
                req=json.loads(content.read_text())
                req['generationConfig']={'candidateCount':1,'maxOutputTokens':cap,'responseMimeType':'application/json','thinkingConfig':{'thinkingLevel':'LOW'}}
                ip,op=(.75,3.75) if model=='gemini-3.8-flash' else (2,10)
                reserved=math.ceil((count['reserved_input_tokens']*ip+cap*op)*7.5*1.10)
                jobs.append((model,item,count,req,reserved))
        frozen={'models':plan['models'],'calls':2,'max_output_tokens':cap,'thinking_level':'LOW',
                'purpose':'Technical pilot only, excluded from research estimates',
                'execution_plan_sha256':pre.sha((HERE/'execution_plan.json').read_bytes()),
                'manifest_sha256':pre.sha((HERE/'manifest.json').read_bytes()),
                'budget_sha256':pre.sha((HERE/'budget_preflight.json').read_bytes()),
                'reserved_total_cny':sum(x[4] for x in jobs)/1e6,
                'request_hashes':[pre.sha(json.dumps(x[3],sort_keys=True).encode()) for x in jobs]}
        assert frozen['reserved_total_cny']<=2
        fp=HERE/'pilot_protocol.json'
        if fp.exists():assert json.loads(fp.read_text())==frozen,'Pilot protocol changed'
        else:pre.dump(fp,frozen)
        lp=HERE/'pilot_ledger.json'
        ledger=json.loads(lp.read_text()) if lp.exists() else {}
        for model,item,count,payload,amount in jobs:
            slot=model+'__'+item['id']
            resultpath=HERE/'pilot_responses'/(slot+'.json')
            if slot in ledger:
                if resultpath.exists() and json.loads(resultpath.read_text()).get('validation',{}).get('valid'):
                    continue
                raise ValueError('Prior unresolved/failed pilot; no automatic retry')
            requestpath=HERE/'pilot_requests'/(slot+'.json')
            pre.dump(requestpath,payload)
            reserve(ledger,slot,amount);pre.dump(lp,ledger)
            key=pre.credential()
            record={'slot':slot,'request_sha256':pre.sha(requestpath.read_bytes()),'started_utc':datetime.now(timezone.utc).isoformat()}
            try:
                req=urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',
                    data=json.dumps(payload).encode(),headers={'x-goog-api-key':key,'Content-Type':'application/json'})
                with urllib.request.urlopen(req,timeout=300) as r:raw=json.load(r)
                record['response']=raw
                record['validation']=validate_response(raw,item,model,cap,count['reserved_input_tokens'])
            except urllib.error.HTTPError as e:
                record['error']='HTTP '+str(e.code)+': '+e.read().decode().replace(key,'[REDACTED]')[:2000]
            except Exception as e:record['error']=str(e).replace(key,'[REDACTED]')
            pre.dump(resultpath,record)
            ledger[slot]['status']='response_recorded';ledger[slot]['response_sha256']=pre.sha(resultpath.read_bytes());pre.dump(lp,ledger)
            valid=record.get('validation',{}).get('valid',False)
            print(json.dumps({'slot':slot,'valid':valid,'error':record.get('error'),'validation_errors':record.get('validation',{}).get('errors'),
                              'usage':record.get('response',{}).get('usageMetadata')}),flush=True)
            if not valid:
                pre.dump(HERE/'pilot_stopped.json',{'slot':slot,'reason':'technical_validation_failed','no_retry':True})
                return
        pre.dump(HERE/'pilot_complete.json',{'calls':2,'valid':2,'formal_calls_submitted':0})

if __name__=='__main__':main()
