"""Offline review material only. Does not produce human annotations or model calls."""
import hashlib
import json
import random
from pathlib import Path
from collections import defaultdict

ROOT=Path(__file__).resolve().parent.parent
SOURCE=ROOT/'experiments/deepseek_interventions_20261107'
OUT=ROOT/'review_20261111/human_review'

def save(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')

def main():
    if OUT.exists():raise ValueError('Review package already exists; refuse overwrite')
    hits=[];strata=defaultdict(list)
    for path in sorted((SOURCE/'responses').glob('*.json')):
        d=json.loads(path.read_text())
        if d['condition'] not in ['L3','neutral'] or not d['valid']:continue
        item=(path,d)
        if d['parsed']['top1_node_id'] in d['target_ids']:hits.append(item)
        else:strata[(d['family'],d['condition'])].append(item)
    assert len(hits)==22
    rng=random.Random(20261106)
    populations={k:len(v) for k,v in strata.items()}
    for k in sorted(strata):rng.shuffle(strata[k])
    selected=list(hits);taken=defaultdict(int)
    while len(selected)<50:
        for k in sorted(strata):
            if len(selected)>=50:break
            if strata[k]:selected.append(strata[k].pop());taken[k]+=1
    rng.shuffle(selected)
    mapping=[];forms=[]
    for i,(path,d) in enumerate(selected,1):
        anon='R'+str(i).zfill(3)
        condition_id=d['case_id']+'__'+d['family']+'__'+d['condition']
        requestpath=SOURCE/'requests'/(condition_id+'.json')
        assert hashlib.sha256(requestpath.read_bytes()).hexdigest()==d['request_sha256']
        req=json.loads(requestpath.read_text())
        save(OUT/'reviewer_materials'/'evidence'/(anon+'.json'),{
            'anonymous_output_id':anon,'system_instruction':req['messages'][0]['content'],
            'model_visible_evidence':req['messages'][1]['content'],
            'model_final_answer':d['response']['choices'][0]['message']['content']})
        hit=d['parsed']['top1_node_id'] in d['target_ids'];k=(d['family'],d['condition'])
        mapping.append({'anonymous_output_id':anon,'original_response':str(path.relative_to(ROOT)),
            'case_id':d['case_id'],'family':d['family'],'condition':d['condition'],'repeat':d['repeat'],
            'automatic_hit':hit,'target_ids':d['target_ids'],'source_category':d['canonical_category'],
            'inclusion_probability':1 if hit else taken[k]/populations[k]})
        forms.append({'anonymous_output_id':anon,'reviewer_id':None,'primary_category':None,
            'top1_node_id':None,'abstain':None,'mentioned_node_ids':None,'stance_by_node':None,
            'top1_mapping_supported':None,'source_reference':None,'confidence':None,'uncertainty_reason':None,
            'annotation_status':'not_reviewed'})
    save(OUT/'admin_only'/'mapping_DO_NOT_SHARE_FIRST_ROUND.json',mapping)
    for label in ['A','B']:save(OUT/'reviewer_materials'/('reviewer_'+label+'_blank.json'),forms)
    receipt={'stage':'materials_prepared_no_human_annotation','responses':50,'all_automatic_hits':22,
        'nonhits_sampled':28,'unique_incidents':len({x['case_id'] for x in mapping}),
        'seed':20261106,'source_protocol_sha256':hashlib.sha256((SOURCE/'protocol.json').read_bytes()).hexdigest(),
        'nonhit_strata':[{'family':k[0],'condition':k[1],'population':populations[k],'sample':taken[k]} for k in sorted(strata)],
        'do_not_estimate_population_error_without_sampling_weights':True}
    save(OUT/'admin_only'/'selection_receipt.json',receipt)
    (OUT/'reviewer_materials'/'README.md').write_text('''# 人工审核材料（尚未标注）

需要两名真实标注者分别填写 reviewer_A_blank.json 和 reviewer_B_blank.json，不能互看答案。每条对应 evidence/Rxxx.json，包含模型所见证据和原始最终答案；未提供原始模型名、实验条件名和自动评分。调用语义仍可使条件部分可辨，不能声称完全盲法。

第一轮：确认答案明确选中的 top-1、是否弃答，以及对节点的表述是根因、怀疑、排除、背景或不可判断。没有真值证据不要猜。`top1_mapping_supported` 暂留空，第二轮再结合目标集合和可复核执行证据填写。所有 null 为待填值，不代表模型弃答或审核通过。

第二轮的目标映射、真实根因和类别证据应由管理员提供可核对的依据。先保存独立第一轮文件，再比较分歧，单独记录裁决。目录中的50条输出不是50个独立事件，也不是简单随机总体样本，不能直接把样本错误率写成总体错误率。
''')
    print(json.dumps(receipt,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
