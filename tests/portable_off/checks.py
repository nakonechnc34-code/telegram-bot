"""Fast negative tests alongside the Docker rehearsal."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import offline
from compose_profile import compose


class Checks(unittest.TestCase):
    def test_profile(self):
        config = compose()
        self.assertEqual(set(config["volumes"]), {"pg", "ipc"})
        services = config["services"]
        self.assertEqual(set(services), {"init", *offline.ROLES})
        for service in services.values():
            self.assertEqual(service["network_mode"], "none")
            self.assertEqual(service["pull_policy"], "never")
            self.assertEqual(service["restart"], "no")
            self.assertFalse({"build", "ports", "networks", "dns", "env_file", "privileged"} & service.keys())
            for mount in service["volumes"]:
                self.assertIn(mount.split(":")[0].split("/")[0], {"pg", "ipc", "${SECRETS}"})
            self.assertIn("${SECRETS}/empty:/etc/resolv.conf:ro", service["volumes"])
        self.assertIn("listen_addresses=", services["db"]["command"])
        self.assertTrue(services["db"]["tmpfs"][0].startswith("/var/lib/postgresql/data:"))
        self.assertIn("ipc:/reader:ro", services["portal"]["volumes"])
        self.assertLessEqual(sum(services[s]["cpus"] for s in offline.ROLES), 4)

    def test_before_docker_load(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(offline, "HERE", Path(tmp)):
            root = Path(tmp)
            (root / "compose.json").write_text("{}")
            (root / "images.tar").write_bytes(b"bad")
            manifest = dict(commit="a"*40, platform=offline.PLATFORM, compose=offline.checksum(root/"compose.json"),
                            sha256="0"*64)
            (root / "manifest.json").write_text(json.dumps(manifest))
            lab = offline.Lab(root)
            lab.engine = Mock()
            for expected, error in (("b"*40, "wrong release"), ("a"*40, "damaged images")):
                with self.assertRaisesRegex(RuntimeError, error):
                    lab.load(root, expected)
            lab.engine.assert_not_called()

    def test_failed_upgrade_restores_only_sales(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab = offline.Lab(Path(tmp))
            lab.state = {"images": {"sales": "known-good"}}
            lab.inspect = Mock(return_value={"sales": "old"})
            lab.verify_image = Mock()
            lab.compose = Mock()
            lab.probe = Mock()
            lab.up = Mock(side_effect=[RuntimeError("unhealthy"), None])
            with self.assertRaisesRegex(RuntimeError, "unhealthy"):
                lab.cycle("candidate")
            self.assertEqual(lab.state["images"]["sales"], "known-good")
            self.assertEqual([call.args for call in lab.up.call_args_list], [("sales",), ("sales",)])
            lab.probe.assert_called_with("read")


if __name__ == "__main__":
    unittest.main()
