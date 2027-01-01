import json,unittest,hashlib
from unittest.mock import patch
from datetime import datetime,timezone
from stage_local_history_continuity import review,core_closed,EXPECTED_LOCAL,ANDROID_SHA,VIEW_DIGEST
from local_history_authority import TARGET,COUNTS
def d(b):return hashlib.sha256(b).hexdigest()
NOW=datetime(2027,1,1,18,tzinfo=timezone.utc)
def inputs():
    settings={"sales_daily_plans":465,"sales_hall_daily_plans":465,"sales_order_type_settings":1,"sales_rating_goal_versions":1,"sales_rating_product_settings":4}
    local=("\n".join([*(f"PROTECTED|{n}|{v}|{d(n.encode())}" for n,v in COUNTS.items()),TARGET,*(f"LOCAL_CONFIG|{n}|{v}|{d(n.encode())}" for n,v in settings.items())])+"\n").encode()
    writer={"kind":"SALES_LOCAL_HISTORY_CURRENT_WRITER_CATALOG_NO_ROWS","target_database":"postgres","target_database_oid":5,"target_system_identifier":"7725413652487463386","target_server_version_num":"170012","unix_only":True,"expected_tables":12,"found_tables":12,"plain_tables":12,"current_other_client_sessions":0,"current_direct_sales_write_capable_sessions":0,"non_superuser_login_direct_sales_write_capable_roles":0,"observed_at":NOW.isoformat(),"proves_no_past_writes":False}
    post={"kind":"SALES_FULL_READ_NOLOGIN_POSTVERIFY_NO_ROWS","identity_ok":True,"roles_off":True,"views_ok":True,"data_acl_ok":True,"capabilities_ok":True,"hba_ident_off":True,"view_digest":VIEW_DIGEST,"source_columns":82,"views":14}
    plan={"operator_sha256":ANDROID_SHA,"shadow_only":False,"session_continuity":True,"provider_calls":False,"business_writes":False,"db_role_writes":False}
    android={"format":"WOKKER_EXISTING_ANDROID_OVERLAY_STATE_V1","plan":plan,"plan_pin":d(json.dumps(plan,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()),"approval_pin":"a"*64}
    return local,writer,(json.dumps(post)+"\nSALES_FULL_READ_NOLOGIN_POSTVERIFY_OK\n").encode(),json.dumps(android).encode()
class Continuity(unittest.TestCase):
    def test_explicit_attestation_not_machine_parity(self):
        raw,w,post,a=inputs()
        with patch("stage_local_history_continuity.EXPECTED_LOCAL",d(raw)):
            p=review(raw,json.dumps(w).encode(),post,a,"fixture-owner-explicit",NOW,core_pin="b"*64)
            self.assertTrue(p["owner_approved_restored_local_read_only"]);self.assertFalse(p["source_target_machine_verified"]);self.assertEqual(len(p["supporting_receipt_sha256"]),4)
            w["current_direct_sales_write_capable_sessions"]=1
            with self.assertRaises(RuntimeError):review(raw,json.dumps(w).encode(),post,a,"fixture-owner-explicit",NOW)
    def test_postgres_oid_json_exact_string_supported(self):
        raw,w,post,a=inputs();w["target_database_oid"]="5"
        with patch("stage_local_history_continuity.EXPECTED_LOCAL",d(raw)):
            self.assertFalse(review(raw,json.dumps(w).encode(),post,a,"fixture-owner-explicit",NOW)["source_target_machine_verified"])
            for bad in ("05"," 5","6",True,5.0):
                w["target_database_oid"]=bad
                with self.assertRaises(RuntimeError):review(raw,json.dumps(w).encode(),post,a,"fixture-owner-explicit",NOW)
    def test_held_core_proof_shape(self):
        c={"version":1,"held":True,"ledger_stopped":True,"publication_allowed":False,"worker_exit":78};b=json.dumps(c).encode();self.assertEqual(core_closed(b,d(b)),d(b))
        c["held"]=False;b=json.dumps(c).encode()
        with self.assertRaises(RuntimeError):core_closed(b,d(b))
    def test_actual_pin_required(self):
        raw,w,post,a=inputs()
        self.assertEqual(EXPECTED_LOCAL,"dcd265e9e4489217c3b6c236a9614ba9612dc4322aa65005e2ba7f2467221e28")
        with self.assertRaises(RuntimeError):review(raw,json.dumps(w).encode(),post,a,"fixture-owner-explicit",NOW)
if __name__=="__main__":unittest.main()
