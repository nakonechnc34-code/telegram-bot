import unittest
import subprocess,sys
from types import SimpleNamespace
from unittest.mock import patch
import management_primary_restart_guard as guard
import management_release_off as release
import management_sales_supervisor as supervisor
from pathlib import Path
from management_profile_review import *
class Tests(unittest.TestCase):
    def test_exact_caddy(self):
        p=Path(__file__).parent
        exact_caddy((p/"Caddyfile.old-exact").read_bytes(),(p/"Caddyfile.employee-management").read_bytes())
        with self.assertRaises(RuntimeError):exact_caddy((p/"Caddyfile.old-exact").read_bytes(),(p/"Caddyfile.employee-management").read_bytes()+b"\n")
    def test_mounts(self):
        old=["docker","run","--read-only","--network","none","-v","/old:/run/public_employee_guest_composed_runtime.py:ro","--entrypoint","python","image","/run/public_employee_guest_composed_runtime.py"]
        new=overlay_args(old);self.assertEqual(new.count("-v"),4)
        self.assertIn("/run/public_employee_management_runtime.py",new)
        self.assertIn("/old:/run/public_employee_guest_composed_runtime.py:ro",new)
        with self.assertRaises(RuntimeError):overlay_args(old+["--read-only"])
    def test_exact_runtime_args(self):
        old=["docker","run","--read-only","--network","none","-v","/old:/run/public_employee_guest_held_runtime.py:ro","--entrypoint","python","image","/run/public_employee_guest_held_runtime.py"]
        g=SimpleNamespace(args_guest=lambda *a:list(old))
        base=list(old);i=base.index("--entrypoint");base[i:i]=["-v",str(guard.STATE/guard.PRIMARY_RUNTIME)+":/run/"+guard.PRIMARY_RUNTIME+":ro"];base[-1]="/run/"+guard.PRIMARY_RUNTIME
        self.assertEqual(guard.primary_args(g,None,None,None,None,{"plan":{}},True),overlay_args(base))
    def test_core_drain_failclosed(self):
        for state in (b"ActiveState=active\nSubState=running\n",b"ActiveState=failed\nSubState=failed\n"):
            with patch.object(release,"cmd",return_value=SimpleNamespace(stdout=state)):
                with self.assertRaises(RuntimeError):release.core_held()
        with patch.object(release,"cmd",return_value=SimpleNamespace(stdout=b"ActiveState=inactive\nSubState=dead\n")):release.core_held()
    def test_exact_confirmation_before_stage(self):
        p={"x":"test"};row=[p]+[None]*16
        a=SimpleNamespace(approved_plan=release.sha(release.canon(p)),review_receipt="/review",approval_ref="test-ref")
        with patch.object(release,"collect",return_value=row),patch.object(release,"raw",return_value=release.canon({"plan":p,"plan_pin":a.approved_plan})),patch.object(release.sys.stdin,"isatty",return_value=True),patch.object(release.sys.stdout,"isatty",return_value=True),patch("builtins.input",return_value="2"),patch.object(release,"stage") as stage:
            with self.assertRaises(RuntimeError):release.activate(a)
            stage.assert_not_called()
    def test_missing_worker_during_rollout_not_recreated(self):
        from unittest.mock import Mock
        m=Mock();context=(None,None,None,Mock(),None,None,None,None,None,m,{},None)
        with patch.object(supervisor,"context",return_value=context),patch.object(supervisor,"raw",side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError):supervisor.worker_run()
        m.docker.assert_not_called()
    def test_root_exporter_without_third_party(self):
        code="""import sys
sys.path.insert(0,sys.argv[1])
import admin_management_metrics_export_off as e
import owner_management_status_donor as d
from datetime import datetime,timezone
stamp=datetime.now(timezone.utc).isoformat()
q=dict(format="WOKKER_MANAGEMENT_STATUS_V1",observed_at=stamp,units={k:dict(active="active",sub="running",result="success") for k in d.UNITS},releases={"sales-static-assets-v1":"APPLIED"},recent_marker_counts={k:None for k in d.MARKERS},management_write_api=False,provider_calls=False)
assert d.validate(q)==q
assert "aiohttp" not in sys.modules and "psycopg2" not in sys.modules
print("ROOT_STDLIB_EXPORTER_IMPORT_AND_STATUS_SCHEMA_OK")
"""
        r=subprocess.run([sys.executable,"-S","-c",code,str(Path(__file__).parent.resolve())],capture_output=True,text=True,check=True)
        self.assertIn("ROOT_STDLIB_EXPORTER_IMPORT_AND_STATUS_SCHEMA_OK",r.stdout)
    def test_exact_lock_path_only(self):
        self.assertIn(b"ReadWritePaths=/run /mnt/wokker-db-secure/wokker-management-off-v1/queue.lock\n",release.EXPORT_BODY)
        self.assertIn(b"ReadWritePaths=/run\n",release.OLD_EXPORT_BODY)
        self.assertNotIn(b"ReadWritePaths=/run /mnt/wokker-db-secure\n",release.EXPORT_BODY)
        from unittest.mock import Mock
        import stat
        p=Mock();p.resolve.return_value=p
        p.lstat.return_value=SimpleNamespace(st_mode=stat.S_IFREG|0o600,st_uid=0,st_gid=0,st_nlink=1)
        with patch.object(release,"QUEUE_LOCK",p):release.queue_lock()
        p.lstat.return_value.st_mode=stat.S_IFREG|0o660
        with patch.object(release,"QUEUE_LOCK",p):
            with self.assertRaises(RuntimeError):release.queue_lock()
    def test_recovery_rejects_bad_pin_before_touch(self):
        with patch.object(release,"remove_exact") as remove,patch.object(release,"core_held") as core:
            with self.assertRaises(RuntimeError):release.recover_projection(SimpleNamespace(failed_plan_pin="wrong"))
            remove.assert_not_called();core.assert_not_called()
if __name__=="__main__":unittest.main()
