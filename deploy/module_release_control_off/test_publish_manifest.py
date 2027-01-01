import datetime as dt,json,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import publish_manifest as m
import pull_controller as p
class Test(unittest.TestCase):
    def test_roundtrip(self):
        d={"expected_generation":2,"expected_previous":"sha256:"+"a"*64,"recipe_sha256":"b"*64}
        now=dt.datetime(2027,1,1,1,tzinfo=dt.timezone.utc)
        record=m.manifest("core",d,"c"*40,"sha256:"+"d"*64,42,now)
        baseline={"generation":2,"digest":d["expected_previous"],"source_commit":"e"*40}
        self.assertEqual(p.parse(json.dumps(record).encode(),"core",baseline,{"recipes":["b"*64]},now),record)
        with self.assertRaises(p.Hold):m.manifest("other",d,"c"*40,"sha256:"+"d"*64,42,now)
    def test_no_production_recipes_present(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(m,'ROOT',Path(tmp)):
            for module in p.MODULES:
                with self.assertRaises(p.Hold):m.verify(module)
