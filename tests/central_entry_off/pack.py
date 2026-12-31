"""Build on the verified PR head. No git, pip or registry required on the VPS."""
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tarfile
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PORTABLE = "362a7bbef172778c4fbb62618fc9967838f45ade"  # #951, sibling branch
BASE = "6aef6d57a39608f87e36ce608cd645a8dc548a85"  # #954 includes #953


def git(*args):
    return sp.check_output(["git", "-C", ROOT, *args])


def portable(name):
    return git("show", PORTABLE + ":tests/portable_off/" + name).decode()


def replace(source, old, new):
    if source.count(old) != 1:
        raise RuntimeError("unexpected portable kit")
    return source.replace(old, new)


def stage(work, kit):
    # Reuse the exact #951 inventory, local CLI, import and inspect helpers.
    # Do not ship the previous lab's installers or business services.
    code = portable("offline.py").split("    def install(self, revision):")[0]
    code = replace(code, '("db", "iiko", "sales", "portal")', '("db", "portal", "probe", "candidate")')
    (kit / "transport.py").write_text(replace(code, "wokker-off/", "wokker-entry/"))
    (work / "pg-off.sh").write_text(replace(portable("pg-off.sh"), "wokker_iiko_kernel_fixture",
                                           "sales_history_auth_fixture"))
    spec = yaml.safe_load((HERE / "compose.yml").read_text())
    for service in spec["services"].values():
        assert service["network_mode"] == "none" and service["pull_policy"] == "never"
        assert not {"ports", "networks", "build", "env_file", "privileged"} & service.keys()
    (kit / "compose.json").write_text(json.dumps(spec, indent=2))
    for file in ("verify.py", "README.md"):
        shutil.copyfile(HERE / file, kit / file)


def main():
    revision, folder = sys.argv[1:]
    if (not __debug__ or git("rev-parse", "HEAD").decode().strip() != revision
            or git("status", "--porcelain", "--untracked-files=no")
            or git("diff", "--name-only", BASE, "HEAD", "--", "routes", "utils", "middleware", "db.py",
                   "config.py", "requirements.txt", "deploy/sales_history_pilot_off")):
        raise SystemExit("unverified sources")
    output = Path(folder)
    output.mkdir()
    with tempfile.TemporaryDirectory() as context, tempfile.TemporaryDirectory() as package:
        work, kit = Path(context), Path(package)
        selected = ["config.py", "db.py", "requirements.txt", "routes", "utils", "middleware", "scripts",
                    "deploy/central_entry_off/gate.py", "deploy/sales_history_pilot_off/policy.py",
                    "deploy/sales_history_pilot_off/integration/seed.sql",
                    *("tests/central_entry_off/" + f for f in ("portal.py", "probe.py", "check.py", "Dockerfile"))]
        sp.run(["tar", "-xf", "-", "-C", work], input=git("archive", "HEAD", *selected), check=True)
        stage(work, kit)
        sys.path.insert(0, package)
        import transport as t

        tags = []
        for role in t.ROLES:
            name = t.tag(role, revision)
            t.require(not t.run("docker", "image", "ls", "-q", name).strip(), "tag exists")
            t.run("docker", "build", "--platform", t.PLATFORM, "--target", role, "--provenance=false",
                  "-f", work / "tests/central_entry_off/Dockerfile", "--label", "wokker.off=" + role,
                  "--label", "org.opencontainers.image.revision=" + revision, "-q", "-t", name, work)
            tags.append(name)
        archive = kit / "images.tar"
        t.run("docker", "image", "save", "-o", archive, *tags)
        manifest = dict(commit=revision, portable=PORTABLE, base=BASE, platform=t.PLATFORM,
                        images=t.inventory(archive, revision), sha256=t.checksum(archive),
                        compose=t.checksum(kit / "compose.json"))
        (kit / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        bundle = output / f"entry-{revision}.tar.gz"
        with tarfile.open(bundle, "x:gz", compresslevel=4) as tar:
            for file in ("manifest.json", "compose.json", "transport.py", "verify.py", "README.md", "images.tar"):
                tar.add(kit / file, arcname=file)
        sha = t.checksum(bundle)
        (output / (bundle.name + ".sha256")).write_text(f"{sha}  {bundle.name}\n")
        print("ENTRY_BUNDLE", revision, bundle.stat().st_size, sha)


if __name__ == "__main__":
    main()
