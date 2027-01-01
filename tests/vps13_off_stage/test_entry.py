"""Only synthetic local unit tests. No Docker/VPS/provider/network."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

P = Path(__file__).resolve().parents[2] / "deploy/vps13_off_stage/entry.py"
spec = importlib.util.spec_from_file_location("night_stage", P)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
DATA = b"synthetic OFF source\n"
SHA = "a" * 40


def manifest():
    return {"version": "wokker-night-source-stage-v1", "target": str(mod.TARGET),
            "components": [{"name": n, "state": "SOURCE_ONLY_OFF",
                            "sources": [{"pr": 1000, "commit": SHA, "files": [
                                {"path": "docs/source.txt", "bytes": len(DATA), "sha256": mod.digest(DATA)}
                            ]}]} for n in sorted(mod.COMPONENTS)]}


def inventory():
    return {"identity": {"debian": 13, "engine": "26.1.5", "pg": "17.12", "protected_mount": "LUKS2_ext4"},
            "docker": {"containers": [], "images": ["old:tag|sha256:" + "d"*64],
                       "volumes": ["preserved"], "networks": ["existing"]},
            "known_images_presence_only": {"old": None},
            "resource": {"cpu": 4, "root_free": 49*mod.GIB}}


class TestStage(unittest.TestCase):
    def validate(self, m):
        return mod.validate_manifest(mod.canonical(m))

    def test_exact_manifest(self):
        self.assertEqual(self.validate(manifest()), manifest())

    def test_manifest_rejections(self):
        variants = []
        m = manifest(); m["components"].pop(); variants.append(m)
        m = manifest(); m["target"] = "/tmp"; variants.append(m)
        m = manifest(); m["components"][0]["sources"][0]["commit"] = "main"; variants.append(m)
        m = manifest(); m["components"][0]["sources"][0]["files"][0]["path"] = "../outside"; variants.append(m)
        m = manifest(); m["components"][0]["sources"][0]["files"][0]["path"] = "a/.env/password"; variants.append(m)
        m = manifest(); m["components"][0]["sources"][0]["files"][0]["bytes"] = mod.MAX_FILE+1; variants.append(m)
        m = manifest(); m["components"][0]["sources"][0]["files"][0]["sha256"] = "unknown"; variants.append(m)
        m = manifest(); m["components"][0]["sources"][0]["files"] *= 2; variants.append(m)
        m = manifest(); m["components"][0]["command"] = "docker run"; variants.append(m)
        m = manifest(); m["components"][0]["state"] = "LIVE"; variants.append(m)
        for v in variants:
            with self.subTest(v=v), self.assertRaises(RuntimeError):
                self.validate(v)
        with self.assertRaises(RuntimeError):
            mod.validate_manifest(b'{"version":"a","version":"b"}')

    def test_resource_floor(self):
        yes = (4, 8*mod.GIB, 7*mod.GIB, 0, 49*mod.GIB, 18*mod.GIB)
        mod.resource_gate(*yes)
        for i, bad in enumerate((2, 6*mod.GIB, 2*mod.GIB, 1, 23*mod.GIB, 4*mod.GIB)):
            vals = list(yes); vals[i] = bad
            with self.subTest(i=i), self.assertRaises(RuntimeError):
                mod.resource_gate(*vals)

    def test_plan_binds_immutable_inputs_and_docker(self):
        a = inventory(); raw = mod.canonical(manifest())
        p = mod.plan_for(raw, b"operator", a)
        b = copy.deepcopy(a); b["resource"]["root_free"] -= 1
        self.assertEqual(p, mod.plan_for(raw, b"operator", b))
        b["docker"]["images"].append("different")
        self.assertNotEqual(p, mod.plan_for(raw, b"operator", b))
        self.assertNotEqual(p, mod.plan_for(raw, b"different", a))
        self.assertNotEqual(p, mod.plan_for(raw+b" ", b"operator", a))

    def test_stage_success_exact_copy_no_overwrite(self):
        raw = mod.canonical(manifest()); m = mod.validate_manifest(raw); before = inventory()
        seen = []
        def get(c, f):
            seen.append((c, f["path"])); return DATA
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "new"
            rec = mod.stage_sources(target, m, raw, b"operator", before, "a"*64, get=get, check=inventory)
            self.assertEqual(len(rec["copied"]), len(mod.COMPONENTS))
            self.assertEqual(len(seen), len(mod.COMPONENTS))
            self.assertTrue(rec["docker_unchanged"])
            self.assertFalse(rec["actual_container_started"])
            self.assertFalse(rec["actual_db_connected"])
            self.assertFalse(rec["business_provider_calls"])
            self.assertEqual(rec["activation"], "HOLD")
            self.assertEqual((target / "manifest.json").read_bytes(), raw)
            self.assertEqual((target / "portal" / SHA / "docs/source.txt").read_bytes(), DATA)
            old = (target / "receipt.json").read_bytes()
            with self.assertRaises(FileExistsError):
                mod.stage_sources(target, m, raw, b"operator", before, "a"*64, get=get, check=inventory)
            self.assertEqual((target / "receipt.json").read_bytes(), old)

    def test_hash_failure_and_inventory_drift_hold(self):
        raw = mod.canonical(manifest()); m = mod.validate_manifest(raw); before = inventory()
        for get, check in (
            (lambda c,f: b"bad", inventory),
            (lambda c,f: DATA, lambda: {**inventory(), "docker": {**inventory()["docker"], "containers": ["unexpected"]}}),
        ):
            with tempfile.TemporaryDirectory() as d:
                target = Path(d) / "new"
                with self.assertRaises(RuntimeError):
                    mod.stage_sources(target, m, raw, b"operator", before, "a"*64, get=get, check=check)
                self.assertTrue((target / "HOLD").is_file())
                self.assertFalse((target / "receipt.json").exists())

    def test_listener_inventory(self):
        raw = "LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\nLISTEN 0 10 127.0.0.1:5432 0.0.0.0:*"
        self.assertEqual(mod.listener_inventory(raw), ["0.0.0.0:22", "127.0.0.1:5432"])
        for endpoint in ("0.0.0.0:5432", "[::]:5432", "127.0.0.1:55432", "0.0.0.0:2375", "[::]:2376", "0.0.0.0:443", "[::]:8080"):
            with self.subTest(endpoint=endpoint), self.assertRaises(RuntimeError):
                mod.listener_inventory("LISTEN 0 128 " + endpoint + " 0.0.0.0:*")

    def test_docker_readonly_command_shape(self):
        with patch.object(mod, "run", return_value="OK") as fake:
            self.assertEqual(mod.docker("image", "ls", "--no-trunc"), "OK")
            fake.assert_called_once_with(mod.DOCKER, "--config", mod.DOCKER_CONFIG,
                "--host=unix:///var/run/docker.sock", "image", "ls", "--no-trunc")


if __name__ == "__main__":
    unittest.main()
