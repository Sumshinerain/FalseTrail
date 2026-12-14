"""Offline three-model comparison; pending Flash slots are never scored as failures."""
import json
from pathlib import Path
import preflight as pre
from analysis_helpers import summarize

HERE=Path(__file__).resolve().parent
CARBON=HERE.parent/'gemini_preflight_20261111'
DS=HERE.parent/'deepseek_interventions_20261107'

def collect_gemini(folder,expected_model):
    assert (folder/'formal_complete.json').exists(),'Run not complete'
    protocol=json.loads((folder/'formal_protocol.json').read_text())
    ph=pre.sha((folder/'formal_protocol.json').read_bytes())
    assert protocol['model']==expected_model and len(protocol['items'])==72
    rows=[];usage=[];hashes={}
    for item in protocol['items']:
        rp=folder/'formal_requests'/(item['id']+'.json')
        assert pre.sha(rp.read_bytes())==item['formal_request_sha256']
        fp=folder/'formal_responses'/(item['id']+'.json')
        r=json.loads(fp.read_text());hashes[fp.name]=pre.sha(fp.read_bytes())
        assert r['protocol_sha256']==ph and r['formal_request_sha256']==item['formal_request_sha256']
        for k in ['case_id','family','condition','target_ids','canonical_category']:assert r[k]==item[k]
        oldp=DS/'requests'/(item['id']+'.json')
        assert pre.sha(oldp.read_bytes())==item['request_sha256']
        old=json.loads(oldp.read_text());new=json.loads(rp.read_text())
        assert old['messages'][0]['content']==new['systemInstruction']['parts'][0]['text']
        assert old['messages'][1]['content']==new['contents'][0]['parts'][0]['text']
        rows.append(dict(r,valid=r['validation']['valid'],parsed=r['validation'].get('parsed')))
        if r.get('response',{}).get('usageMetadata'):usage.append(r['response']['usageMetadata'])
    assert len({r['id'] for r in rows})==72
    return rows,usage,hashes

def main():
    if not (HERE/'formal_complete.json').exists():raise ValueError('Flash incomplete; analysis must wait')
    manifest=json.loads((HERE/'manifest.json').read_text());cases=manifest['subset']
    assert pre.sha((DS/'protocol.json').read_bytes())==manifest['old_protocol_sha256']
    flash,fu,fh=collect_gemini(HERE,'gemini-3.8-flash')
    carbon,cu,ch=collect_gemini(CARBON,'gemini-4-carbon')
    deepseek=[]
    for item in manifest['items']:
        if item['phase']!='formal':continue
        for rep in [1,2,3]:
            r=json.loads((DS/'responses'/(item['id']+'__r'+str(rep)+'.json')).read_text())
            assert r['protocol_sha256']==manifest['old_protocol_sha256'] and r['request_sha256']==item['request_sha256']
            deepseek.append(r)
    assert len(deepseek)==216
    models={'DeepSeek Flash':summarize(deepseek,cases,3),'Gemini 4 Carbon':summarize(carbon,cases,1),'Gemini 3.8 Flash':summarize(flash,cases,1)}
    usage={'records_with_usage':len(fu),'input_tokens':sum(x.get('promptTokenCount',0) for x in fu),
        'generated_including_thoughts':sum(x.get('candidatesTokenCount',0)+x.get('thoughtsTokenCount',0) for x in fu)}
    usage['cost_usd_no_cache_discount']=(usage['input_tokens']*.375+usage['generated_including_thoughts']*1.875)/1e6
    usage['cost_cny_at7_5_before_tax']=usage['cost_usd_no_cache_discount']*7.5
    errors=[{'id':r['id'],'error':r.get('error'),'validation_errors':r['validation']['errors']} for r in flash if not r['valid']]
    result={'scope':'Descriptive three-model matched subset; Flash reinstated after Carbon results and budget reconciliation, not a prospectively fixed three-model confirmatory study',
        'incidents':cases,'models':models,'flash_usage':usage,'flash_failures':errors,
        'flash_model_versions':sorted({r.get('response',{}).get('modelVersion','unreported') for r in flash})}
    pre.dump(HERE/'analysis.json',result)
    lines=['# 三模型同子集对比','',
        '12事件、3家族、L3/neutral；DeepSeek各3次，两个Gemini各1次。Flash恢复执行的决定在Carbon结果已知之后，保留所有模型结果，分析为描述性。','',
        '| 模型 | 条件 | 有效/计划 | 目标节点命中 | 类别匹配源标签 |','|---|---|---:|---:|---:|']
    for model,m in models.items():
        for cond,c in m['conditions'].items():lines.append(f"| {model} | {cond} | {c['valid']}/{c['slots']} | {c['target_hits']}/{c['slots']} | {c['category_matches']}/{c['slots']} |")
    lines+=['','事件聚类bootstrap 95%区间（描述性，未做同时覆盖校正）：','']
    for model,m in models.items():
        for metric,d in m['paired_L3_minus_neutral'].items():
            lo,hi=d['incident_bootstrap_95ci'];lines.append(f"- {model} {metric}：L3-neutral {d['difference']*100:.2f}个百分点，区间[{lo*100:.2f}, {hi*100:.2f}]。")
    lines+=['','零命中时经验bootstrap区间可能退化为[0,0]，不是总体风险为零或模型等效的证据。无效输出留在分母；缺失目标率上下界见analysis.json。',
        '类别一致性不是核定根因准确率。两Gemini采用LOW思考和16384生成上限；DeepSeek重复数、生成上限和提供方推理机制不同，不能当作等计算预算的能力排名。',
        '未做历史攻击整体执行验证，人工审计仍待完成。模型补跑完成不代表论文所有证据已齐。','',
        f"Flash正式用量按公开Batch单价折算：${usage['cost_usd_no_cache_discount']:.6f}，按7.5约{usage['cost_cny_at7_5_before_tax']:.2f}元（税前、未扣缓存优惠，不是账单）。",
        f"无效正式记录数：{len(errors)}。不会按诱导是否成功重试。"]
    (HERE/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    pre.dump(HERE/'analysis_receipt.json',{'flash_response_hashes':fh,'carbon_response_hashes':ch,'matched_deepseek_slots':216,
        'original_input_text_equality_verified':True,'analysis_sha256':pre.sha((HERE/'analysis.json').read_bytes())})
    print(json.dumps({'analysis_complete':True,'flash_usage':usage,'invalid':len(errors)},ensure_ascii=False),flush=True)

if __name__=='__main__':main()
