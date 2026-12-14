import hashlib,json,os
from pathlib import Path
KEYFILE=Path.home() / '.config/falsetrail/gemini.env'
def sha(data):return hashlib.sha256(data).hexdigest()
def dump(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    with tmp.open('w') as f:
        f.write(json.dumps(data,ensure_ascii=False,indent=2)+'\n');f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
def credential():
    cfg={}
    for line in KEYFILE.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k,v=line.split('=',1);cfg[k.strip().removeprefix('export ')]=v.strip().strip(chr(34)+chr(39))
    value=cfg.get('GEMINI_API_KEY','')
    if not value or any(c.isspace() for c in value):raise ValueError('Missing or malformed credential')
    return value

def verify_prior_spend(here,plan):
    receipt=here/'prior_spend_receipt.json'
    assert sha(receipt.read_bytes())==plan['prior_spend_receipt_sha256']
    old=here.parent/'gemini_preflight_20261111'
    r=json.loads(receipt.read_text())
    assert sha((old/'formal_complete.json').read_bytes())==r['carbon_complete_sha256']
    assert len(r['carbon_response_hashes'])==74
    for name,h in r['carbon_response_hashes'].items():assert sha((old/name).read_bytes())==h
    assert all(x['status']=='processed' for x in json.loads((old/'formal_ledger.json').read_text()).values())
    assert r['carbon_budget_fx_and_fees']<=178
    assert plan['prior_spend_reserve_cny']==278
    assert 278+plan['formal_limit_cny']+plan['pilot_limit_cny']+10+20<=400
