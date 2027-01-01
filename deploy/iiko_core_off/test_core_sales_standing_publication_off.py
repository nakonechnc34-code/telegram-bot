import unittest,tempfile,os
from pathlib import Path
from datetime import datetime,timedelta,timezone
import core_sales_standing_publication_off as m
class Standing(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2027,1,1,19,0,tzinfo=timezone.utc)
        self.b={k:self.t for k in ("auth","dictionary","metadata","olap")}
    def test_schedule_floor_and_hold(self):
        b=dict(self.b,olap=self.t+timedelta(seconds=600))
        f=lambda **kw:m.next_generation(**dict(dict(t=self.t,last_started=self.t-timedelta(minutes=20),account_due=self.t,buckets=b,remaining_calls=12,ledger_rows=38,expires=self.t+timedelta(hours=1),outcome="SUCCESS_CLOSED"),**kw))
        self.assertEqual(f()["not_before"],b["olap"].isoformat())
        self.assertEqual(f(outcome="KNOWN_429")["action"],"HOLD_NO_REPLAY")
        self.assertEqual(f(remaining_calls=5)["action"],"STOP_REVIEW_BUDGET")
        self.assertEqual(f(ledger_rows=995)["action"],"STOP_REVIEW_BUDGET")
        self.assertEqual(f(expires=self.t+timedelta(seconds=700))["action"],"STOP_REVIEW_WINDOW")
        self.assertEqual(f(buckets=self.b)["action"],"BEGIN_NEW_SIX_ORDINAL_GENERATION")
    def fixture(self,shift=0,dates=None):
        completed=self.t+timedelta(seconds=shift)
        names={str(i):str(i) for i in range(14)}
        dates=dates or ["2026-12-31","2027-01-01"]
        points=[]
        for i,k in enumerate(names):
            for d in dates:
                points.append(dict(restaurant_key=k,business_day=d,coverage=dict(revenue="PRESENT" if i<11 else "UNKNOWN_NO_ROWS",hourly_checks_discount="UNKNOWN_NO_BASELINE",payment_checks="UNKNOWN_NO_BASELINE"),rows=[{"amount":"1.00"}] if i<11 else None))
        source=dict(format="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF",publication_allowed=False,metrics_qualified=False,channel_mapping_qualified=False,last_good_write_allowed=False,
          names=names,dates=dates,points=points,present_point_days=22,unknown_point_days=6,revenue_observed_not_before=(completed-timedelta(minutes=10)).isoformat(),
          metric_completion_observed_at=(completed-timedelta(seconds=1)).isoformat(),completion_receipt_time=completed.isoformat())
        review=dict(action="CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY",publication_allowed=False,metrics_qualified=False,attempts_total=38+shift,recorded_cycles=[dict(outcome="SUCCESS",new_attempts=6,candidate_sha256="b"*64,payment_partial_sha256="c"*64)],candidate_sha256="b"*64,scope_sha256="d"*64,projection_sha256=m.sha(m.enc(source)))
        rv=m.sha(m.enc(review));transfer=dict(projection_sha256=review["projection_sha256"],source_review_sha256=rv,candidate_sha256="b"*64,scope_sha256="d"*64,publication_allowed=False)
        tr=m.sha(m.enc(transfer));source.update(source_review_sha256=rv,transfer_receipt_sha256=tr,source_candidate_sha256="b"*64,source_scope_sha256="d"*64)
        proof=dict(normalized_sha256=m.sha(m.enc(source)),source_review_sha256=rv,transfer_receipt_sha256=tr,publication_allowed=False)
        return source,review,transfer,proof
    def test_pointer_and_stale_unknown(self):
        s,r,tr,f=self.fixture();p=m.proposed_pointer(s,r,tr,f,None,None,None,"actual-ref-123",self.t)
        self.assertEqual(p["generation"],f["normalized_sha256"])
        self.assertEqual(m.read_health(p,s,self.t)["unknown_point_days"],6)
        self.assertEqual(m.read_health(p,s,self.t+timedelta(hours=1))["status"],"STALE_LAST_GOOD")
        with self.assertRaises(ValueError):m.proposed_pointer(s,r,tr,f,p,s,r,"actual-ref-123",self.t)
        q,qr,qt,qf=self.fixture(1,["2027-01-01","2027-01-02"])
        with self.assertRaises(ValueError):m.proposed_pointer(q,qr,qt,qf,p,s,r,"actual-ref-124",self.t+timedelta(seconds=1))
        q,qr,qt,qf=self.fixture(1)
        p2=m.proposed_pointer(q,qr,qt,qf,p,s,r,"actual-ref-124",self.t+timedelta(seconds=1))
        self.assertEqual(p2["previous_generation"],p["generation"])
    @unittest.skipUnless(os.geteuid()==0,"root only disposable filesystem fixture")
    def test_atomic_pointer_cas_and_immutable_files(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);os.chown(d,0,m.UID);os.chmod(d,0o750)
            def stage(s,r,tr,f,p):
                g=d/p["generation"];g.mkdir();os.chown(g,0,m.UID);os.chmod(g,0o750)
                for n,v in zip(("combined-metrics.json","source-review.json","transfer-receipt.json","stage-result.json"),(s,r,tr,f)):
                    a=g/n;a.write_bytes(m.enc(v));os.chown(a,0,m.UID);os.chmod(a,0o440)
            s,r,tr,f=self.fixture();p=m.proposed_pointer(s,r,tr,f,None,None,None,"actual-ref-123",self.t);stage(s,r,tr,f,p)
            m.atomic_pointer(d,None,p);before=(d/"current.json").read_bytes()
            q,qr,qt,qf=self.fixture(1);p2=m.proposed_pointer(q,qr,qt,qf,p,s,r,"actual-ref-124",self.t+timedelta(seconds=1));stage(q,qr,qt,qf,p2)
            with self.assertRaises(ValueError):m.atomic_pointer(d,None,p2)
            self.assertEqual((d/"current.json").read_bytes(),before)
            m.atomic_pointer(d,before,p2)
            self.assertEqual((d/"current.json").read_bytes(),m.enc(p2));self.assertTrue((d/p["generation"]).is_dir())
if __name__=="__main__":unittest.main()
