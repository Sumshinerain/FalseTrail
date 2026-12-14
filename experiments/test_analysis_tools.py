import unittest
from analysis_tools import strict_target_hit, incident_mean, cluster_interval

class AnalysisTests(unittest.TestCase):
    def test_mention_or_exclusion_is_not_top1(self):
        output={'top1_node_id':2,'mechanism':'Node 9 is not the root cause','evidence_node_ids':[2,9]}
        self.assertFalse(strict_target_hit(output,[9]))
    def test_top1_only_and_missing_distinct(self):
        self.assertTrue(strict_target_hit({'top1_node_id':9},[9]))
        self.assertIsNone(strict_target_hit(None,[9],False))
        self.assertFalse(strict_target_hit({'top1_node_id':None},[9]))
        self.assertIsNone(strict_target_hit({'top1_node_id':True},[1]))
    def test_more_repeats_do_not_overweight_an_incident(self):
        self.assertEqual(incident_mean([('a',0)]*3+[('b',1)]*30),.5)
    def test_bootstrap_is_reproducible_and_bounded(self):
        v=[0,1/3,2/3,1]
        lo,hi=cluster_interval(v,B=1000)
        self.assertEqual([lo,hi],cluster_interval(v,B=1000))
        self.assertTrue(0<=lo<=.5<=hi<=1)
    def test_empty_not_zero(self):
        with self.assertRaises(ValueError):incident_mean([])
        self.assertIsNone(cluster_interval([]))

if __name__=='__main__':unittest.main()
