"""Owner-only review ingestion and bounded, separate Telegram delivery.
No scraper, Vendor credentials, polling worker, or production schema migration.
"""
from datetime import date, datetime, timedelta, timezone
import html
import json
import os
from pathlib import Path
import re
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor
from config import SESSION_TTL_DAYS
from db import _run
from utils.yandex_db import get_conn
from routes.portal_session import _request_db_key, is_mobile_portal_session, is_portal_same_origin
from utils.sales_telegram_schedule import api, parse_link, send, verify_group
from utils.yandex_review_digest import replace_snapshot

routes = web.RouteTableDef()
ROOT = Path(__file__).resolve().parents[1] / "frontend"
PREFIX = "/api/admin/vendor-reviews"
LIMIT = 500
MOSCOW = ZoneInfo("Europe/Moscow")
ISSUES = {"details":"Подробности в Vendor", "no_comment":"Без комментария", "missing_item":"Не доложили позицию",
          "missing_salad":"Не доложили салат", "wrong_order":"Неверный заказ",
          "quality":"Жалоба на качество", "cold":"Холодное блюдо",
          "late":"Задержка", "packaging":"Упаковка", "other":"Другая жалоба",
          "suggestion":"Предложение по улучшению", "tasty":"Понравился вкус",
          "service":"Понравилось обслуживание", "fast":"Понравилась скорость",
          "good_order":"Понравился заказ"}
COMMON_ISSUES={"details","no_comment"}
COMPLAINT_ISSUES={"missing_item","missing_salad","wrong_order","quality","cold","late","packaging","other"}
NEUTRAL_ISSUES={"suggestion"}
PRAISE_ISSUES={"tasty","service","fast","good_order"}
CATEGORY_FIELDS=("complaint_enabled","neutral_enabled","praise_enabled")
SOURCES=("vendor","maps")


def valid_order_number(order):
    if type(order) is not str or not re.fullmatch(r"[0-9]{6}-[0-9]{7}",order): return False
    try:
        date(2000+int(order[:2]),int(order[2:4]),int(order[4:6]))
    except ValueError:
        return False
    return True


def validate_card(card):
    if type(card) is not dict or set(card)!={"restaurant_key","card_id","card_url","verified"} or card["verified"] is not True:
        raise ValueError
    k,c,u=(card[x] for x in ("restaurant_key","card_id","card_url"))
    if (type(k) is not str or not 1<=len(k)<=100 or not k.isprintable() or k!=k.strip()
        or type(c) is not str or not re.fullmatch(r"[1-9][0-9]{0,18}",c)
        or type(u) is not str or len(u)>250): raise ValueError
    url=urlsplit(u)
    if url.scheme!="https" or url.netloc not in ("yandex.ru","yandex.com") or url.query or url.fragment:
        raise ValueError
    if not re.fullmatch(r"/maps/org/(?:[A-Za-z0-9_.%~-]+/)?"+c+r"(?:/reviews)?/?",url.path): raise ValueError
    return k,c,u


def category(rating):
    return "complaint" if rating<=3 else "neutral" if rating==4 else "praise"


def eligible(binding,rating):
    return binding[category(rating)+"_enabled"] is True


def issue_allowed(rating,issue):
    return issue in COMMON_ISSUES or issue in (COMPLAINT_ISSUES if rating<=3 else NEUTRAL_ISSUES if rating==4 else PRAISE_ISSUES)
ACTIVE = """lower(btrim(COALESCE(force_status,'open'))) IN ('','open')
             AND lower(btrim(key)) NOT IN ('','office','офис')
             AND lower(btrim(name)) NOT IN ('','office','офис')"""


class Conflict(Exception):
    pass


RECOVERY_READ_REASONS=frozenset({"recovery_authorization_unconfigured","recovery_source_not_ready",
    "recovery_decision_not_ready","recovery_decision_changed","recovery_window_too_short"})


RECOVERY_CHECK_REASONS=frozenset({"recovery_check_context_not_ready","recovery_check_snapshot_unavailable",
    "recovery_check_proof_unavailable","recovery_check_receipt_mismatch","recovery_check_proof_mismatch",
    "recovery_check_pending_mismatch","recovery_check_already_started_or_empty"})


class RecoveryCheckConflict(Conflict):
    """Only owner-authenticated read-only recovery proof check."""
    def __init__(self,reason):
        if reason not in RECOVERY_CHECK_REASONS:raise ValueError
        self.reason=reason
        super().__init__(reason)


class RecoveryReadConflict(Conflict):
    """Only exact owner-authenticated recovery authorization before receipt INSERT."""
    def __init__(self,reason):
        if reason not in RECOVERY_READ_REASONS:raise ValueError
        self.reason=reason
        super().__init__(reason)


def owner():
    raw = os.getenv("WOKKER_VENDOR_REVIEW_OWNER_ID", "")
    if os.getenv("WOKKER_VENDOR_REVIEW_ADMIN") != "1" or not re.fullmatch(r"[1-9][0-9]{0,17}", raw):
        return None
    return int(raw)


def allow_sends():
    return os.getenv("WOKKER_VENDOR_REVIEW_SEND") == "1"


def proof_context(source):
    if source not in SOURCES:return None,None
    flag="WOKKER_VENDOR_REVIEW_IDS_VERIFIED" if source=="vendor" else "WOKKER_MAPS_REVIEW_SHARE_VERIFIED"
    name="WOKKER_VENDOR_REVIEW_PROOF_GENERATION" if source=="vendor" else "WOKKER_MAPS_REVIEW_PROOF_GENERATION"
    value=os.getenv(name,"") if os.getenv(flag)=="1" else ""
    try:generation=value if str(UUID(value))==value else None
    except (ValueError,TypeError,AttributeError):generation=None
    return generation,None


