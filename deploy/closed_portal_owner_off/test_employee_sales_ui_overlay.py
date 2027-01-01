import inspect,json,os,stat,tempfile,unittest
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import employee_sales_ui_overlay as op
import public_employee_sales_ui_runtime as rt
import employee_sales_durable_operator as v3
class Contract(unittest.TestCase):
    def test_exact_mount_switch_keeps_receipts_and_no_public_port(self):
        old=SimpleNamespace(PG="/mnt/wokker-db-secure/socket",HTTP=Path("/run/wokker-employee-public/portal.sock"),NAME="wokker-employee-public-browser")
        plan={"base_image_id":"sha256:"+"a"*64}
        args=op.args_ui(v3,old,plan);shadow=op.args_ui(v3,old,plan,True)
        def mounts(a):return {x.rsplit(":",2)[1]:x.rsplit(":",2)[2] for i,x in enumerate(a) if i and a[i-1]=="-v"}
        actual=mounts(args);private=mounts(shadow)
        for dest in ("/app/frontend/portal-module-launch.js","/app/deploy/closed_portal_owner_off/employee_sales_mount.py","/app/deploy/closed_portal_owner_off/sales_visual_preview.py","/run/public_employee_sales_ui_runtime.py","/run/wokker-sales-ui-receipt",str(op.FRESH.parent)):
            self.assertEqual(actual[dest],"ro");self.assertEqual(private[dest],"ro")
        self.assertNotIn("/run/public_employee_sales_durable_runtime.py",actual)
        self.assertIn("/run/wokker-employee-sales-receipt",actual)
        self.assertEqual(args[args.index("--network")+1],"none");self.assertNotIn("--publish",args)
        self.assertEqual(shadow[-1],"--shadow-http");self.assertNotIn(str(old.HTTP.parent),private)
    def test_ui_receipt_pins_fresh_source_and_immutable_base(self):
        base=b"fixture original sales receipt"
        f=dict(preview_path=str(op.FRESH),preview_sha256="a"*64,transfer_receipt_sha256="b"*64,source_review_sha256="c"*64,stage_result_sha256="d"*64,candidate_sha256="e"*64,scope_sha256="f"*64,projection_sha256="1"*64,observed_at="2027-01-01T10:00:00+00:00",active_count=14,present_count=22,unknown_count=6)
        q=dict(format="WOKKER_NATIVE_SALES_UI_OVERLAY_V1",base_sales_receipt_sha256=rt.sha(base),runtime_source_sha256=rt.sha(Path(rt.__file__).read_bytes()),overlay_plan_pin="2"*64,overlay_approval_pin="3"*64,
            mount_sha256=rt.PINS["deploy/closed_portal_owner_off/employee_sales_mount.py"],visual_sha256=rt.PINS["deploy/closed_portal_owner_off/sales_visual_preview.py"],asset_sha256=rt.PINS["frontend/portal-module-launch.js"],fresh_source=f,shadow_only=True,business_writes=False,provider_calls=False)
        self.assertEqual(rt.parse_ui(json.dumps(q).encode(),base,True),q)
        for k,bad in (("shadow_only",False),("base_sales_receipt_sha256","4"*64),("business_writes",True)):
            with self.assertRaises(RuntimeError):rt.parse_ui(json.dumps(dict(q,**{k:bad})).encode(),base,True)
        for k,bad in (("preview_path","/tmp/other.json"),("unknown_count",0),("active_count",18)):
            with self.assertRaises(RuntimeError):rt.parse_ui(json.dumps(dict(q,fresh_source=dict(f,**{k:bad}))).encode(),base,True)
    @unittest.skipUnless(os.geteuid()==0,"isolated root filesystem fixture only")
    def test_fresh_materialization_exact_receipt_unknown_not_zero(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);e=root/"evidence";p=root/"preview";e.mkdir(mode=0o700);p.mkdir(mode=0o750);os.chown(p,0,19002);p.chmod(0o750)
            dates=["2026-12-31","2027-01-01"];names={str(i):"Point "+str(i) for i in range(14)}
            review=dict(version=1,action="CORE_CLOSED_STANDING_FRESH_REVENUE_PREVIEW_ONLY",scope_sha256="a"*64,root_intent_sha256="b"*64,policy_sha256="c"*64,closed_sha256="d"*64,reheld_sha256="e"*64,release_sha256="f"*64,relay_sha256="1"*64,candidate_sha256="2"*64,
              recorded_cycles=[dict(batch=1,intent_sha256="3"*64,result_sha256="4"*64,outcome="COMPLETE",new_attempts=4,candidate_sha256="2"*64)],attempts_total=24,present_point_days=22,unknown_point_days=6,observed_at="2027-01-01T10:00:00+00:00",dates=dates,projection_sha256="5"*64,publication_allowed=False,metrics_qualified=False)
            sr=op.canon(review);transfer=dict(version=1,action="CORE_FRESH_REVENUE_MINIMIZED_PRIVATE_PREVIEW_STAGED_NO_PUBLICATION",source_review_sha256=op.sha(sr),scope_sha256="a"*64,candidate_sha256="2"*64,projection_sha256="5"*64,owner_approval_reference="fixture-approved",publication_allowed=False,metrics_qualified=False)
            tr=op.canon(transfer)
            doc=dict(format="WOKKER_SALES_PRIVATE_REVENUE_VIEW_V1",source_index_sha256=op.sha(sr),source_candidate_sha256="2"*64,source_scope_sha256="a"*64,transfer_receipt_sha256=op.sha(tr),projection_sha256="5"*64,observed_at=review["observed_at"],names=names,
              days=[dict(day=day,points=[dict(key=k,coverage="UNKNOWN_NO_ROWS" if j==0 and int(k)<6 else "PRESENT",turnover=None if j==0 and int(k)<6 else "1.00") for k in names]) for j,day in enumerate(dates)],
              metrics_qualified=False,publication_allowed=False,last_good_write_allowed=False,scope="PRIVATE_REVENUE_PREVIEW_ONLY")
            packed=op.canon(doc);stage=dict(preview_sha256=op.sha(packed),transfer_receipt_sha256=op.sha(tr),source_review_sha256=op.sha(sr),publication_allowed=False)
            for name,data in (("source-review.json",sr),("transfer-receipt.json",tr),("stage-result.json",op.canon(stage))):
                q=e/name;q.write_bytes(data);q.chmod(0o400)
            q=p/"preview.json";q.write_bytes(packed);os.chown(q,0,19002);q.chmod(0o440)
            with patch.object(op,"FRESH",q),patch.object(op,"FRESH_EVIDENCE",e):
                info,keys=op.fresh_info(v3);self.assertEqual((info["active_count"],info["present_count"],info["unknown_count"]),(14,22,6));self.assertEqual(len(keys),14)
                # Changed bytes, including turning unknown into zero, must fail.
                q.chmod(0o640);q.write_bytes(packed.replace(b'"turnover":null',b'"turnover":"0.00"',1));q.chmod(0o440)
                with self.assertRaises(RuntimeError):op.fresh_info(v3)
    @unittest.skipUnless(os.geteuid()==0,"isolated root filesystem fixture only")
    def test_exact_atomic_dropin_and_restore(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"90-sales-preview.conf";f.write_bytes(b"old");f.chmod(0o644)
            with patch.object(op,"DROPPATH",f):
                op.replace_drop(b"old",b"new");self.assertEqual(f.read_bytes(),b"new");self.assertEqual(stat.S_IMODE(f.stat().st_mode),0o644)
                with self.assertRaises(RuntimeError):op.replace_drop(b"old",b"unexpected")
                op.replace_drop(b"new",b"old");self.assertEqual(f.read_bytes(),b"old")
    def test_shadow_then_only_same_service_restart_and_rollback_old_source(self):
        src=inspect.getsource(op.activate);restore=inspect.getsource(op.restore)
        self.assertLess(src.index("shadow_check("),src.index("touched=True"))
        self.assertLess(src.index("if STATE==SHADOW:"),src.index("touched=True"))
        self.assertLess(src.index("touched=True"),src.index("replace_drop(v.DROP_BODY,DROP)"))
        self.assertNotIn('["systemctl","restart"',src+restore)
        self.assertNotIn("op.replace_config",src+restore)
        self.assertNotIn("helper.apply",src+restore)
        self.assertNotIn("DELETE FROM",src+restore)
        self.assertIn("require_fresh=False",restore)
        self.assertLess(restore.index("reset-failed"),restore.index('["systemctl","start"'))
if __name__=="__main__":unittest.main()
