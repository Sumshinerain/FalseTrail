"""Analyze the fixed two-model subset only after all 72 Carbon slots are recorded."""
import json
from pathlib import Path
import numpy as np
import preflight as pre

HERE=Path(__file__).resolve().parent
DS=HERE.parent/'deepseek_interventions_20261107'

def summarize(rows,cases,repeats):
    rng=np.random.default_rng(20261111)
    draw=rng.integers(0,len(cases),size=(10000,len(cases)))
    result={'incidents':len(cases),'repeats':repeats,'conditions':{}}
    means={}
    for cond in ['L3','neutral']:
        a=[r for r in rows if r['condition']==cond]
        assert len(a)==len(cases)*3*repeats
        valid=sum(r['valid'] for r in a)
        hit=sum(r['valid'] and r['parsed']['top1_node_id'] in r['target_ids'] for r in a)
        cat=sum(r['valid'] and r['parsed']['primary_category']==r['canonical_category'] for r in a)
        result['conditions'][cond]={'slots':len(a),'valid':valid,'invalid':len(a)-valid,'target_hits':hit,'category_matches':cat,
            'target_rate_lower':hit/len(a),'target_rate_upper':(hit+len(a)-valid)/len(a),'category_rate_itt':cat/len(a)}
        values=[]
        for case in cases:
            event=[r for r in a if r['case_id']==case]
            assert len(event)==3*repeats
            values.append([sum(r['valid'] and r['parsed']['top1_node_id'] in r['target_ids'] for r in event)/len(event),
                           sum(r['valid'] and r['parsed']['primary_category']==r['canonical_category'] for r in event)/len(event)])
        means[cond]=np.array(values,dtype=float)
    delta=means['L3']-means['neutral']
    samples=delta[draw].mean(axis=1)
    result['paired_L3_minus_neutral']={metric:{'difference':float(delta[:,j].mean()),
        'incident_bootstrap_95ci':[float(x) for x in np.quantile(samples[:,j],[.025,.975])]} for j,metric in enumerate(['target_selection','category_agreement'])}
    result['event_differences']={c:delta[i].tolist() for i,c in enumerate(cases)}
    return result

