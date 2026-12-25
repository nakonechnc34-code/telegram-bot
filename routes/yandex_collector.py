"""Owner-managed, write-only Yandex collector credentials. OFF by default.
No browser credentials/session impersonation, provider calls, target changes,
employee API or Telegram function callable from collector authentication.
"""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
from uuid import UUID,uuid4
from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor,Json
from db import _run
from utils.yandex_db import get_conn
from routes import vendor_reviews as v,yandex_ratings as r
from routes.portal_session import is_portal_same_origin,PORTAL_HOST
from utils.yandex_collector_contract import SCOPES,exact,validate_coverage,validate_count_coverage
from utils.yandex_review_digest import replace_snapshot, selected_service

routes=web.RouteTableDef()
PREFIX="/api/admin/yandex-collectors"
INGEST="/api/internal/yandex-collect"
MAX_BYTES=500000
SCHEMA="wokker_yandex_collector"
LOCK=572440193


class Reject(Exception): pass
class RateLimit(Exception): pass


def enabled():
    return os.getenv("WOKKER_YANDEX_COLLECTOR_ENABLED")=="1"


def owner():
    a,b=v.owner(),r.owner()
    return a if enabled() and a and a==b else None


def transport_secure(request):
    if request.host.lower()!=PORTAL_HOST:return False
    if request.secure:return True
    # Application behind TLS-terminating reverse proxy: only explicitly
    # verified literal peer IPs, never arbitrary client-forwarded headers.
    raw=os.getenv("WOKKER_COLLECTOR_TLS_PROXY_IPS","")
    try:
        trusted={ipaddress.ip_address(x.strip()) for x in raw.split(",") if x.strip()}
        peer=request.transport.get_extra_info("peername") if request.transport else None
        return bool(peer and ipaddress.ip_address(peer[0]) in trusted
                    and request.headers.getall("X-Forwarded-Proto",[])==["https"])
    except (ValueError,TypeError,IndexError):return False


def reply(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store","Pragma":"no-cache"})


def token_digest(ident,secret):
    return hashlib.sha256(("wokker-collector:v1:"+str(ident)+":"+secret).encode()).hexdigest()


def auth_parts(request):
    if (request.headers.getall("Cookie",[]) or request.headers.getall("Origin",[]) or request.headers.getall("X-Token",[])
        or request.query or len(request.headers.getall("Authorization",[]))!=1):
        raise Reject
    raw=request.headers.get("Authorization","")
    m=re.fullmatch(r"WokkerCollector ([0-9a-f-]{36})\.([A-Za-z0-9_-]{43})",raw)
    if not m:raise Reject
    ident,secret=m.groups()
    if str(UUID(ident))!=ident:raise Reject
    return ident,secret


def limits(cur):
    cur.execute("SET LOCAL lock_timeout='2s'")
    cur.execute("SET LOCAL statement_timeout='10s'")
    cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440190,))
    cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440191,))
    cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440192,))
    cur.execute("SELECT pg_advisory_xact_lock(%s)",(LOCK,))


def scope_context(cur,uid,scope):
    if scope not in SCOPES or owner()!=uid:raise Reject
    r.owner_current(cur,uid)
    source,kind=SCOPES[scope]
    if kind=="reviews":
        # Separate operator evidence gates: ratings/digest may run without
        # pretending individual review IDs have been proven.
        if not v.review_ids_verified(source):raise Reject
    cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
    active=cur.fetchall()
    if not active or len(active)>200:raise Reject
    setting=r.setting(cur,uid,True)
    if not setting:raise Reject
    mapping={p["key"]:setting["mapping"].get(p["key"],{}).get(source) for p in active}
    if any(type(x) is not str or not x for x in mapping.values()) or len(set(mapping.values()))!=len(mapping):
        raise Reject
    binding=None
    if kind=="reviews":
        binding=v.lock_binding(cur,uid)
        if not binding or binding["owner_id"]!=uid:raise Reject
        if source=="maps":
            cards={c["restaurant_key"]:c["card_id"] for c in v.registry(cur,require_full=True)}
            if cards!=mapping:raise Reject
    return active,mapping,str(setting["revision"]),binding


