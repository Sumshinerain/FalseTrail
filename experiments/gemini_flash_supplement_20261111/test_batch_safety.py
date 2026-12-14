import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import batch_run as batch
import preflight as pre

class BatchSafety(unittest.TestCase):
    def setup_fixture(self,p):
        pre.dump(p/'execution_plan.json',{})
        pre.dump(p/'formal_requests'/'slot.json',{'contents':[]})
        pre.dump(p/'batch_payloads'/'batch.json',{'batch':{}})
        pre.dump(p/'formal_protocol.json',{'dependencies_sha256':{},'execution_plan_sha256':pre.sha((p/'execution_plan.json').read_bytes()),
            'model':'gemini-3.8-flash','formal_calls':72,'reserved_micro_cny':100,'price_deadline_utc':'2099-01-01',
            'items':[{'id':'slot','formal_request_sha256':pre.sha((p/'formal_requests'/'slot.json').read_bytes())}],
            'batches':[{'id':'batch','items':['slot'],'reserved_micro_cny':100,'payload_sha256':pre.sha((p/'batch_payloads'/'batch.json').read_bytes())}]})

    def test_unknown_submission_is_never_retried(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.setup_fixture(p)
            with patch.object(batch,'HERE',p),patch.object(batch,'net',side_effect=RuntimeError('timeout')) as api:
                self.assertEqual(batch.step(),'paused')
                self.assertEqual(batch.step(),'paused')
                self.assertEqual(api.call_count,1)
            ledger=json.loads((p/'formal_ledger.json').read_text())
            self.assertEqual(ledger['batch']['reserved_micro_cny'],100)

    def test_changed_payload_never_sent(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.setup_fixture(p);(p/'batch_payloads'/'batch.json').write_text('{}')
            with patch.object(batch,'HERE',p),patch.object(batch,'net') as api:
                with self.assertRaises(AssertionError):batch.step()
                self.assertEqual(api.call_count,0)

    def test_saved_job_polled_instead_of_resubmitted(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.setup_fixture(p)
            replies=[{'name':'batches/test','metadata':{'state':'JOB_STATE_PENDING'}},{'name':'batches/test','metadata':{'state':'JOB_STATE_RUNNING'}}]
            with patch.object(batch,'HERE',p),patch.object(batch,'net',side_effect=replies) as api:
                self.assertEqual(batch.step(),'running');self.assertEqual(batch.step(),'running')
                self.assertEqual(api.call_args_list[1].args,('batches/test',))

if __name__=='__main__':unittest.main()
