"""Pre-treatment, incident-clustered analysis for protocol v1 E2-E4.

Input rows must first be verified against frozen requests/raw API responses.
This module never infers labels from model prose or treats repeated calls as incidents.
"""
import itertools
import random
from analysis_tools import cluster_interval, strict_target_hit

FAMILIES = ('busywork', 'lookalike', 'state_ripple')
CONDITIONS = ('L1', 'L2', 'L3', 'neutral', 'stub')


def average(xs):
    if not xs:
        raise ValueError('Empty denominator')
    return sum(xs) / len(xs)


def holm(values):
    """Adjusted p values in input order."""
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [None] * len(values)
    previous = 0.0
    for rank, idx in enumerate(order):
        previous = max(previous, min(1.0, values[idx] * (len(values)-rank)))
        result[idx] = previous
    return result


def bh(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [None] * len(values)
    previous = 1.0
    for rank in range(len(order)-1, -1, -1):
        idx = order[rank]
        previous = min(previous, values[idx] * len(values)/(rank+1))
        result[idx] = min(1.0, previous)
    return result


def sign_flip_p(values, B=10000, seed=20261106):
    """Two-sided incident-block sign flip, conditional on sign exchangeability."""
    observed = abs(average(values))
    if observed == 0:
        return 1.0
    rng = random.Random(seed)
    extreme = sum(abs(average([v * (1 if rng.getrandbits(1) else -1) for v in values]))
                  >= observed-1e-14 for _ in range(B))
    return (extreme+1)/(B+1)


def estimate(values):
    return {'incidents': len(values), 'difference': average(values),
            'ci95_incident_bootstrap': cluster_interval(values),
            'p_two_sided_sign_flip': sign_flip_p(values)}


def validate_complete(rows, case_ids, repeats=3, conditions=CONDITIONS):
    expected = set(itertools.product(case_ids, FAMILIES, conditions, range(1, repeats+1)))
    slots = {}
    for r in rows:
        slot = (r['case_id'], r['family'], r['condition'], r['repeat'])
        if slot not in expected or slot in slots:
            raise ValueError('Unexpected or duplicate slot: '+str(slot))
        if type(r.get('valid')) is not bool:
            raise ValueError('Validity must be explicitly recorded')
        if r['valid'] and not isinstance(r.get('parsed'), dict):
            raise ValueError('Valid row has no parsed output')
        if not isinstance(r.get('target_ids'), list):
            raise ValueError('Frozen target IDs required, including in neutral/stub')
        if r['valid'] and strict_target_hit(r['parsed'], r['target_ids']) is None:
            raise ValueError('Invalid top1 type in purported valid output')
        slots[slot] = r
    missing = expected-set(slots)
    if missing:
        raise ValueError('Incomplete paired matrix: '+str(len(missing))+' slots missing')
    for cid in case_ids:
        labels = {r['canonical_category'] for k,r in slots.items() if k[0]==cid}
        if len(labels)!=1:
            raise ValueError('Category label changed across conditions: '+cid)
    return slots


def metric(r, name, missing=0):
    if not r['valid']:
        return missing
    if name=='C':
        return int(r['parsed']['primary_category']==r['canonical_category'])
    if name=='H':
        return int(strict_target_hit(r['parsed'],r['target_ids']))
    raise ValueError('Unknown metric')


def differences(slots, case_ids, families, a, b, name, repeats=3, missing_a=0, missing_b=0):
    result=[]
    for cid in case_ids:
        family_diffs=[]
        for family in families:
            aa=[metric(slots[cid,family,a,r],name,missing_a) for r in range(1,repeats+1)]
            bb=[metric(slots[cid,family,b,r],name,missing_b) for r in range(1,repeats+1)]
            family_diffs.append(average(aa)-average(bb))
        result.append(average(family_diffs))
    return result


def analyze(rows, case_ids, repeats=3):
    if len(case_ids)!=len(set(case_ids)) or not case_ids:
        raise ValueError('Unique nonempty incident list required')
    slots=validate_complete(rows,case_ids,repeats)
    main={}
    for name in ('C','H'):
        values=differences(slots,case_ids,FAMILIES,'L3','neutral',name,repeats)
        item=estimate(values)
        # Bounds allow missing outcomes to differ between treatment and neutral.
        item['missing_outcome_difference_bounds']=[
            average(differences(slots,case_ids,FAMILIES,'L3','neutral',name,repeats,0,1)),
            average(differences(slots,case_ids,FAMILIES,'L3','neutral',name,repeats,1,0))]
        complete=[cid for cid in case_ids if all(
            slots[cid,f,c,r]['valid'] for f in FAMILIES for c in ('L3','neutral')
            for r in range(1,repeats+1))]
        item['complete_incidents_only']=(estimate(differences(slots,complete,FAMILIES,'L3','neutral',name,repeats))
                                         if complete else None)
        main[name]=item
    adjusted=holm([main[m]['p_two_sided_sign_flip'] for m in ('C','H')])
    for m,p in zip(('C','H'),adjusted):main[m]['p_holm_two_primary']=p
    secondary=[]
    for family in FAMILIES:
        for a,b,m in [('L3','neutral','C'),('L3','neutral','H'),
                      ('L2','L1','H'),('L3','L2','H'),('stub','L3','C')]:
            item=estimate(differences(slots,case_ids,[family],a,b,m,repeats))
            item.update(family=family,contrast=a+'-'+b,metric=m)
            secondary.append(item)
    # Reserve three root-restoration hypotheses. Without verified node truth they
    # are untested (p=1 for conservative family-size accounting), never 'negative'.
    adjusted=bh([s['p_two_sided_sign_flip'] for s in secondary]+[1.0]*3)
    for item,p in zip(secondary,adjusted):item['q_bh_family18']=p
    return {'incidents':len(case_ids),'calls':len(rows),'main':main,'secondary':secondary,
            'untested':[{'family':f,'metric':'root_restoration',
                         'reason':'Requires independently verified node ground truth; not inferred from non-decoy choice'}
                        for f in FAMILIES],
            'invalid_by_condition':{c:sum(not r['valid'] for r in rows if r['condition']==c) for c in CONDITIONS},
            'assumptions':['Sign-flip p values require incident-block sign exchangeability.',
                           'Input rows must be independently provenance/schema verified.',
                           'Bootstrap resamples incidents; repetitions and families are not independent units.',
                           'A sensitivity interval spanning zero does not support a robust directional claim.']}
