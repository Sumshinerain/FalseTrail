"""Export only the Auxiliary.run subtree from actual Foundry execution traces."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

HERE=Path(__file__).resolve().parent


def dump(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')


def export():
    source=HERE/'execution_results.json'
    data=json.loads(source.read_text())
    tests=next(iter(data.values()))['test_results']
    abi=json.loads((HERE/'out/Templates.t.sol/Auxiliary.json').read_text())
    selector='0x'+abi['methodIdentifiers']['run(uint256)']
    receipt=[]
    for name,result in sorted(tests.items()):
        if result['status']!='Success':raise ValueError('Failed template execution: '+name)
        tag=name.removeprefix('test_').removesuffix('()')
        family,condition=tag.rsplit('_',1)
        arena=next(t[1]['arena'] for t in result['traces'] if t[0]=='Execution')
        roots=[n for n in arena if n['trace']['data'].startswith(selector)]
        if len(roots)!=1:raise ValueError('Expected unique module invocation')
        rows=[]
        def visit(index,parent):
            node=arena[index]; t=node['trace']
            if not t['success']:raise ValueError('Failed child in template')
            idx=len(rows)
            fields={'from':t['caller'],'to':t['address'],'type':t['kind'],
                    'input':t['data'],'output':t['output'],'value':t['value'],
                    'gas':hex(t['gas_limit']),'gasUsed':hex(t['gas_used'])}
            rows.append({'node_id':idx,'parent_id':parent,'trace_fields':fields})
            for child in node['children']:
                if arena[child]['trace']['caller']!=t['address']:
                    raise ValueError('Unexpected call context')
                visit(child,idx)
        visit(roots[0]['idx'],None)
        expected={'L1':3,'L2':10,'L3':24,'neutral':24,'stub':1}[condition]
        if len(rows)!=expected:raise ValueError('Wrong subtree size')
        dest=HERE/'templates'/(tag+'.json')
        dump(dest,rows)
        receipt.append({'family':family,'condition':condition,'nodes':len(rows),
                        'file':str(dest.relative_to(HERE)),
                        'sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),
                        'root_gas_used':int(rows[0]['trace_fields']['gasUsed'],16),
                        'calldata_bytes':sum((len(r['trace_fields']['input'])-2)//2 for r in rows),
                        'output_bytes':sum((len(r['trace_fields']['output'])-2)//2 for r in rows)})
    dump(HERE/'template_receipt.json',{
        'generated_utc':datetime.now(timezone.utc).isoformat(),
        'execution_results_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
        'solidity_sha256':hashlib.sha256((HERE/'test/Templates.t.sol').read_bytes()).hexdigest(),
        'standalone_local_execution_passed':True,'historical_execution_validated':False,
        'address_remapping_executed':False,'templates':receipt})
    return receipt


if __name__=='__main__':
    print(json.dumps(export(),indent=2))
