"""Separate owner-bound transport for order observations, never feedback IDs."""
from datetime import datetime,timedelta,timezone
import hashlib
import hmac
import json
import os
import re
from uuid import UUID
from psycopg2.extras import RealDictCursor
from routes import vendor_reviews as v,yandex_ratings as r
from utils.yandex_db import get_conn
from utils.yandex_ui_poll import vendor_all_order_window
from utils.vendor_observation_outbox import render, clean_comment
from utils.yandex_collector_contract import stable_hash

class Reject(Exception): pass
SCHEMA="wokker_vendor_reviews"
TOKEN_RE=re.compile(r"WokkerVendorObservation ([A-Za-z0-9_-]{43})")
HASH_RE=re.compile(r"[0-9a-f]{64}")

def config(env=None):
    e=os.environ if env is None else env
    if any(e.get(k)!="1" for k in ("WOKKER_VENDOR_OBSERVATION_ENABLED","WOKKER_VENDOR_OBSERVATION_SOURCE_ALLOWED")):
        raise Reject
    try:
        g,b,m=(e[k] for k in ("WOKKER_VENDOR_OBSERVATION_GENERATION","WOKKER_VENDOR_OBSERVATION_BINDING","WOKKER_VENDOR_OBSERVATION_MAPPING"))
        if any(str(UUID(x))!=x for x in (g,b,m)):raise Reject
        digest=e["WOKKER_VENDOR_OBSERVATION_TOKEN_SHA256"]
        key=e["WOKKER_VENDOR_OBSERVATION_HMAC_KEY"]
        if not HASH_RE.fullmatch(digest) or not HASH_RE.fullmatch(key):raise Reject
        return g,b,m,digest,bytes.fromhex(key)
    except (ValueError,TypeError,KeyError):raise Reject from None

def authenticate(header,cfg):
    match=TOKEN_RE.fullmatch(header or "")
    digest=hashlib.sha256(match.group(1).encode()).hexdigest() if match else "0"*64
    if not match or not hmac.compare_digest(digest,cfg[3]):raise Reject

def locked_context(cur,cfg):
    # Same lock order as reviews/ratings. The configured owner and destination
    # are live checks, not claims supplied by the collector.
    cur.execute("SET LOCAL lock_timeout='2s'")
    cur.execute("SET LOCAL statement_timeout='10s'")
    for lock in (572440190,572440191,572440192,572440193):
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(lock,))
    uid=v.owner()
    if not uid or uid!=r.owner() or v.review_ids_verified("vendor"):raise Reject
    r.owner_current(cur,uid)
    b=v.lock_binding(cur,uid,cfg[1])
    if not b or b["test_state"]!="sent" or not b["test_receipt"] or not b["vendor_enabled"]:
        raise Reject
    v.target_ok(cur,b["chat_id"],b["topic_id"])
    setting=r.setting(cur,uid,True)
    if not setting or str(setting["revision"])!=cfg[2]:raise Reject
    cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
    active=cur.fetchall()
    if not active or len(active)>200:raise Reject
    names={x["key"]:x["name"] for x in active}
    mapping={k:setting["mapping"].get(k,{}).get("vendor") for k in names}
    if any(type(x) is not str or not x for x in mapping.values()) or len(set(mapping.values()))!=len(mapping):
        raise Reject
    delivery=v.observation_delivery_territory(cur,b)
    if not delivery["ready"]:raise Reject
    allowed={p["key"] for p in delivery["points"]}
    if not allowed or not allowed.issubset(names):raise Reject
    return uid,b,mapping,names,allowed

def expected_scope(mapping,key):
    return stable_hash(key,"vendor","visible-order-all-scope",hashlib.sha256(json.dumps(mapping,sort_keys=True,ensure_ascii=True).encode()).hexdigest())

def _feed(cur):
    cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_feed WHERE singleton FOR UPDATE")
    return cur.fetchone()

