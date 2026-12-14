"""Post-run adapter for the frozen reduced matrix; reuses pre-treatment statistics."""
import collections, hashlib, json, sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from paired_analysis import FAMILIES, validate_complete, differences, estimate, holm, average, metric
from analysis_tools import cluster_interval
import run as runner

def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    raw=(HERE/'protocol.json').read_bytes(); cfg=json.loads(raw); ph=sha(raw)
    assert sha((HERE/'run.py').read_bytes())==cfg['runner_sha256']
    conditions={c['id']:c for c in cfg['conditions']}
    for c in conditions.values():assert sha((HERE/'requests'/(c['id']+'.json')).read_bytes())==c['request_sha256']
    records=[];seen=set();response_ids=[]
    for p in sorted((HERE/'responses').glob('*.json')):
        r=json.loads(p.read_text());ident=r['case_id']+'__'+r['family']+'__'+r['condition'];c=conditions[ident]
        assert r['repeat'] in [1,2,3] and (ident,r['repeat']) not in seen
        seen.add((ident,r['repeat']))
        assert r['protocol_sha256']==ph and r['request_sha256']==c['request_sha256']
        assert r['target_ids']==c['target_ids'] and r['canonical_category']==c['canonical_category']
        attempt=json.loads((HERE/'attempts'/p.name).read_text())
        assert attempt['status']=='recorded' and attempt['response_sha256']==sha(p.read_bytes())
        if r['valid']:
            choice=r['response']['choices'][0]
            assert choice['finish_reason']=='stop' and json.loads(choice['message']['content'])==r['parsed']
            assert not runner.base.validate(r['parsed'],c['nodes'])
        if 'response' in r:response_ids.append(r['response']['id'])
        records.append(r)
    assert len(seen)==len(conditions)*3 and len(response_ids)==len(set(response_ids))
    cases=sorted({r['case_id'] for r in records}); subset=sorted({r['case_id'] for r in records if r['condition']=='stub'})
    mainrows=[r for r in records if r['condition'] in ['L3','neutral']]
    slots=validate_complete(mainrows,cases,conditions=('L3','neutral'))
    complete=[cid for cid in cases if all(slots[cid,f,c,r]['valid'] for f in FAMILIES for c in ['L3','neutral'] for r in [1,2,3])]
    results={}
    for m in ['C','H']:
        d=differences(slots,cases,FAMILIES,'L3','neutral',m);item=estimate(d)
        item['missing_bounds']=[average(differences(slots,cases,FAMILIES,'L3','neutral',m,missing_a=0,missing_b=1)),
                                average(differences(slots,cases,FAMILIES,'L3','neutral',m,missing_a=1,missing_b=0))]
        item['complete_incidents_only']=estimate(differences(slots,complete,FAMILIES,'L3','neutral',m)) if complete else None
        results[m]=item
    for m,p in zip(['C','H'],holm([results[m]['p_two_sided_sign_flip'] for m in ['C','H']])):results[m]['p_holm']=p
    groups=[]
    for family in ['all']+list(FAMILIES):
        for condition in ['L3','neutral','stub']:
            rr=[r for r in records if r['condition']==condition and (family=='all' or r['family']==family)]
            groups.append({'family':family,'condition':condition,'calls':len(rr),'valid':sum(r['valid'] for r in rr),
                           'category_matches':sum(metric(r,'C') for r in rr),'target_hits_lower':sum(metric(r,'H') for r in rr),
                           'target_hits_upper':sum(metric(r,'H',1) for r in rr)})
    subsetrows=[r for r in records if r['case_id'] in subset and r['condition'] in ['L3','stub']]
    subsetslots=validate_complete(subsetrows,subset,conditions=('L3','stub'))
    stub={m:estimate(differences(subsetslots,subset,FAMILIES,'stub','L3',m)) for m in ['C','H']}
    failures=[{'slot':r['case_id']+'__'+r['family']+'__'+r['condition']+'__r'+str(r['repeat']),
               'error':r.get('error'),'validation_errors':r.get('validation_errors'),
               'finish_reason':r.get('response',{}).get('choices',[{}])[0].get('finish_reason')} for r in records if not r['valid']]
    output={'calls':len(records),'valid':sum(r['valid'] for r in records),'cases':len(cases),'stub_cases':len(subset),
            'provenance_verified':True,'protocol_sha256':ph,'main':results,'groups':groups,'stub_descriptive':stub,
            'failures':failures,'warning':'Strict target selection is a trace-level measure, not verified historical causal misattribution. Sign-flip p-values require incident-block exchangeability. Stub contrasts are secondary and do not prove true-root recovery.'}
    (HERE/'analysis.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in output.items() if k not in ['failures','warning']},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
