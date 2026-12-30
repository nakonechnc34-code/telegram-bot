"""Disposable offline restore. This image has no external target option."""
from contextlib import contextmanager
import os
import re
from pathlib import Path
import subprocess as sp
import sys
import tempfile

sys.path.insert(0, "/opt/once")
import once

# Names only from #912. No source role passwords, memberships or privileged attributes.
ROLES = ("wokker_push_news_definer", "wokker_push_news_sender", "wokker_stoplist_plan_owner",
         "wokker_stoplist_plan_writer", "wokker_yandex_runtime", "wokker_yandex_storage",
         "wokker_yandex_verifier", "anon", "authenticated", "service_role", "supabase_admin")


@contextmanager
def cluster():
    with tempfile.TemporaryDirectory(dir="/tmp") as work:
        env = dict(once.ENV, PGDATA=work + "/db", PGHOST=work, PGUSER="postgres", PGDATABASE="postgres")
        once.output(["initdb", "-U", "postgres", "-A", "trust", "--encoding=UTF8",
                     "--locale=C.UTF-8", "--locale-provider=icu", "--icu-locale=en-US"], env)
        once.output(["pg_ctl", "-l", os.devnull, "-o", f"-k {work} -c listen_addresses=",
                     "-w", "start"], env)
        try:
            once.output([*once.PSQL, "-c", "".join(f"CREATE ROLE {r} NOLOGIN;" for r in ROLES)], env)
            yield env
        finally:
            once.output(["pg_ctl", "-m", "immediate", "-w", "stop"], env)


def restore_list(stream, decrypt, work):
    # #912 TOC shape. initdb already created public WITH its baseline ACL.
    # Retain all ACL entries, including revokes relative to that baseline.
    toc = Path(work) / "restore.toc"
    with toc.open("xb") as out:
        once.pipeline(decrypt, ["pg_restore", "--list"], once.ENV, once.ENV,
                      stream, out, drain=True)
    stream.seek(0)
    lines = toc.read_bytes().splitlines(keepends=True)
    schemas = {}
    for line in lines:
        if line.startswith(b";"):
            continue
        entry = re.fullmatch(rb"[0-9]+; 2615 [0-9]+ SCHEMA - (\w+) (\w+)\n", line)
        if b"; 2615 " in line:
            once.require(entry)
            name, owner = entry.groups()
            once.require(name.decode() not in schemas)
            schemas[name.decode()] = line
            if name == b"public":
                once.require(owner == b"pg_database_owner")
    once.require(set(schemas) == set(once.SCHEMAS))
    toc.write_bytes(b"".join(line for line in lines if line != schemas["public"]))
    return str(toc)


def verify(args):
    if not args:
        print("OFF")
        return
    once.require(args == ["verify-approved"])
    once.require({p.name for p in Path("/sys/class/net").iterdir()} == {"lo"})
    once.require(any(row.split()[1:3] == ["/tmp", "tmpfs"]
                     for row in Path("/proc/mounts").read_text().splitlines()))
    # Independent reference, not a digest calculated from the received file.
    meta = once.plan(once.CONFIG / "manifest.json", "run_id size sha256 catalog")
    identity = once.private(once.CONFIG / "identity")
    with once.private(once.STATE / "archive.age", once.LIMIT).open("rb") as stream:
        once.check_archive(stream, meta)
        decrypt = ["age", "-d", "-i", str(identity)]
        with tempfile.TemporaryDirectory(dir="/tmp") as work, cluster() as env:
            toc = restore_list(stream, decrypt, work)
            once.pipeline(decrypt,
                          ["pg_restore", "-L", toc, "-w", "--exit-on-error", "--single-transaction", "-d", "postgres"],
                          once.ENV, env, stream, sp.DEVNULL)
            once.require(once.catalog(env) == meta["catalog"])
    print("RESTORE_OK", meta["size"], meta["sha256"])


if __name__ == "__main__":
    once.cli(verify)
