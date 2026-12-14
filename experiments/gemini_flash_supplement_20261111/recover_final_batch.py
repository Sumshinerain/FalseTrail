"""One audited transport recovery; immutable prompts, bounded duplicate-cost reserve."""
import fcntl,json,math,urllib.request
from pathlib import Path
from datetime import datetime,timezone
import preflight as pre
import batch_run as batch

HERE=Path(__file__).resolve().parent
BID='falsetrail-flash-20261111-11'

def main():
    with (HERE/'formal.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        plan=json.loads((HERE/'execution_plan.json').read_text());pre.verify_prior_spend(HERE,plan)
        protocol=json.loads((HERE/'formal_protocol.json').read_text())
        b=next(x for x in protocol['batches'] if x['id']==BID)
        assert len(b['items'])==12
        lp=HERE/'formal_ledger.json';ledger=json.loads(lp.read_text())
        assert ledger[BID]['status']=='submission_attempted' and not ledger[BID].get('name')
        for filename in ['submission_reconciliation_list_11.json','submission_reconciliation_list_11_second.json']:
            d=json.loads((HERE/filename).read_text())
            assert not d.get('nextPageToken') and len(d.get('operations',[]))>=17
            assert not any(x.get('metadata',{}).get('displayName')==BID for x in d['operations'])
        key=pre.credential()
        req=urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/batches?pageSize=100',headers={'x-goog-api-key':key})
        try:
            with urllib.request.urlopen(req,timeout=60) as response:listing=json.load(response)
        except Exception as e:raise RuntimeError(str(e).replace(key,'[REDACTED]')) from None
        pre.dump(HERE/'submission_reconciliation_list_11_final.json',listing)
        assert not listing.get('nextPageToken')
        matching=[x for x in listing.get('operations',[]) if x.get('metadata',{}).get('displayName')==BID]
        assert len(matching)<=1
        if matching:
            raw=matching[0]
            assert raw['metadata']['model']=='models/gemini-3.8-flash'
            assert int(raw['metadata']['batchStats']['requestCount'])==12
            ledger[BID].update(name=raw['name'],status='accepted',recovered_from_read_only_list=True)
            pre.dump(HERE/'batch_receipts'/(BID+'.json'),raw);pre.dump(lp,ledger)
            (HERE/'formal_paused.json').rename(HERE/'resolved_final_batch_pause.json')
            print(json.dumps({'recovered_existing_job':raw['name'],'resubmitted':False}),flush=True)
            return
        recovery_path=HERE/'manual_recovery_11.json'
        assert not recovery_path.exists(),'One recovery attempt already recorded; never repeat blindly'
        assert not any(x.get('metadata',{}).get('displayName')==BID+'-recovery1' for x in listing.get('operations',[]))
        pre.dump(HERE/'formal_ledger_before_manual_recovery.json',ledger)
        observed=0;completed=0
        for item in protocol['batches']:
            if item['id']==BID:continue
            rec=ledger[item['id']];assert rec['status']=='processed'
            amount=0
            for ident in item['items']:
                path=HERE/'formal_responses'/(ident+'.json');r=json.loads(path.read_text())
                u=r['response']['usageMetadata']
                assert isinstance(u.get('promptTokenCount'),int) and isinstance(u.get('candidatesTokenCount'),int)
                amount+=math.ceil((u['promptTokenCount']*.375+(u['candidatesTokenCount']+u.get('thoughtsTokenCount',0))*1.875)*7.5*1.10)
                completed+=1
            rec['original_reserved_micro_cny']=rec['reserved_micro_cny']
            rec['reserved_micro_cny']=amount
            rec['reservation_basis']='Completed usage at full no-cache price with budget FX and fee margin'
            observed+=amount
        assert completed==60
        unknown=b['reserved_micro_cny']
        assert observed+2*unknown<=90_000_000
        assert 278_000_000+observed+2*unknown+2_000_000+30_000_000<=400_000_000
        payload=HERE/'batch_payloads'/(BID+'.json')
        assert pre.sha(payload.read_bytes())==b['payload_sha256']
        body=json.loads(payload.read_text());body['batch']['display_name']=BID+'-recovery1'
        assert len(body['batch']['input_config']['requests']['requests'])==12
        rp=HERE/'batch_payloads'/(BID+'-recovery1.json');pre.dump(rp,body)
        record={'created_utc':datetime.now(timezone.utc).isoformat(),'reason':'Original submission connection closed; three complete server listings contain no original job',
            'no_outcome_based_retry':True,'same_12_prompts_and_settings':True,'original_unknown_reserve_micro_cny':unknown,
            'new_attempt_reserve_micro_cny':unknown,'completed_usage_reserve_micro_cny':observed,
            'formal_total_including_possible_duplicate_micro_cny':observed+2*unknown,
            'original_payload_sha256':b['payload_sha256'],'recovery_payload_sha256':pre.sha(rp.read_bytes()),
            'status':'reserved_before_one_manual_submission','max_recovery_attempts':1}
        pre.dump(recovery_path,record)
        ledger[BID]['original_submission_record']=dict(ledger[BID])
        ledger[BID]['reserved_micro_cny']=2*unknown
        ledger[BID]['manual_recovery_record']='manual_recovery_11.json'
        pre.dump(lp,ledger)
        try:raw=batch.net('models/gemini-3.8-flash:batchGenerateContent',rp.read_bytes())
        except Exception as e:
            record.update(status='recovery_submission_unresolved',error=str(e));pre.dump(recovery_path,record)
            print(json.dumps({'recovery_unresolved':str(e),'automatic_resubmit':False}),flush=True);return
        pre.dump(HERE/'batch_receipts'/(BID+'.json'),raw)
        name=raw.get('name','');assert name.startswith('batches/')
        record.update(status='accepted',name=name);pre.dump(recovery_path,record)
        ledger[BID].update(name=name,status='accepted',state=raw.get('metadata',{}).get('state'))
        pre.dump(lp,ledger)
        (HERE/'formal_paused.json').rename(HERE/'resolved_final_batch_pause.json')
        batch.status(protocol,ledger)
        print(json.dumps({'recovery_job':name,'slots':12,'formal_reserve_including_unknown_cny':(observed+2*unknown)/1e6}),flush=True)

if __name__=='__main__':main()
