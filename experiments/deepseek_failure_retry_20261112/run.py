"""Seven authorized failure recoveries, isolated from the frozen main experiment."""
import argparse,copy,fcntl,getpass,hashlib,importlib.util,json,math,os,sys,time,urllib.request
from datetime import datetime,timezone
from pathlib import Path
HERE=Path(__file__).resolve().parent
OLD=HERE.parent/'deepseek_interventions_20261107'
spec=importlib.util.spec_from_file_location('base_validate',HERE.parent/'deepseek_eval_clean_20261106/run_eval.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
def now():return datetime.now(timezone.utc).isoformat()
def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,x):
 p.parent.mkdir(parents=True,exist_ok=True);temp=p.with_suffix('.tmp')
 with temp.open('w') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
 os.replace(temp,p)
def prepare():
 if (HERE/'protocol.json').exists():return read(HERE/'protocol.json')
 original=read(OLD/'protocol.json');items={x['id']:x for x in original['conditions']};jobs=[]
 for f in sorted((OLD/'responses').glob('*.json')):
  r=read(f)
  if r['valid']:continue
  ident=f.stem.rsplit('__r',1)[0];item=items[ident];source=OLD/'requests'/(ident+'.json')
  assert sha(source)==item['request_sha256']
  payload=read(source);assert payload['max_tokens']==32768 and payload['model']=='deepseek-flash'
  finish=r.get('response',{}).get('choices',[{}])[0].get('finish_reason')
  cap=65536 if finish=='length' else 32768
  payload['max_tokens']=cap
  # Entire original serialized UTF-8 payload plus envelope margin; no cache assumed.
  bound=source.stat().st_size+2048
  assert bound+cap<=1048576
  micro=math.ceil((bound*.3+cap*1.2)*7.5*1.10)
  path=HERE/'requests'/f.name;dump(path,payload)
  jobs.append({'slot':f.stem,'condition_id':ident,'repeat':r['repeat'],'item':item,
    'source_response_sha256':sha(f),'source_request_sha256':sha(source),'request_sha256':sha(path),
    'max_tokens':cap,'reserved_input_tokens':bound,'reserved_micro_cny':micro,
    'original_failure':finish or r.get('error'),'request_change':'max_tokens 32768->65536' if cap==65536 else 'none'})
 assert len(jobs)==7
 total=sum(j['reserved_micro_cny'] for j in jobs);assert total<=10_000_000
 previous=read(HERE.parent/'gemini_carbon_truncation_retry_20261112/protocol.json')['project_budget']
 total_project=previous['including_this_retry_cny']-10+total/1e6
 assert total_project<=400
 p={'created_utc':now(),'purpose':'Post hoc technical recovery and output-budget sensitivity; original main results unchanged',
    'original_protocol_sha256':sha(OLD/'protocol.json'),'model':'deepseek-flash','jobs':jobs,'max_post_attempts_per_slot':1,
    'automatic_retry':False,'limit_cny':10,'reserved_cny':total/1e6,
    'price_source':'https://api-docs.deepseek.com/quick_start/pricing/', 'price_checked_date':'2026-11-12',
    'peak_usd_per_million_input_uncached':.3,'peak_usd_per_million_output':1.2,'fx':7.5,'fee_margin':1.10,
    'budget_allocation':'Allocate 10 CNY from original 20 CNY contingency; remaining contingency 10 CNY',
    'project_reserved_cny_including_this_run':total_project,'project_limit_cny':400}
 dump(HERE/'protocol.json',p);return p
