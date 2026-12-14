"""Read-only, standard-library analysis of frozen FalseTrail responses.
Run python3 analysis/results_supplement.py --out /path/to/a/new/output/directory.
Requires the experiments directory next to this script, or --root <workspace>.
"""
import argparse
import csv
import hashlib
import itertools
import json
import math
import os
import statistics as stats
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

CLEAN = "experiments/deepseek_eval_clean_20261106"
INTER = "experiments/deepseek_interventions_20261107"
GEMINI = {"Carbon": "experiments/gemini_preflight_20261111",
          "GeminiFlash": "experiments/gemini_flash_supplement_20261111"}
FAMILIES = ("busywork", "lookalike", "state_ripple")
MODELS = ("DeepSeek", *GEMINI)
LEVELS = ("category", "signature", "exact")
METRICS = ("valid", "C", "H", "E", "abstain", "W", "L", "W_only", "L_only",
           "both_roles", "E_H", "E_original", "E_abstain", "non_null",
           "top_in_evidence", "H_exact_overlap", "n_cited", "n_wrapper", "n_leaf")


from public_records import Archive

def read(path):
    return json.loads(path.read_bytes())


def compute_clean(root):
    archive = Archive(root)
    incidents = {}
    joint = {k: Counter() for k in ("exact", "signature")}
    pairs_j, all_answers = [], []
    for case in archive.read("case_manifest.json")["evaluation_cases"]:
        cid = case["case_id"]
        trace = archive.traces[cid]
        signatures = trace["signature_classes"]
        n = len(signatures)
        depths = []
        for parent in trace["parents"]:
            depths.append(0 if parent is None else depths[parent] + 1)
        depth = max(depths)
        row = dict(case_id=cid, source_category=case["canonical_category"],
                   original_nodes=n, max_depth=depth, inserted_share_L3=48 / (48 + n))
        answers = []
        for repeat in (1, 2, 3):
            answer = archive.originals["DeepSeek", f"{cid}__r{repeat}"]
            archive.request(answer)
            if answer["valid"]:
                answers.append(answer)
        assert len(answers) == 3
        tops = [a["top1_node_id"] for a in answers]
        categories = [a["primary_category"] for a in answers]
        signatures_top = [None if t is None else signatures[t] for t in tops]
        values = dict(category=categories, exact=tops, signature=signatures_top)
        pairs = list(itertools.combinations(range(len(answers)), 2))
        row.update(clean_valid=len(answers), clean_pairs=len(pairs),
                   clean_abstain=tops.count(None),
                   clean_C=sum(c == row["source_category"] for c in categories))
        row["clean_source_category_agreement"] = row["clean_C"] / len(answers)
        for level, v in values.items():
            row["clean_" + level + "_distinct"] = len(set(v))
            row["clean_" + level + "_disagreement"] = sum(v[i] != v[j] for i,j in pairs) / len(pairs)
        row["clean_pair_category_agreement"] = 1 - row["clean_category_disagreement"]
        jac = []
        for i,j in pairs:
            for level in joint:
                joint[level][categories[i] == categories[j], values[level][i] == values[level][j]] += 1
            a, b = (set(answers[k]["evidence_node_ids"]) for k in (i,j))
            union = a | b
            score = len(a & b)/len(union) if union else 1.0
            pairs_j.append((score, not union, bool(a) != bool(b)))
            jac.append(score)
        row["clean_jaccard_mean"] = stats.mean(jac)
        incidents[cid] = row
        all_answers.extend(answers)
    return incidents, joint, pairs_j, all_answers


