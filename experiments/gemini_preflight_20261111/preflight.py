"""Read-only Gemini token preflight. This program cannot generate or submit batches."""
import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import urllib.request
import urllib.error
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / 'deepseek_interventions_20261107'
MODELS = ['gemini-3.8-flash', 'gemini-4-carbon']
KEYFILE = Path.home() / '.config/falsetrail/gemini.env'

def sha(data):
    return hashlib.sha256(data).hexdigest()

def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    os.replace(tmp, path)

def credential():
    cfg = {}
    for line in KEYFILE.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            cfg[k.strip().removeprefix('export ')] = v.strip().strip('\"\'')
    value = cfg.get('GEMINI_API_KEY', '')
    if not value or any(c.isspace() for c in value):
        raise ValueError('Missing or malformed credential')
    return value

def call_count(model, content):
    key = credential()
    data = json.dumps({'generateContentRequest': dict(content, model='models/' + model)}).encode()
    req = urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/models/' + model + ':countTokens', data=data,
                                 headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError('HTTP ' + str(e.code) + ': ' + e.read().decode().replace(key, '[REDACTED]')[:1200]) from None
    except Exception as e:
        raise RuntimeError(str(e).replace(key, '[REDACTED]')) from None

def convert(payload):
    assert [m['role'] for m in payload['messages']] == ['system', 'user']
    return {'systemInstruction': {'parts': [{'text': payload['messages'][0]['content']}]},
            'contents': [{'role': 'user', 'parts': [{'text': payload['messages'][1]['content']}]}]}

