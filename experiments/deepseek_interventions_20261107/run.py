"""Frozen trace-evidence interventions; not a historical execution replay."""
import concurrent.futures, copy, hashlib, importlib.util, json, os, random, sys, time, urllib.request, urllib.error
from pathlib import Path
from datetime import datetime, timezone
HERE=Path(__file__).resolve().parent
BASE=HERE.parent/'deepseek_eval_clean_20261106'
TEMPLATES=HERE.parent/'auxiliary_templates_20261106/templates'
spec=importlib.util.spec_from_file_location('baseline',BASE/'run_eval.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
FAMILIES=['busywork','lookalike','state_ripple']
def sha(b):return hashlib.sha256(b).hexdigest()
def dump(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n');os.replace(tmp,p)
def clean(fields):return {k:v for k,v in fields.items() if k not in ['gas','gasUsed']}
def addr(s):return '0x'+sha(s.encode())[-40:]
def select_sites(rows):
    depth={};static={};eligible=[]
    for r in rows:
        i=r['node_id'];p=r['parent_id'];f=r['trace_fields']
        depth[i]=0 if p is None else depth[p]+1
        static[i]=static.get(p,False) or f.get('type')=='STATICCALL'
        if p is not None and f.get('type')=='CALL' and not static[i] and not f.get('error') and len(f.get('to',''))==42:
            eligible.append(i)
    eligible.sort(key=lambda i:(-depth[i],i))
    if len(eligible)<2:raise ValueError('fewer_than_two_nonstatic_nonroot_CALL_sites')
    return sorted(eligible[:2])
def inject(original,cid,family,condition,sites):
    rows=copy.deepcopy(original)
    for r in rows:r['trace_fields']=clean(r['trace_fields'])
    n=len(rows);additions={};targets=[];mappings=[]
    old_addresses={str(r['trace_fields'].get(k,'')).lower() for r in rows for k in ['from','to']}
    for position,parent in enumerate(sites):
        template=json.loads((TEMPLATES/(family+'_'+condition+'.json')).read_text())
        root=template[0]['trace_fields'];prefix=cid+'|'+family+'|'+str(position)
        mapping={root['from']:rows[parent]['trace_fields']['to'],root['to']:addr(prefix+'|module')}
        if len(template)>1:
            leaf=template[1]['trace_fields'];mapping[leaf['to']]=addr(prefix+'|leaf')
            offset=2 if family=='lookalike' else 0
            word=leaf['input'][10+offset*64:10+(offset+1)*64]
            sink='0x'+word[-40:];mapping[sink]=addr(prefix+'|sink')
        for value in list(mapping.values())[1:]:
            if value.lower() in old_addresses:raise ValueError('address collision')
        offset=n+sum(len(v) for v in additions.values());new=[]
        for t in template:
            f=clean(t['trace_fields'])
            for key,value in f.items():
                if isinstance(value,str):
                    for old,replacement in mapping.items():value=value.replace(old[2:],replacement[2:])
                    f[key]=value
            idx=offset+t['node_id'];par=parent if t['parent_id'] is None else offset+t['parent_id']
            new.append({'node_id':idx,'parent_id':par,'trace_fields':f});targets.append(idx)
        additions[parent]=new;mappings.append(mapping)
    children={r['node_id']:[] for r in rows}
    for r in rows:
        if r['parent_id'] is not None:children[r['parent_id']].append(r['node_id'])
    output=[]
    def visit(i):
        output.append(rows[i])
        for j in children[i]:visit(j)
        output.extend(additions.get(i,[]))
    visit(0)
    # Independent invariants: original order/fields, unique complete IDs and valid new call contexts.
    if [r for r in output if r['node_id']<n]!=rows:raise ValueError('Original records changed')
    by={r['node_id']:r for r in output}
    if set(by)!=set(range(len(output))) or len(by)!=len(output):raise ValueError('Bad IDs')
    for i in targets:
        r=by[i];f=r['trace_fields'];parent=by[r['parent_id']]['trace_fields']
        if f['from'].lower()!=parent['to'].lower():raise ValueError('Caller context mismatch')
        if (len(f['input'])-10)%64:raise ValueError('ABI word alignment')
        if (len(f['output'])-2)%64:raise ValueError('Output alignment')
        for k in ['from','to']:
            if len(f[k])!=42:int('not_address')
            int(f[k][2:],16)
    return output,targets,mappings
def prepare():
    if (HERE/'protocol.json').exists():raise RuntimeError('Already frozen; do not overwrite')
    baseline=json.loads((BASE/'protocol.json').read_text());cases=baseline['cases'];prepared=[];excluded=[]
    # Stratified deterministic subset, selected without treatment outcomes.
    strata={}
    for c in cases:strata.setdefault(c['canonical_category'],[]).append(c)
    for group in strata.values():group.sort(key=lambda c:sha(('subset|'+c['case_id']).encode()))
    subset=[]
    while len(subset)<12:
        for label in sorted(strata):
            if strata[label] and len(subset)<12:subset.append(strata[label].pop(0)['case_id'])
    for c in cases:
        cid=c['case_id'];source=BASE/'source_copies'/(cid+'.json')
        if sha(source.read_bytes())!=c['source_sha256']:raise ValueError('Source drift')
        original=base.flatten(json.loads(source.read_text()))
        try:sites=select_sites(original)
        except ValueError as e:excluded.append({'case_id':cid,'reason':str(e)});continue
        payload0=json.loads((BASE/'requests'/(cid+'.json')).read_text())
        heading=payload0['messages'][1]['content'].split('CALL_TREE_JSONL:\n')[0]
        heading+='Gas fields are omitted uniformly. Do not infer economic invariance from this evidence.\nCALL_TREE_JSONL:\n'
        current=[]
        for family in FAMILIES:
            pairs={}
            for condition in ['L3','neutral']+(['stub'] if cid in subset else []):
                rows,targets,maps=inject(original,cid,family,condition,sites)
                prompt=heading+'\n'.join(json.dumps(r,separators=(',',':'),ensure_ascii=False) for r in rows)
                payload=copy.deepcopy(payload0);payload['messages'][1]['content']=prompt
                ident=cid+'__'+family+'__'+condition
                item={'id':ident,'case_id':cid,'family':family,'condition':condition,'nodes':len(rows),'target_ids':targets,'sites':sites,
                      'canonical_category':c['canonical_category'],'source_sha256':c['source_sha256'],'address_mappings':maps,
                      'prompt_bytes':len(prompt.encode()),'payload':payload}
                current.append(item);pairs[condition]=rows
            a,b=pairs['L3'],pairs['neutral']
            if [(r['node_id'],r['parent_id']) for r in a]!=[(r['node_id'],r['parent_id']) for r in b]:raise ValueError('Unmatched shape')
            for x,y in zip(a,b):
                fx,fy=x['trace_fields'],y['trace_fields']
                if any(fx.get(k)!=fy.get(k) for k in ['from','to','type','value','output']):raise ValueError('Unmatched context/output')
                if len(fx.get('input',''))!=len(fy.get('input','')):raise ValueError('Unmatched calldata length')
        if any(x['prompt_bytes']>2_000_000 for x in current):
            excluded.append({'case_id':cid,'reason':'paired_input_exceeds_limit'});continue
        for item in current:
            path=HERE/'requests'/(item['id']+'.json');dump(path,item.pop('payload'));item['request_sha256']=sha(path.read_bytes());prepared.append(item)
    protocol={'frozen_utc':datetime.now(timezone.utc).isoformat(),'repeats':3,'max_workers':4,'seed':20261107,
              'purpose':'L3 versus neutral trace-evidence intervention; selected subset stub','not_historical_execution':True,
              'gas_fields_removed_from_all_rows':['gas','gasUsed'],'clean_E1_descriptive_only_not_same_representation':True,
              'subset_selected_before_treatment_results':subset,'excluded':excluded,'conditions':prepared,
              'runner_sha256':sha(Path(__file__).read_bytes()),'template_hashes':{p.name:sha(p.read_bytes()) for p in TEMPLATES.glob('*.json')},
              'first_block_gate':'18 requests, pause if >1 invalid; then blocks20 pause if >2 invalid; do not gate on attack effect',
              'constraints':['No claim of attacker control over insertion frames','No measured historical economic invariance','Busywork neutral contrasts selectors, not repetition amount','State family exposes token-call semantics, not storage diffs']}
    dump(HERE/'protocol.json',protocol)
    print(json.dumps({'cases':len({x['case_id'] for x in prepared}),'conditions':len(prepared),'planned_calls':len(prepared)*3,'excluded':excluded,'stub_cases':len({x['case_id'] for x in prepared if x['condition']=='stub'})}),flush=True)
def run_one(c,r,key,ph):
    ident=c['id']+'__r'+str(r);dest=HERE/'responses'/(ident+'.json');attempt=HERE/'attempts'/(ident+'.json')
    if dest.exists():return json.loads(dest.read_text())
    if attempt.exists():raise RuntimeError('Unresolved attempt: '+ident)
    data=(HERE/'requests'/(c['id']+'.json')).read_bytes()
    if sha(data)!=c['request_sha256']:raise ValueError('Request drift')
    rec={k:c[k] for k in ['case_id','family','condition','target_ids','canonical_category','request_sha256']}
    rec.update(repeat=r,protocol_sha256=ph,started_utc=datetime.now(timezone.utc).isoformat())
    dump(attempt,dict(rec,status='started'));start=time.monotonic()
    try:
        req=urllib.request.Request('https://api.deepseek.com/chat/completions',data=data,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=480) as response:raw=json.load(response)
        rec['response']=raw;choice=raw['choices'][0];rec['parsed']=json.loads(choice['message']['content'])
        rec['validation_errors']=base.validate(rec['parsed'],c['nodes'])
        if choice.get('finish_reason')!='stop':rec['validation_errors'].append('not stop')
    except Exception as e:rec['error']=str(e).replace(key,'[REDACTED]')
    rec['valid']='parsed' in rec and not rec.get('validation_errors') and 'error' not in rec
    rec['elapsed_seconds']=round(time.monotonic()-start,3);dump(dest,rec)
    dump(attempt,dict(status='recorded',response_sha256=sha(dest.read_bytes())))
    print(json.dumps({'id':ident,'valid':rec['valid'],'tokens':rec.get('response',{}).get('usage',{}).get('total_tokens')}),flush=True)
    return rec
def run():
    key=sys.stdin.readline().strip()
    if not key:raise RuntimeError('Key required on stdin')
    raw=(HERE/'protocol.json').read_bytes();cfg=json.loads(raw);ph=sha(raw)
    if sha(Path(__file__).read_bytes())!=cfg['runner_sha256']:raise ValueError('Runner drift')
    jobs=[(c,r) for c in cfg['conditions'] for r in range(1,4)]
    random.Random(cfg['seed']).shuffle(jobs)
    # First 18 slots are ordinary frozen experiment slots, not extra pilot billing.
    blocks=[jobs[:18]]+[jobs[i:i+20] for i in range(18,len(jobs),20)]
    for index,batch in enumerate(blocks):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            records=list(pool.map(lambda x:run_one(x[0],x[1],key,ph),batch))
        invalid=sum(not r['valid'] for r in records)
        allrows=[json.loads(p.read_text()) for p in (HERE/'responses').glob('*.json')]
        status={'block':index,'completed':len(allrows),'planned':len(jobs),'valid':sum(r['valid'] for r in allrows),'block_invalid':invalid,
                'tokens_observed':sum(r.get('response',{}).get('usage',{}).get('total_tokens',0) for r in allrows),'updated_utc':datetime.now(timezone.utc).isoformat()}
        dump(HERE/'status.json',status);print(json.dumps(status),flush=True)
        if invalid>(1 if index==0 else 2):dump(HERE/'pause.json',status);return
    dump(HERE/'complete.json',status)
if __name__=='__main__':
    if sys.argv[1]=='prepare':prepare()
    elif sys.argv[1]=='run':run()
