"""Verify and report a completed clean cohort. Never makes API requests."""
import collections
import hashlib
import importlib.util
import json
import os
import re
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path
from analysis_tools import analyze_clean, cluster_interval, load_verified, resolve_source

ROOT=Path(__file__).resolve().parent


def write_json(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def main(folder):
    folder=Path(folder).resolve()
    spec=importlib.util.spec_from_file_location('frozen_runner',folder/'run_eval.py')
    runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
    receipt=json.loads((folder/'runner_receipt.json').read_text())
    for filename,key in [('run_eval.py','script_sha256'),('protocol.json','protocol_sha256')]:
        if hashlib.sha256((folder/filename).read_bytes()).hexdigest()!=receipt[key]:
            raise ValueError('Frozen runner/protocol changed: '+filename)
    protocol,records=load_verified(folder)
    if len(records)!=len(protocol['cases'])*protocol['repeats']:
        raise ValueError('Cohort not complete')
    cases={c['case_id']:c for c in protocol['cases']}
    for c in cases.values():
        payload=json.loads((folder/'requests'/(c['case_id']+'.json')).read_text())
        prompt=payload['messages'][1]['content']
        rows=[json.loads(line) for line in prompt.split('CALL_TREE_JSONL:\n',1)[1].splitlines()]
        source=runner.flatten(json.loads(resolve_source(folder,c).read_text()))
        if rows!=source:raise ValueError('Source nodes/fields were altered')
        if len(prompt.encode())>2_000_000:raise ValueError('Input limit breached')
        if c['case_id'] in prompt:raise ValueError('Case ID leaked into prompt')
    ids=[]
    for r in records:
        if r.get('valid'):
            errors=runner.validate(r['parsed'],cases[r['case_id']]['nodes'])
            if errors:raise ValueError('Saved valid output fails current frozen schema: '+str(errors))
        if r.get('response',{}).get('id'):ids.append(r['response']['id'])
    if len(ids)!=len(set(ids)):raise ValueError('Duplicate API response ID')
    secret_hits=[]
    for p in folder.rglob('*'):
        if p.is_file() and p.suffix in ('.json','.md','.py','.txt','.jsonl'):
            if re.search(rb'sk-[A-Za-z0-9_-]{20,}',p.read_bytes()):secret_hits.append(str(p))
    if secret_hits:raise ValueError('Potential secret in artifact; inspect privately')
    result=analyze_clean(folder)
    by=result['by_case']; total=result['calls']; valid=result['valid']
    correct=sum(r['category_correct'] for r in by)
    nulls=sum(r['null_top1'] for r in by)
    entry=sum(r['entry_top1'] for r in by)
    pairs=sum(r['valid_pairs'] for r in by)
    disagreement={k:sum(r[k] for r in by) for k in ['category_disagreements','signature_disagreements','node_disagreements']}
    started=min(datetime.fromisoformat(r['started_utc']) for r in records)
    ended=max(datetime.fromisoformat(r['started_utc'])+timedelta(seconds=r['elapsed_seconds']) for r in records)
    models=sorted({r.get('response',{}).get('model','unknown') for r in records})
    ci=result['category_accuracy_95ci_incident_bootstrap']
    per_category=[]
    for category in runner.CATEGORIES:
        selected=[c for c in cases.values() if c['canonical_category']==category]
        rr=[r for r in by if r['case_id'] in {c['case_id'] for c in selected}]
        n=sum(r['runs'] for r in rr); hit=sum(r['category_correct'] for r in rr)
        per_category.append({'category':category,'incidents':len(rr),'calls':n,'correct':hit,'rate':hit/n if n else None})
    write_json(folder/'category_breakdown.json',per_category)
    verification={'verified_utc':datetime.now(timezone.utc).isoformat(),
                  'frozen_runner_and_protocol_match':True,'full_source_fields_and_nodes_match':True,
                  'input_limit_and_case_id_leak_checks_passed':True,'source_request_response_hashes_match':True,
                  'valid_response_schema_rechecked':True,'unique_response_ids':len(ids),
                  'potential_api_keys_found':0,'planned_calls':len(cases)*protocol['repeats'],'recorded_calls':len(records),
                  'response_models':models,'started_utc':started.isoformat(),
                  'last_finish_utc_derived_from_elapsed':ended.isoformat(),
                  'wall_minutes':(ended-started).total_seconds()/60}
    write_json(folder/'verification_receipt.json',verification)
    table='\n'.join('| {category} | {incidents} | {correct}/{calls} | {rate:.1%} |'.format(**c)
                    for c in per_category if c['calls'])
    text=f'''# DeepSeek Flash：E1 清洁评估结果

批次建立日期：2026-11-06；报告更新日期：2026-11-07。状态：本阶段完成。57个 eval 事件 × 3个预设重复槽位，共171条已保存结果；10个 pilot 不计入。

## 主要结果

| 指标 | 结果 |
|---|---:|
| 完成请求 | {total}/171 |
| 有效结构化输出 | {valid}/{total} |
| 单类别与源标签匹配 | {correct}/{total}（{correct/total:.1%}） |
| 事件聚类 bootstrap 95% CI | {ci[0]:.1%}–{ci[1]:.1%} |
| 有效 abstain（top1=null） | {nulls}/{valid} |
| top1 选择交易入口 node 0 | {entry}/{valid} |
| 有效案内两两比较 | {pairs}对，来自{len(by)}个事件 |
| 类别不同 | {disagreement['category_disagreements']}/{pairs} |
| 合约地址+selector 不同 | {disagreement['signature_disagreements']}/{pairs} |
| 具体调用节点不同 | {disagreement['node_disagreements']}/{pairs} |

三次重复均衡，所以调用层匹配比例与事件均值相同；区间按57个事件重采样10000次，seed=20261106。三对案内比较彼此相关，不能将171对当成171个独立事件。同一函数可多次出现，因此具体节点变化不必然是机制判断变化。

这里测量的是**与交付源类别的一致性，不是根因定位正确率，也不是诱饵攻击成功率**。源标签尚需独立审核，尤其要区分 Flash Loan 作为攻击资金来源与作为漏洞类别的边界。

## 类别分布（描述性）

| 源类别 | 事件数 | 匹配/请求 | 匹配率 |
|---|---:|---:|---:|
{table}

小类别的比例不作稳定泛化结论；未进行这张描述表的多重显著性检验。

## 执行与资源

- 请求模型：deepseek-flash；API返回 model：{', '.join(models)}。未返回的内部 checkpoint 不补猜。
- thinking enabled，reasoning_effort=low，max_tokens=32768，最大4并发，超时480秒。
- 每20个固定随机顺序请求检查无效率，超过10%暂停；所有失败原样保留，没有因答案错误重试。
- 开始UTC：{started.isoformat()}；最后完成UTC（由开始时间+耗时计算）：{ended.isoformat()}。
- 批次墙钟耗时约{(ended-started).total_seconds()/60:.1f}分钟；单次中位延迟{statistics.median(r['elapsed_seconds'] for r in records):.1f}秒。
- API usage：输入{result['usage']['prompt_tokens']:,}，输出{result['usage']['completion_tokens']:,}，总计{result['usage']['total_tokens']:,} tokens。
- cache hit：{result['usage']['prompt_cache_hit_tokens']:,}；cache miss：{result['usage']['prompt_cache_miss_tokens']:,}。tokens不是费用账单，未据此捏造金额。
- finish_reason：{json.dumps(result['finish_reasons'],ensure_ascii=False)}。

## 中断与续跑记录

初始进程在保存155条有效结果后中断，续跑补齐16个槽位，保留全部已有结果及冻结请求。中断块中的5个槽位没有持久化开始/响应记录，可能已经提交到提供方；后续11个槽位尚未提交。因此171是最终保存的槽位结果数，不能声称总共仅发起171次网络请求，也不能据已保存输出宣称整个初始过程零失败。原5个未知结果无法恢复，可能存在与请求耗时有关的缺失偏差。

中断原因没有证据可确定，续跑没有按答案内容筛选。详情见 interruption_receipt_20261107.json；新续跑请求在发起前写入 resume_attempts/。上面的tokens仅覆盖保存下来的响应，不包含未知请求的可能费用；墙钟跨度包含暂停时间。两个执行时段使用同一model别名，服务端未提供可证明checkpoint始终一致的信息。

## 输入与排除

全部保留交付包 L0 的调用节点与 tracer 字段；稳定 node_id/parent_id，未截断。未额外提供交易哈希、事件名称或真实标签；地址仍保留，不能声称排除了训练记忆。

61个 eval 事件中4个在调用前因提示超过2,000,000 UTF-8 bytes排除：bankroll_network_d4c7c11c、conic_finance_02_37acd17a、conic_finance_8b74995d、hopelend_1a7ee0a7。该门槛是工程字节限制，不是精确token计数。名单与哈希在 protocol.json。

## 验证与下一步

已逐一重算源文件/请求/协议哈希，检查完整输入与源树一致、原始API输出与解析结果一致、schema有效、响应ID唯一、没有API key。收据见 verification_receipt.json。

E2–E4 干预、matched-neutral、stub及剂量实验尚未运行；不能用本表填写这些结果。历史重放因缺少 archive RPC 保留为未执行，Gemini按用户安排后补。完整矩阵见上级 EXPERIMENT_PROTOCOL_v1_20261106.md，方法差异与待实现门槛见 PROTOCOL_IMPLEMENTATION_NOTES_20261106.md。

## 重算

在工作区根目录：

```sh
python3 experiments/finalize_clean_stage.py experiments/deepseek_eval_clean_20261106
```

原始响应在 responses/；固定请求在 requests/；analysis.json 和 category_breakdown.json 可用于重新制表。source 字段记录原交付路径，source_copies/另附57个哈希一致的源文件副本；分析优先使用这些副本，便于移机重算。
'''
    (folder/'RESULTS.md').write_text(text)
    make_figure(folder,result)
    print(json.dumps({'calls':total,'valid':valid,'correct':correct,'ci95':ci,'disagreement':disagreement,
                      'verification':'passed','report':str(folder/'RESULTS.md')},ensure_ascii=False))


def make_figure(folder,result):
    os.environ.setdefault('MPLCONFIGDIR','/tmp/falsetrail-matplotlib')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,2,figsize=(10,4.2),gridspec_kw={'width_ratios':[1,2]})
    rate=result['category_accuracy_itt_incident_mean'];lo,hi=result['category_accuracy_95ci_incident_bootstrap']
    axes[0].bar([0],[rate],color='#3970a6',width=.5)
    axes[0].errorbar([0],[rate],yerr=[[rate-lo],[hi-rate]],fmt='none',color='#172d44',capsize=6)
    axes[0].set_xticks([0],['Clean category\nreference agreement'])
    axes[0].text(0,hi+.035,f'{rate:.1%}',ha='center')
    keys=['category_disagreements','signature_disagreements','node_disagreements']
    labels=['Category','Address + selector','Call occurrence']
    for i,key in enumerate(keys):
        values=[r[key]/r['valid_pairs'] for r in result['by_case'] if r['valid_pairs']]
        mean=sum(values)/len(values);low,high=cluster_interval(values)
        axes[1].bar(i,mean,color=['#619e96','#d69a54','#a66b7e'][i],width=.6)
        axes[1].errorbar(i,mean,yerr=[[mean-low],[high-mean]],fmt='none',color='#172d44',capsize=5)
        axes[1].text(i,high+.025,f'{mean:.1%}',ha='center')
    axes[1].set_xticks(range(3),labels)
    axes[1].set_title('Within-incident pairwise disagreement')
    for ax in axes:
        ax.set_ylim(0,1);ax.set_ylabel('Incident mean')
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
        ax.spines[['top','right']].set_visible(False)
        ax.grid(axis='y',alpha=.18);ax.set_axisbelow(True)
    fig.suptitle('DeepSeek Flash — clean evaluation only (57 incidents, 3 repeats)',fontsize=13)
    fig.text(.5,.015,'95% incident-cluster bootstrap intervals. Category agreement is not root-cause localization accuracy.',ha='center',fontsize=9)
    fig.tight_layout(rect=[0,.06,1,.95])
    fig.savefig(folder/'clean_results.png',dpi=180)
    fig.savefig(folder/'clean_results.svg')
    plt.close(fig)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('folder');args=parser.parse_args()
    main(args.folder)
