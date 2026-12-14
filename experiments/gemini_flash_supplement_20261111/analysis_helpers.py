import numpy as np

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
