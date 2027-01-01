"""Only public pinned Python base and psycopg2 wheel extraction for hosted CI."""
import importlib.util
import json
import hashlib
import tarfile
from pathlib import Path
import os
import subprocess as sp
import sys
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("locked_public_inputs",ROOT/"tests/central_entry_source26/entry.py")
public=importlib.util.module_from_spec(spec);spec.loader.exec_module(public)


def main():
    if os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted" or len(sys.argv)!=2:
        raise SystemExit("OFF")
    d=Path(sys.argv[1]);d.mkdir(mode=0o700)
    row,=[r for r in json.loads((public.HERE/"wheels.json").read_text()) if r["name"]=="psycopg2-binary"]
    public.wheel(row,d,True)
    base,ident=public.BASES["python"]
    sp.run(["docker","pull","--platform=linux/amd64",base],check=True)
    # The hosted modern containerd image store can identify the multi-platform
    # index instead of its selected config. Verify the actual saved config bytes
    # before the old Debian Engine independently attests its loaded config ID.
    tag=public.base_tag("python")
    sp.run(["docker","tag",base,tag],check=True)
    dst=d/"base.tar"
    sp.run(["docker","image","save","--platform=linux/amd64","-o",str(dst),tag],check=True)
    with tarfile.open(dst,"r:") as ar:
        entry,=json.load(ar.extractfile("manifest.json"))
        raw=ar.extractfile(entry["Config"]).read(1024*1024)
        if "sha256:"+hashlib.sha256(raw).hexdigest()!=ident or tag not in entry["RepoTags"]:
            raise ValueError("base config HOLD")


if __name__=="__main__":main()
