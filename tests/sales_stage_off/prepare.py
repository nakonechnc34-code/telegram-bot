"""Only public pinned Python base and psycopg2 wheel extraction for hosted CI."""
import importlib.util
import json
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
    actual=sp.check_output(["docker","image","inspect","-f","{{.Id}}",base]).decode().strip()
    if actual!=ident:raise ValueError("base HOLD")
    tag=public.base_tag("python")
    sp.run(["docker","tag",ident,tag],check=True)
    sp.run(["docker","save","-o",str(d/"base.tar"),tag],check=True)


if __name__=="__main__":main()
