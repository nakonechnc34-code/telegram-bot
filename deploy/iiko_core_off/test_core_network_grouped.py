from datetime import date,timedelta
import unittest
from uuid import UUID
from utils import iiko_sales as sales
import core_network_grouped as g
import core_revenue_release as r

DAYS=(date(2027,1,1),date(2027,1,2))
NAME="Organization";CODE="Organization.Code"
def card(i):
    c=dict(key=f"fixture_{i}",name=f"Fixture Point {i}",code=f"A{i}")
    c["digest"]=r.sha(r.enc([c["key"],c["name"],c["code"]]));return c
def node(c,with_uid=False):
    return dict(type="DEPARTMENT",name=c["name"],code=c["code"],**({"iikoUid":str(UUID(int=int(c["code"][1:])+1))} if with_uid else {}))
def columns(with_code=True,with_id=False):
    a=[dict(name=sales.DAY_FIELD,displayName="Date",canGroup=True,canFilter=True),
       dict(name=sales.NET_FIELD,displayName="Revenue",canAggregate=True),
       dict(name="Fixture.Hour",displayName="Opening hour",canGroup=True),
       dict(name="Fixture.Payment",displayName="Payment method",canGroup=True)]
    a += [dict(name=NAME,displayName="Department",canGroup=True,canFilter=True)]
    if with_code:a += [dict(name=CODE,displayName="Department code",canGroup=True,canFilter=True)]
    if with_id:a += [dict(name=sales.DEPARTMENT_ID,displayName="Department ID",canGroup=True,canFilter=True)]
    return a
def row(c,day,meta,**fields):
    d={sales.DAY_FIELD:str(day),meta["hour_field"]:12,meta["payment_field"]:"Cash",sales.NET_FIELD:123.45}
    if meta["scope_mode"]=="DEPARTMENT_ID_EXACT":d[sales.DEPARTMENT_ID]=node(c,True)["iikoUid"]
    else:
        d[NAME]=c["name"]
        if meta["scope_mode"]=="EXACT_NAME_AND_CODE_ECHO":d[CODE]=c["code"]
    return dict(d,**fields)

class Grouped(unittest.TestCase):
    def setUp(self):
        self.cards=[card(i) for i in range(14)]
        self.tree=[{"children":[node(c) for c in self.cards]}]
    def plan(self,cols=None):return g.network_scope(self.tree,self.cards,cols or columns(),DAYS)
    def test_exact_14_grouped_two_days_and_missing(self):
        counts,entries,meta,p=self.plan()
        self.assertEqual(counts["cards_unique_exact_pair"],14)
        self.assertEqual(meta["scope_mode"],"EXACT_NAME_AND_CODE_ECHO")
        self.assertEqual([len(x["values"]) for x in p["filters"][1:]],[14,14])
        self.assertEqual(p["groupByRowFields"],[sales.DAY_FIELD,NAME,CODE,meta["hour_field"],meta["payment_field"]])
        data=[row(c,day,meta) for c in self.cards[:-1] for day in DAYS]
        days,coverage=g.parse_network({"data":data},entries,meta,DAYS)
        self.assertEqual(len(days),13);self.assertEqual(len(coverage),14)
        self.assertEqual(set(coverage[self.cards[-1]["key"]].values()),{"UNKNOWN_NO_ROWS"})
        self.assertEqual(sum(sum(v=="PRESENT" for v in x.values()) for x in coverage.values()),26)
    def test_cross_product_rejected_prior_report(self):
        self.tree[0]["children"].append(dict(type="DEPARTMENT",name=self.cards[0]["name"],code=self.cards[1]["code"]))
        with self.assertRaises(Exception):self.plan()
    def test_outside_echo_rejects_all(self):
        _,entries,m,_=self.plan()
        valid=row(self.cards[0],DAYS[0],m)
        with self.assertRaises(Exception):g.parse_network({"data":[valid,row(self.cards[0],DAYS[1],m,**{CODE:"outside"})]},entries,m,DAYS)
    def test_duplicate_and_invalid_date_reject(self):
        _,entries,m,_=self.plan();x=row(self.cards[0],DAYS[0],m)
        for data in ([x,x],[dict(x,**{sales.DAY_FIELD:"1900-01-01"})]):
            with self.assertRaises(Exception):g.parse_network({"data":data},entries,m,DAYS)
    def test_name_only_and_collision(self):
        _,entries,m,p=self.plan(columns(False));self.assertEqual(m["scope_mode"],"EXACT_UNIQUE_NAME_ECHO")
        self.assertEqual(len(p["filters"]),2)
        d,c=g.parse_network({"data":[row(self.cards[0],DAYS[0],m)]},entries,m,DAYS)
        self.assertEqual(len(d),1)
        self.tree[0]["children"].append(dict(type="DEPARTMENT",name=self.cards[0]["name"].upper(),code="other"))
        with self.assertRaises(Exception):self.plan(columns(False))
    def test_dept_id_only(self):
        self.tree=[{"children":[node(c,True) for c in self.cards]}]
        _,entries,m,p=self.plan(columns(True,True));self.assertEqual(m["scope_mode"],"DEPARTMENT_ID_EXACT")
        self.assertEqual(len(p["filters"]),2)
        d,c=g.parse_network({"data":[row(self.cards[0],DAYS[0],m)]},entries,m,DAYS)
        self.assertEqual(len(d),1)
    def test_mixed_uid_text_echo(self):
        self.tree[0]["children"][0]=node(self.cards[0],True)
        _,entries,m,p=self.plan(columns(True,True));self.assertEqual(m["scope_mode"],"EXACT_NAME_AND_CODE_ECHO")
        x=row(self.cards[0],DAYS[0],m,**{sales.DEPARTMENT_ID:entries[0]["department"]})
        d,c=g.parse_network({"data":[x]},entries,m,DAYS);self.assertEqual(len(d),1)
        with self.assertRaises(Exception):g.parse_network({"data":[dict(x,**{sales.DEPARTMENT_ID:str(UUID(int=999))})]},entries,m,DAYS)
    def test_no_rows_and_zero_without_payment_unknown(self):
        _,entries,m,_=self.plan()
        d,c=g.parse_network({"data":[]},entries,m,DAYS);self.assertEqual(d,{})
        d,c=g.parse_network({"data":[row(self.cards[0],DAYS[0],m,**{m["payment_field"]:"без оплаты",sales.NET_FIELD:0})]},entries,m,DAYS)
        self.assertEqual(d,{});self.assertEqual(c[self.cards[0]["key"]][str(DAYS[0])],"UNKNOWN_NO_ROWS")