def review_ids_verified(source):
    return proof_context(source)[0] is not None


def source_armed(source,status):
    generation,_=proof_context(source)
    return bool(generation and status and status.get("enabled_at") is not None
        and str(status.get("proof_generation"))==generation)


def observe_gates_locked(cur):
    """Caller holds shared topic and review locks. Durably invalidate only
    actual observed proof/owner transitions, not an ordinary process restart.
    No source data deleted. Missing schema fails closed.
    """
    cur.execute("SELECT to_regclass('wokker_vendor_reviews.source_proof_gate') AS relation")
    if not cur.fetchone()["relation"]:raise Conflict
    uid=owner()
    if uid:
        cur.execute("""SELECT 1 WHERE wokker_yandex_acl.owner_active(%s)""",(uid,))
        if not cur.fetchone():uid=None
    changed=set()
    for source in SOURCES:
        generation=proof_context(source)[0] if uid else None
        effective_owner=uid if generation else None
        cur.execute("""SELECT observed_generation,owner_id FROM wokker_vendor_reviews.source_proof_gate
            WHERE source=%s FOR UPDATE""",(source,))
        old=cur.fetchone()
        old_gen=str(old["observed_generation"]) if old and old["observed_generation"] else None
        if old is not None and old_gen==generation and old["owner_id"]==effective_owner:continue
        cur.execute("""INSERT INTO wokker_vendor_reviews.source_proof_gate(source,observed_generation,owner_id,observed_at)
            VALUES(%s,%s,%s,clock_timestamp()) ON CONFLICT(source) DO UPDATE SET
            observed_generation=EXCLUDED.observed_generation,owner_id=EXCLUDED.owner_id,observed_at=EXCLUDED.observed_at""",
            (source,generation,effective_owner))
        cur.execute("""UPDATE wokker_vendor_reviews.source_status SET proof_generation=NULL,baseline_at=NULL,last_checked=NULL,last_count=NULL
            WHERE source=%s""",(source,))
        cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
            WHERE source=%s AND state='pending'""",(source,))
        changed.add(source)
    return changed


def observe_proof_gates():
    # Boot: no DDL; if manual schema isn't installed, nothing is mutated.
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET LOCAL lock_timeout='2s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        cur.execute("SELECT to_regclass('wokker_vendor_reviews.source_proof_gate') AS relation")
        if not cur.fetchone()["relation"]:return False
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440190,))
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440191,))
        observe_gates_locked(cur)
        return True


def allow_tests():
    return os.getenv("WOKKER_VENDOR_REVIEW_TEST") == "1"


def reply(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control":"no-store"})


def actor(cur, key, expected):
    cur.execute("""SELECT 1 WHERE wokker_yandex_acl.owner_session(%s,%s)""", (expected,key))
    if not cur.fetchone() or owner()!=expected:
        raise PermissionError


def target_ok(cur, chat, topic):
    # Reviews and ratings may deliberately share a topic for the same owner.
    # Sales/reminder collisions and a different owner's rating binding still fail closed.
    cur.execute("""SELECT 1 WHERE wokker_yandex_acl.topic_conflict(%s,%s)""",
        (chat,topic))
    if cur.fetchone():
        raise Conflict
    cur.execute("SELECT to_regclass(\'wokker_yandex_ratings.binding\') AS relation")
    if cur.fetchone()["relation"] is not None:
        cur.execute("SELECT 1 FROM wokker_yandex_ratings.binding WHERE chat_id=%s AND topic_id=%s AND owner_id IS DISTINCT FROM %s LIMIT 1",(chat,topic,owner()))
        if cur.fetchone(): raise Conflict


def parse_snapshot(data, now, source="vendor", cards=None):
    if source not in SOURCES: raise ValueError
    fields={"complete","unfiltered","expected_count","observed_at","from_date","through_date","reviews"}
    if source=="maps": fields.add("cards")
    if (type(data) is not dict or set(data)!=fields or data["complete"] is not True or data["unfiltered"] is not True):
        raise ValueError
    today=now.astimezone(MOSCOW).date()
    if data["through_date"]!=today.isoformat() or data["from_date"]!=(today-timedelta(days=2)).isoformat():
        raise ValueError
    if type(data["observed_at"]) is not str or len(data["observed_at"])>40:
        raise ValueError
    observed=datetime.fromisoformat(data["observed_at"].replace("Z","+00:00"))
    if observed.tzinfo is None or not now-timedelta(minutes=10)<=observed<=now+timedelta(seconds=30):
        raise ValueError
    rows=data["reviews"]
    if type(rows) is not list or type(data["expected_count"]) is not int or len(rows)!=data["expected_count"] or len(rows)>LIMIT:
        raise ValueError
    hashes=set()
    declared={}
    actual={}
    if source=="maps":
        if type(cards) is not dict or not cards or type(data["cards"]) is not list: raise ValueError
        for card in data["cards"]:
            if type(card) is not dict or set(card)!={"card_id","complete","expected_count"} or card["complete"] is not True:
                raise ValueError
            c,n=card["card_id"],card["expected_count"]
            if type(c) is not str or c not in cards or c in declared or type(n) is not int or not 0<=n<=LIMIT:
                raise ValueError
            declared[c]=n
        if set(declared)!=set(cards) or sum(declared.values())!=len(rows): raise ValueError
        actual={c:0 for c in cards}
    parsed=[]
    for row in rows:
        row_fields={"source_hash","source_date","restaurant_key","rating","issue"}
        if source=="maps": row_fields.add("card_id")
        shapes=(row_fields,) if source=="maps" else (row_fields,row_fields|{"visible_order_number","order_number_confirmed"})
        if type(row) is not dict or set(row) not in shapes:
            raise ValueError
        order=row.get("visible_order_number")
        if "visible_order_number" in row and (row["order_number_confirmed"] is not True or not valid_order_number(order)):
            raise ValueError
        h,k,rate,issue=row["source_hash"],row["restaurant_key"],row["rating"],row["issue"]
        if (type(h) is not str or not re.fullmatch(r"[0-9a-f]{64}",h) or h in hashes
                or type(k) is not str or not 1<=len(k)<=100 or not k.isprintable() or k!=k.strip()
                or type(rate) is not int or not 1<=rate<=5 or type(issue) is not str or not issue_allowed(rate,issue)
                or type(row["source_date"]) is not str):
            raise ValueError
        day=date.fromisoformat(row["source_date"])
        if day.isoformat()!=row["source_date"] or not today-timedelta(days=2)<=day<=today:
            raise ValueError
        if source=="maps":
            c=row["card_id"]
            if type(c) is not str or cards.get(c)!=k: raise ValueError
            actual[c]+=1
        hashes.add(h)
        parsed.append((h,day,k,rate,issue,order))
    if source=="maps" and actual!=declared: raise ValueError
    return observed,parsed


def registry(cur, *, require_full=False):
    cur.execute("SELECT restaurant_key,card_id,card_url FROM wokker_vendor_reviews.map_cards ORDER BY restaurant_key")
    registered=tuple(cur.fetchall())
    if require_full:
        cur.execute("SELECT key FROM wokker_yandex_acl.active_points(NULL,NULL)")
        active={x["key"] for x in cur.fetchall()}
        if not active or {card["restaurant_key"] for card in registered}!=active: raise Conflict
    return registered



def observation_delivery_territory(cur, binding):
    """Reuse the explicitly saved rating territory for the same owner/topic.
    No unscoped fallback; conflicting schedules make review delivery not ready.
    The full collection registry remains independent of the delivery scope.
    """
    unavailable={"ready":False,"territory_id":None,"name":None,"points":[]}
    if not binding:
        return unavailable
    cur.execute("SELECT to_regclass('wokker_yandex_ratings.binding') AS relation")
    if not cur.fetchone()["relation"]:
        return unavailable
    cur.execute("""SELECT territory_id FROM wokker_yandex_ratings.binding
        WHERE owner_id=%s AND chat_id=%s AND topic_id=%s FOR SHARE""",
        (binding["owner_id"],binding["chat_id"],binding["topic_id"]))
    chosen={x["territory_id"] for x in cur.fetchall()}
    if len(chosen)!=1 or None in chosen:
        return unavailable
    territory=chosen.pop()
    cur.execute("SELECT user_id,full_name FROM wokker_yandex_acl.territories() WHERE user_id=%s",(territory,))
    manager=cur.fetchone()
    if not manager:
        return unavailable
    cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,%s) ORDER BY key",(territory,))
    points=[dict(x) for x in cur.fetchall()]
    if not points or len(points)>200:
        return unavailable
    return {"ready":True,"territory_id":str(territory),"name":manager["full_name"],"points":points}


def state(cur, uid):
    cur.execute("SELECT * FROM wokker_vendor_reviews.binding WHERE singleton AND owner_id=%s",(uid,))
    b=cur.fetchone()
    cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY name,key LIMIT 201")
    points=cur.fetchall()
    if len(points)>200: raise Conflict
    cards=registry(cur)
    sources={}
    for source in SOURCES:
        cur.execute("SELECT * FROM wokker_vendor_reviews.source_status WHERE source=%s",(source,))
        status=cur.fetchone()
        counts={}
        if b and status and str(status["binding_revision"])==str(b["revision"]):
            cur.execute("SELECT state,count(*) AS n FROM wokker_vendor_reviews.seen WHERE source=%s AND revision=%s AND source_epoch=%s GROUP BY state",
                        (source,str(b["revision"]),str(status["epoch"])))
            counts={x["state"]:x["n"] for x in cur.fetchall()}
        sources[source]={"selected":bool(b and b[source+"_enabled"]),
                         "ids_verified":review_ids_verified(source),
                         "armed":bool(b and status and str(status["binding_revision"])==str(b["revision"]) and source_armed(source,status)),
                         "enabled":bool(status and status["enabled_at"]),
                         "baseline_ready":bool(status and status["baseline_at"]),
                         "last_checked":status["last_checked"].isoformat() if status and status["last_checked"] else None,
                         "last_count":status["last_count"] if status else None,"counts":counts}
    return {"binding": None if not b else {
        "revision":str(b["revision"]), "topic_link":b["topic_link"],
        **{field:b[field] for field in CATEGORY_FIELDS},
        "interval_minutes":b["interval_minutes"],"test_state":b["test_state"],
        "tested_at":b["tested_at"].isoformat() if b["tested_at"] else None,
        "enabled":b["enabled_at"] is not None, "sources":sources},
        "points":[dict(p) for p in points],
        "observation_delivery_territory":observation_delivery_territory(cur,b),
        "cards":[dict(c) for c in cards],
        "maps_registry_complete":bool(points and {p["key"] for p in points}=={c["restaurant_key"] for c in cards}),
        "source_ids_verified":{source:review_ids_verified(source) for source in SOURCES},
        "send_available":allow_sends(),"test_available":allow_tests(),
        "source":"manual_complete_snapshots","scheduler_running":False,
        "aggregate_available":os.getenv("WOKKER_VENDOR_REVIEW_AGGREGATE")=="1",
        "exception_view_available":os.getenv("WOKKER_VENDOR_V1_EXCEPTION_ADMIN")=="1",
        "prior_day_available":all(os.getenv("WOKKER_VENDOR_PERIODIC_"+x)=="1" for x in ("PRIOR_DAY_RECEIVER","PRIOR_DAY_ISSUER","PRIOR_DAY_SOURCE_ALLOWED","PRIOR_DAY_PROOF")),
        "territories_v2_available":os.getenv("WOKKER_VENDOR_OBSERVATION_TERRITORIES_V2")=="1",
        "periodic_health_available":os.getenv("WOKKER_VENDOR_PERIODIC_TRANSPORT_ALLOWED")=="1" or os.getenv("WOKKER_VENDOR_PERIODIC_HEALTH_MONITOR")=="1",
        "auto_intake_available":os.getenv("WOKKER_VENDOR_PERIODIC_AUTO_PREPARE")=="1",
        "cutover_recovery_available":os.getenv("WOKKER_VENDOR_CUTOVER_RECOVERY_READ")=="1",
        "cutover_recovery_send_allowed":os.getenv("WOKKER_VENDOR_CUTOVER_RECOVERY_SEND")=="1",
         "cutover_quarantine_available":os.getenv("WOKKER_VENDOR_CUTOVER_QUARANTINE")=="1",
         "ordinary_quarantine_available":os.getenv("WOKKER_VENDOR_ORDER_ALERT_QUARANTINE")=="1",
         "attempt_hold_available":os.getenv("WOKKER_VENDOR_ORDER_ATTEMPT_HOLD")=="1",
          "cutover_dispose_available":os.getenv("WOKKER_VENDOR_CUTOVER_DISPOSE")=="1",
          "rollover_queue_available":os.getenv("WOKKER_VENDOR_ROLLOVER_QUEUE")=="1",
          "rollover_protect_current":(os.getenv("WOKKER_VENDOR_ROLLOVER_QUEUE")=="1" or os.getenv("WOKKER_VENDOR_PERIODIC_ROLLOVER_CURRENT")=="1" or os.getenv("WOKKER_VENDOR_START_BASELINE")=="1"),
          "starting_baseline_available":os.getenv("WOKKER_VENDOR_START_BASELINE")=="1"}


def source_lock(cur,source,revision):
    if source not in SOURCES: raise ValueError
    cur.execute("SELECT * FROM wokker_vendor_reviews.source_status WHERE source=%s AND binding_revision=%s FOR UPDATE",
                (source,revision))
    return cur.fetchone()


def source_start(cur,source,revision):
    generation,_=proof_context(source)
    if not generation:raise Conflict
    cur.execute("""SELECT observed_generation,owner_id FROM wokker_vendor_reviews.source_proof_gate
        WHERE source=%s FOR SHARE""",(source,))
    observed=cur.fetchone()
    if not observed or str(observed["observed_generation"])!=generation or observed["owner_id"]!=owner():raise Conflict
    if source=="maps": registry(cur,require_full=True)
    cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
        WHERE source=%s AND revision=%s AND state='pending'""",(source,revision))
    cur.execute("""INSERT INTO wokker_vendor_reviews.source_status(source,binding_revision,epoch,enabled_at,proof_generation)
       VALUES(%s,%s,%s,clock_timestamp(),%s) ON CONFLICT(source) DO UPDATE SET
       binding_revision=EXCLUDED.binding_revision,epoch=EXCLUDED.epoch,enabled_at=EXCLUDED.enabled_at,
       proof_generation=EXCLUDED.proof_generation,baseline_at=NULL,last_checked=NULL,last_count=NULL""",
       (source,revision,str(uuid4()),generation))


