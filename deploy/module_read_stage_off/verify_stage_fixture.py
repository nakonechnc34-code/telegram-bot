"""Source transport and route inventory. The three prior native HTTPS+PG fixture suites are not rerun here."""
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("stage", HERE / "stage.py")
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


class StageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = stage.read_regular(BUNDLE, stage.MAX_BYTES)
        cls.sha = hashlib.sha256(cls.raw).hexdigest()
        cls.schema = stage.lock()
        cls.files = {}
        pos = len(stage.MAGIC)
        for row in cls.schema["sources"]:
            end = pos + row["bytes"]
            cls.files[row["path"]] = cls.raw[pos:end]
            pos = end

    def test_exact_input(self):
        r = stage.verify(self.raw, self.sha)
        self.assertEqual((r["source_files"], r["bytes"]), (len(self.schema["sources"]), len(self.raw)))
        self.assertFalse(any(r[k] for k in ("runtime_images","containers_created","containers_started",
                                            "database_accessed","auth_changed","ingress_enabled")))
        self.assertEqual(r["status"], "MODULE_READ_SOURCE_VERIFIED_OFF")

    def test_tamper_with_or_without_rewritten_outer_hash(self):
        for bad in (self.raw[:-1], self.raw + b"x", self.raw[:-8] + bytes(8), b"x" + self.raw[1:]):
            for h in (self.sha, stage.digest(bad)):
                with self.subTest(length=len(bad),h=h[:7]):
                    with self.assertRaises(ValueError):
                        stage.verify(bad,h)
        with self.assertRaises(ValueError):
            stage.verify(self.raw,"0" * 64)

    def test_nine_real_route_records_match_pinned_sources(self):
        strings = lambda path: {n.value for n in ast.walk(ast.parse(self.files[path]))
                               if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        sources = self.files
        def registrations(path):
            tree = ast.parse(sources[path])
            return {ast.unparse(c.args[0]):c.func.attr for c in ast.walk(tree) if
                    isinstance(c,ast.Call) and isinstance(c.func,ast.Attribute)
                    and c.func.attr in {"add_get","add_post"} and c.args}
        bounds = self.schema["routes"]
        control = registrations("routes/portal_control.py")
        self.assertEqual(control["API + '/{operation:registry|report}'"], "add_post")
        self.assertIn("/api/portal/control",strings("routes/portal_control.py"))
        self.assertEqual(bounds["control"],["POST /api/portal/control/registry","POST /api/portal/control/report"])
        for method_path in bounds["control"]:
            self.assertIn(method_path.split(" ",1)[1],strings("tests/module_control_read_off/check_reader.py"))
        td = registrations("routes/portal_timesheet.py")
        self.assertEqual(td["API + '/{operation:restaurants|matrix|export|edit|approval|transition}'"], "add_post")
        self.assertEqual(bounds["tabell"],["POST /api/portal/timesheet/restaurants","GET /api/timesheet/workspace"])
        for method_path in bounds["tabell"]:
            self.assertIn(method_path.split(" ",1)[1],strings("tests/module_tabell_read_off/check_tabell.py"))
        orig = ast.parse(sources["routes/timesheet.py"])
        self.assertTrue(any(isinstance(n,ast.Tuple) and
                           [x.value for x in n.elts if isinstance(x,ast.Constant)]==["GET","/api/timesheet/workspace"]
                           for n in ast.walk(orig)))
        self.assertTrue(any('app.router.add_get("/api/timesheet/workspace",handle_workspace_settings,allow_head=False)' in item
                            for item in strings("tests/module_tabell_read_off/run.py")))
        orders = registrations("routes/portal_orders.py")
        self.assertEqual(orders["'/api/portal/orders/{action}'"], "add_post")
        patch, = [v for v in strings("tests/module_orders_read_off/run.py") if
                  'request.path.startswith("/api/portal/orders/")' in v]
        parsed = ast.parse(textwrap.dedent(patch))
        actual, = [n for n in ast.walk(parsed) if isinstance(n,ast.SetComp)]
        actions = [e.value for e in actual.generators[0].iter.elts]
        self.assertEqual(bounds["orders"], ["POST /api/portal/orders/" + a for a in actions])
        self.assertEqual(len(set(sum(bounds.values(),[]))),9)
        for prohibited in ("supplier","submit","share","mark_sent","save_supplier_routes"):
            self.assertNotIn(prohibited,actions)

    def test_stage_is_exclusive_and_offline(self):
        with tempfile.TemporaryDirectory() as d:
            parent = Path(d)
            dest = parent / "build-module-read"
            cmd = [sys.executable,"-I",str(HERE/"stage.py"),"park",str(BUNDLE),self.sha,str(dest)]
            # Prefixing PYTHONPATH with a nonexistent dir should be irrelevant under isolated mode.
            env = {"PATH":"","PYTHONPATH":"/not-on-stage","HOME":d,"LANG":"C.UTF-8"}
            bad_cmd=cmd.copy();bad_cmd[-2]="f"*64
            self.assertNotEqual(subprocess.run(bad_cmd,env=env,capture_output=True).returncode,0)
            self.assertFalse(dest.exists())
            parent.chmod(0o750)
            self.assertNotEqual(subprocess.run(cmd,env=env,capture_output=True).returncode,0)
            self.assertFalse(dest.exists())
            parent.chmod(0o700)
            r=subprocess.run(cmd,env=env,check=True,capture_output=True)
            result=json.loads(r.stdout)
            self.assertEqual(result["status"],"MODULE_READ_SOURCE_STAGED_OFF")
            self.assertEqual(result,json.loads((dest/"receipt.json").read_text()))
            self.assertEqual({p.name for p in dest.iterdir()},{"receipt.json","module-read-source.bundle"})
            self.assertEqual((dest/"module-read-source.bundle").read_bytes(),self.raw)
            for x in dest.iterdir():
                self.assertEqual(stat.S_IMODE(x.stat().st_mode),0o400)
            self.assertNotEqual(subprocess.run(cmd,env=env,capture_output=True).returncode,0)
            self.assertEqual((dest/"module-read-source.bundle").read_bytes(),self.raw)

    def test_symlink_fifo_and_basename_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d)
            (d/"fake").symlink_to(BUNDLE)
            os.mkfifo(d/"fifo")
            for name in ("fake","fifo"):
                with self.assertRaises((ValueError,OSError)):
                    stage.read_regular(d/name,stage.MAX_BYTES)
            for dest in (d/"some-live-service",Path("build-module-read")):
                with self.assertRaises(ValueError):
                    stage.park(dest,self.raw,{})
            real=d/"private";real.mkdir(mode=0o700)
            (d/"symlink").symlink_to(real,target_is_directory=True)
            with self.assertRaises(ValueError):
                stage.park(d/"symlink"/"build-module-read",self.raw,{})

    def test_no_execution_or_remote_io_in_parker(self):
        tree=ast.parse((HERE/"stage.py").read_text())
        imported={a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n,ast.Import) for a in n.names}
        imported |= {n.module for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)}
        self.assertTrue(imported <= {"__future__","hashlib","json","os","pathlib","re","stat","sys"})
        blocks={"popen","system","spawn","fork","exec","eval","__import__","connect"}
        self.assertFalse(any((isinstance(n,ast.Name) and n.id in blocks) or
                             isinstance(n,ast.Attribute) and any(n.attr.startswith(x) for x in blocks)
                             for n in ast.walk(tree)))


if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("verify_stage_fixture.py BUNDLE")
    BUNDLE=Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
