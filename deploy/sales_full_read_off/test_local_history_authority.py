import hashlib,json,unittest
from datetime import datetime,timezone
from local_history_authority import build,COUNTS,FOCUS,PRIOR_REPORT,TARGET,KIND
from legacy_reader import Boundary
from datetime import date
def d(b):return hashlib.sha256(b).hexdigest()
NOW=datetime(2027,1,1,18,tzinfo=timezone.utc)
def inputs():
    raw=("\n".join([*(f"PROTECTED|{n}|{v}|{d(n.encode())}" for n,v in COUNTS.items()),TARGET,*(f"LOCAL_CONFIG|{n}|3|{d(n.encode())}" for n in FOCUS)])+"\n").encode()
    c={"kind":"SALES_LOCAL_HISTORY_CONTINUITY_REVIEW_V1","prior_report_id":PRIOR_REPORT,"target_system_identifier":"7725413652487463386","local_target_sha256":d(raw),"reviewed_at":NOW.isoformat(),"supporting_receipt_sha256":["a"*64,"b"*64],"approval_reference":"fixture-owner-review","raw_source_receipts_missing":True,"no_sales_business_writer_observed":True,"no_sales_business_write_since_transfer_attested":True,"owner_approved_restored_local_read_only":True,"source_target_machine_verified":False}
    return raw,c
class LocalHistory(unittest.TestCase):
    def test_explicit_lower_assurance(self):
        raw,c=inputs();b=json.dumps(c).encode();p=build(raw,d(raw),b,d(b),NOW)
        self.assertEqual(p["kind"],KIND);self.assertFalse(p["source_target_machine_verified"]);self.assertFalse(p["publication_allowed"]);self.assertFalse(p["fresh_current_qualified"])
        m=Boundary(date(2026,12,29),"a"*64,"LOCAL_RESTORED_PRIOR_REPORT_ONLY").meta();self.assertEqual(m["kind"],KIND);self.assertFalse(m["source_target_machine_verified"])
    def test_missing_approval_and_wrong_counts_denied(self):
        raw,c=inputs();c["owner_approved_restored_local_read_only"]=False;b=json.dumps(c).encode()
        with self.assertRaises(RuntimeError):build(raw,d(raw),b,d(b),NOW)
        raw,c=inputs();raw=raw.replace(b"|42665|",b"|42664|");c["local_target_sha256"]=d(raw);b=json.dumps(c).encode()
        with self.assertRaises(RuntimeError):build(raw,d(raw),b,d(b),NOW)
if __name__=="__main__":unittest.main()
