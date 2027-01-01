from datetime import datetime,timedelta,timezone
from copy import deepcopy
import unittest
import core_combined_sales_metrics_off as c
import core_network_receipt_metrics as m
import test_core_network_receipt_metrics as old
import test_core_network_grouped as g
from utils import iiko_sales as sales
class Combined(unittest.TestCase):
    def setUp(self):
        self.fixture=old.Metrics();self.fixture.setUp();self.cards=self.fixture.cards;self.tree=self.fixture.tree
        self.days=old.DAYS;self.cols=old.columns();self.proposal=c.plan(self.tree,self.cards,self.cols,self.days)
    def data(self):
        meta=self.proposal["meta"]
        payment=[self.fixture.channel(card,day,meta) for card in self.cards[:11] for day in self.days]
        hourly=[self.fixture.hourly(card,day,meta) for card in self.cards[:11] for day in self.days]
        return {"data":payment},{"data":hourly}
    def test_exact_old_two_payloads(self):
        for phase,name in ((m.CHANNEL,"payment"),(m.HOURLY,"hour")):
            *_,payload=m.plan(self.tree,self.cards,self.cols,self.days,phase)
            self.assertEqual(self.proposal[name],payload)
        self.assertEqual(self.proposal["payment"]["aggregateFields"],[sales.NET_FIELD,old.CHECKS])
        self.assertEqual(self.proposal["hour"]["aggregateFields"],[sales.NET_FIELD,old.CHECKS,old.DISCOUNT])
        with self.assertRaises(Exception):c.plan(self.tree,self.cards,g.columns(),self.days)
    def test_22_exact_and_6_unknown(self):
        p,h=self.data();result=c.combine(p,h,self.proposal,self.cards,self.days)
        self.assertEqual((result["present_point_days"],result["unknown_point_days"],result["hourly_matched_point_days"],result["payment_matched_point_days"]),(22,6,22,22))
        row=result["days"][self.cards[0]["key"]][str(self.days[0])]["rows"][0]
        self.assertEqual((row["hour_checks"],row["hour_discount"],row["payment_checks"]),(3,"5.00",3))
        self.assertFalse(result["metrics_qualified"]);self.assertFalse(result["publication_allowed"])
    def test_moving_net_or_split_payment_never_fakes_metrics(self):
        p,h=self.data();h["data"][0][sales.NET_FIELD]=101
        p["data"][1][old.CHECKS]=4
        result=c.combine(p,h,self.proposal,self.cards,self.days)
        a=self.cards[0]["key"];d1,d2=map(str,self.days)
        row=result["days"][a][d1]["rows"][0];self.assertEqual(row["amount"],"100.00");self.assertIsNone(row["hour_checks"]);self.assertIsNone(row["payment_checks"])
        row=result["days"][a][d2]["rows"][0];self.assertEqual(row["hour_checks"],3);self.assertIsNone(row["payment_checks"])
        self.assertEqual(result["hourly_matched_point_days"],21);self.assertEqual(result["payment_matched_point_days"],20)
    def test_duplicate_or_unknown_echo_rejected(self):
        p,h=self.data()
        for bad in ([p["data"][0],p["data"][0]],[dict(p["data"][0],**{g.NAME:"outside"})]):
            with self.assertRaises(Exception):c.combine({"data":bad},h,self.proposal,self.cards,self.days)
    def test_same_bucket_separate_ordinal_wait(self):
        t=datetime(2027,1,1,18,tzinfo=timezone.utc);exp=t+timedelta(hours=1)
        buckets={x:t for x in ("auth","dictionary","metadata","olap")}
        self.assertEqual(c.permitted_next(3,list(c.STAGES[:3]),buckets,t,t,exp)["ordinal"],3)
        buckets["olap"]=t+timedelta(seconds=600)
        self.assertEqual(c.permitted_next(4,list(c.STAGES[:4]),buckets,t,t+timedelta(seconds=180),exp)["action"],"WAIT_DURABLE_COOLDOWN")
        out=c.permitted_next(4,list(c.STAGES[:4]),buckets,t,t+timedelta(seconds=600),exp)
        self.assertEqual(out["ordinal"],4);self.assertEqual(out["path"],c.PATHS[3])
        self.assertEqual(c.permitted_next(4,list(c.STAGES[:4]),buckets,t,t,exp-timedelta(minutes=55))["action"],"STOP_POLICY_OR_COOLDOWN")
if __name__=="__main__":unittest.main()
