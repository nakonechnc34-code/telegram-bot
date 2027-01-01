"""CI exact Git blob bytes verify all public source bundle manifests."""
from pathlib import Path
import subprocess
import wokkerctl_off as m
root=Path(__file__).resolve().parents[2]
for p in sorted(Path(__file__).with_name("manifests").glob("*.json")):
    q=m.parse_bundle(p.read_bytes())
    subprocess.run(["git","-C",str(root),"fetch","--no-tags","--depth=1","origin",q["commit"]],check=True)
    for path,pin in q["files"].items():
        b=subprocess.check_output(["git","-C",str(root),"cat-file","blob",q["commit"]+":"+path])
        assert m.sha(b)==pin,(p.name,path)
    print("WOKKER_MANIFEST_EXACT_GIT_BYTES",p.name,len(q["files"]),flush=True)
