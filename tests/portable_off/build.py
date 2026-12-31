"""Connected build only. Export four immutable Docker tags in one OCI archive."""
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tarfile
import tempfile

from context import HERE, ROOT, kit, prepare
from compose_profile import compose
from offline import PLATFORM, ROLES, checksum, inventory, require, run, tag


def build(path, revision):
    prepare(path)
    shutil.copyfile(HERE / "pg-off.sh", path / "pg-off.sh")
    dockerfile = path / "Dockerfile"
    with dockerfile.open("a") as out:
        for role, uid in (("iiko", "10001:10001"), ("sales", "10002:11002"), ("portal", "10003:11002")):
            print(f"\nFROM runtime AS {role}\nUSER {uid}", file=out)
            if role == "sales":
                print("ENV STACK_REUSE=1", file=out)
            print(f'CMD ["{role}"]', file=out)
        print(f"\nFROM {kit.PG} AS db\nARG REVISION\nLABEL org.opencontainers.image.revision=$REVISION", file=out)
        print('COPY --chmod=755 pg-off.sh /usr/local/bin/pg-off', file=out)
        print('ENTRYPOINT ["/usr/local/bin/pg-off"]', file=out)
    tags = []
    for role in ROLES:
        name = tag(role, revision)
        require(not run("docker", "image", "ls", "-q", name).strip(), "tag exists")
        run("docker", "build", "-q", "--platform", PLATFORM, "--provenance=false", "--target", role,
            "--build-arg", "REVISION=" + revision, "--label", "wokker.off=" + role,
            "--secret", "id=proxy_ca,src=/etc/ssl/certs/ca-certificates.crt", "-t", name, path)
        if role == "db":
            run("docker", "run", "--rm", "--network=none", "--pull=never", "--entrypoint=sh",
                name, "-ec", "test -x /usr/local/bin/pg-off; sh -n /usr/local/bin/pg-off")
            print("PG_ENTRYPOINT_OK", flush=True)
        tags.append(name)
    return tags


def audit(source, work):
    # All three apps share exactly the runtime stage. Include all installed
    # transitive packages and build tools in addition to the usual Quality job.
    sys.path.insert(0, str(ROOT / "scripts"))
    from dependency_audit_disposition import disposition

    packages = work / "packages.txt"
    packages.write_bytes(run("docker", "run", "--rm", "--network=none", "--pull=never",
                             "--entrypoint=python", source, "-m", "pip", "list",
                             "--disable-pip-version-check", "--format=freeze"))
    result = sp.run([sys.executable, "-m", "pip_audit", "--strict", "-r", packages,
                     "--format=json", "--aliases=on", "--desc=on", "--progress-spinner=off"],
                    stdout=sp.PIPE)
    (work / "audit.json").write_bytes(result.stdout)
    report = json.loads(result.stdout)
    ok, reason = disposition(report, result.returncode, datetime.now(timezone.utc))
    print("IMAGE_AUDIT", reason, flush=True)
    require(ok, "dependency HOLD")


def package(output, work, revision):
    path = work / "images.tar"
    for filename in ("offline.py", "README.md"):
        shutil.copyfile(HERE / filename, work / filename)
    profile = work / "compose.json"
    profile.write_text(json.dumps(compose(), indent=2, sort_keys=True) + "\n")
    meta = dict(commit=revision, platform=PLATFORM, postgres=kit.PG,
                compose=checksum(profile), size=path.stat().st_size,
                sha256=checksum(path), images=inventory(path, revision))
    (work / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
    bundle = output / f"wokker-off-{revision}.tar.gz"
    with tarfile.open(bundle, "x:gz", compresslevel=4) as archive:
        for file in sorted(work.iterdir()):
            archive.add(file, arcname=file.name)
    digest = checksum(bundle)
    (output / (bundle.name + ".sha256")).write_text(f"{digest}  {bundle.name}\n")
    print("BUNDLE", bundle.name, bundle.stat().st_size, digest, flush=True)
    print("IMAGES", json.dumps(meta, indent=2), flush=True)


def main():
    revision, destination = sys.argv[1:]
    require(run("git", "rev-parse", "HEAD").decode().strip() == revision
            and not run("git", "status", "--porcelain", "--untracked-files=no"), "require clean Git HEAD")
    output = Path(destination).resolve()
    output.mkdir()
    with tempfile.TemporaryDirectory() as context, tempfile.TemporaryDirectory() as release:
        tags = build(Path(context), revision)
        work = Path(release)
        audit(tag("portal", revision), work)
        run("docker", "image", "save", "-o", work / "images.tar", *tags)
        package(output, work, revision)


if __name__ == "__main__":
    main()
