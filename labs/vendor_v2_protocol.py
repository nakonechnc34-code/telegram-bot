"""STAGED ONLY: durable Vendor V2 protocol core, not application runtime.

No network, source, transport, configuration, scheduler or Telegram integration.
A separately approved sealed V1 transition is required; the lab uses synthetic
seals only, never reads or changes V1. This module cannot activate anything.
"""
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, date, timedelta, timezone
from uuid import UUID

from psycopg2.extras import RealDictCursor


class Reject(Exception):
    pass


PREFIX = "wokker_vendor_v2."
MAX_ROWS = 2000
MAX_IDENTITIES = 200000
MAX_RECEIPTS = 200000
HASH = re.compile(r"[0-9a-f]{64}")
FIELDS = {"review_hash","route_key","revision","rating","display_day","first_seen","proof_sha","proof_state","checked_at"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def signed(key, domain, value):
    if type(key) is not bytes or len(key) < 32:
        raise Reject
    return hmac.new(key, domain.encode() + b"\x00" + canonical(value), hashlib.sha256).hexdigest()


def verify(key, domain, value, signature):
    if type(signature) is not str or not HASH.fullmatch(signature) or not hmac.compare_digest(signed(key,domain,value),signature):
        raise Reject


def stamp(value):
    try:
        if type(value) is not str:raise ValueError
        x = datetime.fromisoformat(value)
        if x.tzinfo is None or x.utcoffset() != timedelta(0):raise ValueError
        return x
    except (ValueError,TypeError,OverflowError):raise Reject from None


def day(value):
    try:
        if type(value) is not str:raise ValueError
        return date.fromisoformat(value)
    except (ValueError,TypeError):raise Reject from None


def valid_hash(value):
    return type(value) is str and HASH.fullmatch(value) is not None


def lock(cur):
    # Narrow staged singleton lock, never touches any V1 lock/state.
    cur.execute("SELECT pg_advisory_xact_lock(76118217, 2)")


def scope(cur, seal, seal_sig, seal_key, now, *, require_active=True):
    """No usable V2 control row or exact sealed transition => fail closed."""
    lock(cur)
    cur.execute("SELECT * FROM "+PREFIX+"control WHERE singleton")
    control=cur.fetchone()
    if not control or not control["boundary"]<now or (require_active and not now<control["until_at"]):raise Reject
    cur.execute("SELECT route_key,revision::text AS revision,chat_id,topic_id FROM "+PREFIX+"route ORDER BY route_key")
    routes=[dict(x) for x in cur.fetchall()]
    if not routes or len(routes)>100 or digest(routes)!=control["route_sha"]:raise Reject
    if type(seal) is not dict or set(seal)!={"owner_id","generation","scope_sha","route_sha","boundary","old_receipt_commitment","occupied","blocked_routes"}:raise Reject
    if type(seal["occupied"]) is not list or len(seal["occupied"])>MAX_IDENTITIES or type(seal["blocked_routes"]) is not list or len(seal["blocked_routes"])>100:raise Reject
    verify(seal_key,"vendor-v2-legacy-seal",seal,seal_sig)
    if (digest(seal)!=control["legacy_seal_sha"] or seal["owner_id"]!=control["owner_id"]
            or seal["generation"]!=str(control["generation"]) or seal["scope_sha"]!=control["scope_sha"]
            or seal["route_sha"]!=control["route_sha"] or stamp(seal["boundary"])!=control["boundary"]
            or not valid_hash(seal["old_receipt_commitment"])):raise Reject
    occupied=seal["occupied"];blocked=seal["blocked_routes"]
    if (type(occupied) is not list or len(occupied)>MAX_IDENTITIES
            or any(type(i) is not list or len(i)!=2 or not valid_hash(i[0]) or not valid_hash(i[1]) for i in occupied)
            or [i[0] for i in occupied]!=sorted(set(i[0] for i in occupied)) or type(blocked) is not list
            or any(type(i) is not str for i in blocked) or blocked!=sorted(set(blocked))
            or not set(blocked)<=set(x["route_key"] for x in routes)):raise Reject
    return dict(control),{r["route_key"]:r for r in routes},dict(occupied),set(blocked)


def ingest(db, packet, packet_sig, source_key, seal, seal_sig, seal_key, now):
    """Storage ACK_V2 after atomic full-snapshot storage; no delivery implication."""
    if type(packet) is not dict or set(packet)!={"version","owner_id","generation","scope_sha","route_sha","observed_at","expires_at","complete","rows"}:raise Reject
    if type(packet["rows"]) is not list or not 1<=len(packet["rows"])<=MAX_ROWS:raise Reject
    verify(source_key,"vendor-v2-source-packet",packet,packet_sig)
    sha=digest(packet)
    with db,db.cursor(cursor_factory=RealDictCursor) as cur:
        c,routes,occupied,_=scope(cur,seal,seal_sig,seal_key,now)
        cur.execute("SELECT 1 FROM "+PREFIX+"source_authority WHERE singleton")
        if cur.fetchone():raise Reject # no synthetic/direct packet path in full-source mode
        at=stamp(packet["observed_at"]);expires=stamp(packet["expires_at"]);rows=packet["rows"]
        if (packet["version"]!=2 or packet["owner_id"]!=c["owner_id"] or packet["generation"]!=str(c["generation"])
                or packet["scope_sha"]!=c["scope_sha"] or packet["route_sha"]!=c["route_sha"] or packet["complete"] is not True
                or not c["boundary"]<at<=now<expires<=min(at+timedelta(minutes=5),c["until_at"])
                or type(rows) is not list or not 1<=len(rows)<=MAX_ROWS):raise Reject
        cur.execute("SELECT 1 FROM "+PREFIX+"storage_receipt WHERE snapshot_sha=%s",(sha,))
        if cur.fetchone():return ("ACK_STORAGE_V2",sha)
        cur.execute("SELECT max(observed_at) AS latest,count(*) AS n FROM "+PREFIX+"storage_receipt")
        last=cur.fetchone()
        if last["n"]>=MAX_RECEIPTS or (last["latest"] is not None and at<=last["latest"]):raise Reject
        seen=set();matched=0;new=[];presence=[]
        for x in rows:
            if type(x) is not dict or set(x)!=FIELDS:raise Reject
            ident=x["review_hash"];route=routes.get(x["route_key"]) if type(x["route_key"]) is str else None
            if (not valid_hash(ident) or ident in seen or not route or x["revision"]!=route["revision"]
                    or type(x["rating"]) is not int or not 1<=x["rating"]<=5
                    or not valid_hash(x["proof_sha"]) or x["proof_state"] not in ("visible","absent","unverified")):raise Reject
            first=stamp(x["first_seen"]);checked=stamp(x["checked_at"]);display=day(x["display_day"])
            if not first<=checked<=at:raise Reject
            seen.add(ident)
            if ident in occupied:
                # Match only in signed sealed legacy collision set. Do not copy
                # legacy row, receipt, state, pending or order into V2.
                if occupied[ident]!=digest([ident,x["route_key"],x["revision"],x["rating"],display.isoformat()]):raise Reject
                matched+=1;continue
            witness=(x["route_key"],x["revision"],x["rating"],display,first)
            cur.execute("SELECT route_key,revision::text AS revision,rating,display_day,first_seen FROM "+PREFIX+"observation WHERE review_hash=%s",(ident,))
            old=cur.fetchone()
            if old and tuple(old.values())!=witness:raise Reject
            if not old:
                if first<=c["boundary"]:raise Reject
                new.append((ident,*witness))
            presence.append((sha,ident,x["proof_sha"],x["proof_state"],checked))
        cur.execute("SELECT count(*) AS n FROM "+PREFIX+"observation")
        if cur.fetchone()["n"]+len(new)>MAX_IDENTITIES:raise Reject
        cur.executemany("INSERT INTO "+PREFIX+"observation VALUES(%s,%s,%s,%s,%s,%s)",new)
        cur.execute("INSERT INTO "+PREFIX+"storage_receipt VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (sha,c["owner_id"],str(c["generation"]),c["scope_sha"],c["route_sha"],at,expires,len(rows),matched))
        cur.executemany("INSERT INTO "+PREFIX+"presence VALUES(%s,%s,%s,%s,%s)",presence)
    return ("ACK_STORAGE_V2",sha)


def claim(db, storage_sha, ident, route_key, route_proof, now, seal, seal_sig, seal_key,
          *, policy_approved, independently_verified, provider_healthy):
    """One exact route-scoped one-shot claim. No source/provider call here.

    A future authenticated worker must establish the explicit policy and both
    independent permission/health booleans. Nothing in this lab does that.
    """
    if (policy_approved is not True or independently_verified is not True or provider_healthy is not True
            or not valid_hash(storage_sha) or not valid_hash(ident)):raise Reject
    with db,db.cursor(cursor_factory=RealDictCursor) as cur:
        c,routes,occupied,blocked=scope(cur,seal,seal_sig,seal_key,now)
        route=routes.get(route_key)
        if not route or route_proof!=route or ident in occupied or route_key in blocked:raise Reject
        cur.execute("SELECT * FROM "+PREFIX+"storage_receipt ORDER BY observed_at DESC LIMIT 1")
        s=cur.fetchone()
        if (not s or s["snapshot_sha"]!=storage_sha or not s["observed_at"]<=now<=s["observed_at"]+timedelta(seconds=225)
                or min(s["expires_at"],c["until_at"])<=now+timedelta(seconds=75)):raise Reject
        cur.execute("SELECT 1 FROM "+PREFIX+"source_authority WHERE singleton")
        full_mode=cur.fetchone() is not None
        if full_mode:
            cur.execute("SELECT 1 FROM "+PREFIX+"full_source_receipt f JOIN "+PREFIX+"source_presence p ON p.snapshot_sha=f.snapshot_sha JOIN "+PREFIX+"source_witness w USING(review_hash) JOIN "+PREFIX+"presence e ON e.snapshot_sha=f.snapshot_sha AND e.review_hash=w.review_hash AND e.proof_sha=p.marker_proof_sha AND e.proof_state=p.marker_state AND e.checked_at=p.marker_checked_at WHERE f.snapshot_sha=%s AND w.review_hash=%s AND p.marker_state IN ('visible','absent')",(storage_sha,ident))
            if not cur.fetchone():raise Reject
        # A previous unresolved V2 claim blocks its own route, not others.
        cur.execute("SELECT 1 FROM "+PREFIX+"claim c LEFT JOIN "+PREFIX+"delivery_result d USING(review_hash) WHERE c.route_key=%s AND (d.state IS NULL OR d.state='unconfirmed') LIMIT 1",(route_key,))
        if cur.fetchone():raise Reject
        cur.execute("SELECT o.*,p.proof_sha,p.proof_state,p.checked_at FROM "+PREFIX+"observation o JOIN "+PREFIX+"presence p USING(review_hash) WHERE o.review_hash=%s AND p.snapshot_sha=%s",(ident,storage_sha))
        x=cur.fetchone()
        if (not x or x["route_key"]!=route_key or str(x["revision"])!=route["revision"]
                or x["display_day"]!=now.astimezone(timezone(timedelta(hours=3))).date()
                or x["proof_state"] not in ("visible","absent")
                or not x["first_seen"]<=x["checked_at"]<=s["observed_at"] or now-x["checked_at"]>timedelta(seconds=225)):raise Reject
        cur.execute("SELECT 1 FROM "+PREFIX+"claim WHERE review_hash=%s",(ident,))
        if cur.fetchone():raise Reject
        ticket=secrets.token_urlsafe(32)
        ts=hashlib.sha256(ticket.encode()).hexdigest()
        cur.execute("INSERT INTO "+PREFIX+"claim VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (ident,storage_sha,route_key,route["revision"],route["chat_id"],route["topic_id"],x["proof_sha"],ts,now))
    # Do not log, persist or transfer this ephemeral capability. Lost ticket
    # means attempted/unresolved forever until separately approved resolution.
    return ticket


def record_outcome(db, ident, ticket, response, now, seal, seal_sig, seal_key,
                   *, provider_response_verified):
    """Only immediate exact provider receipt can confirm; otherwise unknown.

    The caller must pass actual authenticated provider response, not an owner
    link, storage ACK or synthetic inference. No provider adapter is present.
    """
    if type(ticket) is not str or not valid_hash(ident):raise Reject
    with db,db.cursor(cursor_factory=RealDictCursor) as cur:
        _,routes,occupied,_=scope(cur,seal,seal_sig,seal_key,now)
        cur.execute("SELECT * FROM "+PREFIX+"claim WHERE review_hash=%s",(ident,))
        a=cur.fetchone()
        if not a or ident in occupied or not hmac.compare_digest(a["ticket_sha"],hashlib.sha256(ticket.encode()).hexdigest()) or not a["claimed_at"]<=now<=a["claimed_at"]+timedelta(seconds=75):
            raise Reject
        cur.execute("SELECT 1 FROM "+PREFIX+"delivery_result WHERE review_hash=%s",(ident,))
        if cur.fetchone():raise Reject
        route=routes.get(a["route_key"])
        exact=(provider_response_verified is True and route is not None and str(a["revision"])==route["revision"]
               and type(response) is dict and set(response)=={"chat_id","topic_id","message_id"}
               and type(response["chat_id"]) is int and response["chat_id"]==a["chat_id"]
               and type(response["topic_id"]) is int and response["topic_id"]==a["topic_id"]
               and type(response["message_id"]) is int and response["message_id"]>0)
        cur.execute("INSERT INTO "+PREFIX+"delivery_result VALUES(%s,%s,%s,%s,%s,%s)",
                    (ident,"confirmed" if exact else "unconfirmed",a["chat_id"] if exact else None,
                     a["topic_id"] if exact else None,response["message_id"] if exact else None,now))
    return "confirmed" if exact else "unconfirmed"


def exception_counts(db,seal,seal_sig,seal_key,now):
    """Aggregate staged exception state, not an owner endpoint or manual sender."""
    with db,db.cursor(cursor_factory=RealDictCursor) as cur:
        _,routes,_,blocked=scope(cur,seal,seal_sig,seal_key,now)
        cur.execute("""SELECT o.route_key,count(*) FILTER(WHERE a.review_hash IS NULL) AS pending,
            count(*) FILTER(WHERE a.review_hash IS NOT NULL AND d.state IS NULL) AS attempted,
            count(*) FILTER(WHERE d.state='unconfirmed') AS unconfirmed,
            count(*) FILTER(WHERE d.state='confirmed') AS confirmed
            FROM """+PREFIX+"""observation o LEFT JOIN """+PREFIX+"""claim a USING(review_hash)
            LEFT JOIN """+PREFIX+"""delivery_result d USING(review_hash) GROUP BY o.route_key ORDER BY o.route_key""")
        found={x["route_key"]:dict(x) for x in cur.fetchall()}
        return [dict(found.get(k,{"route_key":k,"pending":0,"attempted":0,"unconfirmed":0,"confirmed":0}),legacy_lane_block=k in blocked) for k in sorted(routes)]
