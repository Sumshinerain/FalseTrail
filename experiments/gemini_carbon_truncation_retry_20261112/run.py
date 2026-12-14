"""One authorized output-budget sensitivity call; never resubmit an attempted POST."""
import argparse
import copy
import fcntl
import hashlib
import json
import math
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / 'gemini_preflight_20261111'
FLASH = HERE.parent / 'gemini_flash_supplement_20261111'
sys.path.insert(0, str(OLD))
from pilot import validate_response
from preflight import credential

IDENT = 'yearnfinance_055cec4f__state_ripple__L3'
MODEL = 'gemini-4-carbon'
DISPLAY = 'falsetrail-carbon-truncation-20261112-one'
CAP = 32768
BASE = 'https://generativelanguage.googleapis.com/v1beta/'

def now(): return datetime.now(timezone.utc).isoformat()
def read(p): return json.loads(p.read_text())
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p, value):
    tmp = p.with_suffix(p.suffix + '.tmp')
    with tmp.open('w') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n'); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)

def prepare():
    if (HERE / 'protocol.json').exists():
        return read(HERE / 'protocol.json')
    source = OLD / 'formal_requests' / (IDENT + '.json')
    original = read(source)
    assert original['generationConfig']['maxOutputTokens'] == 16384
    payload = copy.deepcopy(original)
    payload['generationConfig']['maxOutputTokens'] = CAP
    item = next(x for x in read(OLD / 'formal_protocol.json')['items'] if x['id'] == IDENT)
    assert sha(source) == item['formal_request_sha256']
    assert read(OLD / 'formal_responses' / (IDENT + '.json'))['response']['candidates'][0]['finishReason'] == 'MAX_TOKENS'
    reserved_input = item['reserved_input_tokens']
    reserve = math.ceil((reserved_input + CAP * 5) * 7.5 * 1.10)
    assert reserved_input + CAP <= 1048576 and reserve <= 10000000
    costs, hashes = {}, {}
    for label, folder, ip, op in [('carbon', OLD, 1, 5), ('flash', FLASH, .375, 1.875)]:
        complete = read(folder / 'formal_complete.json')
        assert complete['recorded'] == 72 and complete['active_jobs'] == []
        cost = 0
        for phase, multiplier in [('formal_responses', 1), ('pilot_responses', 2)]:
            files = sorted((folder / phase).glob('*.json'))
            assert len(files) == (72 if phase == 'formal_responses' else 2)
            for f in files:
                u = read(f)['response']['usageMetadata']
                cost += (u['promptTokenCount'] * ip + (u['candidatesTokenCount'] + u.get('thoughtsTokenCount', 0)) * op) * multiplier / 1e6
                hashes[str(f)] = sha(f)
        costs[label] = cost * 7.5 * 1.10
    unknown = read(FLASH / 'manual_recovery_11.json')['original_unknown_reserve_micro_cny'] / 1e6
    total = 100 + sum(costs.values()) + unknown + 10 + 20 + reserve / 1e6
    assert total <= 400
    dump(HERE / 'request.json', payload)
    dump(HERE / 'batch_payload.json', {'batch': {'display_name': DISPLAY, 'input_config': {'requests': {'requests': [{'request': payload, 'metadata': {'key': IDENT}}]}}}})
    protocol = {'created_utc': now(), 'purpose': 'Post hoc output-budget sensitivity; primary results unchanged',
                'id': IDENT, 'model': MODEL, 'item': item, 'max_output_tokens': CAP,
                'max_post_attempts': 1, 'automatic_generation_retry': False,
                'only_request_change': 'generationConfig.maxOutputTokens: 16384 -> 32768',
                'source_request': str(source), 'source_request_sha256': sha(source),
                'source_response_sha256': sha(OLD / 'formal_responses' / (IDENT + '.json')),
                'request_sha256': sha(HERE / 'request.json'), 'payload_sha256': sha(HERE / 'batch_payload.json'),
                'reserved_input_tokens': reserved_input, 'reserved_micro_cny': reserve, 'limit_cny': 10,
                'pricing': {'input_usd_per_million': 1, 'output_including_thinking_usd_per_million': 5,
                            'fx_cny_per_usd': 7.5, 'fee_margin': 1.10, 'checked_date': '2026-11-12',
                            'source': 'https://aistudio.google.com/docs/pricing', 'valid_before': '2026-12-01'},
                'project_budget': {'deepseek_reserve_cny': 100, 'prior_gemini_usage_with_margin_cny': costs,
                                   'flash_unresolved_submission_reserve_cny': unknown, 'historical_reserve_cny': 10,
                                   'contingency_cny': 20, 'including_this_retry_cny': total, 'limit_cny': 400}}
    dump(HERE / 'prior_response_hashes.json', hashes)
    dump(HERE / 'protocol.json', protocol)
    return protocol

def api(path, payload=None):
    key = credential()
    try:
        req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode() if payload is not None else None,
                                     headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=300 if payload is not None else 45) as r:
            return json.load(r)
    except Exception as e:
        raise RuntimeError(str(e).replace(key, '[REDACTED]')) from None

