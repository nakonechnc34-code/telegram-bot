"""Destructive only to explicitly created disposable volumes in the empty CI Engine."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess as sp
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit
from kit import public, need

DB = "wokker_iiko_qualification"
HOLDER = "wokker-iiko-synthetic-holder"
LOCK = """SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND classid=6144 AND objid=977
          AND objsubid=2 AND mode='ExclusiveLock' AND granted"""


def limits(docker, cid, role, image):
    row, = json.loads(docker("inspect", cid))
    host = row["HostConfig"]
    pg = role == "ledger"
    uid, cpu, memory, pids = (999, 1.5, 1536, 96) if pg else (10011, 1, 512, 64)
    need(row["Image"] == image and row["Config"]["User"] == f"{uid}:{uid}"
         and host["ReadonlyRootfs"] and not host["Privileged"] and not host["CapAdd"]
         and {v.upper() for v in host["CapDrop"]} == {"ALL"}
         and "no-new-privileges:true" in host["SecurityOpt"]
         and host["NetworkMode"] == "none" and not host["PortBindings"] and not host["PublishAllPorts"]
         and not host["Devices"] and host["RestartPolicy"]["Name"] in ("", "no"), "runtime confinement")
    mounts = {(m["Name"], m["Destination"], m["RW"]) for m in row["Mounts"] if m["Type"] == "volume"}
    expected = {("wokker-iiko-off-socket", "/var/run/postgresql", True),
                ("wokker-iiko-off-ledger17", "/var/lib/postgresql/data", True)} if pg else {
                ("wokker-iiko-off-socket", "/run/postgresql", False)}
    need(mounts == expected and all(m["Destination"] == "/fixture" and not m["RW"]
         for m in row["Mounts"] if m["Type"] == "bind"), "mount scope")
    need(host["Memory"] == host["MemorySwap"] == memory * 2**20 and host["PidsLimit"] == pids
         and host["NanoCpus"] == cpu * 10**9, "hard limits")
    actual = docker("exec", cid, "cat", "/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/memory.max",
                    "/sys/fs/cgroup/pids.max").decode().split()
    quota, period, mem, tasks = map(int, actual)
    need(quota == period * cpu and mem == memory * 2**20 and tasks == pids, "live cgroup v2")
    print("LIVE_LIMITS_OK", role, cpu, memory, pids, flush=True)


def exercise(cfg, dest, fixture, ids):
    def docker(*args, **kw):
        return public.docker(cfg, *args, timeout=100, **kw)

    def compose(*args, **kw):
        return docker("compose", "-p", "wokker-iiko-off", "--env-file", dest / "empty.env",
                      "-f", dest / "compose.json", *args, **kw)

    def sql(statement):
        return compose("exec", "-T", "ledger", "psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
                       "-h", "/var/run/postgresql", "-d", DB, input=statement.encode()).decode().strip()

    def start():
        compose("up", "--pull", "never", "--no-build", "-d", "--wait", "--wait-timeout", "50")
        cid = compose("ps", "-q", "ledger").decode().strip()
        need(re.fullmatch("[a-f0-9]{64}", cid) and docker("ps", "-q", "--no-trunc").split() == [cid.encode()],
             "ledger alone")
        limits(docker, cid, "ledger", ids["ledger"])
        need(sql("""SELECT current_setting('server_version_num'),inet_server_addr() IS NULL,
                 current_setting('listen_addresses')='',current_setting('fsync'),current_setting('synchronous_commit'),
                 current_setting('data_checksums'),(SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL
                 OR type <> 'local' OR auth_method NOT IN ('peer','reject'))""") == "170012|t|t|on|on|on|0",
             "private durable PG17")
        return cid

    def worker(mode):
        flags = ("-d", "--name", HOLDER) if mode == "hold" else ("--rm",)
        return compose("run", "-T", "--no-deps", *flags, "-v", f"{fixture}:/fixture:ro",
                       "--entrypoint", "python", "collector", "-I", "-B", "/fixture/fixture.py", mode).strip()

    def snapshot():
        return sql("""SELECT system_identifier,
              (SELECT md5(string_agg(row_to_json(a)::text,',' ORDER BY request)) FROM wokker_iiko_admission.attempt a),
              (SELECT md5(row_to_json(a)::text) FROM wokker_iiko_admission.account a),
              (SELECT md5(string_agg(row_to_json(m)::text,',' ORDER BY bucket)) FROM wokker_iiko_admission.method m)
              FROM pg_control_system()""")

    def denied(*args):
        try:
            compose("run", "-T", "--no-deps", "--rm", *args, stderr=sp.DEVNULL)
        except sp.CalledProcessError as exc:
            need(exc.returncode == (78 if args[0] == "collector" else 1), "unexpected rejection")
            return
        raise AssertionError("unexpected execution")

    def off():
        result = compose("run", "-T", "--rm", "--no-deps", "collector")
        need(result.strip() == b"COLLECTOR_QUALIFICATION_OFF_NO_PROVIDER_NO_DATABASE", "default OFF")

    denied("ledger", "serve")
    compose("run", "-T", "--no-deps", "--rm", "ledger", "install-off")
    denied("ledger", "install-off")
    off()
    denied("collector", "--armed")
    first = start()
    need(sql("SELECT count(*) FROM wokker_iiko_admission.account") == "0", "no default grant")
    print("EMPTY_INSTALL_OFF_OK", flush=True)
    fp = worker("seed").decode()
    need(re.fullmatch("[a-f0-9]{64}", fp), "fixture binding")
    sql(f"""BEGIN;
