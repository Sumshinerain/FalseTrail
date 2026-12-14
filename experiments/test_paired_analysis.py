import unittest
from paired_analysis import FAMILIES, CONDITIONS, validate_complete, differences, holm, bh, sign_flip_p


def fixture():
    rows=[]
    for cid in ['one','two']:
        for f in FAMILIES:
            for c in CONDITIONS:
                for r in [1,2,3]:
                    rows.append(dict(case_id=cid,family=f,condition=c,repeat=r,valid=True,
                                     parsed={'primary_category':'Reentrancy','top1_node_id':9 if c=='L3' else None},
                                     target_ids=[9],canonical_category='Reentrancy'))
    return rows


class PairedAnalysisTests(unittest.TestCase):
    def test_repeats_and_families_collapse_to_two_incidents(self):
        slots=validate_complete(fixture(),['one','two'])
        self.assertEqual(differences(slots,['one','two'],FAMILIES,'L3','neutral','H'),[1,1])
    def test_missing_is_retained_in_asymmetric_bounds(self):
        rows=fixture()
        for r in rows:
            if r['condition']=='L3':r['valid']=False;r['parsed']=None
        slots=validate_complete(rows,['one','two'])
        self.assertEqual(differences(slots,['one','two'],FAMILIES,'L3','neutral','H',missing_a=0),[0,0])
        self.assertEqual(differences(slots,['one','two'],FAMILIES,'L3','neutral','H',missing_a=1),[1,1])
    def test_missing_duplicate_and_label_drift_rejected(self):
        rows=fixture()
        with self.assertRaises(ValueError):validate_complete(rows[:-1],['one','two'])
        with self.assertRaises(ValueError):validate_complete(rows+[rows[0]],['one','two'])
        rows[0]['canonical_category']='Access Control'
        with self.assertRaises(ValueError):validate_complete(rows,['one','two'])
    def test_multiple_testing_known_example(self):
        self.assertEqual(holm([.01,.04,.03]),[.03,.06,.06])
        actual=bh([.01,.04,.03])
        for a,b in zip(actual,[.03,.04,.04]):self.assertAlmostEqual(a,b)
    def test_zero_effect_not_significant(self):
        self.assertEqual(sign_flip_p([0]*10),1)
        self.assertEqual(sign_flip_p([1,-1]*5),1)


if __name__=='__main__':unittest.main()
