import json
from hashlib import sha256
import unittest
from release_contract import plan_candidate,fixture_switch,RECIPES

def hx(n):return format(n,"064x")
def dg(n):return "sha256:"+hx(n)
def raw(data):return json.dumps(data,sort_keys=True,separators=(",",":")).encode()
def candidate(module="portal"):
    recipe,source=RECIPES[module]
    return dict(schema="WOKKER_MODULE_RELEASE_V1",module=module,source_commit=source,recipe_commit=recipe,
      image_digest=dg(1),image_config_digest=dg(2),builder_run_id=99,
      provenance_sha256=hx(3),sbom_sha256=hx(4),classification="BUILD_ONLY_OFF")
def plan(data,expected="portal",pin=None):
    value=raw(data);recipe,source=RECIPES[expected]
    return plan_candidate(value,pin or sha256(value).hexdigest(),expected_module=expected,
                          expected_source=source,expected_recipe=recipe)

class ReleaseContract(unittest.TestCase):
    def test_exact_module_stays_off(self):
        for module in RECIPES:
            r=plan(candidate(module),module);self.assertEqual(r.status,"RUNTIME_AUTHORITY_HOLD")
            self.assertTrue(r.exact_image.endswith("@"+dg(1)));self.assertFalse(r.activation_allowed)
    def test_tampering_and_cross_module(self):
        for key,value in (("module","sales"),("source_commit","a"*40),("recipe_commit","b"*40),
                          ("image_digest","latest"),("provenance_sha256",""),("builder_run_id",True),
                          ("classification","DEPLOY"),("shell","run arbitrary")):
            d=candidate();d[key]=value;self.assertEqual(plan(d).status,"CONTRACT_HOLD")
        self.assertEqual(plan(candidate(),pin=hx(123)).status,"CONTRACT_HOLD")
    def test_module_cas_and_rollback(self):
        active={"portal":dg(1),"sales":dg(2)}
        new,status=fixture_switch(active,module="sale"+"s",expected_previous=dg(2),candidate=dg(3),health_ok=True)
        self.assertEqual(new,{"portal":dg(1),"sales":dg(3)});self.assertEqual(status,"FIXTURE_SWITCHED")
        old,status=fixture_switch(new,module="sales",expected_previous=dg(3),candidate=dg(2),health_ok=True)
        self.assertEqual(old,active)
        bad,status=fixture_switch(active,module="portal",expected_previous=dg(1),candidate=dg(3),health_ok=False)
        self.assertEqual(bad,active);self.assertEqual(status,"HEALTH_HOLD");self.assertEqual(active["portal"],dg(1))
        with self.assertRaises(ValueError):fixture_switch(active,module="portal",expected_previous=dg(9),candidate=dg(3),health_ok=True)
if __name__=="__main__":unittest.main()