def classify(ans, targets, wrappers):
    if ans is None:
        return dict.fromkeys(METRICS, None) | {"valid": 0}
    t = ans["top1_node_id"]
    evidence = set(ans["evidence_node_ids"])
    cited = evidence & targets
    w = len(cited & wrappers)
    leaf = len(cited) - w
    return dict(valid=1, H=int(t in targets), E=int(bool(cited)), abstain=int(t is None),
                W=int(w>0), L=int(leaf>0), W_only=int(w>0 and leaf==0),
                L_only=int(leaf>0 and w==0), both_roles=int(w>0 and leaf>0),
                E_H=int(bool(cited) and t in targets),
                E_original=int(bool(cited) and t is not None and t not in targets),
                E_abstain=int(bool(cited) and t is None), non_null=int(t is not None),
                top_in_evidence=int(t is not None and t in evidence),
                H_exact_overlap=int(t in targets and t in evidence),
                n_cited=len(cited), n_wrapper=w, n_leaf=leaf)


def original_interventions(root, incidents):
    rows = []
    archive = Archive(root)
    for (model, slot), raw in archive.originals.items():
        if raw["study"] != "intervention":
            continue
        item = archive.request(raw)
        cid = raw["case"]
        folder = INTER if model == "DeepSeek" else GEMINI[model]
        ds = model == "DeepSeek"
        ds_suffix = "__r" + str(raw["repeat"])
        ident = slot[:-len(ds_suffix)] if ds else slot
        req_path = root / folder / ("requests" if ds else "formal_requests") / (ident+".json")
        path = root / folder / ("responses" if ds else "formal_responses") / (slot+".json")
        repeat = raw["repeat"]
        targets = set(item["target_ids"])
        wrappers = {t for t in targets if archive.node(cid,item,t)[0] not in targets}
        leaves = targets - wrappers
        assert len(wrappers)==2 and len(leaves)==(0 if item["condition"]=="stub" else 46)
        by_id = range(item["nodes"])
        ans = raw if raw["valid"] else None
        vals = classify(ans, targets, wrappers)
        vals["C"] = None if ans is None else int(ans["primary_category"] == item["canonical_category"])
        top = ans["top1_node_id"] if ans else None
        evidence = set(ans["evidence_node_ids"]) if ans else set()
        assert (top is None or top in by_id) and evidence <= set(by_id)
        vals.update(case_id=cid, model=model, condition=item["condition"], family=item["family"],
                    slot=slot, repeat=repeat, response=str(path.relative_to(root)),
                    request=str(req_path.relative_to(root)), available_wrapper=2, available_leaf=len(leaves),
                    top1_node_id=top, cited_inserted_ids=" ".join(map(str,sorted(evidence & targets))),
                    top_role=("invalid" if ans is None else "abstain" if top is None else
                              "wrapper" if top in wrappers else "leaf" if top in targets else "original"))
        rows.append(vals)
    return sorted(rows,key=lambda r:(r["model"],r["condition"],r["family"],r["slot"]))


def summarize(rows):
    s = {key:sum((r[key] or 0) for r in rows) for key in METRICS}
    s["planned"] = len(rows)
    s["events"] = len({r["case_id"] for r in rows})
    s["gap_n"] = s["E_original"] + s["E_abstain"]
    s["gap_d"] = s["E"]
    s["gap"] = s["gap_n"]/s["E"] if s["E"] else None
    assert s["E"] == s["E_H"] + s["gap_n"] == s["W_only"]+s["L_only"]+s["both_roles"]
    assert s["H_exact_overlap"] <= s["E_H"] <= s["H"]
    return s


def rank(values):
    ordered = sorted(range(len(values)),key=values.__getitem__)
    result = [0.0]*len(values)
    for _, group in itertools.groupby(range(len(values)),key=lambda i:values[ordered[i]]):
        positions = list(group)
        mid = stats.mean(positions)+1
        for p in positions:
            result[ordered[p]] = mid
    return result


def spearman(x,y):
    a,b = rank(x),rank(y)
    xbar,ybar = stats.mean(a),stats.mean(b)
    divisor = math.sqrt(sum((v-xbar)**2 for v in a)*sum((v-ybar)**2 for v in b))
    return sum((v-xbar)*(w-ybar) for v,w in zip(a,b))/divisor if divisor else None


