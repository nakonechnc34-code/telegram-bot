"""Closed synthetic SOURCE_BUILD_ONLY overlay on exact Debian13 Docker26.

Reuses prior #963 verified local portal layer and exact #964/#965 fixtures.
No network pulls, real credentials, DB paths, archive files or live commands.
"""
from pathlib import Path
import hashlib
import importlib.util
import io
import json
import os
import re
import runpy
import shutil
import socket
import stat
import secrets
import sys
import tarfile
import tempfile

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
BASE="f4696942071ce9f24d0c84f086fe066fb341f8c9"
AUTH="b1fff8240fe9a9fed96bae13be64dde287be0ff6"
ARCHIVE="408b20749588421b05079c34875a5da818aff93f"
spec=importlib.util.spec_from_file_location("public_inputs",REPO/"tests/central_entry_source26/entry.py")
public=importlib.util.module_from_spec(spec);spec.loader.exec_module(public)
need=public.need


def extract(ref,paths,dest):
    archive=public.git("archive","--format=tar",ref,*paths)
    with tarfile.open(fileobj=io.BytesIO(archive),mode="r:") as ar:
        for member in ar:
            path=Path(member.name)
            need(not path.is_absolute() and ".." not in path.parts
                 and (member.isfile() or member.isdir()),"tracked source type")
            target=dest/path
            if member.isdir():
                target.mkdir(exist_ok=True,parents=True)
            else:
                target.parent.mkdir(exist_ok=True,parents=True)
                with ar.extractfile(member) as f,target.open("xb") as out:
                    shutil.copyfileobj(f,out)


def verified_prior(state,cfg):
    public.private(state)
    receipt=state/"receipt.json"
    info=receipt.lstat()
    need(stat.S_ISREG(info.st_mode) and not receipt.is_symlink() and info.st_uid==0
         and info.st_mode&0o077==0 and info.st_size<8192,"private prior receipt")
    d=json.loads(receipt.read_text())
    rows=d.pop("images")
    need(set(rows)==set(public.ROLES) and d=={"kind":"SOURCE_BUILD_ONLY","build":BASE,"auth":public.AUTH,
         "transport":public.PORTABLE,"wheel_lock":public.sha(public.HERE/"wheels.json"),
         "compose":public.sha(public.HERE/"compose.json")},"prior #963 source receipt")
    result=public.receipt_image(cfg,"portal",rows["portal"],BASE)
    public.check_bases(cfg)
    return result