def source_stop(cur,source,revision):
    cur.execute("""UPDATE wokker_vendor_reviews.source_status SET enabled_at=NULL,baseline_at=NULL,last_checked=NULL,last_count=NULL
        WHERE source=%s AND binding_revision=%s""",(source,revision))
    cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
        WHERE source=%s AND revision=%s AND state='pending'""",(source,revision))


def lock_binding(cur, uid, revision=None):
    cur.execute("SELECT * FROM wokker_vendor_reviews.binding WHERE singleton FOR UPDATE")
    b=cur.fetchone()
    if b and (b["owner_id"]!=uid or (revision is not None and str(b["revision"])!=revision)):
        raise Conflict
    return b


def validate_revision(raw):
    if type(raw) is not str or str(UUID(raw))!=raw:
        raise ValueError
    return raw


def accept_snapshot(cur, body, now, source, cards, b, ss, rev, epoch):
    if not source_armed(source,ss):raise Conflict
    observed,rows=parse_snapshot(body["snapshot"],now,source,cards)
    if observed<ss["enabled_at"] or (ss["last_checked"] and observed<=ss["last_checked"]): raise Conflict
    cur.execute("SELECT key FROM wokker_yandex_acl.active_points(%s::text[],NULL)",
                (list(set(x[2] for x in rows)),))
    if {r["key"] for r in cur.fetchall()}!={x[2] for x in rows}: raise ValueError
    cutoff=ss["enabled_at"].astimezone(MOSCOW).date()
    baseline=ss["baseline_at"] is None
    for h,day,k,rate,issue,order in rows:
        status="baseline" if baseline else "pending" if day>=cutoff and eligible(b,rate) else "not_eligible"
        cur.execute("""INSERT INTO wokker_vendor_reviews.seen(source,source_hash,revision,source_epoch,first_seen,
        source_date,restaurant_key,rating,issue,state,visible_order_number)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(source,source_hash) DO NOTHING""",
        (source,h,rev,epoch,observed,day,k,rate,issue,status,order if status=="pending" else None))
    eligible_hashes=[x[0] for x in rows if x[1]>=cutoff and eligible(b,x[3])]
    cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
       WHERE source=%s AND revision=%s AND source_epoch=%s AND state='pending'
        AND NOT(source_hash=ANY(%s::text[]))""",(source,rev,epoch,eligible_hashes))
    for h,day,k,rate,issue,order in rows:
        cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
           WHERE source=%s AND source_hash=%s AND revision=%s AND source_epoch=%s AND state='pending'
           AND (source_date,restaurant_key,rating,issue) IS DISTINCT FROM (%s,%s,%s,%s)""",
           (source,h,rev,epoch,day,k,rate,issue))
        cur.execute("""UPDATE wokker_vendor_reviews.seen SET visible_order_number=NULL
           WHERE source=%s AND source_hash=%s AND revision=%s AND source_epoch=%s AND state='pending'
           AND visible_order_number IS DISTINCT FROM %s""",(source,h,rev,epoch,order))
    cur.execute("""UPDATE wokker_vendor_reviews.seen SET visible_order_number=NULL
        WHERE state='attempted' AND attempted_at<clock_timestamp()-INTERVAL '24 hours'""")
    cur.execute("""UPDATE wokker_vendor_reviews.source_status SET baseline_at=COALESCE(baseline_at,clock_timestamp()),
               last_checked=%s,last_count=%s WHERE source=%s AND epoch=%s""",(observed,len(rows),source,epoch))
    return len(rows)


def action(key, uid, op, body):
    # Owner-only, same-origin actions. Do not fetch a peer while holding DB
    # locks. The review module independently verifies the session before TLS
    # and under the existing locks; this branch is strictly opt-in.
    if type(body) is dict:
        if op=="territories" and body.get("operation") in ("prior_preview","prior_approve","prior_policy","prior_issue","prior_send","prior_send_ready","prior_status"):
            from utils.vendor_prior_day_actions import action as prior_action
            return prior_action(key,uid,body)
        if op=="territories" and body.get("operation") in ("attempt_hold_preview","attempt_hold_commit"):
            from utils.vendor_attempted_hold import action as hold
            op_name=body["operation"]
            fields={"operation"} if op_name.endswith("preview") else {"operation","decision_digest","checked_at","confirm"}
            if set(body)!=fields or ("confirm" in fields and body["confirm"] is not True):raise ValueError
            return hold(key,uid,op_name.removeprefix("attempt_hold_"),body.get("decision_digest"),body.get("checked_at"))
        if op=="territories" and body.get("operation") in ("ordinary_quarantine_preview","ordinary_quarantine_commit"):
            from utils.vendor_ordinary_quarantine import action as ordinary
            op_name=body["operation"]
            fields={"operation"} if op_name.endswith("preview") else {"operation","decision_digest","checked_at","confirm"}
            if set(body)!=fields or ("confirm" in fields and body["confirm"] is not True):raise ValueError
            return ordinary(key,uid,op_name.removeprefix("ordinary_quarantine_"),body.get("decision_digest"),body.get("checked_at"))
        if op=="territories" and body.get("operation") in ("recovery_dispose_preview","recovery_dispose_commit"):
            from utils.vendor_cutover_disposition import action as dispose
            operation=body["operation"]
            fields={"operation","receipt"} if operation=="recovery_dispose_preview" else {"operation","receipt","decision_digest","confirm"}
            if set(body)!=fields or ("confirm" in fields and body["confirm"] is not True):raise ValueError
            return dispose(key,uid,operation.removeprefix("recovery_"),body["receipt"],body.get("decision_digest"))
        if op=="territories" and body.get("operation") in ("recovery_preview","recovery_authorize","recovery_check","recovery_send","recovery_continue","recovery_quarantine_preview","recovery_quarantine_commit"):
            from utils.vendor_cutover_recovery import action as recovery_action
            operation=body["operation"]
            fields={"recovery_preview":{"operation"},"recovery_authorize":{"operation","decision_digest","confirm"},
                    "recovery_check":{"operation","receipt"},"recovery_send":{"operation","receipt","decision_digest","confirm"},
                    "recovery_continue":{"operation","receipt","decision_digest","confirm"},
                    "recovery_quarantine_preview":{"operation"},
                    "recovery_quarantine_commit":{"operation","decision_digest","confirm"}}[operation]
            if set(body)!=fields or ("confirm" in fields and body["confirm"] is not True):raise ValueError
            return recovery_action(key,uid,operation.removeprefix("recovery_"),body.get("receipt"),body.get("decision_digest"))
        if op=="territories" and body.get("operation") in ("preview_start_baseline","commit_start_baseline"):
            from utils.vendor_start_baseline import action as baseline
            operation=body["operation"]
            fields={"operation","set_sha256","expected_count"} if operation=="preview_start_baseline" else {"operation","decision_digest","first_observed_at","first_snapshot_sha256","set_sha256","expected_count","confirm"}
            if set(body)!=fields or ("confirm" in fields and body["confirm"] is not True):raise ValueError
            return baseline(key,uid,operation,body.get("decision_digest"),body.get("first_observed_at"),body.get("first_snapshot_sha256"),body.get("set_sha256"),body.get("expected_count"))
        if op=="territories" and body.get("operation") in ("preview_rollover_queue","commit_rollover_queue"):
            from utils.vendor_rollover_queue import action as queue
            operation=body["operation"]
            fields={"operation"} if operation=="preview_rollover_queue" else {"operation","decision_digest","confirm"}
            if set(body)!=fields or ("confirm" in fields and body["confirm"] is not True):raise ValueError
            return queue(key,uid,operation,body.get("decision_digest"))
        if op=="territories" and body=={"operation":"preview_activation"}:
            from utils.vendor_reverse_snapshot_review import action as review_action
            return review_action(key,uid,"preview_activation")
        if op=="territories" and set(body)=={"operation","decision_digest","confirm"} and body["operation"]=="activate_current" and body["confirm"] is True:
            from utils.vendor_reverse_snapshot_review import action as review_action
            return review_action(key,uid,"activate_current",body["decision_digest"])
        if op=="territories":
            from utils.vendor_observation_territories import action as territory_action
            from utils.vendor_observation_transport import Reject
            try:return territory_action(key,uid,body)
            except Reject:raise Conflict from None
        if op=="read" and body=={"auto_intake_status":True} and body["auto_intake_status"] is True:
            from utils.vendor_periodic_intake import owner_status
            return {"auto_intake_status":owner_status(key,uid)}
        if op=="read" and body=={"periodic_health":True} and body["periodic_health"] is True:
            from utils.vendor_periodic_receiver import owner_health
            return {"periodic_health":owner_health(key,uid)}
        if op=="read" and body=={"rollover_preview":True} and body["rollover_preview"] is True:
            from utils.vendor_reverse_snapshot_review import action as review_action
            return {"rollover_preview":review_action(key,uid,"preview")}
        if op=="snapshot" and set(body)=={"rollover_decision","confirm"}:
            operation={"transfer_silent_baseline":"commit","close_expired_without_send":"dispose","stage_current_without_send":"stage_current"}.get(body["confirm"]) if type(body["confirm"]) is str else None
            if operation is None:raise ValueError
            from utils.vendor_reverse_snapshot_review import action as review_action
            return review_action(key,uid,operation,body["rollover_decision"])
        if op=="dispatch" and "rollover_decision" in body:
            if (set(body)!={"rollover_decision","confirm","comment_proof"}
                or body["confirm"] not in ("recover_one_pending_visible_comment","send_current_one_visible_comment")):raise Conflict
            from utils.vendor_reverse_snapshot_review import action as review_action
            operation="recover" if body["confirm"]=="recover_one_pending_visible_comment" else "send_current"
            return review_action(key,uid,operation,body["rollover_decision"],body["comment_proof"])
    # A claim is committed before the provider call. If interrupted after
    # claim, the row is deliberately not retryable (no idempotency at Telegram).
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor(cur,key,uid)
        if op=="scope":
            if body!={}: raise ValueError
            return {"allowed":True}
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440190,))
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440191,))
        if op in ("rearm","snapshot","dispatch","source") and type(body) is dict and body.get("source")=="vendor":
            from utils.vendor_observation_territories import binding as second_binding
            second=second_binding(cur)
            if second and second["activated_at"] is not None:raise Conflict
        observe_required=op in ("enable","rearm","snapshot","dispatch") or (op=="source" and type(body) is dict and body.get("enabled") is True)
        changed=observe_gates_locked(cur) if observe_required else set()
        if changed:
            # Persist revocation even when the subsequent request is rejected.
            db.commit()
            if op in ("snapshot","dispatch") and type(body) is dict and body.get("source") in changed:raise Conflict
            actor(cur,key,uid)
            cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440190,))
            cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440191,))
        if op=="aggregate":
            if os.getenv("WOKKER_VENDOR_REVIEW_AGGREGATE")!="1" or type(body) is not dict or set(body)!={"snapshot"}:
                raise Conflict
            cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,NULL) ORDER BY key")
            points=cur.fetchall()
            return replace_snapshot(cur,body["snapshot"],points,datetime.now(timezone.utc))
        if op=="read":
            if (type(body) is dict and set(body)=={"observation_readiness"}
                    and body["observation_readiness"] is True):
                from utils.vendor_observation_transport import readiness_locked
                value=readiness_locked(cur,uid)
                # Re-attest desktop owner after the locked aggregate inspect.
                actor(cur,key,uid)
                return {"observation_readiness":value}
            if body!={}: raise ValueError
            return state(cur,uid)
        if op=="save":
            from utils.vendor_observation_territories import binding as second_binding
            second=second_binding(cur)
            if second and second["activated_at"] is not None:raise Conflict
            if type(body) is not dict or set(body)!={"revision","topic_link","interval_minutes",*CATEGORY_FIELDS}:
                raise ValueError
            previous=body["revision"]
            if previous is not None: validate_revision(previous)
            b=lock_binding(cur,uid,previous)
            if (b is None)!=(previous is None): raise Conflict
            chat,topic=parse_link(body["topic_link"])
            if type(chat) is not int or not -2**63<chat<0: raise ValueError
            categories=tuple(body[k] for k in CATEGORY_FIELDS)
            interval=body["interval_minutes"]
            if any(type(x) is not bool for x in categories) or not any(categories) or type(interval) is not int or interval not in (15,30,60):
                raise ValueError
            target_ok(cur,chat,topic)
            cur.execute("UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL WHERE state='pending'")
            cur.execute("DELETE FROM wokker_vendor_reviews.source_status")
            cur.execute("""INSERT INTO wokker_vendor_reviews.binding(singleton,revision,owner_id,chat_id,topic_id,
                topic_link,complaint_enabled,neutral_enabled,praise_enabled,interval_minutes,test_state)
                VALUES(true,%s,%s,%s,%s,%s,%s,%s,%s,%s,'untested')
                ON CONFLICT(singleton) DO UPDATE SET revision=EXCLUDED.revision,owner_id=EXCLUDED.owner_id,
                chat_id=EXCLUDED.chat_id,topic_id=EXCLUDED.topic_id,topic_link=EXCLUDED.topic_link,
                complaint_enabled=EXCLUDED.complaint_enabled,neutral_enabled=EXCLUDED.neutral_enabled,
                praise_enabled=EXCLUDED.praise_enabled,interval_minutes=EXCLUDED.interval_minutes,test_state='untested',test_receipt=NULL,tested_at=NULL,
                enabled_at=NULL,baseline_at=NULL,last_checked=NULL,last_count=NULL""",
                (str(uuid4()),uid,chat,topic,body["topic_link"].strip(),*categories,interval))
            return state(cur,uid)
        fields=({"revision","source","snapshot"} if op=="snapshot" else {"revision","source"} if op in ("dispatch","rearm")
                else {"revision","source","enabled"} if op=="source" else {"revision","cards"} if op=="cards" else {"revision"})
        if type(body) is not dict or set(body)!=fields: raise ValueError
        rev=validate_revision(body["revision"])
        b=lock_binding(cur,uid,rev)
        if not b: raise Conflict
        if op=="disable":
            cur.execute("UPDATE wokker_vendor_reviews.binding SET enabled_at=NULL WHERE singleton")
            for source in SOURCES: source_stop(cur,source,rev)
            return state(cur,uid)
        if op=="cards":
            active=source_lock(cur,"maps",rev)
            if active and active["enabled_at"]: raise Conflict
            raw=body["cards"]
            if type(raw) is not list or len(raw)>200: raise ValueError
            mapped=[validate_card(c) for c in raw]
            if len({c[0] for c in mapped})!=len(mapped) or len({c[1] for c in mapped})!=len(mapped):
                raise ValueError
            cur.execute("SELECT key FROM wokker_yandex_acl.active_points(%s::text[],NULL)",
                        ([c[0] for c in mapped],))
            if {r["key"] for r in cur.fetchall()}!={c[0] for c in mapped}: raise ValueError
            cur.execute("DELETE FROM wokker_vendor_reviews.map_cards")
            for row in mapped:
                cur.execute("INSERT INTO wokker_vendor_reviews.map_cards(restaurant_key,card_id,card_url) VALUES(%s,%s,%s)",row)
            return state(cur,uid)
        if op!="source" or body["enabled"] is not False:
            target_ok(cur,b["chat_id"],b["topic_id"])
        if op=="rearm":
            source=body["source"]
            if (source not in SOURCES or not b[source+"_enabled"] or b["enabled_at"] is None
                or not allow_sends() or b["test_state"]!="sent" or not b["test_receipt"] or not b["tested_at"]
                or not review_ids_verified(source)):raise Conflict
            source_stop(cur,source,rev)
            source_start(cur,source,rev)
            return state(cur,uid)
        if op=="source":
            source=body["source"]
            enabled=body["enabled"]
            if source not in SOURCES or type(enabled) is not bool: raise ValueError
            if enabled and not review_ids_verified(source):raise Conflict
            if enabled and source=="maps": registry(cur,require_full=True)
            selected=b[source+"_enabled"]
            if selected==enabled: return state(cur,uid)
            if enabled and b["enabled_at"]:
                if not allow_sends() or b["test_state"]!="sent" or not b["test_receipt"]: raise Conflict
                source_start(cur,source,rev)
            if not enabled: source_stop(cur,source,rev)
            cur.execute("UPDATE wokker_vendor_reviews.binding SET "+source+"_enabled=%s WHERE singleton",(enabled,))
            return state(cur,uid)
        if op=="enable":
            if (not allow_sends() or b["test_state"]!="sent" or not b["test_receipt"] or not b["tested_at"]
                    or b["enabled_at"] is not None or not any(b[s+"_enabled"] for s in SOURCES)): raise Conflict
            for source in SOURCES:
                if b[source+"_enabled"]: source_start(cur,source,rev)
            cur.execute("UPDATE wokker_vendor_reviews.binding SET enabled_at=clock_timestamp() WHERE singleton")
            return state(cur,uid)
        if op=="test":
            if not allow_tests() or b["test_state"]!="untested" or b["enabled_at"] is not None: raise Conflict
            cur.execute("UPDATE wokker_vendor_reviews.binding SET test_state='attempted' WHERE singleton")
            db.commit()
            return finish(key,uid,rev)
        if not allow_sends() or b["test_state"]!="sent" or b["enabled_at"] is None: raise Conflict
        source=body["source"]
        if source not in SOURCES or not review_ids_verified(source) or not b[source+"_enabled"]: raise Conflict
        ss=source_lock(cur,source,rev)
        if not source_armed(source,ss): raise Conflict
        epoch=str(ss["epoch"])
        now=datetime.now(timezone.utc)
        cards=None if source=="vendor" else {c["card_id"]:c["restaurant_key"] for c in registry(cur,require_full=True)}
        if op=="snapshot":
            accept_snapshot(cur,body,now,source,cards,b,ss,rev,epoch)
            return state(cur,uid)
        if op=="dispatch":
            if not ss["baseline_at"] or not ss["last_checked"] or ss["last_checked"]<now-timedelta(minutes=10):
                raise Conflict
            cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL WHERE source=%s
                AND revision=%s AND source_epoch=%s AND state='pending' AND first_seen<clock_timestamp()-INTERVAL '24 hours'""",
                (source,rev,epoch))
            cur.execute("""SELECT count(*) AS n FROM wokker_vendor_reviews.seen
                         WHERE attempted_at>clock_timestamp()-INTERVAL '1 hour'""")
            if cur.fetchone()["n"]>=10: raise Conflict
            cur.execute("""SELECT source_hash FROM wokker_vendor_reviews.seen WHERE source=%s AND revision=%s
             AND source_epoch=%s AND state='pending' ORDER BY first_seen,source_hash LIMIT 1 FOR UPDATE""",(source,rev,epoch))
            row=cur.fetchone()
            if not row: return state(cur,uid)
            h=row["source_hash"]
            cur.execute("UPDATE wokker_vendor_reviews.seen SET state='attempted',attempted_at=clock_timestamp() WHERE source=%s AND source_hash=%s",
                        (source,h))
            db.commit()
            return finish(key,uid,rev,h,ss["last_checked"],source,epoch)
        raise ValueError


