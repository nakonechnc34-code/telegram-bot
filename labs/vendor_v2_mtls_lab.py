"""STAGED ONLY: distinct loopback V2 mTLS source lease / storage ACK protocol.

No production bind, source browser, V1 receipt, app worker or provider sender.
Only the fake source harness uses this module; actual deployment is not present.
"""
import base64
import hashlib
import hmac
import http.client
import json
from http.server import BaseHTTPRequestHandler
import re
import sqlite3
import ssl
import threading
from contextlib import contextmanager,closing
from datetime import timedelta

from psycopg2.extras import RealDictCursor
from labs import vendor_v2_protocol as v2, vendor_v2_source_contract as source
from labs import vendor_v2_full_storage as storage
from scripts import vendor_reverse_tls_listener as tls
from utils import vendor_reverse_snapshot as wire

HOST="127.0.0.1"
LEASE_PATH="/vendor-v2-lab/source-lease"
STORAGE_ACK_PATH="/vendor-v2-lab/storage-ack"
MAX_LEASE=2*4*((wire.MAX_BODY+2)//3)+4096
MAX_ACK=4096
LEASE_FIELDS={"version","owner_id","generation","scope_sha","route_map_sha","source_pins","proof_epoch",
              "observed_at","expires_at","source_snapshot_sha","partial_sha","snapshot_b64","partial_b64"}


class TransportRejected(Exception):
    pass


def _sha(raw):return hashlib.sha256(raw).hexdigest()


def _encode(value,limit):
    try:raw=json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode("ascii")
    except (ValueError,TypeError,RecursionError):raise TransportRejected from None
    if not 1<=len(raw)<=limit:raise TransportRejected
    return raw


def _body(key,domain,value):
    return _encode({"payload":value,"signature":v2.signed(key,domain,value)},MAX_LEASE if domain=="vendor-v2-lab-lease" else MAX_ACK)


def _signed_body(raw,limit,key,domain):
    try:
        value=wire.decode(raw,limit=limit)
        if type(value) is not dict or set(value)!={"payload","signature"} or _encode(value,limit)!=raw:raise ValueError
        if type(value["payload"]) is not dict:raise ValueError
        v2.verify(key,domain,value["payload"],value["signature"])
        return value["payload"]
    except (ValueError,v2.Reject,wire.PullError):raise TransportRejected from None


def make_lease(raw_snapshot,raw_partial,*,source_key,owner,generation,scope_sha,route_map_sha,pins,proof_epoch,expires_at):
    """Test-source lease envelope; raw data stays in protected TLS only."""
    if not 1<=len(raw_snapshot)<=wire.MAX_BODY or not 1<=len(raw_partial)<=wire.MAX_BODY:raise TransportRejected
    try:snap=wire.parse(raw_snapshot,pins)
    except wire.PullError:raise TransportRejected from None
    payload={"version":"vendor-v2-lab-lease-v1","owner_id":owner,"generation":generation,"scope_sha":scope_sha,
             "route_map_sha":route_map_sha,"source_pins":list(pins),"proof_epoch":proof_epoch,
             "observed_at":snap.observation["observed_at"],"expires_at":expires_at.isoformat(),
             "source_snapshot_sha":_sha(raw_snapshot),"partial_sha":_sha(raw_partial),
             "snapshot_b64":base64.b64encode(raw_snapshot).decode("ascii"),
             "partial_b64":base64.b64encode(raw_partial).decode("ascii")}
    return _body(source_key,"vendor-v2-lab-lease",payload)


def _parse_lease(raw,source_key,now):
    p=_signed_body(raw,MAX_LEASE,source_key,"vendor-v2-lab-lease")
    try:
        if set(p)!=LEASE_FIELDS or p["version"]!="vendor-v2-lab-lease-v1":raise ValueError
        at=v2.stamp(p["observed_at"]);expires=v2.stamp(p["expires_at"])
        if not at<=now<expires<=at+timedelta(minutes=5):raise ValueError
        decoded=[]
        for field,digest in (("snapshot_b64","source_snapshot_sha"),("partial_b64","partial_sha")):
            value=p[field]
            if type(value) is not str or len(value)>4*((wire.MAX_BODY+2)//3):raise ValueError
            item=base64.b64decode(value,validate=True)
            if not 1<=len(item)<=wire.MAX_BODY or base64.b64encode(item).decode("ascii")!=value or _sha(item)!=p[digest]:raise ValueError
            decoded.append(item)
        if type(p["source_pins"]) is not list:raise ValueError
        snap=wire.parse(decoded[0],tuple(p["source_pins"]))
        if snap.observation["observed_at"]!=p["observed_at"]:raise ValueError
        return p,decoded[0],decoded[1]
    except (ValueError,TypeError,v2.Reject,wire.PullError):raise TransportRejected from None


def _ack_payload(lease_raw,p,storage_sha):
    if not v2.valid_hash(storage_sha):raise TransportRejected
    return {"version":"vendor-v2-lab-storage-ack-v1","state":"stored_only","owner_id":p["owner_id"],
            "generation":p["generation"],"scope_sha":p["scope_sha"],"lease_sha":_sha(lease_raw),
            "source_snapshot_sha":p["source_snapshot_sha"],"partial_sha":p["partial_sha"],"storage_sha":storage_sha}


def _reply(source_key,ack):
    return _body(source_key,"vendor-v2-lab-ack-reply",{"version":"vendor-v2-lab-storage-ack-reply","state":"stored_acknowledged",
                     "lease_sha":ack["lease_sha"],"storage_sha":ack["storage_sha"]})


class SourceSlot:
    """Fake source durable ACK ledger, distinct from any V1 path/state."""
    def __init__(self,path,raw,source_key,ack_key,clock):
        self.path=path;self.raw=raw;self.source_key=source_key;self.ack_key=ack_key;self.clock=clock
        _parse_lease(raw,source_key,clock())
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("CREATE TABLE IF NOT EXISTS v2_storage_ack(lease_sha TEXT PRIMARY KEY,storage_sha TEXT NOT NULL,ack_sha TEXT NOT NULL)")
    def lease(self):
        _parse_lease(self.raw,self.source_key,self.clock())
        return self.raw
    def acknowledge(self,raw):
        p,_,_=_parse_lease(self.raw,self.source_key,self.clock())
        ack=_signed_body(raw,MAX_ACK,self.ack_key,"vendor-v2-lab-storage-ack")
        if ack!=_ack_payload(self.raw,p,ack.get("storage_sha")):raise TransportRejected
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("BEGIN IMMEDIATE")
            prior=db.execute("SELECT storage_sha,ack_sha FROM v2_storage_ack WHERE lease_sha=?",(ack["lease_sha"],)).fetchone()
            expected=(ack["storage_sha"],_sha(raw))
            if prior is not None and prior!=expected:raise TransportRejected
            if prior is None:db.execute("INSERT INTO v2_storage_ack VALUES(?,?,?)",(ack["lease_sha"],*expected))
        return _reply(self.source_key,ack)
    def receipts(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT lease_sha,storage_sha,ack_sha FROM v2_storage_ack ORDER BY lease_sha").fetchall()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,status,data):
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers();self.wfile.write(data)
    def permitted(self):
        return self.headers.get_all("Host")==[f"{HOST}:{self.server.server_port}"] and self.headers.get("Transfer-Encoding") is None
    def do_GET(self):
        if not self.permitted() or self.path!=LEASE_PATH or self.headers.get_all("Content-Length") not in (None,["0"]):
            self.send(404,b"{}");return
        try:self.send(200,self.server.slot.lease())
        except TransportRejected:self.send(409,b"{}")
    def do_POST(self):
        lengths=self.headers.get_all("Content-Length")
        if (not self.permitted() or self.path!=STORAGE_ACK_PATH or self.headers.get_all("Content-Type")!=["application/json"]
                or lengths is None or len(lengths)!=1 or not re.fullmatch(r"[1-9][0-9]{0,3}",lengths[0]) or int(lengths[0])>MAX_ACK):
            self.send(404,b"{}");return
        try:
            raw=self.rfile.read(int(lengths[0]))
            if len(raw)!=int(lengths[0]):raise TransportRejected
            result=self.server.slot.acknowledge(raw)
            if self.server.drop_after_ack:
                self.close_connection=True;return
            self.send(200,result)
        except TransportRejected:self.send(409,b"{}")


@contextmanager
def serve(slot,ctx,client_pin):
    if (not isinstance(ctx,ssl.SSLContext) or ctx.protocol!=ssl.PROTOCOL_TLS_SERVER
            or ctx.verify_mode!=ssl.CERT_REQUIRED or ctx.minimum_version<ssl.TLSVersion.TLSv1_2
            or ctx.keylog_filename is not None or not v2.valid_hash(client_pin)):raise TransportRejected
    with tls.Server((HOST,0),ctx,HOST,client_pin) as server:
        server.RequestHandlerClass=Handler;server.slot=slot;server.drop_after_ack=False
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:yield server
        finally:server.shutdown();thread.join(5)


def exchange(port,ctx,server_pin,method,path,body=None):
    if (type(port) is not int or not 1<=port<=65535 or not isinstance(ctx,ssl.SSLContext)
            or ctx.protocol!=ssl.PROTOCOL_TLS_CLIENT or ctx.verify_mode!=ssl.CERT_REQUIRED
            or not ctx.check_hostname or ctx.minimum_version<ssl.TLSVersion.TLSv1_2 or ctx.keylog_filename is not None
            or not v2.valid_hash(server_pin) or (method,path) not in (("GET",LEASE_PATH),("POST",STORAGE_ACK_PATH))):
        raise TransportRejected
    if (method=="GET" and body is not None) or (method=="POST" and (type(body) is not bytes or not 1<=len(body)<=MAX_ACK)):
        raise TransportRejected
    conn=http.client.HTTPSConnection(HOST,port,context=ctx,timeout=4)
    try:
        conn.connect()
        if not hmac.compare_digest(_sha(conn.sock.getpeercert(binary_form=True)),server_pin):raise TransportRejected
        headers={"Accept":"application/json","Connection":"close","Host":f"{HOST}:{port}"}
        if body is not None:headers.update({"Content-Type":"application/json","Content-Length":str(len(body))})
        conn.request(method,path,body=body,headers=headers)
        response=conn.getresponse();fields={}
        for name,value in response.getheaders():
            name=name.lower()
            if name in fields:raise TransportRejected
            fields[name]=value
        length=fields.get("content-length","");limit=MAX_LEASE if method=="GET" else MAX_ACK
        if (response.status!=200 or fields.get("content-type")!="application/json" or "transfer-encoding" in fields
                or not re.fullmatch(r"[1-9][0-9]{0,6}",length) or int(length)>limit):raise TransportRejected
        raw=response.read(int(length)+1)
        if len(raw)!=int(length):raise TransportRejected
        return raw
    except (OSError,ssl.SSLError,http.client.HTTPException):raise TransportRejected from None
    finally:conn.close()


def _known(db,seal,seal_sig,seal_key,now):
    with db,db.cursor(cursor_factory=RealDictCursor) as cur:
        _,_,occupied,_=v2.scope(cur,seal,seal_sig,seal_key,now)
        cur.execute("SELECT review_hash,witness_sha FROM "+v2.PREFIX+"source_witness ORDER BY review_hash LIMIT %s",(v2.MAX_IDENTITIES+1,))
        rows=cur.fetchall()
        if len(rows)>v2.MAX_IDENTITIES:raise v2.Reject
        return occupied,{x["review_hash"]:x["witness_sha"] for x in rows}


def _recover(db,packet,sign_key,seal,seal_sig,seal_key,now):
    """Exact committed full receipt on reconnect; never synthesize an ACK."""
    with db,db.cursor(cursor_factory=RealDictCursor) as cur:
        c,_,_,_=v2.scope(cur,seal,seal_sig,seal_key,now)
        cur.execute("SELECT * FROM "+v2.PREFIX+"source_authority WHERE singleton")
        a=cur.fetchone()
        if (not a or packet["owner_id"]!=c["owner_id"] or packet["generation"]!=str(c["generation"]) or packet["source_scope"]!=c["scope_sha"]
                or a["sign_key_sha"]!=_sha(sign_key) or a["route_map_sha"]!=packet["route_map_sha"]
                or str(a["proof_epoch"])!=packet["proof_epoch"]
                or [str(a[k]) for k in ("source_generation","source_binding","source_mapping")]!=packet["source_pins"]):
            raise v2.Reject
        cur.execute("SELECT f.*,s.owner_id,s.generation,s.scope_sha,s.route_sha,s.observed_at,s.expires_at,s.visible_total FROM "+v2.PREFIX+"full_source_receipt f JOIN "+v2.PREFIX+"storage_receipt s USING(snapshot_sha) WHERE f.source_snapshot_sha=%s",(packet["source_snapshot_sha"],))
        row=cur.fetchone()
        if not row:return None
        if (row["owner_id"]!=c["owner_id"] or str(row["generation"])!=str(c["generation"]) or row["scope_sha"]!=c["scope_sha"]
                or row["route_sha"]!=c["route_sha"] or row["partial_proof_sha"]!=packet["partial_proof_sha"]
                or row["observed_at"]!=v2.stamp(packet["observed_at"]) or row["expires_at"]!=v2.stamp(packet["expires_at"])
                or row["visible_total"]!=packet["visible_total"]
                or row["qualified_count"]+row["unqualified_count"]+row["legacy_matches"]!=row["visible_total"]):
            raise v2.Reject
        cur.execute("SELECT w.review_hash,w.witness_sha,w.short_order_ref,p.marker_first_seen,p.marker_checked_at,p.marker_proof_sha,p.marker_state,p.marker_reason FROM "+v2.PREFIX+"source_presence p JOIN "+v2.PREFIX+"source_witness w USING(review_hash) WHERE p.snapshot_sha=%s ORDER BY w.review_hash",(row["snapshot_sha"],))
        persisted={x["review_hash"]:(x["witness_sha"],x["short_order_ref"],x["marker_first_seen"],x["marker_checked_at"],x["marker_proof_sha"],x["marker_state"],x["marker_reason"]) for x in cur.fetchall()}
        expected={};legacy_matches=0
        for item in packet["witnesses"]:
            if item["classification"]=="legacy_match":legacy_matches+=1;continue
            marker=item["marker"]
            marker_values=(v2.stamp(marker["first_seen"]),v2.stamp(marker["checked_at"]),marker["proof_sha"],marker["proof_state"],marker["reason"]) if marker is not None else (None,None,None,None,None)
            expected[item["review_hash"]]=(item["witness_sha"],item["short_order_ref"],*marker_values)
        if persisted!=expected or legacy_matches!=row["legacy_matches"] or len(persisted)+legacy_matches!=row["visible_total"]:raise v2.Reject
        return row["snapshot_sha"]


def pull_store(db,port,ctx,server_pin,*,source_key,ack_key,seal,seal_sig,seal_key,
               expected_pins,mapping,stable_key,privacy_key,sign_key,owner,generation,expected_scope,
               route_map,expected_route_map_sha,proof_epoch,grant_from,grant_until,boundary,now,source_authorized=False):
    """Actual loopback TLS -> exact parser -> durable PG17 receipt -> V2 ACK."""
    if source_authorized is not True:raise TransportRejected
    lease_raw=exchange(port,ctx,server_pin,"GET",LEASE_PATH)
    p,raw_snapshot,raw_partial=_parse_lease(lease_raw,source_key,now)
    if (p["owner_id"]!=owner or p["generation"]!=generation or p["scope_sha"]!=expected_scope
            or p["route_map_sha"]!=expected_route_map_sha or p["source_pins"]!=list(expected_pins)
            or p["proof_epoch"]!=proof_epoch):raise TransportRejected
    legacy,known=_known(db,seal,seal_sig,seal_key,now)
    candidate=source.build_contract(raw_snapshot,raw_partial,expected_pins=expected_pins,mapping=mapping,
        stable_key=stable_key,privacy_key=privacy_key,sign_key=sign_key,owner=owner,generation=generation,
        expected_scope=expected_scope,route_map=route_map,expected_route_map_sha=expected_route_map_sha,
        proof_epoch=proof_epoch,grant_from=grant_from,grant_until=grant_until,boundary=boundary,
        lease_until=v2.stamp(p["expires_at"]),now=now,legacy_witnesses=legacy,known_v2_witnesses=known,
        source_authorized=True)
    packet=candidate["packet"]
    stored=_recover(db,packet,sign_key,seal,seal_sig,seal_key,now)
    if stored is None:
        status,stored=storage.ingest_full(db,packet,candidate["signature"],sign_key,seal,seal_sig,seal_key,now)
        if status!="ACK_STORAGE_V2":raise TransportRejected
    # Reconnect may change derived classification new->known. Only actual
    # committed exact source receipt is reused, not a recalculated digest.
    ack=_ack_payload(lease_raw,p,stored)
    response=exchange(port,ctx,server_pin,"POST",STORAGE_ACK_PATH,_body(ack_key,"vendor-v2-lab-storage-ack",ack))
    if response!=_reply(source_key,ack):raise TransportRejected
    return ("ACK_STORAGE_V2",stored)
