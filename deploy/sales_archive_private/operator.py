"""Root-local explicit archive-group preflight/export, no publication."""
import os
from pathlib import Path
import stat
import subprocess as sp
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tests.central_history_armed import contract as prior
from deploy.sales_archive_private import source


def write_output(path,value):
    p=Path(path);d=p.parent
    source.need(p.is_absolute() and p.resolve()==p and d.parent==Path("/dev/shm")
                and d.stat().st_uid==0 and stat.S_IMODE(d.stat().st_mode)==0o700
                and sp.check_output(["/usr/bin/findmnt","-n","-o","FSTYPE","--target",str(d)]).strip()==b"tmpfs"
                and len(Path("/proc/swaps").read_text().splitlines())==1)
    raw=source.canonical(value)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
    return source.digest(raw)


def main():
    if len(sys.argv)==1:print("ARCHIVE_GROUP_OPERATOR_OFF");return 0
    source.need(os.getuid()==os.geteuid()==0)
    if len(sys.argv)==4 and sys.argv[1]=="--preflight":
        arm=prior.arm_manifest(sys.argv[2],sys.argv[3])
        result=source.local_execute(arm,source.preflight_query(source.identity(arm))).strip()
        source.need(result==b"ARCHIVE_SOURCE_SCHEMA_OK")
        print("ARCHIVE_SOURCE_SCHEMA_OK_CATALOG_ONLY")
        return 0
    source.need(len(sys.argv)==7 and sys.argv[1]=="--export-reviewed")
    state,rev,manifest,pin,output=sys.argv[2:]
    arm=prior.arm_manifest(manifest,pin)
    # Exact prior protected #963 source-build and #969 parser overlay; no
    # actual workbook sent to a different host or processed on the host.
    from tests.central_history_armed import entry
    with tempfile.TemporaryDirectory(prefix="wokker-archive-group-config-") as cfg:
        entry.physical.prepared_environment(cfg,rev)
        os.environ.clear();os.environ.update(entry.public.ENV)
        with tempfile.TemporaryDirectory(prefix="wokker-archive-group-work-") as work:
            prior_path=Path(state);source.need(prior_path.is_absolute() and prior_path.resolve()==prior_path)
            tag,image,app=entry.overlay(prior_path,cfg,rev,Path(work))
            try:
                legacy,_adapter=entry.load_legacy(app,image,cfg)
                data=source.operator_export(arm,legacy)
                pin=write_output(output,data)
                print("ARCHIVE_GROUP_PROJECTION_PREPARED_HOLD_PUBLICATION",pin,flush=True)
            finally:
                entry.public.check_label(cfg,tag,image)
                entry.public.docker(cfg,"image","rm",tag)
    return 0


if __name__=="__main__":
    try:raise SystemExit(main())
    except (Exception,KeyboardInterrupt):print("ARCHIVE_GROUP_HOLD");raise SystemExit(78) from None
