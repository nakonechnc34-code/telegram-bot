from pathlib import Path
import tempfile
import unittest

from scripts import wokker_base_inputs as base


class BaseInputsTests(unittest.TestCase):
    def test_recipe_matches(self):
        base.check_recipe()
        self.assertRegex(base.fingerprint(), r"^[0-9a-f]{64}$")

    def test_digest_required(self):
        for value in ("", "registry.example/base:latest", "registry.example/base@sha256:abc"):
            with self.assertRaises(SystemExit):
                base.check_digest(value)
        base.check_digest("registry.example/base@sha256:" + "a" * 64)

    def test_code_changes_do_not_rekey_dependencies_but_inputs_do(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in base.INPUTS:
                dst = root / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes((base.ROOT / name).read_bytes())
            meta = root / "metadata"
            meta.mkdir()
            key = base.fingerprint(root)
            (meta / "inputs.sha256").write_text(key)
            image = "registry.example/base@sha256:" + "a" * 64
            base.verify(image, root, meta)
            (root / "app.py").write_text("# code-only candidate")
            self.assertEqual(key, base.fingerprint(root))
            base.verify(image, root, meta)
            (root / "requirements.txt").write_text("# changed dependency")
            self.assertNotEqual(key, base.fingerprint(root))
            with self.assertRaises(SystemExit):
                base.verify(image, root, meta)
