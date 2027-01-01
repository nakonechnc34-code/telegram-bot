from datetime import date
import unittest
from copy import deepcopy
from decimal import Decimal
import core_network_receipt_metrics as m
import core_network_revenue_release as r
import test_core_network_grouped as g
from utils import iiko_sales as sales

DAYS=g.DAYS
CHECKS="Fixture.Receipts";DISCOUNT="Fixture.Discounts"
def columns():
    return g.columns()+[dict(name=CHECKS,displayName="Receipt count",canAggregate=True),
                       dict(name=DISCOUNT,displayName="Discount sum",canAggregate=True)]
def point_day(payment="Cash",amount="100.00"):
    rows=[dict(hour=12,payment=payment,amount=amount,hour_checks=None,hour_discount=None,payment_checks=None)]
    return dict(rows=rows,content_sha256=r.sha(r.enc(rows)))

class Metrics(unittest.TestCase):
    def setUp(self):
        self.cards=[g.card(i) for i in range(14)]
        self.tree=[dict(children=[g.node(c) for c in self.cards])]
        self.prior={c["key"]:{str(d):point_day() for d in DAYS} for c in self.cards[:11]}
    def plan(self,phase):
        _,entries,meta,fields,p=m.plan(self.tree,self.cards,columns(),DAYS,phase)
        return entries,meta,fields,p
    def hourly(self,c,d,meta,**kw):
        return dict({sales.DAY_FIELD:str(d),g.NAME:c["name"],g.CODE:c["code"],meta["hour_field"]:12,
                     sales.NET_FIELD:100,CHECKS:3,DISCOUNT:5},**kw)
    def channel(self,c,d,meta,**kw):
        return dict(g.row(c,d,meta),**{sales.NET_FIELD:100,CHECKS:3,**kw})
    def test_grouped_hourly_14_no_payment_and_exact_22(self):
        e,meta,f,p=self.plan(m.HOURLY)
        self.assertNotIn(meta["payment_field"],p["groupByRowFields"])
        self.assertEqual(p["aggregateFields"],[sales.NET_FIELD,CHECKS,DISCOUNT])
        self.assertEqual([len(x["values"]) for x in p["filters"][1:]],[14,14])
        data=[self.hourly(c,d,meta) for c in self.cards for d in DAYS]
        out,c=m.apply({"data":data},e,meta,f,DAYS,self.prior,m.HOURLY)
        self.assertEqual(sum(len(x) for x in out.values()),22)
        self.assertEqual(sum(v=="UNKNOWN_NO_BASELINE" for x in c.values() for v in x.values()),6)
        row=out[self.cards[0]["key"]][str(DAYS[0])]["rows"][0]
        self.assertEqual((row["hour_checks"],row["hour_discount"],row["payment_checks"]),(3,"5.00",None))
    def test_changed_net_missing_never_overwrites(self):
        e,meta,f,p=self.plan(m.HOURLY);a=self.cards[0];b=self.cards[1]
        data=[self.hourly(a,DAYS[0],meta,**{sales.NET_FIELD:101}),self.hourly(b,DAYS[0],meta)]
        old=deepcopy(self.prior)
        out,c=m.apply({"data":data},e,meta,f,DAYS,self.prior,m.HOURLY)
        self.assertEqual(self.prior,old);self.assertNotIn(a["key"],out)
        self.assertEqual(c[a["key"]][str(DAYS[0])],"UNKNOWN_HOUR_REVENUE_MISMATCH_OR_MISSING")
        self.assertIn(b["key"],out)
    def test_duplicate_outside_invalid_checks_rejected(self):
        e,meta,f,p=self.plan(m.HOURLY);x=self.hourly(self.cards[0],DAYS[0],meta)
        for data in ([x,x],[dict(x,**{g.NAME:"outside"})],[dict(x,**{CHECKS:True})]):
            with self.assertRaises(Exception):m.apply({"data":data},e,meta,f,DAYS,self.prior,m.HOURLY)
    def test_channel_verified_requires_independent_hour(self):
        e,meta,f,p=self.plan(m.CHANNEL)
        self.assertIn(meta["payment_field"],p["groupByRowFields"])
        self.assertEqual(p["aggregateFields"],[sales.NET_FIELD,CHECKS])
        with self.assertRaises(Exception):m.apply({"data":[]},e,meta,f,DAYS,self.prior,m.CHANNEL)
        a=self.cards[0];d=DAYS[0]
        rows=[dict(hour=12,payment="Cash",amount="40.00",hour_checks=None,hour_discount=None,payment_checks=None),
              dict(hour=12,payment="Card",amount="60.00",hour_checks=None,hour_discount=None,payment_checks=None)]
        rows.sort(key=lambda x:(x["hour"],x["payment"]))
        prior={a["key"]:{str(d):dict(rows=rows,content_sha256=r.sha(r.enc(rows)))}}
        hr,_=m.apply({"data":[self.hourly(a,d,meta)]},e,meta,f,DAYS,prior,m.HOURLY)
        data=[self.channel(a,d,meta,**{meta["payment_field"]:"Cash",sales.NET_FIELD:40,CHECKS:2}),
              self.channel(a,d,meta,**{meta["payment_field"]:"Card",sales.NET_FIELD:60,CHECKS:1})]
        result,c=m.apply({"data":data},e,meta,f,DAYS,hr,m.CHANNEL)
        self.assertEqual(c[a["key"]][str(d)],"MATCHED_ALL_PAYMENT_ROWS")
        self.assertEqual(sum(row["payment_checks"] for row in result[a["key"]][str(d)]["rows"]),3)
        data[1][CHECKS]=2;result,c=m.apply({"data":data},e,meta,f,DAYS,hr,m.CHANNEL)
        self.assertEqual(result,{})
        self.assertEqual(c[a["key"]][str(d)],"UNKNOWN_PAYMENT_OR_CHECK_MISMATCH")
    def test_missing_metadata_holds_before_olap(self):
        with self.assertRaises(Exception):m.plan(self.tree,self.cards,g.columns(),DAYS,m.HOURLY)
    def test_prior_digest_tamper(self):
        e,meta,f,p=self.plan(m.HOURLY)
        self.prior[self.cards[0]["key"]][str(DAYS[0])]["rows"][0]["amount"]="1.00"
        with self.assertRaises(Exception):m.apply({"data":[]},e,meta,f,DAYS,self.prior,m.HOURLY)

if __name__=="__main__":unittest.main()
