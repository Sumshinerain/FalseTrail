"""Standalone standard-library recomputation from the shipped derived CSV.
This verifies aggregates/statistics, not the provenance of raw API responses.
Run: python3 analysis/recompute_from_metrics.py
"""
from pathlib import Path
import csv,random,json,statistics,math
R=Path(__file__).resolve().parents[1]
with (R/'data/analysis_ready_metrics.csv').open() as f:rows=list(csv.DictReader(f))
for r in rows:
 for k in ['repeat','in_matched_subset','valid','C','H','E','abstain']:r[k]=int(r[k])
assert len({(r['model'],r['scenario'],r['slot']) for r in rows})==len(rows)
groups={}
for r in rows:
 key=' / '.join(r[k] for k in ['model','scenario','condition']);d=groups.setdefault(key,dict(n=0,valid=0,C=0,H=0,E=0))
 d['n']+=1
 for k in ['valid','C','H','E']:d[k]+=r[k]
ds=[r for r in rows if r['model']=='DeepSeek' and r['scenario']=='primary' and r['condition'] in ['L3','neutral']]
cases=sorted({r['case'] for r in ds});assert len(cases)==57
def quantile(xs,q):
 xs=sorted(xs);a=(len(xs)-1)*q;i=int(a);return xs[i]+(xs[min(i+1,len(xs)-1)]-xs[i])*(a-i)
result={}
for m in ['C','H']:
 values=[]
 for c in cases:
  rr=[r for r in ds if r['case']==c];assert len(rr)==18
  values.append(sum((1 if r['condition']=='L3' else -1)*r[m] for r in rr)/9)
 mean=statistics.mean(values);rng=random.Random(20261106)
 boot=[sum(rng.choice(values) for _ in values)/len(values) for _ in range(10000)]
 rng=random.Random(20261106);extreme=sum(abs(sum(v*(1 if rng.getrandbits(1) else -1) for v in values)/len(values))>=abs(mean)-1e-14 for _ in range(10000))
 result[m]={'difference':mean,'ci95':[quantile(boot,.025),quantile(boot,.975)],'p':(extreme+1)/10001}
order=sorted(result,key=lambda m:result[m]['p']);last=0
for i,m in enumerate(order):last=max(last,min(1,result[m]['p']*(2-i)));result[m]['p_holm']=last
expected=json.loads((R/'data/current_results.json').read_text())['main_tests_recomputed']
for m in result:
 assert abs(result[m]['difference']-expected[m]['difference'])<1e-12
 assert abs(result[m]['p_holm']-expected[m]['p_holm'])<1e-12
 assert max(abs(a-b) for a,b in zip(result[m]['ci95'],expected[m]['ci95_incident_bootstrap']))<1e-12
assert groups['DeepSeek / recovered / L3']==dict(n=513,valid=513,C=140,H=18,E=42)
assert groups['Carbon / recovered / L3']['C']==22
print(json.dumps({'verification':'PASS','groups':groups,'primary_statistics':result},indent=2))
