"""No provider, database or production credentials."""
from unittest import TestCase
from utils.iiko_data_quality import reconcile_counts


class CountReconciliationTests(TestCase):
    def test_exact_or_partial_same_unit_total(self):
        for total, reported, expected, gap in ((0,0,"reconciled",0),(100,73,"partial",27),
                                               (5,0,"partial",5),(43,43,"reconciled",0),
                                               (43,42,"partial",1),(4,5,"conflict",None)):
            result = reconcile_counts(total,reported)
            self.assertEqual((result.state,result.gap),(expected,gap))

    def test_never_coerce_missing_or_invalid_to_zero(self):
        for bad in (None,True,False,-1,1.0,"1"):
            for pair in ((bad,0),(0,bad)):
                with self.subTest(pair=pair):
                    result = reconcile_counts(*pair)
                    self.assertEqual((result.state,result.gap),("unmeasured",None))