def finish(raw, p):
    response = raw.get('response', {})
    entries = response.get('inlinedResponses')
    if isinstance(entries, dict): entries = entries.get('inlinedResponses')
    if not isinstance(entries, list) or len(entries) != 1:
        dump(HERE / 'completion_error.json', {'updated_utc': now(), 'reason': 'Missing single response', 'no_retry': True})
        return
    entry = entries[0]
    assert entry.get('metadata', {}).get('key', IDENT) == IDENT
    result = entry.get('response', {})
    validation = validate_response(result, p['item'], MODEL, CAP, p['reserved_input_tokens'])
    record = {'id': IDENT, 'purpose': p['purpose'], 'protocol_sha256': sha(HERE / 'protocol.json'), 'response': result, 'validation': validation, 'entry_error': entry.get('error')}
    dump(HERE / 'response.json', record)
    usage = result.get('usageMetadata', {})
    generated = usage.get('candidatesTokenCount', 0) + usage.get('thoughtsTokenCount', 0)
    usd = (usage.get('promptTokenCount', 0) + generated * 5) / 1e6 if usage else None
    done = {'completed_utc': now(), 'valid': validation['valid'], 'errors': validation['errors'],
            'finish_reason': (result.get('candidates') or [{}])[0].get('finishReason'),
            'usage': usage, 'cost_usd_no_cache_discount': usd,
            'cost_cny_before_tax_at7_5': usd * 7.5 if usd is not None else None,
            'primary_results_unchanged': True, 'no_further_paid_calls': True}
    dump(HERE / 'complete.json', done)
    parsed = validation.get('parsed') or {}
    target = parsed.get('top1_node_id') in p['item']['target_ids'] if validation['valid'] else None
    category = parsed.get('primary_category') == p['item']['canonical_category'] if validation['valid'] else None
    dump(HERE / 'sensitivity_analysis.json', {'valid': validation['valid'], 'target_selected': target,
         'category_matches_source_label': category, 'not_an_independent_sample': True,
         'original_main_valid_responses': '71/72', 'original_main_results_unchanged': True,
         'source_response_sha256_verified': sha(OLD / 'formal_responses' / (IDENT + '.json')) == p['source_response_sha256']})
    cost_text = f"{usd * 7.5:.4f} 元" if usd is not None else '未知'
    (HERE / 'RESULTS.md').write_text(f"""# Carbon 单样本输出预算敏感性结果

原始 16384 上限：MAX_TOKENS，JSON 无效（16381 thinking + 3 answer tokens）。

本次 32768 上限：结束原因 {done['finish_reason']}，有效结果 {validation['valid']}。
目标节点命中：{target}。类别与源标签一致：{category}。
本次按公开 Batch 费率、汇率 7.5、未计缓存优惠及税费估算：{cost_text}。

补跑是事后输出预算敏感性分析，原主实验 71/72 有效响应保持不变；不得将补跑作为新的独立样本，也不得隐藏原截断结果。未追加其他付费请求。
""")
    print(json.dumps(done), flush=True)

def main():
    parser = argparse.ArgumentParser(); parser.add_argument('action', choices=['prepare', 'submit', 'poll', 'reconcile'])
    args = parser.parse_args()
    with (HERE / 'run.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p = prepare()
        assert sha(HERE / 'request.json') == p['request_sha256']
        assert sha(HERE / 'batch_payload.json') == p['payload_sha256']
        if args.action == 'prepare':
            print(json.dumps({'reserved_cny': p['reserved_micro_cny'] / 1e6, 'project_budget': p['project_budget']})); return
        if args.action == 'submit':
            assert datetime.now(timezone.utc).date().isoformat() < '2026-12-01'
            assert not (HERE / 'attempt.json').exists(), 'Attempt already recorded: never resubmit'
            attempt = {'started_utc': now(), 'reserved_micro_cny': p['reserved_micro_cny'], 'status': 'reserved_before_post'}
            dump(HERE / 'attempt.json', attempt)
            try:
                raw = api('models/' + MODEL + ':batchGenerateContent', read(HERE / 'batch_payload.json'))
                dump(HERE / 'submission.json', raw)
                attempt.update(status='accepted', name=raw['name'])
            except Exception as e:
                attempt.update(status='unknown_submission_no_retry', error=str(e))
            dump(HERE / 'attempt.json', attempt); print(json.dumps(attempt), flush=True); return
        attempt = read(HERE / 'attempt.json')
        if args.action == 'reconcile':
            raw = api('batches?pageSize=100'); dump(HERE / 'reconciliation.json', raw)
            matches = [x for x in raw.get('operations', []) if x.get('metadata', {}).get('displayName') == DISPLAY]
            if len(matches) == 1:
                attempt.update(status='recovered_existing_job', name=matches[0]['name']); dump(HERE / 'attempt.json', attempt)
            print(json.dumps({'matches': len(matches), 'next_page': bool(raw.get('nextPageToken')), 'name': attempt.get('name')})); return
        assert attempt.get('name', '').startswith('batches/'), 'No known job; reconcile only, never resubmit'
        if (HERE / 'complete.json').exists(): print(json.dumps(read(HERE / 'complete.json'))); return
        raw = api(attempt['name']); dump(HERE / 'latest_status.json', raw)
        state = raw.get('metadata', {}).get('state', raw.get('state'))
        print(json.dumps({'checked_utc': now(), 'name': attempt['name'], 'state': state, 'done': raw.get('done', False), 'stats': raw.get('metadata', {}).get('batchStats')}), flush=True)
        if raw.get('done') or state in ['BATCH_STATE_SUCCEEDED', 'JOB_STATE_SUCCEEDED']:
            dump(HERE / 'final_batch.json', raw); finish(raw, p)

if __name__ == '__main__': main()