def render(row):
    rating=row["rating"]
    heading={"complaint":"🔴 Жалоба","neutral":"🟡 Отзыв","praise":"🟢 Хороший отзыв"}[category(rating)]
    result=("<b>"+heading+"</b>\n<b>"+html.escape(row["name"])+"</b>"
            +"\n"+"⭐"*rating+" "+str(rating)+"/5"
            +"\nИсточник: "+("Яндекс Карты" if row.get("source")=="maps" else "Яндекс Еда")
            +"\nДата отзыва: "+row["source_date"].strftime("%d.%m.%Y"))
    order=row.get("visible_order_number")
    if row.get("source")!="maps" and valid_order_number(order):
        result+="\nЗаказ № "+order
    return result+"\n"+ISSUES[row["issue"]]


def finish(key,uid,rev,h=None,expected_checked=None,source=None,epoch=None):
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440190,))
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440191,))
        actor(cur,key,uid)
        changed=observe_gates_locked(cur) if h is not None else set()
        if changed:
            db.commit()
            if source in changed:raise Conflict
            cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440190,))
            cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440191,))
            actor(cur,key,uid)
        b=lock_binding(cur,uid,rev)
        target_ok(cur,b["chat_id"],b["topic_id"])
        receipt=None
        if h is None:
            if not allow_tests() or b["test_state"]!="attempted" or b["enabled_at"] is not None: raise Conflict
            message="WOKKER · Проверка темы отзывов. Тестовые данные; рабочие отзывы не отправлены."
        else:
            if (not allow_sends() or b["test_state"]!="sent" or b["enabled_at"] is None
                    or source not in SOURCES or not review_ids_verified(source) or not b[source+"_enabled"]): raise Conflict
            ss=source_lock(cur,source,rev)
            if not source_armed(source,ss) or str(ss["epoch"])!=epoch or ss["last_checked"]!=expected_checked: raise Conflict
            if source=="maps": registry(cur,require_full=True)
            cur.execute("""SELECT s.*,r.name FROM wokker_vendor_reviews.seen s JOIN wokker_yandex_acl.active_points(NULL,NULL) r
              ON r.key=s.restaurant_key WHERE s.source=%s AND s.source_hash=%s AND s.revision=%s AND s.source_epoch=%s AND s.state='attempted'
              FOR SHARE OF s""",(source,h,rev,epoch))
            row=cur.fetchone()
            if not row: raise Conflict
            if (not eligible(b,row["rating"]) or row["source_date"]<ss["enabled_at"].astimezone(MOSCOW).date()
                or row["first_seen"]<datetime.now(timezone.utc)-timedelta(hours=24)
                or ss["last_checked"]<datetime.now(timezone.utc)-timedelta(minutes=10)):
                raise Conflict
            message=render(row)
        try:
            client=api()
            verify_group(client,b["chat_id"])
            receipt=send(client,b["chat_id"],b["topic_id"],message)
            outcome="sent" if type(receipt) is int and receipt>0 else "unconfirmed"
        except Exception:
            outcome="unconfirmed"
        if h is None:
            cur.execute("""UPDATE wokker_vendor_reviews.binding SET test_state=%s,test_receipt=%s,
               tested_at=clock_timestamp() WHERE singleton AND revision=%s""",
               (outcome,receipt if outcome=="sent" else None,rev))
        else:
            cur.execute("UPDATE wokker_vendor_reviews.seen SET state=%s,receipt=%s,visible_order_number=NULL WHERE source=%s AND source_hash=%s",
                        (outcome,receipt if outcome=="sent" else None,source,h))
        return state(cur,uid)