def api(key,path,payload=None):
 try:
  req=urllib.request.Request('https://api.deepseek.com/'+path,data=json.dumps(payload,ensure_ascii=False).encode() if payload is not None else None,
    headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
  with urllib.request.urlopen(req,timeout=1200 if payload is not None else 45) as r:return json.load(r)
 except Exception as e:raise RuntimeError(str(e).replace(key,'[REDACTED]')) from None

def summarize(p):
 rows=[read(f) for f in sorted((HERE/'responses').glob('*.json'))]
 usd=sum(r.get('cost_usd_at_peak_no_cache_discount',0) for r in rows)
 summary={'updated_utc':now(),'planned':7,'recorded':len(rows),'valid':sum(r['valid'] for r in rows),
  'failures':[r['slot'] for r in rows if not r['valid']],'usage_cost_cny_at_peak_fx7_5_before_tax':usd*7.5,
  'original_main_results_unchanged':True,'reserved_cny':p['reserved_cny'],'automatic_retry':False}
 dump(HERE/'status.json',summary)
 if len(rows)==7:
  dump(HERE/'complete.json',summary)
  lines=['# DeepSeek 七条失败补跑结果','','事后技术恢复/输出预算敏感性分析；原始 1134 条主记录保持不变。','',
   '| 原槽位 | 补跑有效 | 结束原因 | 目标节点命中 | 类别与源标签一致 |','|---|---|---|---|---|']
  for r in rows:
   lines.append(f"| {r['slot']} | {r['valid']} | {r.get('finish_reason')} | {r.get('target_hit')} | {r.get('category_match')} |")
  lines+=['',f"已记录 {len(rows)}/7，有效 {summary['valid']}/7。按峰时无缓存价格和汇率 7.5 的用量上估约 {usd*7.5:.4f} 元，未计税费，非账户账单。",
   '原主分析仍为 1127/1134 有效，不能隐去原失败或将补跑当作新的独立事件。']
  (HERE/'RESULTS.md').write_text('\n'.join(lines)+'\n')
 return summary

def main():
 a=argparse.ArgumentParser();a.add_argument('action',choices=['prepare','run']);args=a.parse_args()
 with (HERE/'run.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);p=prepare()
  print(json.dumps({'planned':7,'reserved_cny':p['reserved_cny'],'project_reserved_cny':p['project_reserved_cny_including_this_run']}),flush=True)
  if args.action=='prepare':return
  assert datetime.now(timezone.utc).date().isoformat()<'2026-11-14','Recheck prices before later run'
  assert sha(OLD/'protocol.json')==p['original_protocol_sha256']
  key=getpass.getpass('Experiment credential (hidden): ') if sys.stdin.isatty() else sys.stdin.readline().strip()
  if not key:raise ValueError('Missing credential')
  models=api(key,'models');assert any(x['id']=='deepseek-flash' for x in models['data'])
  dump(HERE/'model_preflight.json',{'checked_utc':now(),'model_ids':[x['id'] for x in models['data']]})
  for j in p['jobs']:
   dest=HERE/'responses'/(j['slot']+'.json');attempt=HERE/'attempts'/(j['slot']+'.json')
   if dest.exists():continue
   if attempt.exists():raise ValueError('Unresolved prior attempt: do not resubmit')
   assert sha(OLD/'responses'/dest.name)==j['source_response_sha256']
   source=OLD/'requests'/(j['condition_id']+'.json');assert sha(source)==j['source_request_sha256']
   path=HERE/'requests'/dest.name;assert sha(path)==j['request_sha256']
   payload=read(path);check=copy.deepcopy(payload);check['max_tokens']=32768;assert check==read(source)
   r={'slot':j['slot'],'started_utc':now(),'protocol_sha256':sha(HERE/'protocol.json'),'request_sha256':sha(path),'valid':False}
   dump(attempt,{'status':'reserved_before_post','reserved_micro_cny':j['reserved_micro_cny'],'started_utc':now()})
   print(json.dumps({'submitting':j['slot'],'max_tokens':j['max_tokens']}),flush=True)
   try:
    raw=api(key,'chat/completions',payload);r['response']=raw
    choice=raw['choices'][0];r['finish_reason']=choice.get('finish_reason');issues=[]
    try:parsed=json.loads(choice['message']['content']);r['parsed']=parsed;issues.extend(base.validate(parsed,j['item']['nodes']))
    except Exception:issues.append('invalid or empty JSON final answer')
    if r['finish_reason']!='stop':issues.append('not stop')
    if raw.get('model')!='deepseek-flash':issues.append('unexpected model')
    u=raw.get('usage',{})
    if not isinstance(u.get('prompt_tokens'),int) or not isinstance(u.get('completion_tokens'),int):issues.append('missing usage')
    else:
     if u['prompt_tokens']>j['reserved_input_tokens'] or u['completion_tokens']>j['max_tokens']:issues.append('budget reservation exceeded')
     r['cost_usd_at_peak_no_cache_discount']=(u['prompt_tokens']*.3+u['completion_tokens']*1.2)/1e6
    r['validation_errors']=issues;r['valid']=not issues
    if r['valid']:
     r['target_hit']=r['parsed']['top1_node_id'] in j['item']['target_ids']
     r['category_match']=r['parsed']['primary_category']==j['item']['canonical_category']
   except Exception as e:r['error']=str(e).replace(key,'[REDACTED]')
   r['finished_utc']=now();dump(dest,r);dump(attempt,{'status':'recorded','response_sha256':sha(dest),'reserved_micro_cny':j['reserved_micro_cny']})
   print(json.dumps(summarize(p)),flush=True)
   if r.get('error') or 'budget reservation exceeded' in r.get('validation_errors',[]) or 'unexpected model' in r.get('validation_errors',[]):
    dump(HERE/'paused.json',{'slot':j['slot'],'reason':r.get('error') or r.get('validation_errors'),'no_auto_retry':True});return
  summarize(p)
if __name__=='__main__':main()
