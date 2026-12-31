"""Materialize only exact tracked source into a new private build context."""
import os
from pathlib import Path
import re
import subprocess as sp
import sys

ROOT=Path(__file__).resolve().parents[2]
PIN="e919b11975d5d0a14e2d9f26c08bc4ac566765cb"
FILES=("utils/modular_iiko_kernel.py","utils/modular_iiko_collector.py","utils/iiko_sales.py",
       "utils/iiko_shared_admission.py","utils/iiko_shared_admission_core.py","utils/iiko_roster_sync_budget.py",
       "utils/iiko_supabase_ca.py","utils/dedicated_direct_pg.py","scripts/check_iiko_sales_access.py")
TEST=("tests/test_modular_iiko_kernel_pg17.py","tests/test_modular_iiko_collector_pg17.py")
HERE=Path(__file__).resolve().parent

def git(*args):
    return sp.check_output(["git","-C",ROOT,*args])

def put(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as file:
        file.write(data)

def main():
    if len(sys.argv)!=4 or sys.argv[1] not in ("--runtime","--synthetic"):
        raise SystemExit("OFF")
    mode,head,dest=sys.argv[1:]
    if not re.fullmatch(r"[a-f0-9]{40}",head) or git("rev-parse","HEAD").decode().strip()!=head:
        raise SystemExit("HOLD exact source")
    if git("status","--porcelain","--untracked-files=no"):
        raise SystemExit("HOLD modified source")
    if git("rev-parse",PIN).decode().strip()!=PIN:
        raise SystemExit("HOLD pinned collector")
    os.umask(0o077)
    dest=Path(dest)
    if not dest.is_absolute() or dest.resolve()!=dest:
        raise SystemExit("HOLD context")
    dest.mkdir(mode=0o700)
    for name in FILES+(TEST if mode=="--synthetic" else ()):
        put(dest/name,git("show",PIN+":"+name))
    prefix=str(HERE.relative_to(ROOT))
    for name in ("contract.py","qualifier.py","requirements.txt"):
        put(dest/name,git("show",head+":"+prefix+"/"+name))
    if mode=="--synthetic":
        put(dest/"tests/test_qualification.py",git("show",head+":"+prefix+"/test_qualification.py"))
        put(dest/"gate.sql",git("show",PIN+":docs/sql/iiko-shared-admission-review-only.sql"))
    print("SOURCE_INPUTS_OK")

if __name__=="__main__":
    main()
