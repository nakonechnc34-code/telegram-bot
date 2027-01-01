"""WOKKER Russian VPS overnight source staging. NO runtime/container/DB actions.

Only --check (read only) and --stage-only (bounded pinned public file copies).
No arbitrary subprocess from manifest, no compose/build/run/load/restart/prune.
Component-specific reviewed build-only operators remain separate; this receipt
does not assert actual application images or production readiness.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import urllib.request

TARGET = Path("/root/wokker-night-stage-20270101")
PG_MOUNT = Path("/mnt/wokker-db-secure")
DOCKER = "/usr/bin/docker"
DOCKER_CONFIG = "/run/wokker-night-inventory-no-config"
HOST = "https://raw.githubusercontent.com/nakonechnc34-code/telegram-bot"
GIB = 1024**3
MIB = 1024**2
MIN_ROOT_FREE = 24 * GIB
MIN_PG_FREE = 5 * GIB
MIN_AVAILABLE = 3 * GIB
MAX_FILE = 4 * MIB
MAX_TOTAL = 96 * MIB
MAX_FILES = 180
HEX = re.compile(r"[0-9a-f]{64}")
SHA = re.compile(r"[0-9a-f]{40}")
PATH_RE = re.compile(r"[A-Za-z0-9_./-]{1,240}")
COMPONENTS = frozenset({
    "portal", "sales", "control-tabell-orders", "iiko-core",
    "review-alert", "ratings", "stoplists", "release-control", "native-owner",
    "architecture",
})
# Already observed on actual VPS. Presence alone is not receipt validation.
KNOWN_TAGS = (
    "wokker-iiko-off/collector:98bbe136e4107a429cd9cd320f2fbf619b2acd04",
    "wokker-iiko-off/ledger:98bbe136e4107a429cd9cd320f2fbf619b2acd04",
    "wokker-entry-source/candidate:f4696942071ce9f24d0c84f086fe066fb341f8c9",
    "wokker-entry-source/probe:f4696942071ce9f24d0c84f086fe066fb341f8c9",
    "wokker-entry-source/portal:f4696942071ce9f24d0c84f086fe066fb341f8c9",
    "wokker-entry-source/db:f4696942071ce9f24d0c84f086fe066fb341f8c9",
    "wokker-off/portal:26e9b5f96d9d8a088943fcd734aa46469809d895",
    "wokker-off/sales:26e9b5f96d9d8a088943fcd734aa46469809d895",
    "wokker-off/iiko:26e9b5f96d9d8a088943fcd734aa46469809d895",
    "wokker-off/db:26e9b5f96d9d8a088943fcd734aa46469809d895",
    "wokker-source-base/python:central-v1", "wokker-source-base/postgres:central-v1",
)


def need(ok, marker):
    if not ok:
        raise RuntimeError(marker)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def duplicate_free(pairs):
    out = {}
    for key, value in pairs:
        need(key not in out, "HOLD_DUPLICATE_KEY")
        out[key] = value
    return out


def private_read(path: Path, limit: int):
    need(path.is_absolute() and path.resolve(strict=True) == path, "HOLD_OPERATOR_PATH")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid == 0
             and stat.S_IMODE(st.st_mode) & 0o022 == 0 and 0 < st.st_size <= limit,
             "HOLD_OPERATOR_FILE")
        raw = f.read(limit + 1)
    need(len(raw) == st.st_size, "HOLD_OPERATOR_FILE_SIZE")
    return raw


def validate_manifest(raw):
    need(len(raw) <= 128 * 1024, "HOLD_MANIFEST_SIZE")
    data = json.loads(raw, object_pairs_hook=duplicate_free)
    need(type(data) is dict and set(data) == {"version", "target", "components"}
         and data["version"] == "wokker-night-source-stage-v1" and data["target"] == str(TARGET),
         "HOLD_MANIFEST")
    groups = data["components"]
    need(type(groups) is list and len(groups) == len(COMPONENTS), "HOLD_COMPONENT_SET")
    seen = set(); destinations = set(); n = total = 0
    for g in groups:
        need(type(g) is dict and set(g) == {"name", "state", "sources"}
             and g["name"] in COMPONENTS and g["name"] not in seen
             and g["state"] in ("SOURCE_ONLY_OFF", "BUILD_OPERATOR_OFF", "EXISTING_IMAGE_OFF"),
             "HOLD_COMPONENT")
        seen.add(g["name"]); sources = g["sources"]
        need(type(sources) is list and 0 < len(sources) <= 12, "HOLD_SOURCE_SET")
        for s in sources:
            need(type(s) is dict and set(s) == {"pr", "commit", "files"} and type(s["pr"]) is int
                 and 0 < s["pr"] < 100000 and type(s["commit"]) is str and SHA.fullmatch(s["commit"])
                 and type(s["files"]) is list and 0 < len(s["files"]) <= 40, "HOLD_SOURCE")
            for f in s["files"]:
                need(type(f) is dict and set(f) == {"path", "bytes", "sha256"}
                     and type(f["path"]) is str and PATH_RE.fullmatch(f["path"])
                     and type(f["bytes"]) is int and 0 < f["bytes"] <= MAX_FILE
                     and type(f["sha256"]) is str and HEX.fullmatch(f["sha256"]), "HOLD_FILE")
                path = PurePosixPath(f["path"])
                need(not path.is_absolute() and all(x not in ("", ".", "..") for x in f["path"].split("/"))
                     and all(x not in (".env", ".git", "receipt.json") and not x.startswith(".env.") for x in path.parts), "HOLD_FILE_PATH")
                dest = (g["name"], s["commit"], f["path"])
                need(dest not in destinations, "HOLD_FILE_DUPLICATE")
                destinations.add(dest); n += 1; total += f["bytes"]
    need(seen == COMPONENTS and n <= MAX_FILES and total <= MAX_TOTAL, "HOLD_TOTAL")
    return data


def run(*argv, timeout=15):
    # No inherited credentials/proxies, no shell, absolute paths/fixed argv.
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "LANG": "C",
           "HOME": "/root"}
    r = subprocess.run(argv, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=timeout, env=env)
    marker = {"docker": "HOLD_DOCKER_READONLY", "findmnt": "HOLD_MOUNT_READONLY",
              "cryptsetup": "HOLD_LUKS_READONLY", "postgres": "HOLD_PG_VERSION_READONLY",
              "ss": "HOLD_LISTENER_READONLY"}.get(Path(argv[0]).name, "HOLD_READONLY_COMMAND")
    need(r.returncode == 0 and len(r.stdout) <= MIB, marker)
    return r.stdout.decode("utf-8").strip()


def docker(*args):
    return run(DOCKER, "--config", DOCKER_CONFIG, "--host=unix:///var/run/docker.sock", *args)


def mem_bytes():
    d = {}
    for row in Path("/proc/meminfo").read_text().splitlines():
        key, value = row.split(":", 1)
        if key in ("MemTotal", "MemAvailable", "SwapTotal"):
            d[key] = int(value.split()[0]) * 1024
    return d


def resource_gate(cpu, mem_total, mem_avail, swap, root_free, pg_free):
    need(cpu >= 4 and mem_total >= 7 * GIB and mem_avail >= MIN_AVAILABLE
         and swap == 0 and root_free >= MIN_ROOT_FREE and pg_free >= MIN_PG_FREE,
         "HOLD_RESOURCE_HEADROOM")


def listener_inventory(raw):
    listen = []
    for line in raw.splitlines():
        p = line.split()
        need(len(p) >= 5 and p[0] == "LISTEN", "HOLD_LISTENER_INVENTORY")
        endpoint = p[3]; listen.append(endpoint)
        host, sep, port = endpoint.rpartition(":")
        need(sep and port.isdigit(), "HOLD_LISTENER_INVENTORY")
        need(port not in ("55432", "2375", "2376"), "HOLD_PROTECTED_TCP")
        if port == "5432":
            need(host in ("127.0.0.1", "[::1]", "::1"), "HOLD_PUBLIC_PG_TCP")
        if port in ("80", "443", "8080", "8443", "3000"):
            need(host in ("127.0.0.1", "[::1]", "::1"), "HOLD_PUBLIC_APP_TCP")
    return sorted(listen)


def inventory():
    need(os.geteuid() == 0 and sys.flags.isolated and __debug__, "HOLD_ROOT_ISOLATED")
    for k in ("DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
        need(not os.environ.get(k), "HOLD_DOCKER_OVERRIDE")
    need(not Path(DOCKER_CONFIG).exists() and platform.machine() == "x86_64", "HOLD_HOST")
    os_release = {}
    for row in Path("/etc/os-release").read_text().splitlines():
        if "=" in row:
            k, v = row.split("=", 1); os_release[k] = v.strip('"')
    need(os_release.get("ID") == "debian" and os_release.get("VERSION_ID") == "13", "HOLD_DEBIAN")
    st = Path("/var/run/docker.sock").stat()
    need(stat.S_ISSOCK(st.st_mode) and st.st_uid == 0, "HOLD_DOCKER_SOCKET")
    sv = docker("version", "--format", "{{.Server.Version}}")
    cv = docker("compose", "version", "--short")
    need(re.fullmatch(r"26\.1\.5(?:\+dfsg[0-9]+(?:-[A-Za-z0-9.+~]+)?)?", sv)
         and re.fullmatch(r"v?2\.26\.1(?:-[A-Za-z0-9.+~]+)?", cv), "HOLD_ENGINE_VERSION")
    info = docker("info", "--format", "{{.DockerRootDir}}|{{.CgroupVersion}}|{{.OSType}}")
    parts = info.split("|")
    need(len(parts) == 3 and parts[0] == "/var/lib/docker" and parts[1:] == ["2", "linux"], "HOLD_ENGINE_PROFILE")
    mount = run("/usr/bin/findmnt", "-rn", "-o", "TARGET,FSTYPE,SOURCE", "--target", str(PG_MOUNT)).split()
    need(len(mount) == 3 and mount[0] == str(PG_MOUNT) and mount[1] == "ext4"
         and mount[2].startswith("/dev/mapper/"), "HOLD_PROTECTED_MOUNT")
    mapping = mount[2].rsplit("/", 1)[-1]
    need(re.fullmatch(r"[A-Za-z0-9_.+-]+", mapping), "HOLD_MAPPER")
    crypt = run("/usr/sbin/cryptsetup", "status", mapping)
    need(re.search(r"(?m)^\s*type:\s*LUKS2\s*$", crypt) is not None, "HOLD_LUKS2")
    pg = run("/usr/lib/postgresql/17/bin/postgres", "--version")
    need(re.search(r"\b17\.12\b", pg) is not None, "HOLD_PG_VERSION")
    # Only metadata/stat: no PostgreSQL connection or reading the DB tree.
    data = PG_MOUNT / "pgdata"; socket = PG_MOUNT / "socket" / ".s.PGSQL.55432"
    need(data.is_dir() and not data.is_symlink() and stat.S_ISSOCK(socket.stat().st_mode),
         "HOLD_PROTECTED_PG")
    m = mem_bytes(); cpu = len(os.sched_getaffinity(0)); root_free = shutil.disk_usage("/").free
    pg_free = shutil.disk_usage(PG_MOUNT).free
    resource_gate(cpu, m["MemTotal"], m["MemAvailable"], m["SwapTotal"], root_free, pg_free)
    # No ps app inspection or env output. Docker list/inspect queries only.
    containers = sorted(docker("container", "ls", "-aq", "--no-trunc").splitlines())
    need(not containers, "HOLD_EXISTING_CONTAINER")
    images = sorted(docker("image", "ls", "--no-trunc", "--format", "{{.Repository}}:{{.Tag}}|{{.ID}}").splitlines())
    volumes = sorted(docker("volume", "ls", "-q").splitlines())
    networks = sorted(docker("network", "ls", "--no-trunc", "--format", "{{.ID}}").splitlines())
    # Host listening endpoint metadata only; no process names or payload.
    # Preserve pre-existing endpoints, refuse TCP PostgreSQL protected port
    # or Docker API listeners. 5432 may be pre-existing loopback-only.
    listen = listener_inventory(run("/usr/bin/ss", "-ltnH"))
    tags = {line.split("|", 1)[0]: line.split("|", 1)[1] for line in images if "|" in line}
    known = {tag: tags.get(tag) for tag in KNOWN_TAGS}
    need(all(v is None or re.fullmatch(r"sha256:[0-9a-f]{64}", v) for v in known.values()), "HOLD_IMAGE_ID")
    return {
        "identity": {"debian": 13, "engine": sv, "compose": cv, "cgroup": 2, "pg": "17.12", "protected_mount": "LUKS2_ext4"},
        "resource": {"cpu": cpu, "mem_total": m["MemTotal"], "mem_available": m["MemAvailable"], "swap": m["SwapTotal"],
                     "root_free": root_free, "protected_free": pg_free},
        "docker": {"containers": containers, "images": images, "volumes": volumes, "networks": networks,
                   "host_tcp_listeners": sorted(listen)},
        "known_images_presence_only": known,
    }


def plan_for(raw, operator, observed):
    # Bind exact artifact bytes and stable inventory, not naturally varying
    # free RAM/disk. Fresh resource floors are still checked separately.
    return digest(canonical({"manifest": digest(raw), "operator": digest(operator),
                             "identity": observed["identity"], "docker": observed["docker"],
                             "target": str(TARGET)}))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download(commit, file):
    # Fixed public host and exact approved immutable Git SHA, no tokens,
    # credentials, proxy, redirects, app/provider requests or executable paths.
    url = HOST + "/" + commit + "/" + file["path"]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": "WOKKER-OFF-source-stage/1"})
    with opener.open(req, timeout=30) as resp:
        need(resp.status == 200 and resp.geturl() == url, "HOLD_PUBLIC_SOURCE")
        raw = resp.read(file["bytes"] + 1)
    need(len(raw) == file["bytes"] and digest(raw) == file["sha256"], "HOLD_PUBLIC_SOURCE_HASH")
    return raw


def write_exclusive(path, raw):
    with path.open("xb") as f:
        f.write(raw)
        f.flush(); os.fsync(f.fileno())


def stage_sources(target, manifest, raw_manifest, operator, before, plan, get=download, check=inventory):
    # New private directory only. On failure keep exact partial evidence;
    # never overwrite/prune/delete existing files. No real data in this root.
    target.mkdir(mode=0o700, parents=False, exist_ok=False)
    try:
        write_exclusive(target / "manifest.json", raw_manifest)
        copied = []
        for g in manifest["components"]:
            for s in g["sources"]:
                for f in s["files"]:
                    dest = target / g["name"] / s["commit"] / f["path"]
                    data = get(s["commit"], f)
                    need(len(data) == f["bytes"] and digest(data) == f["sha256"], "HOLD_STAGED_HASH")
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    write_exclusive(dest, data)
                    copied.append({"component": g["name"], "pr": s["pr"], "commit": s["commit"], **f})
        after = check()
        need(after["identity"] == before["identity"] and after["docker"] == before["docker"],
             "HOLD_INVENTORY_DRIFT")
        receipt = {"version": "WOKKER_SOURCE_ONLY_OFF", "plan_sha256": plan,
                   "manifest_sha256": digest(raw_manifest), "operator_sha256": digest(operator),
                   "copied": copied, "prior_image_presence_not_receipt": before["known_images_presence_only"],
                   "docker_unchanged": True, "actual_container_started": False,
                   "actual_db_connected": False, "business_provider_calls": False, "activation": "HOLD"}
        write_exclusive(target / "receipt.json", canonical(receipt) + b"\n")
    except Exception:
        try:
            write_exclusive(target / "HOLD", b"STAGING_INCOMPLETE_NO_ACTIVATION\n")
        except OSError:
            pass
        raise
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true")
    action.add_argument("--stage-only", action="store_true")
    parser.add_argument("--approved-plan")
    parser.add_argument("--manifest", type=Path, default=Path(__file__).with_name("manifest.json"))
    args = parser.parse_args()
    os.umask(0o077)
    need(args.check != bool(args.approved_plan), "HOLD_PLAN_ARGUMENT")
    need(not TARGET.exists() and not TARGET.is_symlink() and TARGET.parent == Path("/root"), "HOLD_DEST_EXISTS")
    parent = TARGET.parent.stat()
    need(not TARGET.parent.is_symlink() and parent.st_uid == 0 and stat.S_IMODE(parent.st_mode) & 0o077 == 0
         and parent.st_dev == Path("/").stat().st_dev, "HOLD_STAGE_PARENT")
    raw = private_read(args.manifest, 128 * 1024)
    operator = private_read(Path(__file__).resolve(), 128 * 1024)
    manifest = validate_manifest(raw)
    before = inventory()
    plan = plan_for(raw, operator, before)
    if args.check:
        print("WOKKER_STAGE_CHECK_OK NO_WRITES NO_CONTAINER NO_DB", flush=True)
        print("PLAN_SHA256", plan, flush=True)
        print("CPU", before["resource"]["cpu"], "RAM_AVAILABLE_MIB", before["resource"]["mem_available"] // MIB,
              "ROOT_FREE_MIB", before["resource"]["root_free"] // MIB,
              "PROTECTED_FREE_MIB", before["resource"]["protected_free"] // MIB)
        print("EXISTING_IMAGE_TAGS_PRESENT", sum(x is not None for x in before["known_images_presence_only"].values()), "OF", len(KNOWN_TAGS))
        print("HOLD_NO_RUNTIME_OR_PROVIDER")
        return
    need(HEX.fullmatch(args.approved_plan or "") and args.approved_plan == plan, "HOLD_PLAN_MISMATCH")
    receipt = stage_sources(TARGET, manifest, raw, operator, before, plan)
    print("WOKKER_SOURCE_STAGE_OK OFF", len(receipt["copied"]), "PINNED_FILES")
    print("DOCKER_UNCHANGED NO_CONTAINERS NO_DB NO_PROVIDER")
    print("HOLD_COMPONENT_BUILD_RECEIPTS_AND_SEPARATE_ACTIVATION")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Fixed marker only; no paths/URLs/tracebacks/secret-bearing error output.
        marker = str(exc) if re.fullmatch(r"HOLD_[A-Z0-9_]+", str(exc)) else "HOLD_STAGE_FAILED"
        raise SystemExit(marker)
