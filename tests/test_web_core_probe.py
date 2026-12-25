import unittest
from utils import web_core_probe as probe
class WebCoreGateTests(unittest.TestCase):
    def test_default_closed(self):
        for env in ({},{probe.ENABLE:"0",probe.RUN_ID:"00000000-0000-4000-8000-000000000001"},{probe.ENABLE:"1"},{probe.ENABLE:"1",probe.RUN_ID:"bad"}):
            self.assertIsNone(probe.run_id(env))
    def test_exact_generation(self):
        ident="00000000-0000-4000-8000-000000000001"
        self.assertEqual(probe.run_id({probe.ENABLE:"1",probe.RUN_ID:ident}),ident)
        self.assertIsNone(probe.run_id({probe.ENABLE:"1",probe.RUN_ID:ident+" "}))
    def test_flow_gate_is_independent(self):
        ident="00000000-0000-4000-8000-000000000001"
        self.assertIsNone(probe.flow_run_id({probe.ENABLE:"1",probe.RUN_ID:ident}))
        self.assertEqual(probe.flow_run_id({probe.FLOW_ENABLE:"1",probe.FLOW_RUN_ID:ident}),ident)
        self.assertIsNone(probe.flow_run_id({probe.FLOW_ENABLE:"1",probe.FLOW_RUN_ID:"invalid"}))

    def test_full_keeps_bundled_node(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            root=Path(directory)
            (root/"driver").mkdir()
            (root/"driver/node").write_bytes(b"synthetic")
            with patch.object(probe.importlib.util,"find_spec",return_value=SimpleNamespace(origin=str(root/"__init__.py"))):
                self.assertEqual(probe.node_path(),root/"driver/node")
                (root/"driver/node").unlink()
                with self.assertRaisesRegex(RuntimeError,"bundled_node_unavailable"):probe.node_path()

    def test_lean_never_resolves_path_or_accepts_unprotected_node(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            root=Path(directory)
            candidate=root/"node"
            with patch.object(probe.importlib.util,"find_spec",return_value=None),patch.object(probe,"FIXED_NODE",candidate):
                with self.assertRaisesRegex(RuntimeError,"fixed_node_unavailable"):probe.node_path()
                candidate.write_bytes(b"synthetic")
                candidate.chmod(0o777)
                with self.assertRaisesRegex(RuntimeError,"fixed_node_unavailable"):probe.node_path()
                candidate.unlink()
                actual=root/"other"; actual.write_bytes(b"synthetic")
                candidate.symlink_to(actual)
                with self.assertRaisesRegex(RuntimeError,"fixed_node_unavailable"):probe.node_path()
