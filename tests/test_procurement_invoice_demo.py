import unittest
from dataclasses import replace
from utils.procurement_invoice_demo import Attachment, DemoDenied, DemoConflict, DemoQueue, OrderRef

class Clock:
    def __init__(self): self.t=1
    def __call__(self): return self.t
    def advance(self,n): self.t+=n

A=OrderRef("90000000000000101","demo-a")
C=OrderRef("90000000000000103","demo-a")
B=OrderRef("90000000000000107","demo-b")
CANCELLED=OrderRef("90000000000000105","demo-a")
REPLACEMENT=OrderRef("90000000000000110","demo-a")
def req(key="a",fixture="img-a",ref=A,revision=4,restaurant="demo-a",supplier=81,**kw):
    return Attachment(key*32,restaurant,supplier,fixture,ref,revision,**kw)

class TestDemoQueue(unittest.TestCase):
    def setUp(self):
        self.clock=Clock(); self.q=DemoQueue(self.clock); self.token=self.q.fixture_worker_token
    def test_scoped_waiting(self):
        r=self.q.list_view("manager-a","demo-a")
        self.assertTrue(r["demo_only"]); self.assertTrue(r["waiting"])
        self.assertTrue(all(x["ref"]["restaurant"]=="demo-a" and not x["physical_receipt_confirmed"] for x in r["waiting"]))
        refs={x["ref"]["batch"] for x in r["waiting"]};self.assertNotIn(CANCELLED.batch,refs);self.assertIn(REPLACEMENT.batch,refs)
        self.assertNotIn("90000000000000106",refs) # approved, not sent
    def test_cross_restaurant(self):
        with self.assertRaises(DemoDenied): self.q.list_view("manager-a","demo-b")
        with self.assertRaises(DemoDenied): self.q.attach("manager-a",req(ref=B,revision=1,restaurant="demo-b"))
        with self.assertRaises(DemoDenied): self.q.attach("manager-a",req(ref=B,revision=1))
    def test_active_same_territory_extras(self):
        self.assertTrue(self.q.list_view("manager-a","demo-c")["waiting"])
        with self.assertRaises(DemoDenied): self.q.list_view("manager-a","demo-closed")
    def test_denied_roles(self):
        for role in ("employee","supplier","guest","owner","territory","denied","fired","unknown"):
            with self.subTest(role=role):
                with self.assertRaises(DemoDenied):self.q.list_view(role,"demo-a")
                with self.assertRaises(DemoDenied):self.q.attach(role,req())
    def test_no_claimed_scope_in_request(self):
        with self.assertRaises(ValueError):self.q.attach("employee",{"restaurant":"demo-a","role":"управляющий сменой"})
    def test_linked_and_waiting(self):
        a=self.q.attach("manager-a",req())
        self.assertEqual(a["link_status"],"linked");self.assertFalse(a["posted"])
        self.assertFalse(any(x["ref"]["batch"]==A.batch for x in self.q.list_view("manager-a","demo-a")["waiting"]))
    def test_request_idempotency(self):
        x=self.q.attach("manager-a",req());y=self.q.attach("manager-a",req())
        self.assertEqual(x["id"],y["id"])
        with self.assertRaises(DemoConflict):self.q.attach("manager-a",req(fixture="img-b"))
    def test_same_photo_second_request(self):
        x=self.q.attach("manager-a",req());y=self.q.attach("manager-a",req("b"))
        self.assertEqual(x["id"],y["id"])
    def test_photo_cannot_migrate_order(self):
        self.q.attach("manager-a",req())
        with self.assertRaises(DemoConflict):self.q.attach("manager-a",req("b",ref=C,revision=5,supplier=83))
    def test_stale_revision_and_cancelled(self):
        with self.assertRaises(DemoConflict):self.q.attach("manager-a",req(revision=3))
        with self.assertRaises(DemoConflict):self.q.attach("manager-a",req(ref=CANCELLED,revision=2))
    def test_replacement_does_not_inherit_docs(self):
        self.q.attach("manager-a",req(ref=REPLACEMENT,revision=1))
        self.assertEqual(self.q.list_view("manager-a","demo-a")["uploaded"][0]["order"]["batch"],REPLACEMENT.batch)
    def test_partial_multiple_deliveries(self):
        x=self.q.attach("manager-a",req(partial_declared=True))
        y=self.q.attach("manager-a",req("b",fixture="img-b",partial_declared=True))
        self.assertNotEqual(x["delivery"],y["delivery"])
        z=self.q.attach("manager-a",req("c",fixture="img-c",delivery=x["delivery"],partial_declared=True))
        self.assertEqual(x["delivery"],z["delivery"])
        self.assertTrue(all(d["partial_declared"] and not d["physical_receipt_confirmed"] for d in (x,y,z)))
    def test_correction_append_only(self):
        x=self.q.attach("manager-a",req(partial_declared=True))
        y=self.q.attach("manager-a",req("b",fixture="img-b",delivery=x["delivery"],correction_of=x["id"],partial_declared=True))
        self.assertNotEqual(x["id"],y["id"]);self.assertEqual(y["correction_of"],x["id"])
        self.assertEqual(len(self.q.list_view("manager-a","demo-a")["uploaded"]),2)
        with self.assertRaises(DemoConflict):self.q.attach("manager-a",req("c",fixture="img-c",delivery=x["delivery"],correction_of=x["id"],partial_declared=True))
    def test_cross_delivery(self):
        x=self.q.attach("manager-a",req())
        with self.assertRaises(DemoDenied):self.q.attach("manager-a",req("b",fixture="img-b",ref=C,revision=5,supplier=83,delivery=x["delivery"]))
    def test_manual_unlinked(self):
        x=self.q.attach("manager-a",req(ref=None,revision=None,supplier=84))
        self.assertIsNone(x["order"]);self.assertIsNone(x["delivery"])
        self.assertEqual(x["link_status"],"manual_required");self.assertFalse(x["posted"])
        self.assertTrue(self.q.list_view("manager-a","demo-a")["waiting"])
    def test_manual_denied_restaurant_supplier(self):
        for restaurant,supplier in (("demo-b",81),("demo-a",999),("demo-closed",81)):
            with self.assertRaises(DemoDenied):self.q.attach("manager-a",req(ref=None,revision=None,restaurant=restaurant,supplier=supplier))
    def test_manual_unlinked_no_assumed_revision(self):
        with self.assertRaises(DemoDenied):self.q.attach("manager-a",req(ref=None,revision=4))
    def test_not_real_file(self):
        with self.assertRaises(ValueError):self.q.attach("manager-a",req(fixture="C:/actual/photo.jpg"))
        with self.assertRaises(ValueError):self.q.attach("manager-a",req(fixture=b"fake"))
    def test_worker_auth_and_metadata(self):
        self.q.attach("manager-a",req())
        with self.assertRaises(DemoDenied):self.q.poll("wrong")
        job=self.q.poll(self.token)
        self.assertEqual(set(job),{"job_id","lease","expires_in","fixture","sha256","link_status"})
        self.assertIsNone(self.q.poll(self.token))
    def test_worker_ack_not_posting(self):
        doc=self.q.attach("manager-a",req()); j=self.q.poll(self.token)
        self.assertTrue(self.q.ack(self.token,j["job_id"],j["lease"],"fields_read"))
        self.assertTrue(self.q.ack(self.token,j["job_id"],j["lease"],"fields_read"))
        self.assertFalse(self.q.ack(self.token,j["job_id"],j["lease"],"failed"))
        d=self.q.list_view("manager-a","demo-a")["uploaded"][0]; self.assertEqual(d["state"],"read_for_review");self.assertFalse(d["posted"])
        with self.assertRaises(DemoDenied):self.q.post(doc["id"])
    def test_worker_manual_and_correction_stay_manual(self):
        self.q.attach("manager-a",req(ref=None,revision=None,supplier=84));j=self.q.poll(self.token)
        self.assertTrue(self.q.ack(self.token,j["job_id"],j["lease"],"fields_read"))
        self.assertEqual(self.q.list_view("manager-a","demo-a")["uploaded"][0]["state"],"manual_review")
    def test_expired_lease(self):
        self.q.attach("manager-a",req());j=self.q.poll(self.token);self.clock.advance(121)
        self.assertFalse(self.q.ack(self.token,j["job_id"],j["lease"],"fields_read"))
        new=self.q.poll(self.token);self.assertNotEqual(new["lease"],j["lease"])
        self.clock.advance(121);self.assertIsNone(self.q.poll(self.token))
        self.assertEqual(self.q.list_view("manager-a","demo-a")["uploaded"][0]["state"],"expired")
    def test_revoked_scope(self):
        self.q.attach("manager-a",req());j=self.q.poll(self.token)
        self.q._accounts["manager-a"]=replace(self.q._accounts["manager-a"],active=False)
        self.assertFalse(self.q.ack(self.token,j["job_id"],j["lease"],"fields_read"))
        self.assertIsNone(self.q.poll(self.token))
    def test_order_changes_while_queued(self):
        self.q.attach("manager-a",req());self.q._orders[A]=replace(self.q._orders[A],revision=5)
        self.assertIsNone(self.q.poll(self.token))
        self.assertEqual(self.q.list_view("manager-a","demo-a")["uploaded"][0]["state"],"order_changed")
    def test_scoped_duplicate_no_cross_disclosure(self):
        a=self.q.attach("manager-a",req())
        b=self.q.attach("manager-b",req(ref=B,revision=1,restaurant="demo-b"))
        self.assertNotEqual(a["id"],b["id"])
        self.assertTrue(all(d["id"]!=b["id"] for d in self.q.list_view("manager-a","demo-a")["uploaded"]))
    def test_bounded_request_receipts(self):
        for i in range(128):
            self.q.attach("manager-a",Attachment(f"{i:032x}","demo-a",81,"img-a",A,4))
        with self.assertRaises(DemoConflict):
            self.q.attach("manager-a",Attachment(f"{128:032x}","demo-a",81,"img-a",A,4))
    def test_correction_result_manual(self):
        d=self.q.attach("manager-a",req())
        corrected=self.q.attach("manager-a",req("b",fixture="img-b",delivery=d["delivery"],correction_of=d["id"]))
        first=self.q.poll(self.token);self.q.ack(self.token,first["job_id"],first["lease"],"fields_read")
        second=self.q.poll(self.token);self.q.ack(self.token,second["job_id"],second["lease"],"fields_read")
        rows=self.q.list_view("manager-a","demo-a")["uploaded"]
        self.assertEqual(next(r for r in rows if r["id"]==corrected["id"])["state"],"manual_review")
if __name__=="__main__":unittest.main()


