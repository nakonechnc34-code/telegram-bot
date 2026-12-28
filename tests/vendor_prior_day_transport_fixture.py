"""Synthetic-only prior-day proof mTLS consumer. Never imported by production.

Uses the existing loopback reverse snapshot fixture path; no public route,
provider, Telegram, ACK or production DB. Receipt records proof consumption
only, NOT permission to dispatch and NOT confirmed delivery.
"""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import hmac
import socket
import time
import re
import sqlite3

from utils import vendor_periodic_stage as stage, vendor_prior_day_proof as prior
from utils import vendor_reverse_snapshot as wire

VERSION="wokker-fixture-prior-proof-bundle-v1"


def pack(before,after,proof):
    values=[wire.decode(x) for x in (before,after,proof)]
    if any(wire.encode(v)!=x for v,x in zip(values,(before,after,proof))):
        raise wire.PullError("noncanonical_body")
    return wire.encode(dict(version=VERSION,before=values[0],after=values[1],proof=values[2]))


def unpack(raw):
    value=wire.decode(raw)
    if (type(value) is not dict or set(value)!={"version","before","after","proof"}
            or value["version"]!=VERSION or wire.encode(value)!=raw):
        raise wire.PullError("invalid_body")
    return tuple(wire.encode(value[k]) for k in ("before","after","proof"))


class ProofClient(wire.FixtureClient):
    """Dedicated loopback GET; pin server leaf in addition to CA + IP SAN."""
    def __init__(self,port,context,server_fingerprint):
        super().__init__(port,context)
        if type(server_fingerprint) is not str or wire.HASH.fullmatch(server_fingerprint) is None:
            raise wire.PullError("invalid_tls_config")
        self.server_fingerprint=server_fingerprint

    def bundle(self):
        deadline=time.monotonic()+12
        def remaining():
            left=deadline-time.monotonic()
            if left<=0:raise TimeoutError
            return min(left,4)
        try:
            with socket.create_connection((wire.HOST,self.port),timeout=remaining()) as tcp:
                tcp.settimeout(remaining())
                with self.context.wrap_socket(tcp,server_hostname=wire.HOST) as conn:
                    cert=conn.getpeercert(binary_form=True)
                    if not cert or not hmac.compare_digest(sha256(cert).hexdigest(),self.server_fingerprint):
                        raise wire.PullError("pin_mismatch")
                    request=(f"GET {wire.GET_PATH} HTTP/1.1\r\nHost: {wire.HOST}:{self.port}\r\n"
                             "Accept: application/json\r\nConnection: close\r\n\r\n")
                    conn.settimeout(remaining())
                    conn.sendall(request.encode("ascii"))
                    data=b""
                    while b"\r\n\r\n" not in data:
                        conn.settimeout(remaining())
                        chunk=conn.recv(4096)
                        if not chunk:raise wire.PullError("invalid_response")
                        data+=chunk
                        if b"\r\n\r\n" not in data and len(data)>4096:raise wire.PullError("invalid_response")
                    head,_,raw=data.partition(b"\r\n\r\n")
                    if len(head)>4096:raise wire.PullError("invalid_response")
                    lines=head.split(b"\r\n")
                    if lines[0] not in (b"HTTP/1.1 200 OK",b"HTTP/1.0 200 OK"):
                        raise wire.PullError("invalid_response")
                    seen={}
                    for line in lines[1:]:
                        name,sep,value=line.partition(b":")
                        name=name.lower()
                        if not sep or name in seen:raise wire.PullError("invalid_response")
                        seen[name]=value.strip()
                    length=seen.get(b"content-length",b"")
                    if (seen.get(b"content-type")!=b"application/json" or b"transfer-encoding" in seen
                            or not re.fullmatch(rb"[1-9][0-9]{0,5}",length)
                            or int(length)>wire.MAX_BODY):
                        raise wire.PullError("invalid_response")
                    expected=int(length)
                    while len(raw)<=expected:
                        conn.settimeout(remaining())
                        chunk=conn.recv(min(65536,expected-len(raw)+1))
                        if not chunk:break
                        raw+=chunk
                    if len(raw)!=expected:raise wire.PullError("invalid_response")
                    return raw
        except wire.PullError:raise
        except (OSError,ValueError):
            raise wire.PullError("transport_unconfirmed") from None

    # Deliberately disable inherited snapshot and acknowledgement entry points.
    def snapshot(self):raise wire.PullError("fixture_only_bundle")
    def acknowledge(self,digest):raise wire.PullError("no_ack")
    def _call(self,*args,**kwargs):raise wire.PullError("no_other_method")