def check_feed(feed,uid,cfg,scope=None):
    if not feed or feed["owner_id"]!=uid or str(feed["generation"])!=cfg[0] or str(feed["binding_revision"])!=cfg[1] or str(feed["mapping_revision"])!=cfg[2] or (scope is not None and feed["scope"]!=scope):
        raise Reject

def preflight(header):
    """Authenticate and check current pinned context; no queue or provider access.

    Deliberately independent of WOKKER_VENDOR_OBSERVATION_SEND: operators
    can prove the protected receiver before enabling delivery. The usual
    configuration, owner, binding, mapping and territory gates all remain.
    """
    cfg=config();authenticate(header,cfg)
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        locked_context(cur,cfg)
        if config()!=cfg:raise Reject
        return {"state":"ready"}


def ingest(header,observation,now=None):
    return _ingest(header,observation,now)


def ingest_pull(header,observation,pins,now=None):
    """Internal pull adapter. Only an exact current replay earns another ACK.

    No public route, startup worker or source authorization is added here.
    Caller must independently establish the dedicated authenticated TLS peer.
    The ordinary push API remains strict on equal timestamps.
    """
    if type(pins) is not tuple or len(pins)!=3:
        raise Reject
    return _ingest(header,observation,now,pins)


def ingest_pull_baseline(header,observation,pins,authorize,now=None):
    """First supervised transfer only; no existing feed writes or pending rows."""
    if type(pins) is not tuple or len(pins)!=3 or not callable(authorize):
        raise Reject
    return _ingest(header,observation,now,pins,authorize)


def _baseline_authorized(authorize):
    return authorize is None or (os.getenv("WOKKER_VENDOR_OBSERVATION_SEND")=="0" and authorize() is True)