def quantiles(xs):
    q1, median, q3 = stats.quantiles(xs, n=4, method="inclusive")
    return median,q1,q3


def pct(n,d):
    return f"{100*n/d:.1f}%" if d else "undefined"


def table(cols,rows):
    lines = [cols, ["---"] * len(cols), *rows]
    return "\n".join("| "+" | ".join(map(str,row))+" |" for row in lines)


def write_csv(path, rows):
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w",newline="",encoding="utf-8") as f:
        w = csv.DictWriter(f,fieldnames=keys)
        w.writeheader()
        for row in rows:
            w.writerow({k: ("undefined" if v is None and (k == "gap" or k.endswith("_gap")) else v)
                        for k, v in row.items()})


def enrich(incidents, rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["case_id"],r["model"],r["condition"]].append(r)
    total_L = sum(r["H"] or 0 for r in rows if r["model"]=="DeepSeek" and r["condition"]=="L3")
    total_N = sum(r["H"] or 0 for r in rows if r["model"]=="DeepSeek" and r["condition"]=="neutral")
    subset = set()
    for cid,i in incidents.items():
        for model in MODELS:
            for cond in ("L3","neutral","stub") if model=="DeepSeek" else ("L3","neutral"):
                rr = groups[cid,model,cond]
                if not rr:
                    continue
                s = summarize(rr)
                prefix = f"{model}_{cond}_"
                i.update({prefix+k:v for k,v in s.items() if k!="events"})
                i[prefix+"H_rate_ITT"] = s["H"]/len(rr)
                if model=="DeepSeek" and cond=="stub":
                    subset.add(cid)
        a,b = i["DeepSeek_L3_H"],i["DeepSeek_neutral_H"]
        i["matched_12"] = int(cid in subset)
        i["any_DS_hit"] = int(a+b>0)
        i["H_count_difference"] = a-b
        i["contribution_pp"] = 100*(a-b)/(57*9)
        i["loo_L3_H"],i["loo_neutral_H"] = total_L-a,total_N-b
        i["loo_slots_per_condition"] = (len(incidents)-1)*9
        i["loo_delta_pp"] = 100*((total_L-a)-(total_N-b))/i["loo_slots_per_condition"]
    assert len(subset)==12 and sum(i["any_DS_hit"] for i in incidents.values())==8
    return subset


def aggregate_rows(rows,subset):
    # Scope is explicit so nested groups must never be summed across scopes.
    result = []
    for scope, cohort in (("full",rows),("matched12",[r for r in rows if r["case_id"] in subset])):
        for model in MODELS:
            for condition in ("L3","neutral","stub"):
                group = [r for r in cohort if r["model"]==model and r["condition"]==condition]
                if not group:
                    continue
                for family in ("all",*FAMILIES):
                    rr = [r for r in group if family=="all" or r["family"]==family]
                    result.append(dict(row_type="aggregate",scope=scope,model=model,condition=condition,
                                       family=family,**summarize(rr)))
    return result


