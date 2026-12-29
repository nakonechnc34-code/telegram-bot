import json
import unittest
from datetime import date
from utils.procurement_invoice_snapshot import compose_witness, batch_int, Conflict, Denied

def row():
    return {"cancelled_at":None,"finalized_at":True,"shared_at":True,"sent_at":None,"revision":7,
            "batch_id":90000000000000101,"supplier_id":81,"delivery_date":date(2026,12,27),"restaurant_key":"demo-a",
            "final_snapshot":json.dumps({"orders":[{"key":"demo-a","quantities":{"A":"2.500","B":"3 к"}},
                                                 {"key":"demo-b","quantities":{"C":"9"}}],
                                         "catalog":[{"sku":"A","name":"Учебный А","unit":"кг"},
                                                    {"sku":"B","name":"Учебный Б","unit":"шт"},
                                                    {"sku":"C","name":"PRIVATE_OTHER","unit":"шт"}],
                                         "routing":{"demo-b":{"phone":"NOT_IN_WITNESS"}}})}
class TestWitness(unittest.TestCase):
    def test_exact_frozen_and_opaque_bigint(self):
        w,h=compose_witness(row(),7)
        self.assertEqual(w["batch"],"90000000000000101");self.assertEqual(w["revision"],7)
        self.assertEqual([x["quantity_token"] for x in w["items"]],["2.500","3 к"])
        self.assertNotIn("PRIVATE_OTHER",json.dumps(w));self.assertNotIn("NOT_IN_WITNESS",json.dumps(w))
        self.assertFalse(w["physical_receipt_confirmed"]);self.assertFalse(w["posted"])
        self.assertEqual(compose_witness(row(),7)[1],h)
    def test_stale_canceled_missing_dispatch(self):
        for changed in ({"cancelled_at":True},{"shared_at":None},{"finalized_at":None},{"revision":8}):
            with self.assertRaises(Conflict):compose_witness({**row(),**changed},7)
    def test_ambiguous_snapshot(self):
        x=row();p=json.loads(x["final_snapshot"]);p["orders"].append(p["orders"][0]);x["final_snapshot"]=json.dumps(p)
        with self.assertRaises(Conflict):compose_witness(x)
    def test_unknown_sku_missing_snapshot(self):
        x=row();p=json.loads(x["final_snapshot"]);p["catalog"].pop(0);x["final_snapshot"]=json.dumps(p)
        with self.assertRaises(Conflict):compose_witness(x)
        with self.assertRaises(Conflict):compose_witness({**row(),"final_snapshot":None})
    def test_empty_and_malformed_quantities(self):
        for q in ({},{"A":"0"},{"A":1},{"A":"nan"}):
            x=row();p=json.loads(x["final_snapshot"]);p["orders"][0]["quantities"]=q;x["final_snapshot"]=json.dumps(p)
            with self.assertRaises(Conflict):compose_witness(x)
    def test_batch_strict(self):
        self.assertEqual(batch_int("90000000000000101"),90000000000000101)
        for v in (1,"01","1e4","9223372036854775808",True):
            with self.assertRaises(Denied):batch_int(v)
if __name__=="__main__":unittest.main()