def _ingest(header,observation,now,pull_pins=None,baseline_authorize=None):
    cfg=config();authenticate(header,cfg)
    if pull_pins is not None and pull_pins!=cfg[:3]:raise Reject
    if not _baseline_authorized(baseline_authorize):raise Reject
    now=now or datetime.now(timezone.utc)
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        uid,b,mapping,names,allowed=locked_context(cur,cfg)
        snapshot=vendor_all_order_window(mapping,observation,now,cfg[4])
        rows=snapshot["order_observations"]
        if any(x[2] is None for x in rows.values()):raise Reject
        at=snapshot["observed_at"];day=snapshot["window"][1];scope=snapshot["scope"]
        feed=_feed(cur)
        if baseline_authorize is not None:
            # Refuse an orphaned queue, or any previous notification state.
            cur.execute("SELECT 1 FROM wokker_vendor_reviews.order_observation_seen" +
                        (" WHERE state<>'baseline'" if feed else "") + " LIMIT 1")
            if cur.fetchone():raise Reject
        if feed:
            check_feed(feed,uid,cfg,scope)
            if pull_pins is not None and at==feed["observed_at"]:
                # An ACK can be lost after the DB commit. Compare the entire
                # current normalized visible set under the same feed/ACL locks.
                # Dispatch only changes state/receipt, not these witness fields.
                if feed["display_day"].isoformat()!=day:raise Reject
                cur.execute("""SELECT observation_hash,restaurant_key,display_day,rating,state
                  FROM wokker_vendor_reviews.order_observation_seen WHERE visible LIMIT 200""")
                visible=cur.fetchall()
                if len(visible)>=200:raise Reject
                current={x["observation_hash"]:(x["restaurant_key"],x["display_day"].isoformat(),x["rating"]) for x in visible}
                if (current!=rows or config()!=cfg or not _baseline_authorized(baseline_authorize)
                    or (baseline_authorize is not None and any(x["state"]!="baseline" for x in visible))):raise Reject
                return {"state":"accepted"}
            if (baseline_authorize is not None or at<=feed["observed_at"]
                or at<feed["observed_at"]+timedelta(seconds=15)):raise Reject
        baseline=not feed or feed["display_day"].isoformat()!=day
        if not feed:
            cur.execute("""INSERT INTO wokker_vendor_reviews.order_observation_feed
                (singleton,owner_id,generation,binding_revision,mapping_revision,scope,display_day,observed_at)
                VALUES(true,%s,%s,%s,%s,%s,%s,%s)""",(uid,cfg[0],cfg[1],cfg[2],scope,day,at))
        if baseline:
            cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen
                SET state='suppressed',order_number=NULL WHERE state='pending'""")
        orders={stable_hash(cfg[4],"vendor",x["source_key"],"all-order-observation:"+x["visible_order_number"]):x["visible_order_number"] for x in observation["rows"]}
        cur.execute("SELECT count(*) AS n FROM wokker_vendor_reviews.order_observation_seen")
        if cur.fetchone()["n"]+len(rows)>200000:raise Reject
        queued=0
        # No history deletion or retry; only the full visible snapshot refreshes visibility.
        cur.execute("UPDATE wokker_vendor_reviews.order_observation_seen SET visible=false WHERE visible")
        for ident,(restaurant,group,rating) in rows.items():
            state="pending" if not baseline and group==day and restaurant in allowed and v.eligible(b,rating) else "baseline"
            cur.execute("""INSERT INTO wokker_vendor_reviews.order_observation_seen
                (observation_hash,restaurant_key,display_day,rating,first_seen,visible,state,order_number)
                VALUES(%s,%s,%s,%s,%s,true,%s,%s) ON CONFLICT(observation_hash) DO NOTHING""",
                (ident,restaurant,group,rating,at,state,orders[ident] if state=="pending" else None))
            if cur.rowcount==1:
                queued+=state=="pending"
            else:
                cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen SET
                    state=CASE WHEN state='pending' AND (restaurant_key<>%s OR display_day<>%s OR rating<>%s) THEN 'suppressed' ELSE state END,
                    order_number=CASE WHEN state='pending' AND (restaurant_key<>%s OR display_day<>%s OR rating<>%s) THEN NULL ELSE order_number END,
                    restaurant_key=%s,display_day=%s,rating=%s,visible=true WHERE observation_hash=%s""",
                    (restaurant,group,rating,restaurant,group,rating,restaurant,group,rating,ident))
        cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen SET state='suppressed',order_number=NULL
                       WHERE state='pending' AND (NOT visible OR NOT (restaurant_key=ANY(%s::text[])))""",(sorted(allowed),))
        cur.execute("""UPDATE wokker_vendor_reviews.order_observation_feed SET display_day=%s,observed_at=%s WHERE singleton""",(day,at))
        if config()!=cfg or not _baseline_authorized(baseline_authorize):raise Reject
        return {"state":"accepted"} if pull_pins is not None else {"baseline":baseline,"visible":len(rows),"queued":queued}

def _check_fresh(feed,now):
    if not now-timedelta(minutes=10)<=feed["observed_at"]<=now+timedelta(seconds=30):raise Reject


def next_pending(header,now=None):
    """Read only the next currently eligible order in the configured territory."""
    cfg=config();authenticate(header,cfg)
    if os.getenv("WOKKER_VENDOR_OBSERVATION_SEND")!="1":raise Reject
    now=now or datetime.now(timezone.utc)
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        uid,b,mapping,names,allowed=locked_context(cur,cfg)
        feed=_feed(cur);check_feed(feed,uid,cfg,expected_scope(mapping,cfg[4]));_check_fresh(feed,now)
        cur.execute("""SELECT observation_hash,restaurant_key,order_number,rating FROM wokker_vendor_reviews.order_observation_seen
            WHERE state='pending' AND visible AND restaurant_key=ANY(%s::text[])
            AND display_day=%s AND first_seen>=%s ORDER BY first_seen,observation_hash LIMIT 200""",
            (sorted(allowed),feed["display_day"],now-timedelta(hours=24)))
        row=next((x for x in cur.fetchall() if v.eligible(b,x["rating"])),None)
        if not row:return {"state":"empty"}
        return {"state":"ready","observation_id":row["observation_hash"],"restaurant_key":row["restaurant_key"],
            "order_number":row["order_number"],"rating":row["rating"],"observed_at":feed["observed_at"].isoformat()}

def dispatch_input(body):
    if (type(body) is not dict or set(body)!={"observation_id","restaurant_key","order_number","rating","observed_at","comment"}
        or type(body["observation_id"]) is not str or not HASH_RE.fullmatch(body["observation_id"])
        or type(body["restaurant_key"]) is not str or not 1<=len(body["restaurant_key"])<=100
        or not v.valid_order_number(body["order_number"]) or type(body["rating"]) is not int or not 1<=body["rating"]<=5
        or type(body["observed_at"]) is not str or not 1<=len(body["observed_at"])<=40):
        raise ValueError
    stamp=datetime.fromisoformat(body["observed_at"].replace("Z","+00:00"))
    if stamp.tzinfo is None:raise ValueError
    return stamp,clean_comment(body["comment"])

def dispatch(header,body,now=None):
    cfg=config();authenticate(header,cfg)
    if os.getenv("WOKKER_VENDOR_OBSERVATION_SEND")!="1":raise Reject
    stamp,comment=dispatch_input(body)
    clock_override=now
    now=now or datetime.now(timezone.utc)
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        uid,b,mapping,names,allowed=locked_context(cur,cfg)
        feed=_feed(cur);check_feed(feed,uid,cfg,expected_scope(mapping,cfg[4]));_check_fresh(feed,now)
        if stamp!=feed["observed_at"]:raise Reject
        cur.execute("""SELECT * FROM wokker_vendor_reviews.order_observation_seen
            WHERE observation_hash=%s AND state='pending' AND visible FOR UPDATE""",(body["observation_id"],))
        row=cur.fetchone()
        if not row:raise Reject
        ident=row["observation_hash"]
        if (row["restaurant_key"]!=body["restaurant_key"] or row["order_number"]!=body["order_number"]
            or row["rating"]!=body["rating"]):raise Reject
        if (row["restaurant_key"] not in allowed or not v.eligible(b,row["rating"]) or
            row["display_day"]!=feed["display_day"] or row["first_seen"]<now-timedelta(hours=24)):
            cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen SET state='suppressed',order_number=NULL WHERE observation_hash=%s""",(ident,))
            return {"state":"suppressed"}
        # Committed on context exit BEFORE the provider call.
        cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen SET state='attempted',order_number=NULL WHERE observation_hash=%s""",(ident,))
    # A stopped process leaves attempted permanently, never retried.
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        actual=clock_override or datetime.now(timezone.utc)
        uid,b,mapping,names,allowed=locked_context(cur,cfg)
        current=_feed(cur);check_feed(current,uid,cfg,expected_scope(mapping,cfg[4]));_check_fresh(current,actual)
        cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=%s FOR UPDATE",(ident,))
        saved=cur.fetchone()
        if (config()!=cfg or os.getenv("WOKKER_VENDOR_OBSERVATION_SEND")!="1" or current["observed_at"]!=feed["observed_at"]
            or not saved or saved["state"]!="attempted" or not saved["visible"] or saved["rating"]!=row["rating"]
            or saved["restaurant_key"]!=row["restaurant_key"] or saved["display_day"]!=row["display_day"]
            or row["restaurant_key"] not in allowed or not v.eligible(b,row["rating"])):
            raise Reject
        try:
            client=v.api()
            v.verify_group(client,b["chat_id"])
            receipt=v.send(client,b["chat_id"],b["topic_id"],render(row,names[row["restaurant_key"]],comment))
            state="sent" if type(receipt) is int and receipt>0 else "unconfirmed"
        except Exception:
            receipt=None;state="unconfirmed"
        cur.execute("""UPDATE wokker_vendor_reviews.order_observation_seen SET state=%s,receipt=%s
                        WHERE observation_hash=%s AND state='attempted'""",(state,receipt if state=="sent" else None,ident))
        return {"state":state}