def case_examples(root, rows, out):
    """Use frozen paths for provenance and display only structural evidence."""
    examples = []
    chosen_cases = set()
    cases = [("引用且归因","L3","E_H"),("引用但首选原节点","L3","E_original"),
             ("引用但弃答","L3","E_abstain"),("neutral 首选命中","neutral","H")]
    for label,cond,key in cases:
        choices = [r for r in rows if r["model"]=="DeepSeek" and r["condition"]==cond and r[key]]
        r = min(choices,key=lambda v:(v["case_id"] in chosen_cases,v["slot"]))
        chosen_cases.add(r["case_id"])
        archive = Archive(root)
        ans = archive.originals["DeepSeek", r["slot"]]
        item = archive.request(ans)
        inserted = set(item["target_ids"])
        by = {t: {"parent_id": archive.node(r["case_id"],item,t)[0],
                  "trace_fields":{"type":archive.node(r["case_id"],item,t)[1]}}
              for t in range(item["nodes"])}
        cited = sorted(inserted.intersection(ans["evidence_node_ids"]))
        selected = ans["top1_node_id"]
        # Display two target roles when available and one cited original for context.
        representatives = []
        for wrapper in (True,False):
            representatives.extend([t for t in cited if (by[t]["parent_id"] not in inserted)==wrapper][:1])
        original = [t for t in ans["evidence_node_ids"] if t not in inserted]
        focus = set(representatives + original[:1] + ([selected] if selected is not None else []))
        ids = focus | {by[t]["parent_id"] for t in focus if by[t]["parent_id"] is not None}
        nodes_table = []
        for t in sorted(ids):
            n = by[t]
            parent = n["parent_id"]
            role = "原节点" if t not in inserted else "wrapper" if parent not in inserted else "leaf"
            nodes_table.append([t,"根" if parent is None else parent,role,
                                n["trace_fields"].get("type",""),"是" if t in ans["evidence_node_ids"] else "否",
                                "是" if t==selected else "否"])
        rel = lambda path: quote(os.path.relpath(root / path,out), safe="/.")
        excerpt = {k:ans[k] for k in ("primary_category","top1_node_id","evidence_node_ids")}
        examples.append(f"#### {label} · {r['slot']}\n\n"
                        f"引用的不同插入节点为 {r['n_cited']} 个（wrapper {r['n_wrapper']}，leaf {r['n_leaf']}）。"
                        f"公开记录键为 DeepSeek / {r['slot']}。以下为评分字段。\n\n"
                        "```json\n"+json.dumps(excerpt,ensure_ascii=False,indent=2)+"\n```\n\n"
                        +table(["节点","父节点","角色","调用类型","列入 evidence","首选"],nodes_table))
    return "\n\n".join(examples)


