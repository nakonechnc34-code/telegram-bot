import unittest
from datetime import timedelta
from test_core_sales_standing_publication_off import Standing
import core_sales_day_index_off as m
import core_sales_standing_publication_off as p
class Index(Standing):
    def test_rollover_preserves_history_and_unknown(self):
        s,r,tr,f=self.fixture();pv,ix=m.build_next(None,None,None,None,s,r,tr,f,"actual-ref-123",self.t)
        self.assertEqual(pv["day_index_sha256"],p.sha(p.enc(ix)))
        q,qr,qt,qf=self.fixture(1,["2027-01-01","2027-01-02"])
        nv,ni=m.build_next(pv,ix,s,r,q,qr,qt,qf,"actual-ref-124",self.t+timedelta(seconds=1))
        self.assertEqual(set(ni["days"]),{"2026-12-31","2027-01-01","2027-01-02"})
        self.assertEqual(m.selected(ni,"2026-12-31","0","revenue")["latest"]["generation"],pv["generation"])
        self.assertEqual(m.selected(ni,"2027-01-02","13","revenue")["status"],"UNKNOWN_NO_LAST_KNOWN")
        self.assertEqual(m.selected(ni,"2026-12-30","0","revenue")["status"],"UNVERIFIED_HISTORY_GAP")
        self.assertEqual(nv["previous_generation"],pv["generation"])
        with self.assertRaises(ValueError):m.build_next(pv,dict(ix,latest_generation="f"*64),s,r,q,qr,qt,qf,"actual-ref-124",self.t+timedelta(seconds=1))
    def test_latest_unknown_keeps_explicit_last_known(self):
        s,r,tr,f=self.fixture();pv,ix=m.build_next(None,None,None,None,s,r,tr,f,"actual-ref-123",self.t)
        # Exact verified source fixture with changed per-point coverage; rebuild all hashes.
        q,qr,qt,qf=self.fixture(1)
        for x in q["points"]:
            if x["restaurant_key"]=="0":
                x["coverage"]=dict(revenue="UNKNOWN_NO_ROWS",hourly_checks_discount="UNKNOWN_NO_BASELINE",payment_checks="UNKNOWN_NO_BASELINE");x["rows"]=None
        q.update(present_point_days=20,unknown_point_days=8)
        projection={k:v for k,v in q.items() if k not in ("source_review_sha256","transfer_receipt_sha256","source_candidate_sha256","source_scope_sha256")}
        qr["projection_sha256"]=p.sha(p.enc(projection));q["source_review_sha256"]=p.sha(p.enc(qr));qt["projection_sha256"]=qr["projection_sha256"];qt["source_review_sha256"]=q["source_review_sha256"];q["transfer_receipt_sha256"]=p.sha(p.enc(qt));qf.update(normalized_sha256=p.sha(p.enc(q)),source_review_sha256=q["source_review_sha256"],transfer_receipt_sha256=q["transfer_receipt_sha256"])
        nv,ni=m.build_next(pv,ix,s,r,q,qr,qt,qf,"actual-ref-124",self.t+timedelta(seconds=1))
        e=m.selected(ni,"2027-01-01","0","revenue");self.assertEqual(e["status"],"UNKNOWN_WITH_EXPLICIT_LAST_KNOWN");self.assertEqual(e["last_known"]["generation"],pv["generation"]);self.assertEqual(e["latest"]["generation"],nv["generation"])
if __name__=="__main__":unittest.main()