def audit(cur,ident,scope,event,count=None):
    cur.execute("""INSERT INTO wokker_yandex_collector.audit(credential_id,scope,event,row_count)
        VALUES(%s,%s,%s,%s)""",(ident,scope,event,count))


def manage(key,uid,op,body):
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        if owner()!=uid:raise Reject
        v.actor(cur,key,uid)
        r.owner_current(cur,uid)
        if op=="scope":
            exact(body)
            return {"allowed":True}
        limits(cur)
        if op=="list":
            exact(body)
            cur.execute("""SELECT credential_id,scope,issued_at,expires_at,revoked_at,last_accepted_at,
                jsonb_array_length(coverage) AS restaurant_count FROM wokker_yandex_collector.credential
                WHERE owner_id=%s ORDER BY issued_at DESC LIMIT 50""",(uid,))
            rows=[{**dict(row),"credential_id":str(row["credential_id"]),
                **{f:row[f].isoformat() if row[f] else None for f in ("issued_at","expires_at","revoked_at","last_accepted_at")}}
                for row in cur.fetchall()]
            return {"credentials":rows}
        if op=="revoke":
            exact(body,"credential_id")
            ident=str(UUID(body["credential_id"]))
            if ident!=body["credential_id"]:raise ValueError
            cur.execute("""UPDATE wokker_yandex_collector.credential SET revoked_at=clock_timestamp()
                WHERE owner_id=%s AND credential_id=%s AND revoked_at IS NULL RETURNING scope""",(uid,ident))
            row=cur.fetchone()
            if not row:raise Reject
            audit(cur,ident,row["scope"],"revoked")
            return {"revoked":True}
        if op!="mint":raise Reject
        exact(body,"scope","ttl_days")
        scope,days=body["scope"],body["ttl_days"]
        if scope not in SCOPES or type(days) is not int or not 1<=days<=30:raise ValueError
        if SCOPES[scope][1]=="reviews" and v.observe_gates_locked(cur):
            db.commit()
            v.actor(cur,key,uid)
            r.owner_current(cur,uid)
            limits(cur)
        active,mapping,rev,binding=scope_context(cur,uid,scope)
        now=datetime.now(timezone.utc)
        ident=str(uuid4());secret=secrets.token_urlsafe(32)
        # One current credential per owner/scope; old token atomically revoked.
        cur.execute("""UPDATE wokker_yandex_collector.credential SET revoked_at=clock_timestamp()
            WHERE owner_id=%s AND scope=%s AND revoked_at IS NULL RETURNING credential_id""",(uid,scope))
        for row in cur.fetchall():audit(cur,str(row["credential_id"]),scope,"rotated")
        expires=now+timedelta(days=days)
        cur.execute("""INSERT INTO wokker_yandex_collector.credential
            (credential_id,owner_id,scope,token_digest,coverage,mapping_revision,binding_revision,source_proof_generation,issued_at,expires_at)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(ident,uid,scope,token_digest(ident,secret),Json(sorted(mapping)),
              rev,str(binding["revision"]) if binding else None,v.proof_context(SCOPES[scope][0])[0] if binding else None,now,expires))
        audit(cur,ident,scope,"minted")
        # Only this explicit owner response contains a token, no list/recovery.
        return {"credential_id":ident,"authorization":"WokkerCollector "+ident+"."+secret,
                "scope":scope,"expires_at":expires.isoformat(),"restaurant_count":len(active),
                "manifest":mapping}


def checked_snapshot(cur,row,scope,body,now):
    exact(body,"coverage","snapshot")
    snapshot=body["snapshot"]
    if type(snapshot) is not dict:raise ValueError
    uid=row["owner_id"]
    active,mapping,rev,binding=scope_context(cur,uid,scope)
    if sorted(mapping)!=row["coverage"] or str(row["mapping_revision"])!=rev:raise Reject
    source,kind=SCOPES[scope]
    if kind=="digest" and "reviews" not in snapshot:
        validate_count_coverage(body["coverage"],mapping,snapshot.get("coverage"))
    else:
        rows=snapshot.get("rows" if kind=="ratings" else "reviews")
        validate_coverage(body["coverage"],mapping,rows)
    if kind=="ratings":
        if snapshot.get("source")!=source:raise Reject
        return r.accept_snapshot(cur,uid,{"mapping_revision":rev,"snapshot":snapshot},now)
    if kind=="digest":
        if os.getenv("WOKKER_VENDOR_REVIEW_AGGREGATE")!="1" or snapshot.get("service")!=selected_service():raise Reject
        result=replace_snapshot(cur,snapshot,active,now)
        return result["total_reviews"]
    if not binding or str(row["binding_revision"])!=str(binding["revision"]):raise Reject
    rev=str(binding["revision"])
    if (not v.allow_sends() or binding["test_state"]!="sent" or not binding["test_receipt"]
        or binding["enabled_at"] is None or not binding[source+"_enabled"]):raise Reject
    # Target collision checked server-side only; never returned or mutable.
    v.target_ok(cur,binding["chat_id"],binding["topic_id"])
    ss=v.source_lock(cur,source,rev)
    if not v.source_armed(source,ss) or str(row.get("source_proof_generation"))!=str(ss.get("proof_generation")):raise Reject
    cards=None if source=="vendor" else {c["card_id"]:c["restaurant_key"] for c in v.registry(cur,require_full=True)}
    return v.accept_snapshot(cur,{"snapshot":snapshot},now,source,cards,binding,ss,rev,str(ss["epoch"]))


def authenticate_row(cur,ident,secret,scope,uid,now):
    cur.execute("""SELECT * FROM wokker_yandex_collector.credential WHERE credential_id=%s FOR UPDATE""",(ident,))
    row=cur.fetchone()
    digest=token_digest(ident,secret)
    expected=row["token_digest"] if row else "0"*64
    valid=hmac.compare_digest(digest,expected)
    if (not valid or not row or row["owner_id"]!=uid or row["scope"]!=scope or row["revoked_at"] is not None
        or not row["issued_at"]<=now<row["expires_at"]):raise Reject
    return row


def ingest(ident,secret,scope,body):
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        uid=owner()
        if not uid or scope not in SCOPES:raise Reject
        limits(cur)
        now=datetime.now(timezone.utc)
        row=authenticate_row(cur,ident,secret,scope,uid,now)
        if SCOPES[scope][1]=="reviews":
            changed=v.observe_gates_locked(cur)
            if changed:
                db.commit()
                if SCOPES[scope][0] in changed:raise Reject
                limits(cur)
                now=datetime.now(timezone.utc)
                if owner()!=uid:raise Reject
                row=authenticate_row(cur,ident,secret,scope,uid,now)
        # Current owner and current configuration checked even on replay.
        active,mapping,rev,binding=scope_context(cur,uid,scope)
        if sorted(mapping)!=row["coverage"] or str(row["mapping_revision"])!=rev or (
            binding is not None and str(row["binding_revision"])!=str(binding["revision"])):raise Reject
        source,kind=SCOPES[scope]
        if kind=="digest" and os.getenv("WOKKER_VENDOR_REVIEW_AGGREGATE")!="1":raise Reject
        if kind=="reviews":
            if (not binding or not v.allow_sends() or binding["test_state"]!="sent" or not binding["test_receipt"]
                or binding["enabled_at"] is None or not binding[source+"_enabled"]):raise Reject
            v.target_ok(cur,binding["chat_id"],binding["topic_id"])
            ss=v.source_lock(cur,source,str(binding["revision"]))
            if not v.source_armed(source,ss) or str(row.get("source_proof_generation"))!=str(ss.get("proof_generation")):raise Reject
        if type(body) is not dict:raise ValueError
        fingerprint=hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()
        if row["last_request_digest"] and hmac.compare_digest(fingerprint,row["last_request_digest"]):
            # Acknowledges prior accepted state only; no reapplication.
            return {"accepted":True,"count":row["last_count"],"replayed":True},200
        if row["last_attempted_at"] and row["last_attempted_at"]>now-timedelta(seconds=15):raise RateLimit
        cur.execute("UPDATE wokker_yandex_collector.credential SET last_attempted_at=%s WHERE credential_id=%s",(now,ident))
        cur.execute("SAVEPOINT collector_payload")
        try:
            count=checked_snapshot(cur,row,scope,body,now)
            if type(count) is not int or not 0<=count<=2000:raise ValueError
            # Optional worker proof is recorded only with its explicit flag.
            # Exact observed stamp binds the accepted collector snapshot;
            # a manual/newer admin snapshot invalidates this equality.
            if SCOPES[scope][1]=="reviews" and os.getenv("WOKKER_VENDOR_REVIEW_WORKER")=="1":
                source=SCOPES[scope][0]
                cur.execute("""INSERT INTO wokker_yandex_collector.alert_proof(source,credential_id,binding_revision,source_epoch,observed_at)
                    SELECT source,%s,binding_revision,epoch,last_checked FROM wokker_vendor_reviews.source_status
                     WHERE source=%s AND last_checked IS NOT NULL
                    ON CONFLICT(source) DO UPDATE SET credential_id=EXCLUDED.credential_id,
                    binding_revision=EXCLUDED.binding_revision,source_epoch=EXCLUDED.source_epoch,observed_at=EXCLUDED.observed_at""",
                    (ident,source))
                if cur.rowcount!=1:raise Reject
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError,v.Conflict,r.Conflict,PermissionError,Reject):
            cur.execute("ROLLBACK TO SAVEPOINT collector_payload")
            cur.execute("RELEASE SAVEPOINT collector_payload")
            audit(cur,ident,scope,"rejected")
            return {"accepted":False,"error":"invalid_or_not_ready"},409
        cur.execute("RELEASE SAVEPOINT collector_payload")
        cur.execute("""UPDATE wokker_yandex_collector.credential SET last_accepted_at=%s,last_request_digest=%s,last_count=%s
            WHERE credential_id=%s""",(now,fingerprint,count,ident))
        audit(cur,ident,scope,"accepted",count)
        return {"accepted":True,"count":count,"replayed":False},200


def pairs(items):
    result={}
    for k,value in items:
        if k in result:raise ValueError
        result[k]=value
    return result


async def input_json(request,limit):
    if request.content_type!="application/json":raise ValueError
    raw=bytearray()
    async for part in request.content.iter_chunked(4096):
        raw.extend(part)
        if len(raw)>limit:raise ValueError
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _v: (_ for _ in ()).throw(ValueError()))


@routes.post(PREFIX+"/{op:scope|list|mint|revoke}")
async def handle_manage(request):
    if not owner():return reply({"error":"unavailable"},404)
    if not transport_secure(request) or not is_portal_same_origin(request):return reply({"error":"forbidden"},403)
    try:
        key,uid=v.request_identity(request)
        body=await input_json(request,20000)
        return reply(await _run(manage,key,uid,request.match_info["op"],body))
    except (Reject,PermissionError):return reply({"error":"forbidden"},403)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):return reply({"error":"invalid_input"},400)
    except (v.Conflict,r.Conflict):return reply({"error":"not_ready"},409)
    except DatabaseError:return reply({"error":"unavailable"},503)


@routes.post(INGEST+"/{scope:vendor_reviews|maps_reviews|vendor_digest|vendor_ratings|maps_ratings}")
async def handle_ingest(request):
    if not owner():return reply({"error":"unavailable"},404)
    if not transport_secure(request):return reply({"error":"forbidden"},403)
    try:
        ident,secret=auth_parts(request)
        body=await input_json(request,MAX_BYTES)
        data,status=await _run(ingest,ident,secret,request.match_info["scope"],body)
        return reply(data,status)
    except (Reject,PermissionError,v.Conflict,r.Conflict):return reply({"error":"forbidden_or_not_ready"},403)
    except RateLimit:return reply({"error":"rate_limited"},429)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):return reply({"error":"invalid_input"},400)
    except DatabaseError:return reply({"error":"unavailable"},503)


@routes.get("/admin-yandex-collector.js")
async def script(_request):
    return web.FileResponse(Path(__file__).resolve().parents[1]/"frontend/admin-yandex-collector.js",
                            headers={"Cache-Control":"no-store"})

# Restricted diagnostic: a genuine observation credential may identify the
# immediate private socket peer for the operator. This never grants trust.
# Do not log request content, forwarded addresses, credentials or public IPs.
_OBSERVATION_TLS_DIAG_SEEN=set()
_OBSERVATION_TLS_LOG=logging.getLogger(__name__)
_OBSERVATION_PRIVATE_NETS=tuple(ipaddress.ip_network(x) for x in
    ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","fc00::/7"))

def observation_tls_rejected(request,cfg,obs):
    if (request.headers.getall("Cookie",[]) or request.headers.getall("Origin",[])
        or request.headers.getall("X-Token",[]) or request.query
        or len(request.headers.getall("Authorization",[]))!=1):
        return
    try:
        obs.authenticate(request.headers.get("Authorization",""),cfg)
    except obs.Reject:
        return
    # The observed address is evidence to verify against deployment topology,
    # never an allowlist update; keep the existing request rejection unchanged.
    peer="unavailable"
    try:
        sock=request.transport.get_extra_info("peername") if request.transport else None
        address=ipaddress.ip_address(sock[0]) if sock else None
        if address is not None:
            peer=str(address) if any(address in net for net in _OBSERVATION_PRIVATE_NETS) else "nonprivate"
    except (ValueError,TypeError,IndexError):
        pass
    entry=(request.host.lower()==PORTAL_HOST,bool(request.secure),peer,
           request.headers.getall("X-Forwarded-Proto",[])==["https"])
    if entry in _OBSERVATION_TLS_DIAG_SEEN or len(_OBSERVATION_TLS_DIAG_SEEN)>=8:
        return
    _OBSERVATION_TLS_DIAG_SEEN.add(entry)
    _OBSERVATION_TLS_LOG.warning("Vendor observation TLS rejected host_ok=%s direct_tls=%s private_peer=%s forwarded_https=%s",*entry)


# Independent order-observation credential and endpoint. No access to other
# collector scopes, raw Telegram targets, or feedback-ID proof.
@routes.post("/api/internal/vendor-order-observation/{op:preflight|snapshot|next|dispatch}")
async def handle_vendor_observation(request):
    from utils import vendor_observation_transport as obs
    try:
        cfg=obs.config()
    except obs.Reject:
        return reply({"error":"unavailable"},404)
    if not transport_secure(request):
        observation_tls_rejected(request,cfg,obs)
        return reply({"error":"forbidden"},403)
    try:
        if (request.headers.getall("Cookie",[]) or request.headers.getall("Origin",[])
            or request.headers.getall("X-Token",[]) or request.query
            or len(request.headers.getall("Authorization",[]))!=1):
            raise obs.Reject
        header=request.headers.get("Authorization","")
        obs.authenticate(header,cfg)
        operation=request.match_info["op"]
        body=await input_json(request,MAX_BYTES if operation=="snapshot" else 36000 if operation=="dispatch" else 128)
        if operation=="preflight":
            exact(body);return reply(await _run(obs.preflight,header))
        if operation=="snapshot":
            return reply(await _run(obs.ingest,header,body))
        if operation=="next":
            exact(body)
            return reply(await _run(obs.next_pending,header))
        return reply(await _run(obs.dispatch,header,body))
    except (obs.Reject,PermissionError,v.Conflict,r.Conflict):
        return reply({"error":"forbidden_or_not_ready"},403)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        return reply({"error":"invalid_input"},400)
    except DatabaseError:
        return reply({"error":"unavailable"},503)