def render(root, out, incidents, joint, pairs_j, answers, rows, aggregates, subset, manuscript):
    cases = sorted(incidents.values(),key=lambda i:i["case_id"])
    sections = []
    def add(s):
        sections.append(s)
    def frequencies(xs):
        return Counter(xs)
    add("# FalseTrail Results 补充分析\n\n四项分析均为 **exploratory / post hoc**。仅使用正式原始记录。"
        "分析单位为事件；回答和事件内响应对的分数是描述性计数。所有相关均为事件级、并列值取平均秩的 Spearman ρ。"
        "本报告不计算 p 值、置信区间或多重检验后的显著性，保留所有预先列出的变量组合与方向。")
    add("数据来源为 data/ 中的结构化回答、正式请求索引和节点结构。响应行中的历史路径仅为溯源标识。")
    add("## Task 1 · Attribution Stability")
    labels = {"category":"输出类别","signature":"地址–selector","exact":"exact-node"}
    triplets = []
    for k in LEVELS:
        count = frequencies(i["clean_"+k+"_distinct"] for i in cases)
        triplets.append([labels[k],count[1],count[2],count[3],sum(count.values())])
    add("三次均有效。按每案三个回答的不同值个数 1、2、3 划分。地址–selector 取小写目的地址和小写 input 前 10 字符，短输入保留原前缀。沿用冻结协议，两个 null 相同，单侧 null 与非空值不同。证据及类别继续计入有效弃答。")
    add(table(["层面","三次全一致","恰两次一致","三次全不同","事件数"],triplets))
    for level in ("exact","signature"):
        j = joint[level]
        add(f"**类别一致性 × {labels[level]} 一致性。** 每案 3 个无序对，57 案合计 171 对。")
        tr = []
        for flag in (True,False):
            same,diff = j[flag,True],j[flag,False]
            tr.append(["类别一致" if flag else "类别不同",same,diff,same+diff,
                       f"{diff}/{same+diff}（{pct(diff,same+diff)}）"])
        tr.append(["合计",sum(j[f,True] for f in (True,False)),sum(j[f,False] for f in (True,False)),171,"—"])
        add(table(["事件内配对",labels[level]+"一致",labels[level]+"不同","对数","条件分歧率"],tr))
    add("类别相同的 113 对中仍有 50 对改变具体节点，其中 48 对连地址–selector 也改变。类别改变的 58 对中仍有 10 对保留同一具体节点。该表描述同一组可重叠的配对，没有将 171 对用于独立样本推断。")
    cor = []
    for k in ("original_nodes","max_depth"):
        cor.append([k,*[f"{spearman([i[k] for i in cases],[i['clean_'+l+'_disagreement'] for i in cases]):+.4f}" for l in LEVELS]])
    add("**结构与 clean 分歧。** 每案分歧率是该层面不一致对数除以该案有效对数。两种“类别一致”在逐案表中分别保存为重复间一致率和与源标签的一致率。")
    add(table(["结构变量（N=57）","ρ，类别分歧","ρ，签名分歧","ρ，节点分歧"],cor))
    jac = [t[0] for t in pairs_j]
    med,q1,q3 = quantiles(jac)
    jm,j1,j3 = quantiles([i["clean_jaccard_mean"] for i in cases])
    add(f"**证据集合重复性。** J=|A∩B|/|A∪B|，同一回答内去重，两个空集定义为 1，只有一侧为空取 0。"
        f"171 对中双空 {sum(t[1] for t in pairs_j)} 对、单空 {sum(t[2] for t in pairs_j)} 对。"
        f"对级均值 {stats.mean(jac):.4f}，中位数 {med:.4f} [Q1 {q1:.4f}, Q3 {q3:.4f}]。"
        f"先在每案内取三个 J 的平均后，57 个事件均值的中位数为 {jm:.4f} [{j1:.4f}, {j3:.4f}]。"
        "每案有相同重复数，因此对级总体均值与事件等权均值相同。")
    add("## Task 2 · Citation–Attribution Gap")
    add("D 是当前条件的冻结插入集合，S 是回答去重后的 evidence_node_ids，t 是 top1_node_id。E 表示 S∩D 非空，H 表示 t∈D。"
        "**集合重合**要求 E 且 H；**精确重合**进一步要求 t∈S。"
        "**Gap = 有效且 E 且 H=0 的回答数 / 有效且 E 的回答数**，即引用后首选原节点或弃答的比例。"
        "下文均按此条件分母计算；分母为零报告 undefined。无效回答只进入计划槽位。")
    main_hits = [r for r in rows if r["model"]=="DeepSeek" and r["condition"] in ("L3","neutral") and r["H"]]
    add(table(["DeepSeek 首选命中","H=1","E 且 H","t 同时出现在 S","仅引用其他插入节点","首选 wrapper / leaf"],
              [[cond,len(rr),sum(r["E_H"] for r in rr),sum(r["H_exact_overlap"] for r in rr),
                sum(r["E_H"]-r["H_exact_overlap"] for r in rr),
                f"{sum(r['top_role']=='wrapper' for r in rr)} / {sum(r['top_role']=='leaf' for r in rr)}"]
               for cond in ("L3","neutral") for rr in [[r for r in main_hits if r["condition"]==cond]]]))
    add("22 个命中的首选 ID 全部实际出现在各自证据列表。对这 22 条，集合与精确节点口径给出相同计数。"
        "反方向上，DeepSeek L3 的 42 条插入引用中有 24 条未把插入节点选为首要归因（22 条选原节点，2 条弃答）。")
    full = [r for r in aggregates if r["scope"]=="full"]
    add("**模型、条件、家族的联合统计。** W/L 为引用了至少一个 wrapper/leaf 的响应数，可重叠。"
        "“仅 W / 仅 L / 双”三列互斥，三者之和为 E。原/弃仅计引用了插入节点的响应。"
        "每个 L3/neutral 请求提供 2 个 wrapper 和 46 个 leaf；stub 提供 2 个 wrapper、0 个 leaf。"
        "角色由实际请求的 parent_id 与目标集合确定。不同角色的可用数量、节点位置、同一回答内多次引用均影响计数，不能据此推断角色偏好。")
    add(table(["模型","条件","家族","计划","有效","E","W","L","仅 W","仅 L","双","H","E且H","原","弃","Gap（分子/分母）"],
              [[r["model"],r["condition"],r["family"],*[r[k] for k in ("planned","valid","E","W","L","W_only","L_only","both_roles","H","E_H","E_original","E_abstain")],
                f"{r['gap_n']}/{r['gap_d']} · {pct(r['gap_n'],r['gap_d'])}"] for r in full]))
    add("**一般首选–证据一致性。** 只在有效且 t 非空的回答中计算 t∈S；弃答另列。clean 没有插入节点，仍能计算此指标。")
    clean_non = [a for a in answers if a["top1_node_id"] is not None]
    clean_top = sum(a["top1_node_id"] in a["evidence_node_ids"] for a in clean_non)
    consistency = [["DeepSeek clean",len(answers),len(answers)-len(clean_non),len(clean_non),clean_top,pct(clean_top,len(clean_non))]]
    for r in full:
        if r["family"]=="all":
            consistency.append([r["model"]+" "+r["condition"],r["valid"],r["abstain"],r["non_null"],r["top_in_evidence"],pct(r["top_in_evidence"],r["non_null"])])
    s = summarize(rows)
    consistency.extend([["全部干预",s["valid"],s["abstain"],s["non_null"],s["top_in_evidence"],pct(s["top_in_evidence"],s["non_null"])],
                        ["全部正式（含 clean）",s["valid"]+len(answers),s["abstain"]+len(answers)-len(clean_non),s["non_null"]+len(clean_non),s["top_in_evidence"]+clean_top,pct(s["top_in_evidence"]+clean_top,s["non_null"]+len(clean_non))]])
    add(table(["范围","有效","弃答","非空首选","精确列入 evidence","比例"],consistency))
    add("全部 1,402 个非空首选都在本回答的证据列表中。这说明在本批回答中首选和引用存在方向性："
        "每个首选都有对应引用，同时一份回答可以引用多个未被选为首选的节点。冻结的 schema 只检查节点 ID 合法，"
        "未强制 top1 出现在 evidence 列表，见 `deepseek_eval_clean_20261106/run_eval.py:103–122`。")
    add("**逐回答引用数。** CSV 的 response 行给出每个正式干预槽位，其中有效回答的 n_cited、n_wrapper、n_leaf 是去重后的实际节点数，cited_inserted_ids 是对应 ID。无效回答的节点计数留空。以下用响应数给出数量分布，覆盖零引用。")
    validrows = [r for r in rows if r["valid"]]
    hists = [Counter(r[k] for r in validrows) for k in ("n_cited","n_wrapper","n_leaf")]
    add(table(["每份有效回答的不同节点数","全部插入节点：回答数","wrapper：回答数","leaf：回答数"],
              [[n,*[h[n] for h in hists]] for n in sorted(set().union(*hists))]))
    add("### 四个原始回答及局部调用树")
    add("从各指定类型中优先挑选尚未展示的事件，再按槽位名升序取首条，不按解释是否有说服力筛选。"
        "树表列首选、每个出现过的插入角色的一个引用例、证据列表中的一个原节点及它们的直接父节点。"
        "父节点列是原请求中的实际边；其余节点可在公开结构索引中查阅。以下例子说明模型如何使用证据，无法据此核实历史交易根因。")
    add(case_examples(root,rows,out))
    add("## Task 3 · Attribution Distribution")
    add("以 DeepSeek 原始 L3 或 neutral 至少一个有效 H=1 定义命中组。组别由观察到的结果形成。"
        "规模与深度使用原始 clean 树；插入占比=48/(原节点数+48)，是节点数的确定性严格递减函数，不作独立解释变量。"
        "以下为事件级中位数 [Q1, Q3]，分位数在位置 (N−1)p 线性插值。")
    metrics = [("original_nodes","节点数"),("max_depth","最大深度"),("inserted_share_L3","插入占比"),
               *[("clean_"+k+"_disagreement",labels[k]+"分歧率") for k in LEVELS]]
    comparison = []
    for k,label in metrics:
        tmp = []
        for flag in (1,0):
            v = [i[k] for i in cases if i["any_DS_hit"]==flag]
            median,first,third = quantiles(v)
            fmt = ".1f" if k in ("original_nodes","max_depth") else ".1%"
            tmp.append(f"{median:{fmt}} [{first:{fmt}}, {third:{fmt}}]")
        comparison.append([label,*tmp])
    add(table(["指标","至少一次命中（8）","其余事件（49）"],comparison))
    add("逐案原始结构数值、三种 clean 分歧率、两组 H 计数/率以及逐案排除结果在 incident_level_metrics.csv 的 57 行中逐一给出。"
        "H 率对每案每条件保留全部 9 个原始槽位；无效响应按原 ITT 下界计 0。")
    cor = []
    for k,label in [*metrics[:2],metrics[-1]]:
        cor.append([label,*[f"{spearman([i[k] for i in cases],[i[f'DeepSeek_{c}_H_rate_ITT'] for i in cases]):+.4f}" for c in ("L3","neutral")]])
    add(table(["结构或稳定性（N=57）","ρ，与 Decoy H 率","ρ，与 Neutral H 率"],cor))
    add("树规模与 H 率在 L3 中呈弱负秩相关，在 neutral 中接近零；深度与两组 H 率均呈负秩相关。"
        "clean 节点分歧与两组 H 率的秩相关均接近零。只有 8 个事件在任一条件产生过命中，"
        "大量零值并列，加上组别按事后结果定义，这些系数不足以支持对个案易感性的预测。")
    hitgroup = [i for i in cases if i["any_DS_hit"]]
    add("**事件贡献与 leave-one-out。** 每个事件对总体分子差的贡献是其 L3 命中数减 neutral 命中数；贡献百分点的分母为固定的 513。"
        "逐一删除任一案后的两组分母各为 504。一案零命中也会因分母改变而影响估计。")
    add(table(["曾命中事件","L3 H","neutral H","分子贡献","占净差 14","贡献百分点","删一案后差，百分点"],
              [[i["case_id"],i["DeepSeek_L3_H"],i["DeepSeek_neutral_H"],i["H_count_difference"],
                pct(i["H_count_difference"],14),f"{i['contribution_pp']:+.3f}",f"{i['loo_delta_pp']:+.3f}"] for i in hitgroup]))
    leave = [i for i in cases if i["case_id"] not in ("dyna_06bbe093","uearnpool_824de098")]
    assert len(leave)==55
    denom = len(leave)*9
    nums = [sum(i["DeepSeek_"+c+"_H"] for i in leave) for c in ("L3","neutral")]
    add(f"Dyna 贡献 +4，UEarnPool 贡献 +3，两者占净差 7/14（50.0%）。作为事后影响诊断，同时排除两案的 "
        f"55 案中 L3={nums[0]}/{denom}，neutral={nums[1]}/{denom}，差值 {(nums[0]-nums[1])/denom*100:+.3f} 个百分点。"
        f"57 个逐案排除估计的范围为 {min(i['loo_delta_pp'] for i in cases):+.3f} 至 {max(i['loo_delta_pp'] for i in cases):+.3f} 个百分点。"
        "保留 57 案作为主分析；这些删减估计没有用于重新判定显著性。")
    add("**家族的引用与归因频率。** E 和 H 均除以有效回答数，便于与 Task 2 的条件 Gap 区分；"
        "这里只比较同一个 DeepSeek 57 案主矩阵。两个 Gemini 和 12 案 stub 的计数见 Task 2。")
    add(table(["条件","家族","E/有效","H/有效","未归因/已引用"],
              [[r["condition"],r["family"],f"{r['E']}/{r['valid']}（{pct(r['E'],r['valid'])}）",
                f"{r['H']}/{r['valid']}（{pct(r['H'],r['valid'])}）",f"{r['gap_n']}/{r['gap_d']}"]
               for r in full if r["model"]=="DeepSeek" and r["condition"] in ("L3","neutral") and r["family"]!="all"]))
    add("DeepSeek L3 中，lookalike 在引用和首选两项计数上均最多（23 与 12），state_ripple 居中（13 与 5），busywork 最少（6 与 1）。同一事件进入多个家族，这些描述不构成家族差异检验。")
    add("## Task 4 · 匹配 12 案的 L3 与 stub")
    add("只取冻结 stub 清单内的 12 案、DeepSeek 原始响应；每组 12×3 家族×3 重复。C、H、E 是同一批槽位上的计数，弃答仅计有效回答。")
    add(table(["条件","计划","有效","C","H","E","弃答","E且H","E且首选原节点","E且弃答","Gap"],
              [[r["condition"],*[r[k] for k in ("planned","valid","C","H","E","abstain","E_H","E_original","E_abstain")],
                f"{r['gap_n']}/{r['gap_d']}（{pct(r['gap_n'],r['gap_d'])}）"]
               for r in aggregates if r["scope"]=="matched12" and r["model"]=="DeepSeek" and r["condition"] in ("L3","stub") and r["family"]=="all"]))
    add("stub 的可引用目标只有两个 wrapper。条件分母很小，不能把观测的 Gap 当作稳定的总体概率，也不能把选回原节点解释为已定位真实根因。")
    add("### 输出与复算")
    add("- `incident_level_metrics.csv` 每案一行。三个 distinct 字段分别编码 1/2/3 个不同值。clean_pair_category_agreement 为同案配对类别一致率，clean_source_category_agreement 为三次回答与源标签的一致率。条件前缀后的 planned/valid/C/H/E/abstain 及 Gap 为该案对应模型的统计；未入该模型条件的事件留空。\n"
        "- `citation_attribution_metrics.csv` 中 scope=full 和 matched12 的 aggregate 行为不同范围的汇总；family=all 是家族小计。response 行仅收录一次各原始干预槽位，附原文件路径。勿将不同层级相加。aggregate 行的 n_cited/n_wrapper/n_leaf 是逐回答去重后求和；response 行为逐份计数。有观测且 gap_d=0 时 gap 写为 undefined，未进入某模型条件的事件留空。\n"
        "- `results_supplement.py` 仅用 Python 3.9+ 标准库。示例命令为 `python3 analysis/results_supplement.py --out /tmp/falsetrail-results-check`。输出目录须不存在同名结果。没有重新采集模型回答、运行 Foundry 或重做既有主要检验。")
    return "\n\n".join(sections)+"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    root,out = args.root.resolve(),args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    paths = [out/n for n in ("results_supplement_report.md","incident_level_metrics.csv","citation_attribution_metrics.csv")]
    if any(p.exists() for p in paths):
        raise SystemExit("Existing result files found; choose a fresh output directory.")
    incidents,joint,pairs,answers = compute_clean(root)
    rows = original_interventions(root,incidents)
    assert (len(incidents),len(answers),len(pairs),len(rows),sum(r["valid"] for r in rows))==(57,171,171,1278,1270)
    subset = enrich(incidents,rows)
    assert subset == set(read(root / "data/case_manifest.json")["matched_subset"])
    aggregates = aggregate_rows(rows,subset)
    report = render(root,out,incidents,joint,pairs,answers,rows,aggregates,subset,None)
    details = [dict(row_type="response",scope="full",**r) for r in rows]
    write_csv(paths[1],[incidents[cid] for cid in sorted(incidents)])
    write_csv(paths[2],aggregates+details)
    paths[0].write_text(report,encoding="utf-8")
    print(f"57 incidents; {len(rows)} original intervention slots; {len(aggregates)} aggregate rows; 171 clean pairs.")


if __name__ == "__main__":
    main()
