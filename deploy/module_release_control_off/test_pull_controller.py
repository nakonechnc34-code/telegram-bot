import datetime as dt,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import pull_controller as p

class Adapter:
    def __init__(self,fail=()):self.calls=[];self.fail=fail
    def action(self,verb,old,new):
        self.calls.append(verb)
        if verb in self.fail:raise RuntimeError("fixture")
class Test(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.directory=Path(self.tmp.name)
        self.old="sha256:"+"a"*64;self.new="sha256:"+"b"*64
        self.base={"schema":"WOKKER_RELEASE_STATE_V1","generation":4,"digest":self.old,"source_commit":"c"*40}
        self.m={"schema":"WOKKER_MODULE_RELEASE_V2","module":"employee-entry-sales","source_commit":"d"*40,
           "expected_generation":4,"expected_previous":self.old,"image_digest":self.new,
           "recipe_sha256":"e"*64,"run_id":42,"created_utc":"2027-01-01T10:00:00Z"}
        self.clock=dt.datetime(2027,1,1,10,5,tzinfo=dt.timezone.utc)
        self.policy={"recipes":["e"*64],"gh_sha256":"f"*64,"workflow_blob":"9"*40}
        p.atomic(self.directory/"state.json",self.base)
    def raw(self,**changes):return json.dumps(dict(self.m,**changes)).encode()
    def parse(self,raw):return p.parse(raw,"employee-entry-sales",self.base,self.policy,self.clock)
    def test_strict(self):
        self.assertEqual(self.parse(self.raw()),self.m)
        for kwargs in ({"module":"core"},{"expected_generation":3},{"expected_previous":self.new},
                       {"image_digest":self.old},{"source_commit":"c"*40},{"source_commit":"x;rm"},
                       {"recipe_sha256":"z"*64},{"run_id":True},{"created_utc":"2026-12-30T00:00:00Z"},
                       {"url":"https://evil.invalid"},{"command":"shell"}):
            with self.subTest(kwargs=kwargs),self.assertRaises((p.Hold,ValueError)):self.parse(self.raw(**kwargs))
        with self.assertRaises(p.Hold):self.parse(self.raw()[:-1]+b',"module":"core"}')
    def transition(self,fail=()):
        a=Adapter(fail);raw=self.raw();result=p.transition(self.directory,raw,self.parse(raw),self.base,a)
        return a,result
    def test_success_and_independent_module(self):
        other=self.directory/"core.json";p.atomic(other,{"generation":9})
        a,result=self.transition()
        self.assertEqual(result,"ACTIVE");self.assertEqual(a.calls,["prepare","candidate-health","switch","active-health"])
        self.assertFalse((self.directory/"pending.json").exists())
        self.assertEqual(json.loads((self.directory/"state.json").read_text())["digest"],self.new)
        self.assertEqual(json.loads(other.read_text()),{"generation":9})
    def test_bad_preflight_no_switch(self):
        a,result=self.transition(("candidate-health",))
        self.assertNotIn("switch",a.calls);self.assertEqual(result,"ROLLBACK_VERIFIED_HOLD")
        self.assertTrue((self.directory/"pending.json").exists())
        self.assertEqual(json.loads((self.directory/"state.json").read_text()),self.base)
        with self.assertRaises(p.Hold):self.transition()
    def test_bad_post_switch_rollback(self):
        a,result=self.transition(("active-health",))
        self.assertEqual(result,"ROLLBACK_VERIFIED_HOLD");self.assertEqual(a.calls[-2:],["rollback","old-health"])
    def test_rollback_uncertain(self):
        a,result=self.transition(("switch","rollback"))
        self.assertEqual(result,"ROLLBACK_UNCERTAIN_HOLD");self.assertTrue((self.directory/"pending.json").exists())
    def test_attestation_exact_two_subjects(self):
        r={"head_sha":"d"*40,"event":"push","head_branch":"main","status":"completed","conclusion":"success","path":".github/workflows/module-release-publish-off.yml"}
        with patch.object(p,"executable"),patch.object(p,"query",side_effect=[b"9"*40,json.dumps(r).encode()]),patch.object(p,"run") as run:
            p.attest(Path("/tmp/release.json"),self.m,self.policy)
            self.assertEqual(run.call_count,2)
            for args in run.call_args_list:
                argv=args.args[0]
                self.assertIn("--deny-self-hosted-runners",argv);self.assertIn("refs/heads/main",argv)
                self.assertIn("d"*40,argv);self.assertIn(p.WORKFLOW,argv)
            self.assertEqual(run.call_args_list[1].args[0][-1],"oci://"+p.MODULES["employee-entry-sales"]+"@"+self.new)
        with patch.object(p,"executable"),patch.object(p,"query",side_effect=[b"8"*40]),patch.object(p,"run") as run:
            with self.assertRaises(p.Hold):p.attest(Path("/tmp/release.json"),self.m,self.policy)
            run.assert_not_called()
        r["conclusion"]="failure"
        with patch.object(p,"executable"),patch.object(p,"query",side_effect=[b"9"*40,json.dumps(r).encode()]),patch.object(p,"run") as run:
            with self.assertRaises(p.Hold):p.attest(Path("/tmp/release.json"),self.m,self.policy)
            run.assert_not_called()
if __name__=="__main__":unittest.main()