def prepared_environment(cfg,revision):
    public.verify_source(revision)
    public.exact_engine(cfg)
    for path in (Path(__file__),HERE/"local_adapter.py",REPO/"tests/central_history_off/run.py"):
        need(not path.is_symlink() and path.read_bytes()==public.read(revision,path.relative_to(REPO).as_posix()),"changed local fixture source")
    for rev in (AUTH,ARCHIVE):
        need(public.git("cat-file","-t",rev).strip()==b"commit","missing exact prior public source")
    need({n for _,n in socket.if_nameindex()}=={"lo"}
         and os.readlink("/proc/self/ns/net")!=os.readlink("/proc/1/ns/net"),"private network namespace")
    need(public.docker(cfg,"info","--format","{{.CgroupVersion}}").strip()==b"2","cgroup2 required")
    # No host reconfiguration or pressure on its protected PG. No actual data
    # runs; the minimum headroom applies even to synthetic fixture containers.
    available=next(int(x.split()[1]) for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable:"))
    need(available>=4*1024**2 and shutil.disk_usage("/tmp").free>2*1024**3,"resource headroom")
    # Synthetic data only. Do not modify host swap configuration; the real-data\n    # pilot continues to require its distinct approved storage/memory preflight.


def overlay(state,cfg,revision,work):
    prior=verified_prior(state,cfg)
    ctx=work/"overlay";ctx.mkdir();app=ctx/"app";app.mkdir()
    extract(AUTH,["deploy/central_entry_off/archive.py","tests/central_history_off/exercise.py",
                  "deploy/sales_history_pilot_off/attest.sql"],app)
    extract(ARCHIVE,["deploy/sales_history_pilot_off/legacy_review",
                     "deploy/sales_history_pilot_off/offline_operator"],app)
    for obj in (app,*app.rglob("*")):
        obj.chmod(0o755 if obj.is_dir() else 0o644)
    (ctx/"Dockerfile").write_text("FROM "+prior["tag"]+"\nUSER root\n"
      "RUN install -d -o 10002 -g 11002 -m 2750 /reader\nENV PYTHONPATH=/lab\nCOPY app/ /lab/\n"
      "USER 10003:11002\nENTRYPOINT [\"python\",\"/lab/tests/central_history_off/exercise.py\"]\n")
    tag="wokker-archive-overlay:"+secrets.token_hex(12)
    public.docker(cfg,"build","--pull=false","--network=none","--platform=linux/amd64",
                  "--memory=1536m","--cpu-period=100000","--cpu-quota=150000",
                  "--label","wokker.archive.synthetic="+revision,"--label","wokker.archive.prior="+prior["id"],
                  "-q","-t",tag,ctx)
    row,=json.loads(public.docker(cfg,"image","inspect",tag))
    image=row["Id"]
    need(re.fullmatch(r"sha256:[a-f0-9]{64}",image) and row["Config"]["Labels"]["wokker.archive.synthetic"]==revision
         and row["Config"]["Labels"]["wokker.archive.prior"]==prior["id"] and row["Os"]=="linux"
         and row["Architecture"]=="amd64","overlay identity")
    need(verified_prior(state,cfg)==prior,"prior changed after overlay")
    print("ARCHIVE_LOCAL_OVERLAY_OK source-only; does not claim CI image equivalence",flush=True)
    return tag,image,app


def adapted_materialization(app,image,pg,cfg):
    # Derive a separate synthetic test-only copy of exact #965. The actual
    # #958 operator, SQL classifier and parser_child are never altered.
    sys.path.insert(0,str(HERE))
    import local_adapter
    local_adapter.bind(image,pg,cfg)
    legacy=app/"deploy/sales_history_pilot_off/legacy_review"
    src=legacy/"archive_materialize_fixture.py"
    raw=src.read_bytes()
    need(raw==public.read(ARCHIVE,"deploy/sales_history_pilot_off/legacy_review/archive_materialize_fixture.py"),"exact #965 source")
    text=raw.decode()
    original_import="from synthetic_test import fixture, book, NAME"
    alternate_import=("from synthetic_test import fixture, NAME\nimport local_adapter, local_runner\n"
      "from local_adapter import book\nlocal_runner.parse_isolated=local_adapter.parse\n"
      "fixture.PG=local_adapter.pg_image()\nfixture.DOCKER=local_adapter.docker_argv()")
    exact_guard="return os.getenv('WOKKER_ARCHIVE_EXPORT_FIXTURE')=='1' and os.getenv('GITHUB_ACTIONS')=='true'"
    need(text.count(original_import)==1 and text.count(exact_guard)==1,"fixture transport interface")
    text=text.replace(original_import,alternate_import).replace(exact_guard,"return local_adapter.enabled()")
    derived=legacy/"physical_materialization_fixture.py"
    derived.write_text(text)
    sys.path.insert(0,str(legacy))
    # No real DB, path, archive, principal or secrets are supplied: all inputs
    # produced inside the exact fixture and transport bound to this local overlay.
    runpy.run_path(str(derived),run_name="__main__")


def main():
    if len(sys.argv)!=4 or sys.argv[1]!="--synthetic":
        raise SystemExit("OFF")
    state=Path(os.path.abspath(sys.argv[2]));rev=sys.argv[3]
    need(state==state.resolve(),"prior state path")
    with tempfile.TemporaryDirectory(prefix="wokker-archive-docker-config-") as cfg:
        prepared_environment(cfg,rev)
        # Scrub inherited environment in this disposable process; no host DB
        # or Docker authentication settings travel into fixture operations.
        os.environ.clear();os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(prefix="wokker-archive-physical-") as d:
            tag,image,app=overlay(state,cfg,rev,Path(d))
            try:
                pg=public.BASES["postgres"][1]
                spec=importlib.util.spec_from_file_location("history_fixture",REPO/"tests/central_history_off/run.py")
                lab=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab)
                lab.run_fixture(image,pg)
                adapted_materialization(app,image,pg,cfg)
                print("ARCHIVE_PHYSICAL_SYNTHETIC_OK; #964/#965 contracts only; Sales/iiko/Telegram OFF",flush=True)
            finally:
                public.check_label(cfg,tag,image)
                public.docker(cfg,"image","rm",tag)


if __name__=="__main__":
    main()