INSERT INTO wokker_iiko_admission.account(account,revision,active,credential_fingerprint,owner_verified,shared_verified,account_seconds,bucket_seconds,lease_seconds,ledger_limit) VALUES('cccccccc-1111-4444-8888-111111111111','dddddddd-1111-4444-8888-222222222222',true,'{fp}',true,true,1,1,30,1000);
INSERT INTO wokker_iiko_admission.method SELECT account,bucket FROM wokker_iiko_admission.account CROSS JOIN unnest(ARRAY['auth','dictionary','metadata','olap']) AS bucket;
COMMIT;""")
    worker("hold")
    for _ in range(30):
        if sql(LOCK) == "1":
            break
        time.sleep(0.5)
    need(sql(LOCK) == "1", "first batch lock")
    limits(docker, HOLDER, "collector", ids["collector"])
    need(worker("contend") == b"SECOND_BATCH_DENIED_ZERO_ATTEMPTS" and sql(LOCK) == "1", "duplicate")
    docker("kill", HOLDER)
    docker("rm", HOLDER)
    need(sql(LOCK) == "0", "session fence release")
    print("SECOND_BATCH_DENIED_ZERO_ATTEMPTS", flush=True)
    need(worker("complete") == b"EXACT_977_TLS_SIX_COMPLETE_NO_PUBLICATION", "qualification")
    need(sql("SELECT count(*) FROM wokker_iiko_admission.attempt WHERE state='complete'") == "6", "attempts")
    proof = snapshot()
    need(re.fullmatch(r"[0-9]+(\|[a-f0-9]{32}){3}", proof), "snapshot")
    compose("stop", "ledger")
    need(not docker("ps", "-q").strip() and docker("inspect", "-f", "{{.State.ExitCode}}", first).strip()
         == b"0", "clean stop")
    need(start() == first and snapshot() == proof, "warm restart")
    compose("down")
    denied("ledger", "install-off")
    need(start() != first and snapshot() == proof, "cold restart")
    off()
    need(worker("replay") == b"NONEMPTY_LEDGER_DENIED" and snapshot() == proof, "replay")
    print("EXACT_977_TLS_SIX_COMPLETE STOP_WARM_COLD_OK LEDGER_UNCHANGED REPLAY_DENIED", flush=True)
    compose("down")


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "--synthetic" or not sys.flags.isolated or not __debug__:
        raise SystemExit("OFF")
    need(os.getuid() == 0 and {name for _, name in socket.if_nameindex()} == {"lo"}
         and os.readlink("/proc/1/ns/net") != os.readlink("/proc/self/ns/net"), "CI namespace")
    head = sys.argv[2]
    prior, wheel = kit.verify(head)
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        cfg, dest, fixture = root / "cfg", root / "kit", root / "fixture"
        cfg.mkdir()
        public.exact_engine(cfg)
        need(not public.docker(cfg, "ps", "-aq").strip() and not public.docker(cfg, "volume", "ls", "-q").strip(),
             "empty CI engine")
        ids = kit.build(cfg, head, Path("/inputs"), dest, prior, wheel)
        fixture.mkdir()
        fixture.chmod(0o755)
        for name, data in [("fixture.py", (kit.HERE / "fixture.py").read_bytes()),
                           ("test_qualification.py", public.read(kit.QUAL, kit.PRIOR+"test_qualification.py")),
                           *((Path(f).name, public.read(kit.ADAPTER, f)) for f in prior.TEST)]:
            (fixture / name).write_bytes(data)
            (fixture / name).chmod(0o444)
        volumes = [v["name"] for v in json.loads((dest / "compose.json").read_bytes())["volumes"].values()]
        for name in volumes:
            public.docker(cfg, "volume", "create", "--label", "wokker.synthetic="+head, name)
        exercise(cfg, dest, fixture, ids)
        for name in volumes:
            public.docker(cfg, "volume", "rm", name)
    print("IIKO_KIT_SYNTHETIC_OK", head, flush=True)


if __name__ == "__main__":
    main()
