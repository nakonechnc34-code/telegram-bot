"""Generate an attested public release manifest from a tracked declaration."""
import datetime as dt,hashlib,json,os,re,subprocess,sys
from pathlib import Path
from pull_controller import MODULES,COMMIT,DIGEST,HEX,decode,exact,generation,matches,need
ROOT=Path(__file__).resolve().parents[2]
def verify(module):
    need(module in MODULES)
    declaration=ROOT/"release-control"/(module+".json")
    context=ROOT/"release-images"/module
    need(context.is_dir() and context.resolve()==context)
    d=decode(declaration.read_bytes())
    need(exact(d,"schema expected_generation expected_previous recipe_sha256") and
         d["schema"]=="WOKKER_MODULE_DECLARATION_V1" and generation(d["expected_generation"]) and
         matches(DIGEST,d["expected_previous"]) and matches(HEX,d["recipe_sha256"]))
    h=hashlib.sha256()
    for filename in ("Dockerfile","verify.sh"):
        f=context/filename
        need(f.is_file() and f.resolve()==f and 0<f.stat().st_size<=65536)
        h.update(filename.encode()+b"\x00"+hashlib.sha256(f.read_bytes()).digest())
    need(h.hexdigest()==d["recipe_sha256"])
    # git-controlled public build context only: no symlinks, generated archives,
    # credentials or other untracked files can enter the publish context.
    tracked=subprocess.check_output(["git","-C",str(ROOT),"ls-files","-z","--",str(context.relative_to(ROOT)),str(declaration.relative_to(ROOT))])
    files={ROOT/x.decode() for x in tracked.split(b"\x00") if x}
    actual={x for x in context.rglob("*") if not x.is_dir()}|{declaration}
    need(files==actual and all(x.is_file() and x.resolve()==x for x in actual))
    subprocess.run(["git","-C",str(ROOT),"diff","--exit-code","HEAD","--",str(context.relative_to(ROOT)),str(declaration.relative_to(ROOT))],check=True,stdout=subprocess.DEVNULL)
    return d
def manifest(module,d,source,digest,run_id,clock):
    need(module in MODULES and matches(COMMIT,source) and matches(DIGEST,digest) and type(run_id) is int and 0<run_id<2**63)
    return {"schema":"WOKKER_MODULE_RELEASE_V2","module":module,"source_commit":source,
            "expected_generation":d["expected_generation"],"expected_previous":d["expected_previous"],
            "recipe_sha256":d["recipe_sha256"],"image_digest":digest,"run_id":run_id,
            "created_utc":clock.strftime("%Y-%m-%dT%H:%M:%SZ")}
def main():
    need(len(sys.argv) in (3,4) and sys.argv[1] in ("verify","write"))
    module=sys.argv[2];d=verify(module)
    if sys.argv[1]=="verify":
        need(len(sys.argv)==3);return
    need(len(sys.argv)==4 and os.environ.get("GITHUB_REF")=="refs/heads/main" and
         os.environ.get("GITHUB_EVENT_NAME")=="push")
    output=ROOT/"release.json"
    with output.open("x",encoding="utf-8") as f:json.dump(manifest(module,d,os.environ["GITHUB_SHA"],sys.argv[3],int(os.environ["GITHUB_RUN_ID"]),dt.datetime.now(dt.timezone.utc)),f,sort_keys=True)
if __name__=="__main__":main()
