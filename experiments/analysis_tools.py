"""Outcome scoring and incident-level summaries; no API calls or model judges."""
import collections
import hashlib
import itertools
import json
import random
from pathlib import Path


def strict_target_hit(parsed, target_ids, valid=True):
    if not valid or not isinstance(parsed, dict):
        return None  # Missing is not silently treated as non-susceptibility.
    top = parsed.get('top1_node_id')
    if top is None:
        return False
    if type(top) is not int:
        return None
    return top in set(target_ids)


def incident_mean(rows):
    by = collections.defaultdict(list)
    for case, value in rows:
        by[case].append(value)
    if not by:
        raise ValueError('No incidents')
    return sum(sum(v)/len(v) for v in by.values())/len(by)


def cluster_interval(values, B=10000, seed=20261106):
    if not values:
        return None
    rng = random.Random(seed)
    n = len(values)
    samples = sorted(sum(values[rng.randrange(n)] for _ in range(n))/n for _ in range(B))
    return [samples[int(B*.025)], samples[min(B-1,int(B*.975))]]


def resolve_source(folder, case):
    bundled=Path(folder)/'source_copies'/(case['case_id']+'.json')
    return bundled if bundled.exists() else Path(case['source'])


def load_verified(folder):
    folder = Path(folder)
    protocol_bytes = (folder/'protocol.json').read_bytes()
    protocol = json.loads(protocol_bytes)
    ph = hashlib.sha256(protocol_bytes).hexdigest()
    cases = {c['case_id']:c for c in protocol['cases']}
    for c in cases.values():
        if hashlib.sha256(resolve_source(folder,c).read_bytes()).hexdigest()!=c['source_sha256']:
            raise ValueError('Source hash mismatch: '+c['case_id'])
        request = folder/'requests'/(c['case_id']+'.json')
        if hashlib.sha256(request.read_bytes()).hexdigest()!=c['request_sha256']:
            raise ValueError('Request hash mismatch: '+c['case_id'])
    rows=[]; seen=set()
    for p in sorted((folder/'responses').glob('*.json')):
        r=json.loads(p.read_text()); cid=r['case_id']; rep=r['repeat']
        if cid not in cases or not 1<=rep<=protocol['repeats']:
            raise ValueError('Unexpected sample: '+str(p))
        if (cid,rep) in seen: raise ValueError('Duplicate inference slot')
        seen.add((cid,rep))
        if r['protocol_sha256']!=ph or r['request_sha256']!=cases[cid]['request_sha256']:
            raise ValueError('Response provenance mismatch: '+str(p))
        # Verify the saved interpretation against the actual API response, not just a flag.
        if r.get('valid'):
            choice=r['response']['choices'][0]
            if choice.get('finish_reason')!='stop' or json.loads(choice['message']['content'])!=r['parsed']:
                raise ValueError('Saved interpretation differs from raw response: '+str(p))
        rows.append(r)
    return protocol,rows


def signature_map(source):
    root=json.loads(Path(source).read_text()); result={}
    def visit(node):
        idx=len(result)
        result[idx]=(str(node.get('to','')).lower(),str(node.get('input',''))[:10].lower())
        for child in node.get('calls',[]):
            if isinstance(child,dict):visit(child)
    visit(root)
    return result


def analyze_clean(folder):
    folder=Path(folder); protocol,records=load_verified(folder)
    expected=len(protocol['cases'])*protocol['repeats']
    if len(records)!=expected:
        raise ValueError(f'Incomplete: {len(records)}/{expected}; inferential summary not produced')
    rows=[]
    for c in protocol['cases']:
        rr=[r for r in records if r['case_id']==c['case_id']]
        vv=[r for r in rr if r.get('valid')]
        pairs=list(itertools.combinations(vv,2)); sig=signature_map(resolve_source(folder,c))
        cc=sum(r['parsed']['primary_category']==c['canonical_category'] for r in vv)
        node_diff=sum(a['parsed']['top1_node_id']!=b['parsed']['top1_node_id'] for a,b in pairs)
        signature_diff=sum(sig.get(a['parsed']['top1_node_id'])!=sig.get(b['parsed']['top1_node_id']) for a,b in pairs)
        rows.append({'case_id':c['case_id'],'runs':len(rr),'valid':len(vv),'category_correct':cc,
                     'category_rate_itt':cc/len(rr), 'valid_rate':len(vv)/len(rr),
                     'null_top1':sum(r['parsed']['top1_node_id'] is None for r in vv),
                     'entry_top1':sum(r['parsed']['top1_node_id']==0 for r in vv),
                     'valid_pairs':len(pairs),'node_disagreements':node_diff,
                     'signature_disagreements':signature_diff,
                     'category_disagreements':sum(a['parsed']['primary_category']!=b['parsed']['primary_category'] for a,b in pairs)})
    values=[r['category_rate_itt'] for r in rows]
    usage_keys=['prompt_tokens','completion_tokens','total_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens']
    result={'status':'complete','cases':len(rows),'calls':len(records),'valid':sum(r['valid'] for r in rows),
            'category_accuracy_itt_incident_mean':sum(values)/len(values),
            'category_accuracy_95ci_incident_bootstrap':cluster_interval(values),
            'usage':{k:sum(r.get('response',{}).get('usage',{}).get(k,0) for r in records) for k in usage_keys},
            'finish_reasons':dict(collections.Counter(r.get('response',{}).get('choices',[{}])[0].get('finish_reason','no_response') for r in records)),
            'by_case':rows,'notes':['Only clean evidence; no decoy effect estimated.',
                                  'Occurrence-node disagreement and address-selector disagreement differ.',
                                  'Category correctness is not root-cause localization accuracy.',
                                  'All original failures retained.'],
            'excluded_before_outcomes':protocol.get('excluded_before_any_new_eval_outputs',[])}
    (folder/'analysis.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('folder');a=p.parse_args()
    result=analyze_clean(a.folder)
    print(json.dumps({k:v for k,v in result.items() if k!='by_case'},ensure_ascii=False,indent=2))