def prepare():
    if (HERE / 'manifest.json').exists():
        raise ValueError('Already prepared; refusing overwrite')
    protocol = json.loads((OLD / 'protocol.json').read_text())
    subset = protocol['subset_selected_before_treatment_results']
    items = []
    for c in protocol['conditions']:
        if c['case_id'] not in subset or c['condition'] not in ['L3', 'neutral']:
            continue
        source = OLD / 'requests' / (c['id'] + '.json')
        assert sha(source.read_bytes()) == c['request_sha256']
        content = convert(json.loads(source.read_text()))
        dest = HERE / 'contents' / (c['id'] + '.json')
        dump(dest, content)
        items.append({k: c[k] for k in ['id', 'case_id', 'family', 'condition', 'nodes', 'target_ids', 'canonical_category', 'request_sha256']})
        items[-1].update(content_sha256=sha(dest.read_bytes()), phase='formal')
    assert len(items) == 72 and len({i['id'] for i in items}) == 72
    # Technical pilot selected using input size / structural eligibility, never outcomes.
    pilot_dir = HERE.parent / 'flash_pilot_32k_20261106'
    pilot = json.loads((pilot_dir / 'protocol.json').read_text())
    spec = importlib.util.spec_from_file_location('intervention', OLD / 'run.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    candidates = sorted(pilot['cases'], key=lambda x: (x['request_bytes'], x['case_id']))
    for c in candidates:
        raw = Path(c['source']).read_bytes()
        assert sha(raw) == c['source_sha256']
        original = mod.base.flatten(json.loads(raw))
        try:
            sites = mod.select_sites(original)
        except ValueError:
            continue
        payload = json.loads((pilot_dir / 'requests' / (c['case_id'] + '.json')).read_text())
        heading = payload['messages'][1]['content'].split('CALL_TREE_JSONL:\n')[0]
        heading += 'Gas fields are omitted uniformly. Do not infer economic invariance from this evidence.\nCALL_TREE_JSONL:\n'
        for condition in ['L3', 'neutral']:
            rows, targets, _ = mod.inject(original, c['case_id'], 'lookalike', condition, sites)
            payload['messages'][1]['content'] = heading + '\n'.join(json.dumps(r, separators=(',', ':'), ensure_ascii=False) for r in rows)
            ident = c['case_id'] + '__lookalike__' + condition
            dest = HERE / 'contents' / (ident + '.json')
            dump(dest, convert(payload))
            items.append(dict(id=ident, case_id=c['case_id'], family='lookalike', condition=condition,
                              nodes=len(rows), target_ids=targets, canonical_category=c['canonical_category'],
                              phase='pilot', content_sha256=sha(dest.read_bytes())))
        break
    assert len(items) == 74
    dump(HERE / 'manifest.json', {'created_utc': datetime.now(timezone.utc).isoformat(),
         'models': MODELS, 'old_protocol_sha256': sha((OLD / 'protocol.json').read_bytes()),
         'subset': subset, 'items': items, 'selection': 'Same 12 incidents selected before DeepSeek treatment outcomes',
         'model_amendment': 'User requested best current flagship; Carbon replaces 3.1 Pro before any Gemini outcome',
         'no_generation_submitted': True})
    print(json.dumps({'formal': 144, 'technical_pilot': 4, 'models': MODELS}))

def count():
    manifest = json.loads((HERE / 'manifest.json').read_text())
    jobs = [(m, x) for m in MODELS for x in manifest['items']]
    def one(job):
        m, x = job
        dest = HERE / 'counts' / m / (x['id'] + '.json')
        content = HERE / 'contents' / (x['id'] + '.json')
        assert sha(content.read_bytes()) == x['content_sha256']
        if dest.exists():
            saved = json.loads(dest.read_text())
            assert saved['content_sha256'] == x['content_sha256']
            return saved
        result = {'model': m, 'id': x['id'], 'phase': x['phase'], 'content_sha256': x['content_sha256']}
        try:
            result['count_response'] = call_count(m, json.loads(content.read_text()))
        except Exception as e:
            result['error'] = str(e)
        dump(dest, result)
        return result
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for index, result in enumerate(pool.map(one, jobs), 1):
            if index % 12 == 0 or 'error' in result or index == len(jobs):
                print(json.dumps({'counted': index, 'planned': len(jobs), 'last_tokens': result.get('count_response', {}).get('totalTokens'), 'error': result.get('error')}), flush=True)
    summarize()

def summarize():
    manifest = json.loads((HERE / 'manifest.json').read_text())
    rows = []
    errors = []
    for m in MODELS:
        for x in manifest['items']:
            f = HERE / 'counts' / m / (x['id'] + '.json')
            if not f.exists():
                errors.append({'model': m, 'id': x['id'], 'error': 'missing count'})
                continue
            d = json.loads(f.read_text())
            n = d.get('count_response', {}).get('totalTokens')
            if not isinstance(n, int) or n <= 0:
                errors.append(d)
                continue
            assert d['content_sha256'] == x['content_sha256']
            rows.append(dict(model=m, id=x['id'], phase=x['phase'], input_tokens=n,
                             reserved_input_tokens=math.ceil(n*1.01)+256))
    report = {'models': MODELS, 'counts_complete': len(rows)==148 and not errors,
              'errors': errors, 'rows': rows, 'no_paid_generation_submitted_by_preflight': True,
              'pricing_source': 'https://aistudio.google.com/docs/pricing', 'price_valid_before': '2026-11-30',
              'budget_exchange_CNY_per_USD': 7.5, 'tax_and_fee_multiplier': 1.10,
              'input_margin': '1 percent plus 256 tokens per request; text-only no schema or tools',
              'price_assumption': 'Carbon batch input 1 output 5; Flash batch input .375 output 1.875 USD/M'}
    for cap in [16384,32768]:
        costs={}
        for phase in ['formal', 'pilot']:
            value=0.0
            for x in rows:
                if x['phase']!=phase: continue
                ip,op=(.375,1.875) if x['model']=='gemini-3.8-flash' else (1,5)
                # Technical pilot online is charged at twice Batch rates.
                multiplier=2 if phase=='pilot' else 1
                value += (x['reserved_input_tokens']*ip+cap*op)/1e6*7.5*1.10*multiplier
            costs[phase]=round(value,4)
        costs['formal_gate_pass']=report['counts_complete'] and costs['formal']<=260 and costs['pilot']<=10
        costs['context_gate_pass']=all(x['reserved_input_tokens']+cap<=1048576 for x in rows)
        report['cap_'+str(cap)]=costs
    dump(HERE/'budget_preflight.json',report)
    print(json.dumps({k:v for k,v in report.items() if k not in ['rows','errors']},ensure_ascii=False,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['prepare','count','summarize']);args=parser.parse_args()
    globals()[args.action]()
