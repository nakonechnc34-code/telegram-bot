import tempfile,time,unittest,os
from pathlib import Path
import approved_release_off as a
from wokkerctl_off import enc,sha
class Release(unittest.TestCase):
    def setUp(self):
        self.q=dict(format="WOKKER_APPROVED_MODULE_RELEASE_V1",repo=a.REPO,module="sales",version=2,tag="wokker-sales-v2",commit="a"*40,image_digest="sha256:"+"b"*64,pr=123,ci={"99":["pg17","browser"]},source_bundle_sha256="c"*64,approval_reference="Sentinel_fixture",core_restart=False,provider_calls=False,business_writes=False)
        self.b=enc(self.q)
        self.ap=dict(format="WOKKER_RELEASE_OWNER_APPROVAL_V1",tag=self.q["tag"],manifest_sha256=sha(self.b),commit=self.q["commit"],image_digest=self.q["image_digest"],approval_reference=self.q["approval_reference"],expires_unix=int(time.time())+600,fixture_only=True)
    def fetch(self,url):
        if "/releases/tags/" in url:return enc(dict(tag_name=self.q["tag"],draft=False,prerelease=False,immutable=True,id=12,body=self.b.decode()))
        if "/git/ref/tags/" in url:return enc(dict(ref="refs/tags/"+self.q["tag"],object=dict(type="commit",sha=self.q["commit"])))
        if "/pulls/" in url:return enc(dict(number=123,head=dict(sha=self.q["commit"],repo=dict(full_name=a.REPO))))
        if url.endswith("/jobs"):return enc(dict(jobs=[dict(name=n,id=i,run_id=99,status="completed",conclusion="success") for i,n in enumerate(("pg17","browser"),1)]))
        return enc(dict(id=99,head_sha=self.q["commit"],event="pull_request",status="completed",conclusion="success"))
    def test_exact_recognition_fixture_switch_rollback_and_replay(self):
        r=a.recognize(self.q["tag"],self.ap,self.fetch);self.assertFalse(r["activation_allowed"])
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);os.chmod(root,0o700);self.assertEqual(a.stage(root,r)["state"],"STAGED_OFF")
            old="sha256:"+"d"*64;core="sha256:"+"e"*64;ex=a.FixtureExecutor({"sales":old,"core":core,"orders":old})
            self.assertEqual(a.execute_fixture(root,r,ex,False),"ROLLED_BACK_FIXTURE")
            self.assertEqual(ex.services,{"sales":old,"core":core,"orders":old})
            self.assertEqual(a.stage(root,r)["state"],"ROLLED_BACK_FIXTURE")
            with self.assertRaises(RuntimeError):a.execute_fixture(root,r,ex,True)
            self.assertTrue(all(k=="sales" for k,v in ex.events))
    def test_success_only_target_updated(self):
        r=a.recognize(self.q["tag"],self.ap,self.fetch)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);os.chmod(root,0o700);a.stage(root,r)
            old="sha256:"+"d"*64;ex=a.FixtureExecutor({"sales":old,"core":old,"orders":old})
            self.assertEqual(a.execute_fixture(root,r,ex,True),"APPLIED_FIXTURE")
            self.assertEqual(ex.services["sales"],self.q["image_digest"]);self.assertEqual(ex.services["core"],old);self.assertEqual(ex.services["orders"],old)
    def test_bad_approval_release_and_ci_denied(self):
        for mutation in (dict(manifest_sha256="1"*64),dict(image_digest="sha256:"+"1"*64),dict(expires_unix=0),dict(fixture_only=False)):
            with self.assertRaises(RuntimeError):a.recognize(self.q["tag"],dict(self.ap,**mutation),self.fetch)
        def fail(url):
            from wokkerctl_off import dec
            q=dec(self.fetch(url))
            if url.endswith("/jobs"):q["jobs"][1]["conclusion"]="failure"
            return enc(q)
        with self.assertRaises(RuntimeError):a.recognize(self.q["tag"],self.ap,fail)
        def mutable(url):
            from wokkerctl_off import dec
            q=dec(self.fetch(url))
            if "/releases/tags/" in url:q["immutable"]=False
            return enc(q)
        with self.assertRaises(RuntimeError):a.recognize(self.q["tag"],self.ap,mutable)
if __name__=="__main__":unittest.main()
