"""Explicit custom PostgreSQL endpoint pins, never an implicit provider fallback."""
import hashlib
import hmac
import os
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

TLS_SQL = ("SELECT ssl FROM pg_catalog.pg_stat_ssl "
           "WHERE pid=pg_catalog.pg_backend_pid()")


def validate_pins(host, database, digest, *, actual_host, actual_db):
    if (type(host) is not str or len(host)>253
            or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
                               r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", host)
            or not host.rsplit(".",1)[-1][0].isalpha()
            or host.endswith((".supabase.co",".supabase.com"))
            or host!=actual_host or type(database) is not str
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,63}",database)
            or database!=actual_db or type(digest) is not str
            or not re.fullmatch(r"[0-9a-f]{64}",digest)):
        raise ValueError("custom endpoint unqualified")


class TransportUnqualified(OSError):
    pass


@contextmanager
def pinned_ca(path, digest):
    # Reject ambient libpq overrides; in particular PGHOSTADDR and PGSERVICE
    # can change where credentials go, and GSS can replace TLS.
    if any(key.startswith("PG") and value for key,value in os.environ.items()):
        raise TransportUnqualified("ambient libpq settings unqualified")
    if type(path) is not str or not path.startswith("/") or len(path)>512:
        raise TransportUnqualified("custom CA unqualified")
    with Path(path).open("rb") as source:
        payload=source.read(1024*1024+1)
    if (not payload or len(payload)>1024*1024
            or not hmac.compare_digest(hashlib.sha256(payload).hexdigest(),digest)):
        raise TransportUnqualified("custom CA unqualified")
    # The bytes checked are the bytes provided to libpq, even if a mounted
    # source file changes between validation and connection.
    with NamedTemporaryFile(prefix="wokker-pg-ca-") as snapshot:
        snapshot.write(payload)
        snapshot.flush()
        yield snapshot.name


def require_backend_tls(cur, *, mapping=False):
    cur.execute(TLS_SQL)
    row=cur.fetchone()
    if (row is None or (row.get("ssl") if mapping else row[0]) is not True):
        raise TransportUnqualified("custom backend TLS unqualified")
