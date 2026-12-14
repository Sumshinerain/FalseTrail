"""Fixed label-blind heuristic; this is not a reproduction of TraceLLM or DAppFL."""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path


def rank(root):
    nodes=[]
    def visit(node,depth,parent):
        i=len(nodes)
        signature=(str(node.get('to','')).lower(),str(node.get('input',''))[:10].lower())
        value=node.get('value','0x0')
        try:value=int(value,16) if isinstance(value,str) and value.startswith('0x') else int(value)
        except (TypeError,ValueError):value=0
        nodes.append({'node_id':i,'parent_id':parent,'depth':depth,'signature':signature,'has_native_value':int(value>0)})
        for child in node.get('calls',[]):
            if isinstance(child,dict):visit(child,depth+1,i)
    visit(root,0,None)
    frequencies=collections.Counter(n['signature'] for n in nodes)
    maxdepth=max(1,max(n['depth'] for n in nodes))
    maxfreq=max(frequencies.values())
    for n in nodes:
        n['frequency']=frequencies[n['signature']]
        n['score']=(n['depth']/maxdepth + math.log1p(n['frequency'])/math.log1p(maxfreq)+n['has_native_value'])/3
    return sorted(nodes,key=lambda n:(-n['score'],n['node_id']))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('protocol');p.add_argument('--out',required=True);a=p.parse_args()
    protocol=json.loads(Path(a.protocol).read_text()); results=[]
    for case in protocol['cases']:
        raw=Path(case['source']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=case['source_sha256']:raise ValueError('Source changed')
        ranked=rank(json.loads(raw))
        results.append({'case_id':case['case_id'],'source_sha256':case['source_sha256'],'top10':ranked[:10]})
    out=Path(a.out);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({'definition':'Equal-weight normalized depth, log signature frequency, positive native CALL value; ID tie-break',
                               'weights_fitted':False,'reference_labels_read':False,'model_prompts_changed':False,
                               'limitations':'Native value is not complete token/state dependency evidence. No correctness claimed without node labels.',
                               'cases':results},indent=2)+'\n')
    print('Computed fixed heuristic for',len(results),'cases')
