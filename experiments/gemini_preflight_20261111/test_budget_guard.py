import unittest
from pilot import reserve,validate_response

class GuardTests(unittest.TestCase):
    def test_unknown_request_still_consumes_reservation(self):
        ledger={};reserve(ledger,'unknown',9_000_000)
        with self.assertRaises(ValueError):reserve(ledger,'next',1_000_001)
        self.assertEqual(len(ledger),1)

    def test_duplicate_cannot_spend_twice(self):
        ledger={};reserve(ledger,'a',100)
        with self.assertRaises(ValueError):reserve(ledger,'a',100)
        self.assertEqual(ledger['a']['reserved_micro_cny'],100)

    def test_exact_limit_and_overflow(self):
        ledger={};reserve(ledger,'a',10_000_000)
        with self.assertRaises(ValueError):reserve(ledger,'b',1)

    def test_invalid_reservation(self):
        for x in [-1,0,1.5]:
            with self.assertRaises(ValueError):reserve({},'a',x)

    def test_thinking_and_model_mismatch_are_rejected(self):
        raw={'modelVersion':'other-model','usageMetadata':{'promptTokenCount':100,'candidatesTokenCount':50,'thoughtsTokenCount':200},
             'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"primary_category":"Reentrancy","top1_node_id":null,"mechanism":"unknown","evidence_node_ids":[],"limitations":[]}'}]}}]}
        v=validate_response(raw,{'nodes':1},'gemini-4-carbon',100,99)
        self.assertFalse(v['valid'])
        self.assertIn('generation token reservation exceeded',v['errors'])
        self.assertIn('input reservation exceeded',v['errors'])
        self.assertIn('unverified or unexpected model version',v['errors'])

if __name__=='__main__':unittest.main()