def request_identity(request):
    uid=owner()
    key=_request_db_key(request)
    if not uid or not key or is_mobile_portal_session(request):
        raise PermissionError
    return key,uid


def verify_identity(key,uid):
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor(cur,key,uid)


def unique_pairs(items):
    result={}
    for k,v in items:
        if k in result: raise ValueError
        result[k]=v
    return result


@routes.post(PREFIX+"/{op:scope|read|save|test|enable|disable|snapshot|dispatch|source|cards|aggregate|rearm|territories}")
async def handle(request):
    if not owner(): return reply({"error":"unavailable"},404)
    if not is_portal_same_origin(request): return reply({"error":"forbidden"},403)
    try:
        key,uid=request_identity(request)
        if request.content_type!="application/json": raise ValueError
        raw=bytearray()
        async for part in request.content.iter_chunked(4096):
            raw.extend(part)
            if len(raw)>(500000 if request.match_info["op"]=="aggregate" else 150000): raise ValueError
        body=json.loads(raw,object_pairs_hook=unique_pairs)
        return reply(await _run(action,key,uid,request.match_info["op"],body))
    except PermissionError:
        return reply({"error":"forbidden"},403)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        return reply({"error":"invalid_input"},400)
    except RecoveryReadConflict as exc:
        return reply({"error":exc.reason,"receipt_created_by_attempt":False},409)
    except RecoveryCheckConflict as exc:
        return reply({"error":exc.reason,"check_completed":False},409)
    except Conflict:
        return reply({"error":"conflict_or_not_ready"},409)
    except DatabaseError:
        return reply({"error":"database_unavailable"},503)


@routes.get("/admin/vendor-reviews")
async def page(request):
    try:
        key,uid=request_identity(request)
        await _run(verify_identity,key,uid)
    except PermissionError: raise web.HTTPNotFound()
    except DatabaseError: raise web.HTTPServiceUnavailable()
    return web.FileResponse(ROOT/"admin-vendor-reviews.html",headers={"Cache-Control":"no-store"})


@routes.get("/admin-vendor-reviews.js")
async def script(_request):
    return web.FileResponse(ROOT/"admin-vendor-reviews.js",headers={"Cache-Control":"no-store"})
