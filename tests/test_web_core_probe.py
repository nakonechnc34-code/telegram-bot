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
