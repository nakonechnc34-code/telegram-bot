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
from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor
from config import SESSION_TTL_DAYS
from db import _run, get_conn
from routes.portal_session import _request_db_key, is_mobile_portal_session, is_portal_same_origin
from utils.sales_telegram_schedule import api, parse_link, send, verify_group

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


def valid_order_number(order):
    if type(order) is not str or not re.fullmatch(r"[0-9]{6}-[0-9]{7}",order): return False
    try:
        date(2000+int(order[:2]),int(order[2:4]),int(order[4:6]))
    except ValueError:
        return False
    return True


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


def owner():
    raw = os.getenv("WOKKER_VENDOR_REVIEW_OWNER_ID", "")
    if os.getenv("WOKKER_VENDOR_REVIEW_ADMIN") != "1" or not re.fullmatch(r"[1-9][0-9]{0,17}", raw):
        return None
    return int(raw)


def allow_sends():
    return os.getenv("WOKKER_VENDOR_REVIEW_SEND") == "1"


def allow_tests():
    return os.getenv("WOKKER_VENDOR_REVIEW_TEST") == "1"


def reply(data, status=200):
    return web.json_response(data, status=status, headers={"Cache-Control":"no-store"})


def actor(cur, key, expected):
    cur.execute("""SELECT 1 FROM public.users u JOIN public.web_sessions s ON s.user_id=u.user_id
        WHERE u.user_id=%s AND s.token=%s AND u.is_super_admin IS TRUE AND u.is_fired IS FALSE
        AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
        AND s.last_used_at>NOW()-%s*INTERVAL '1 day'
        AND NOT EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
        FOR SHARE OF u,s""", (expected,key,SESSION_TTL_DAYS))
    if not cur.fetchone() or owner()!=expected:
        raise PermissionError


def target_ok(cur, chat, topic):
    # Prevent any accidental reuse of the rating or reminder theme.
    cur.execute("""SELECT 1 FROM public.sales_telegram_schedules WHERE chat_id=%s AND topic_id=%s
        UNION ALL SELECT 1 FROM public.telegram_group_reminders WHERE chat_id=%s AND topic_id=%s LIMIT 1""",
        (chat,topic,chat,topic))
    if cur.fetchone():
        raise Conflict


def parse_snapshot(data, now):
    if (type(data) is not dict or set(data)!={"complete","unfiltered","expected_count","observed_at",
        "from_date","through_date","reviews"} or data["complete"] is not True or data["unfiltered"] is not True):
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
    parsed=[]
    for row in rows:
        fields={"source_hash","source_date","restaurant_key","rating","issue"}
        if type(row) is not dict or set(row) not in (fields,fields|{"visible_order_number","order_number_confirmed"}):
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
        hashes.add(h)
        parsed.append((h,day,k,rate,issue,order))
    return observed,parsed


def state(cur, uid):
    cur.execute("SELECT * FROM wokker_vendor_reviews.binding WHERE singleton AND owner_id=%s",(uid,))
    b=cur.fetchone()
    cur.execute("SELECT key,name FROM public.restaurants WHERE "+ACTIVE+" ORDER BY name,key LIMIT 201")
    points=cur.fetchall()
    if len(points)>200:
        raise Conflict
    counts={}
    if b:
        cur.execute("SELECT state,count(*) AS n FROM wokker_vendor_reviews.seen WHERE revision=%s GROUP BY state",(str(b["revision"]),))
        counts={x["state"]:x["n"] for x in cur.fetchall()}
    return {"binding": None if not b else {
        "revision":str(b["revision"]), "topic_link":b["topic_link"],
        **{field:b[field] for field in CATEGORY_FIELDS},
        "interval_minutes":b["interval_minutes"],"test_state":b["test_state"],"tested_at":b["tested_at"].isoformat() if b["tested_at"] else None,
        "enabled":b["enabled_at"] is not None, "baseline_ready":b["baseline_at"] is not None,
        "last_checked":b["last_checked"].isoformat() if b["last_checked"] else None,
        "last_count":b["last_count"], "counts":counts},
        "points":[dict(p) for p in points],
        "send_available":allow_sends(),"test_available":allow_tests(),
        "source":"manual_complete_vendor_snapshot","maps_connected":False,"scheduler_running":False}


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


