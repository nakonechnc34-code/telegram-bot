import tempfile,unittest,os,json
from pathlib import Path
import release_host_review_off as r
class Review(unittest.TestCase):
    def test_exact_host_bundle_and_tamper(self):
        repo=Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);os.chmod(base,0o700);p=base/("bundle-"+r.KEY);p.mkdir(mode=0o700);(p/"source").mkdir(mode=0o700)
            manifest=(Path(__file__).with_name("manifests")/"release-manager-1186.json").read_bytes()
            def put(path,b):
                path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b);os.chmod(path,0o600)
            put(p/"manifest.json",manifest)
            ci=r.enc(dict(commit=r.COMMIT,pr=1186,jobs=[dict(run_id=k,name=v,conclusion="success") for k,v in r.CI.items()]))
            put(p/"ci.json",ci);put(p/"staged.json",r.enc(dict(manifest_sha256=r.KEY,ci_sha256=r.sha(ci),files=len(r.FILES),execution_allowed=False,activation_allowed=False)))
            for path,pin in r.FILES.items():put(p/"source"/path,(repo/path).read_bytes())
            self.assertFalse(r.review(base)["activation_allowed"])
            path=next(iter(r.FILES));(p/"source"/path).write_text("tamper")
            with self.assertRaises(RuntimeError):r.review(base)
if __name__=="__main__":unittest.main()