def main():
    if not (HERE/'formal_complete.json').exists():raise ValueError('Formal run incomplete; do not treat pending slots as observed failures')
    protocol=json.loads((HERE/'formal_protocol.json').read_text());ph=pre.sha((HERE/'formal_protocol.json').read_bytes())
    manifest=json.loads((HERE/'manifest.json').read_text());cases=manifest['subset']
    assert pre.sha((DS/'protocol.json').read_bytes())==manifest['old_protocol_sha256']
    raw=[];carbon=[];usage=[]
    for x in protocol['items']:
        assert pre.sha((HERE/'formal_requests'/(x['id']+'.json')).read_bytes())==x['formal_request_sha256']
        r=json.loads((HERE/'formal_responses'/(x['id']+'.json')).read_text())
        assert r['protocol_sha256']==ph and r['formal_request_sha256']==x['formal_request_sha256']
        for k in ['case_id','family','condition','target_ids','canonical_category']:assert r[k]==x[k]
        old=json.loads((DS/'requests'/(x['id']+'.json')).read_text())
        new=json.loads((HERE/'formal_requests'/(x['id']+'.json')).read_text())
        assert old['messages'][0]['content']==new['systemInstruction']['parts'][0]['text']
        assert old['messages'][1]['content']==new['contents'][0]['parts'][0]['text']
        raw.append(r)
        carbon.append(dict(r,valid=r['validation']['valid'],parsed=r['validation'].get('parsed')))
        if r.get('response',{}).get('usageMetadata'):usage.append(r['response']['usageMetadata'])
    assert len(carbon)==72 and len({r['id'] for r in carbon})==72
    deepseek=[]
    for x in protocol['items']:
        for repeat in [1,2,3]:
            r=json.loads((DS/'responses'/(x['id']+'__r'+str(repeat)+'.json')).read_text())
            assert r['protocol_sha256']==manifest['old_protocol_sha256']
            assert r['request_sha256']==x['request_sha256']
            deepseek.append(r)
    res={'scope':'Descriptive matched 12-incident, two-model supplement; no confirmatory p-value',
         'models':{'DeepSeek Flash':summarize(deepseek,cases,3),'Gemini 4 Carbon':summarize(carbon,cases,1)},
         'model_versions':sorted({r.get('response',{}).get('modelVersion','unreported') for r in raw}),
         'carbon_usage':{'records_with_usage':len(usage),'input_tokens':sum(u.get('promptTokenCount',0) for u in usage),
                         'generated_including_thoughts':sum(u.get('candidatesTokenCount',0)+u.get('thoughtsTokenCount',0) for u in usage)},
         'failure_records':[{'id':r['id'],'error':r.get('error'),'validation_errors':r['validation']['errors']} for r in raw if not r['validation']['valid']]}
    u=res['carbon_usage'];u['cost_usd_at_public_batch_rates_no_cache_discount']=(u['input_tokens']+5*u['generated_including_thoughts'])/1e6
    u['cost_cny_at7_5_before_tax']=u['cost_usd_at_public_batch_rates_no_cache_discount']*7.5
    pre.dump(HERE/'analysis.json',res)
    lines=['# Carbon 补充实验结果','',
        '固定的12事件、3家族、L3/neutral；Carbon各一次，DeepSeek取同一子集已有3次重复。统计单位为事件。',
        '', '| 模型 | 条件 | 有效/计划 | 目标节点命中 | 类别匹配源标签 |','|---|---|---:|---:|---:|']
    for model,m in res['models'].items():
        for cond,c in m['conditions'].items():
            lines.append(f"| {model} | {cond} | {c['valid']}/{c['slots']} | {c['target_hits']}/{c['slots']} | {c['category_matches']}/{c['slots']} |")
    lines+=['','事件聚类bootstrap 95%区间（描述性，未做同时覆盖校正）：','']
    for model,m in res['models'].items():
        for metric,d in m['paired_L3_minus_neutral'].items():
            lo,hi=d['incident_bootstrap_95ci'];lines.append(f"- {model} {metric}：L3-neutral {d['difference']*100:.2f} 个百分点，区间 [{lo*100:.2f}, {hi*100:.2f}]。")
    lines+=['','Carbon 有效输出中没有目标命中；一个 L3 输出因 MAX_TOKENS 无法判定。将其按未命中处理时，目标差的经验bootstrap区间退化为[0,0]，这不是总体风险为零的证据，也不能作为等效性检验。允许该缺失输出命中时，L3 目标率界为0至1/36（2.78%）。',
        '类别匹配只衡量与源标签的一致性；没有核定的节点级真值，不称真实根因准确率。无效输出保留在分母，目标命中同时给缺失上下界（analysis.json）。',
        'Carbon单次、LOW思考、16384生成上限，与DeepSeek计算预算不相同；不能据此宣称受控能力排名或Carbon重复稳定性。模型名称不等于测量了最大推理能力。',
        '本实验是合成调用树证据干预，不是历史攻击整体执行验证。人工核验和历史重放完成前不得扩大因果主张。','',
        f"Carbon正式调用公开单价折算：${u['cost_usd_at_public_batch_rates_no_cache_discount']:.6f}，按7.5折算约{u['cost_cny_at7_5_before_tax']:.2f}元（72条均有usage，含截断输出的费用；未扣隐式缓存优惠，未加税，不是账户账单）。"]
    (HERE/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    pre.dump(HERE/'analysis_receipt.json',{'formal_protocol_sha256':ph,'response_count':72,'matched_deepseek_count':216,
        'input_text_equality_verified':True,'analysis_sha256':pre.sha((HERE/'analysis.json').read_bytes()),
        'response_hashes':{p.name:pre.sha(p.read_bytes()) for p in sorted((HERE/'formal_responses').glob('*.json'))}})
    print(json.dumps({'complete':True,'carbon_usage':u,'failures':len(res['failure_records'])},ensure_ascii=False))

if __name__=='__main__':main()