def action(key, uid, op, body):
    # A claim is committed before the provider call. If interrupted after
    # claim, the row is deliberately not retryable (no idempotency at Telegram).
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        actor(cur,key,uid)
        if op=="scope":
            if body!={}: raise ValueError
            return {"allowed":True}
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440191,))
        if op=="read":
            if body!={}: raise ValueError
            return state(cur,uid)
        if op=="save":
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
        fields={"revision","snapshot"} if op=="snapshot" else {"revision"}
        if type(body) is not dict or set(body)!=fields: raise ValueError
        rev=validate_revision(body["revision"])
        b=lock_binding(cur,uid,rev)
        if not b: raise Conflict
        if op=="disable":
            cur.execute("UPDATE wokker_vendor_reviews.binding SET enabled_at=NULL,baseline_at=NULL,last_checked=NULL,last_count=NULL WHERE singleton")
            cur.execute("UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL WHERE revision=%s AND state='pending'",(rev,))
            return state(cur,uid)
        target_ok(cur,b["chat_id"],b["topic_id"])
        if op=="enable":
            if not allow_sends() or b["test_state"]!="sent" or not b["test_receipt"] or not b["tested_at"] or b["enabled_at"] is not None: raise Conflict
            cur.execute("UPDATE wokker_vendor_reviews.binding SET enabled_at=clock_timestamp(),baseline_at=NULL,last_checked=NULL,last_count=NULL WHERE singleton")
            return state(cur,uid)
        if op=="test":
            if not allow_tests() or b["test_state"]!="untested" or b["enabled_at"] is not None: raise Conflict
            cur.execute("UPDATE wokker_vendor_reviews.binding SET test_state='attempted' WHERE singleton")
            db.commit()
            return finish(key,uid,rev)
        if not allow_sends() or b["test_state"]!="sent" or b["enabled_at"] is None: raise Conflict
        now=datetime.now(timezone.utc)
        if op=="snapshot":
            observed,rows=parse_snapshot(body["snapshot"],now)
            if observed<b["enabled_at"] or (b["last_checked"] and observed<=b["last_checked"]): raise Conflict
            cur.execute("SELECT key FROM public.restaurants WHERE "+ACTIVE+" AND key=ANY(%s::text[]) FOR SHARE",
                        (list(set(x[2] for x in rows)),))
            if {r["key"] for r in cur.fetchall()}!={x[2] for x in rows}: raise ValueError
            cutoff=b["enabled_at"].astimezone(MOSCOW).date()
            baseline=b["baseline_at"] is None
            for h,day,k,rate,issue,order in rows:
                status="baseline" if baseline else "pending" if day>=cutoff and eligible(b,rate) else "not_eligible"
                cur.execute("""INSERT INTO wokker_vendor_reviews.seen(source_hash,revision,first_seen,source_date,restaurant_key,rating,issue,state,visible_order_number)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(source_hash) DO NOTHING""",
                  (h,rev,observed,day,k,rate,issue,status,order if status=="pending" else None))
            # If a pending review vanished or was edited to a non-eligible
            # rating, suppress it rather than sending stale content. Never
            # revive an existing ID on edits/reappearance.
            eligible_hashes=[x[0] for x in rows if x[1]>=cutoff and eligible(b,x[3])]
            cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
                WHERE revision=%s AND state='pending' AND NOT(source_hash=ANY(%s::text[]))""",(rev,eligible_hashes))
            # Suppress changed content/rating, don't guess identity or resend.
            for h,day,k,rate,issue,order in rows:
                cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
                   WHERE source_hash=%s AND revision=%s AND state='pending'
                   AND (source_date,restaurant_key,rating,issue) IS DISTINCT FROM (%s,%s,%s,%s)""",
                   (h,rev,day,k,rate,issue))
                # An optional order number may disappear/change in the new view.
                # Never resend nor retain a number whose visible proof changed.
                cur.execute("""UPDATE wokker_vendor_reviews.seen SET visible_order_number=NULL
                    WHERE source_hash=%s AND revision=%s AND state=\'pending\'
                    AND visible_order_number IS DISTINCT FROM %s""",(h,rev,order))
            cur.execute("""UPDATE wokker_vendor_reviews.seen SET visible_order_number=NULL
                WHERE state=\'attempted\' AND attempted_at<clock_timestamp()-INTERVAL \'24 hours\'""")
            cur.execute("""UPDATE wokker_vendor_reviews.binding SET baseline_at=COALESCE(baseline_at,clock_timestamp()),
                       last_checked=%s,last_count=%s WHERE singleton""",(observed,len(rows)))
            return state(cur,uid)
        if op=="dispatch":
            if not b["baseline_at"] or not b["last_checked"] or b["last_checked"]<now-timedelta(minutes=10):
                raise Conflict
            cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL WHERE revision=%s
                AND state='pending' AND first_seen<clock_timestamp()-INTERVAL '24 hours'""",(rev,))
            cur.execute("""SELECT count(*) AS n FROM wokker_vendor_reviews.seen
                         WHERE attempted_at>clock_timestamp()-INTERVAL '1 hour'""")
            if cur.fetchone()["n"]>=10: raise Conflict
            cur.execute("""SELECT source_hash FROM wokker_vendor_reviews.seen WHERE revision=%s AND state='pending'
                ORDER BY first_seen,source_hash LIMIT 1 FOR UPDATE""",(rev,))
            row=cur.fetchone()
            if not row: return state(cur,uid)
            h=row["source_hash"]
            cur.execute("UPDATE wokker_vendor_reviews.seen SET state='attempted',attempted_at=clock_timestamp() WHERE source_hash=%s",(h,))
            db.commit()
            return finish(key,uid,rev,h,b["last_checked"])
        raise ValueError


def render(row):
    rating=row["rating"]
    heading={"complaint":"🔴 Жалоба","neutral":"🟡 Отзыв","praise":"🟢 Хороший отзыв"}[category(rating)]
    result=("<b>"+heading+"</b>\n<b>"+html.escape(row["name"])+"</b>"
            +"\n"+"⭐"*rating+" "+str(rating)+"/5"
            +"\nИсточник: Яндекс Еда"
            +"\nДата отзыва: "+row["source_date"].strftime("%d.%m.%Y"))
    order=row.get("visible_order_number")
    if valid_order_number(order):
        result+="\nЗаказ № "+order
    return result+"\n"+ISSUES[row["issue"]]


def finish(key,uid,rev,h=None,expected_checked=None):
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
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
                    or b["last_checked"]!=expected_checked): raise Conflict
            cur.execute("""SELECT s.*,r.name FROM wokker_vendor_reviews.seen s JOIN public.restaurants r
              ON r.key=s.restaurant_key WHERE s.source_hash=%s AND s.revision=%s AND s.state='attempted'
              AND lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
              AND lower(btrim(r.key)) NOT IN ('','office','офис') AND lower(btrim(r.name)) NOT IN ('','office','офис')
              FOR SHARE OF r,s""",(h,rev))
            row=cur.fetchone()
            if not row: raise Conflict
            if (not eligible(b,row["rating"]) or row["source_date"]<b["enabled_at"].astimezone(MOSCOW).date()
                or row["first_seen"]<datetime.now(timezone.utc)-timedelta(hours=24)
                or b["last_checked"]<datetime.now(timezone.utc)-timedelta(minutes=10)):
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
            cur.execute("UPDATE wokker_vendor_reviews.seen SET state=%s,receipt=%s,visible_order_number=NULL WHERE source_hash=%s",
                        (outcome,receipt if outcome=="sent" else None,h))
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


@routes.post(PREFIX+"/{op:scope|read|save|test|enable|disable|snapshot|dispatch}")
async def handle(request):
    if not owner(): return reply({"error":"unavailable"},404)
    if not is_portal_same_origin(request): return reply({"error":"forbidden"},403)
    try:
        key,uid=request_identity(request)
        if request.content_type!="application/json": raise ValueError
        raw=bytearray()
        async for part in request.content.iter_chunked(4096):
            raw.extend(part)
            if len(raw)>150000: raise ValueError
        body=json.loads(raw,object_pairs_hook=unique_pairs)
        return reply(await _run(action,key,uid,request.match_info["op"],body))
    except PermissionError:
        return reply({"error":"forbidden"},403)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        return reply({"error":"invalid_input"},400)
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
