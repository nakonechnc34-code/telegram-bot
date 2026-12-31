"""Public inputs, then a network-free build with a tiny explicit context."""
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
QUAL = "34fbc7526b108935cc09d01b1781672e1ff94bc3"
ADAPTER = "e919b11975d5d0a14e2d9f26c08bc4ac566765cb"
KERNEL = "d08cdd764af097badd9908e3006499d9527893ca"
BASE = "f4696942071ce9f24d0c84f086fe066fb341f8c9"
PRIOR = "deploy/iiko_qualification_off/"
SOURCE = "tests/central_entry_source26/"


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


public = module("inputs963", SOURCE + "entry.py")
need = public.need


def verify(head):
    need(re.fullmatch("[a-f0-9]{40}", head) and public.git("rev-parse", "HEAD").decode().strip() == head,
         "exact head")
    for rev, paths in ((BASE, (SOURCE+"entry.py", SOURCE+"wheels.json")), (QUAL, (PRIOR+"prepare.py",))):
        for name in paths:
            need((ROOT / name).read_bytes() == public.read(rev, name), "prior tooling")
    public.git("diff", "--quiet", QUAL, head, "--", PRIOR)
    for name in ("kit.py", "ci.py", "fixture.py", "prepare_ci.py", "Dockerfile", "compose.template.json",
                 "gate.sh", "pg_hba.conf", "pg_ident.conf", "off.py"):
        path = HERE / name
        need(not path.is_symlink() and path.read_bytes() == public.read(head, path.relative_to(ROOT).as_posix()),
             "kit source")
    prior = module("prepare977", PRIOR+"prepare.py")
    need(prior.PIN == ADAPTER and public.read(ADAPTER, "utils/modular_iiko_kernel.py")
         == public.read(KERNEL, "utils/modular_iiko_kernel.py"), "kernel or adapter drift")
    wheel, = [r for r in json.loads(public.read(BASE, SOURCE+"wheels.json")) if r["name"] == "psycopg2-binary"]
    need(public.read(QUAL, PRIOR+"requirements.txt").decode().strip()
         == f"psycopg2-binary=={wheel['version']} --hash=sha256:{wheel['sha256']}", "wheel pin")
    return prior, wheel


def inputs(cfg, directory, wheel):
    directory.mkdir(mode=0o700)
    public.wheel(wheel, directory, True)
    for role, (ref, ident) in public.BASES.items():
        tag = public.base_tag(role)
        if not public.docker(cfg, "image", "ls", "-q", tag).strip():
            public.docker(cfg, "pull", "--platform=linux/amd64", ref)
            public.check_label(cfg, ref, ident)
            public.docker(cfg, "image", "tag", ident, tag)
    public.check_bases(cfg)


def build(cfg, head, directory, dest, prior, wheel):
    public.check_bases(cfg)
    need(not dest.exists(), "new output directory required")
    name = public.wheel(wheel, directory, False)
    doc = json.loads((HERE / "compose.template.json").read_bytes())
    ids = {}
    with tempfile.TemporaryDirectory() as work:
        ctx = Path(work)

        def put(name, data):
            path = ctx / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o644)

        for file in ("Dockerfile", "gate.sh", "pg_hba.conf", "pg_ident.conf"):
            put(file, (HERE / file).read_bytes())
        put("gate.sql", public.read(ADAPTER, "docs/sql/iiko-shared-admission-review-only.sql"))
        put("wheels/"+name, (directory / name).read_bytes())
        put("requirements.txt", public.read(QUAL, PRIOR+"requirements.txt"))
        put("core/off.py", (HERE / "off.py").read_bytes())
        for file in ("contract.py", "qualifier.py"):
            put("core/"+file, public.read(QUAL, PRIOR+file))
        for file in prior.FILES:
            put("core/"+file, public.read(ADAPTER, file))
        # The non-root process must be able to traverse nested packages.
        for path in ctx.rglob("*"):
            if path.is_dir():
                path.chmod(0o755)
        for role, service in doc["services"].items():
            tag = f"wokker-iiko-off/{role}:{head}"
            need(not public.docker(cfg, "image", "ls", "-q", tag).strip(), "existing kit tag")
            public.docker(cfg, "build", "--platform=linux/amd64", "--network=none", "--pull=false",
                          "--cpu-period=100000", "--cpu-quota=100000", "--memory=1g",
                          "--label", "wokker.iiko.off="+head, "--target", role, "-q", "-t", tag, ctx)
            ident = public.docker(cfg, "image", "inspect", "-f", "{{.Id}}", tag).decode().strip()
            info = public.check_label(cfg, tag, ident)
            need(info["Config"]["User"] == service["user"], "runtime user")
            ids[role] = ident
            service["image"] = tag
            print("OFF_IMAGE", role, ident, info["Size"], flush=True)
    public.check_bases(cfg)
    dest.mkdir(mode=0o700)
    (dest / "compose.json").write_text(json.dumps(doc, indent=2))
    (dest / "images.json").write_text(json.dumps(ids, indent=2))
    (dest / "empty.env").touch()
    return ids


def main():
    if len(sys.argv) not in (4, 5) or not sys.flags.isolated or not __debug__:
        raise SystemExit("OFF")
    os.umask(0o077)
    mode, head, directory, *target = sys.argv[1:]
    prior, wheel = verify(head)
    with tempfile.TemporaryDirectory() as cfg:
        if mode == "--inputs" and not target:
            inputs(cfg, Path(directory), wheel)
        elif mode == "--build" and len(target) == 1:
            build(cfg, head, Path(directory), Path(target[0]), prior, wheel)
        else:
            raise SystemExit("OFF")


if __name__ == "__main__":
    main()