class ReceiptLedger:
    """Isolated SQLite proof receipt, not shared production claim locking."""
    def __init__(self,path):
        self.path=path
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("""CREATE TABLE IF NOT EXISTS fixture_prior_receipt(
                receipt_id TEXT PRIMARY KEY,manifest_sha TEXT NOT NULL UNIQUE,
                proof_sha TEXT NOT NULL UNIQUE,observation_hash TEXT NOT NULL UNIQUE,
                origin_sha TEXT NOT NULL,before_sha TEXT NOT NULL,after_sha TEXT NOT NULL)""")

    def consume(self,receipt_id,candidate,revalidate):
        try:
            with closing(sqlite3.connect(self.path,timeout=5)) as db,db:
                db.execute("BEGIN IMMEDIATE")
                if not revalidate():raise wire.PullError("authority_changed")
                db.execute("""INSERT INTO fixture_prior_receipt
                    VALUES (?,?,?,?,?,?,?)""",(receipt_id,candidate["manifest_sha256"],
                    candidate["proof_sha256"],candidate["observation_hash"],
                    candidate["origin_receipt_sha256"],candidate["before_sha256"],candidate["after_sha256"]))
                # Failure after insert must rollback before returning.
                if not revalidate():raise wire.PullError("authority_changed")
            return {"state":"proof_consumed","proof_sha256":candidate["proof_sha256"]}
        except sqlite3.IntegrityError:
            raise wire.PullError("proof_already_consumed") from None

    def count(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT count(*) FROM fixture_prior_receipt").fetchone()[0]


def consume(client,ledger,raw_manifest,authority,clock):
    """One GET, strict proof parse, durable one-use receipt. No automatic retry.

    Independent authority must supply the actual approved manifest SHA and
    current source scope to the receiver. This harness only supplies synthetic
    fixtures; it cannot attest an actual owner or current DB eligibility.
    """
    if not prior.enabled():return {"state":"disabled"}
    if type(client) is not ProofClient or type(ledger) is not ReceiptLedger:
        raise wire.PullError("invalid_fixture")
    initial=deepcopy(authority())
    if not isinstance(initial,dict) or set(initial)!={"pins","grant","owner","route","base_sha",
                                                      "mapping","stable_key","expected_manifest_sha256"}:
        raise wire.PullError("invalid_authority")
    if sha256(raw_manifest).hexdigest()!=initial["expected_manifest_sha256"]:
        raise wire.PullError("manifest_changed")
    # Validate owner/route/lease before connecting; parse revalidates afterwards.
    g,_,_=prior._manifest(raw_manifest,initial["pins"],initial["grant"],initial["owner"],
          initial["route"],initial["base_sha"],initial["mapping"],clock())
    if authority()!=initial:raise wire.PullError("authority_changed")
    raw=client.bundle()
    before,after,proof=unpack(raw)
    if authority()!=initial:raise wire.PullError("authority_changed")
    candidate=prior.parse(proof,raw_manifest,before,after,stamp=clock(),**initial)
    def revalidate():
        if authority()!=initial or not prior.enabled():return False
        return candidate==prior.parse(proof,raw_manifest,before,after,stamp=clock(),**initial)
    return ledger.consume(g["receipt"],candidate,revalidate)
