"""Opt-in daily Yandex rating digest. No source scraper, credentials or automatic migration."""
import asyncio
from datetime import datetime, timedelta, timezone
import html
import json
import logging
import os
from pathlib import Path
import re
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo
from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor, Json
from config import SESSION_TTL_DAYS
from db import _run, get_conn
from routes.portal_session import _request_db_key, is_mobile_portal_session, is_portal_same_origin
from utils.sales_telegram_schedule import api, parse_link, send, verify_group
from utils.yandex_rating_image import card, send_photo

routes = web.RouteTableDef()
ROOT = Path(__file__).resolve().parents[1] / "frontend"
PREFIX = "/api/admin/yandex-ratings"
MOSCOW = ZoneInfo("Europe/Moscow")
SOURCES = ("vendor","maps")
MAX_AGE = timedelta(minutes=90)
GRACE = timedelta(minutes=15)
LIMIT = 100
ACTIVE = """lower(btrim(COALESCE(force_status,'open'))) IN ('','open')
    AND lower(btrim(key)) NOT IN ('','office','офис')
    AND lower(btrim(name)) NOT IN ('','office','офис')"""
logger=logging.getLogger(__name__)


class Conflict(Exception):
    pass


def owner():
    raw=os.getenv("WOKKER_YANDEX_RATINGS_OWNER_ID","")
    return int(raw) if os.getenv("WOKKER_YANDEX_RATINGS_ADMIN")=="1" and re.fullmatch(r"[1-9][0-9]{0,17}",raw) else None


def allow_tests():
    return os.getenv("WOKKER_YANDEX_RATINGS_TEST")=="1"


def allow_sends():
    return os.getenv("WOKKER_YANDEX_RATINGS_SEND")=="1"


def worker_enabled():
    return bool(owner() and allow_sends() and os.getenv("WOKKER_YANDEX_RATINGS_WORKER")=="1")


def reply(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})


def actor(cur, key, expected):
    cur.execute("""SELECT 1 FROM public.users u JOIN public.web_sessions s ON s.user_id=u.user_id
        WHERE u.user_id=%s AND s.token=%s AND u.is_super_admin IS TRUE AND u.is_fired IS FALSE
        AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
        AND s.last_used_at>NOW()-%s*INTERVAL '1 day'
        AND NOT EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
        FOR SHARE OF u,s""", (expected,key,SESSION_TTL_DAYS))
    if not cur.fetchone() or owner()!=expected:
        raise PermissionError



def owner_current(cur,uid):
    if owner()!=uid:
        raise PermissionError
    cur.execute("""SELECT 1 FROM public.users u WHERE u.user_id=%s AND u.is_super_admin IS TRUE AND u.is_fired IS FALSE
        AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
        AND NOT EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
        FOR SHARE OF u""",(uid,))
    if not cur.fetchone():
        raise PermissionError


def locks(cur):
    # Shared topic registry lock, before each module's own lock.
    cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440190,))
    cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440192,))


def target_ok(cur,chat,topic):
    cur.execute("""SELECT 1 FROM public.sales_telegram_schedules WHERE chat_id=%s AND topic_id=%s
        UNION ALL SELECT 1 FROM public.telegram_group_reminders WHERE chat_id=%s AND topic_id=%s LIMIT 1""",(chat,topic,chat,topic))
    if cur.fetchone():
        raise Conflict
    cur.execute("SELECT to_regclass('wokker_vendor_reviews.binding') AS registry")
    if cur.fetchone()["registry"]:
        cur.execute("SELECT 1 FROM wokker_vendor_reviews.binding WHERE chat_id=%s AND topic_id=%s",(chat,topic))
        if cur.fetchone():
            raise Conflict


def private_topic(client,chat):
    group=verify_group(client,chat)
    if group.get("username") or group.get("active_usernames"):
        raise Conflict


def fields(body,expected):
    if type(body) is not dict or set(body)!=set(expected):
        raise ValueError


def revision(value):
    if type(value) is not str or str(UUID(value))!=value:
        raise ValueError
    return value


def points(cur):
    cur.execute("SELECT key,name FROM public.restaurants WHERE "+ACTIVE+" ORDER BY name,key LIMIT %s FOR SHARE",(LIMIT+1,))
    p=cur.fetchall()
    if len(p)>LIMIT:
        raise Conflict
    return [dict(row) for row in p]


def parse_mapping(rows,active):
    if type(rows) is not list or len(rows)>LIMIT:
        raise ValueError
    result={}
    used={s:set() for s in SOURCES}
    keys={p["key"] for p in active}
    for row in rows:
        fields(row,("restaurant_key","vendor","maps"))
        k=row["restaurant_key"]
        if type(k) is not str or k not in keys or k in result:
            raise ValueError
        m={}
        for source in SOURCES:
            val=row[source]
            if val is None or val=="":
                continue
            if type(val) is not str or not val.isprintable() or val!=val.strip() or val in used[source]:
                raise ValueError
            # Public Maps numeric org ID, not user/review ID; Vendor exact visible business address.
            if source=="maps":
                if not re.fullmatch(r"[1-9][0-9]{0,19}",val):
                    raise ValueError
            elif not 5<=len(val)<=180 or any(x in val for x in ("@","http:","https:","<",">")):
                raise ValueError
            used[source].add(val)
            m[source]=val
        result[k]=m
    return result


def normalized_rating(value):
    # Accept only explicitly observed tenths; no floating rounding or interpolation.
    if value is None:
        return None
    if type(value) is not str or not re.fullmatch(r"(?:[1-4][.,][0-9]|5[.,]0|[1-5])",value):
        raise ValueError
    return int(value[0])*10+(int(value[-1]) if len(value)==3 else 0)


def parse_snapshot(data,now,mapping,active):
    fields(data,("source","complete","expected_count","observed_at","rows"))
    source=data["source"]
    if source not in SOURCES or data["complete"] is not True:
        raise ValueError
    if type(data["observed_at"]) is not str or len(data["observed_at"])>40:
        raise ValueError
    at=datetime.fromisoformat(data["observed_at"].replace("Z","+00:00"))
    if at.tzinfo is None or not now-timedelta(minutes=10)<=at<=now+timedelta(seconds=30) or at.astimezone(MOSCOW).date()!=now.astimezone(MOSCOW).date():
        raise ValueError
    expected={p["key"]:mapping.get(p["key"],{}).get(source) for p in active}
    expected={k:v for k,v in expected.items() if v}
    rows=data["rows"]
    if not expected or type(rows) is not list or type(data["expected_count"]) is not int or len(rows)!=data["expected_count"] or len(rows)!=len(expected):
        raise ValueError
    ratings={}
    for row in rows:
        base_fields={"restaurant_key","source_key","rating"}
        if type(row) is not dict or set(row) not in (base_fields,base_fields|{"number_of_five_star_reviews","next_user_rating","current_user_rating","needed_confirmed"}):
            raise ValueError
        needed=row.get("number_of_five_star_reviews")
        next_user=None
        current_user=None
        if "number_of_five_star_reviews" in row:
            if source!="vendor" or row["needed_confirmed"] is not True or type(needed) is not int or not 1<=needed<=1000000:
                raise ValueError
            next_user=normalized_rating(row["next_user_rating"])
            current_user=normalized_rating(row["current_user_rating"])
            if not current_user or not next_user or next_user<=current_user:
                raise ValueError
        k=row["restaurant_key"]
        if type(k) is not str or k not in expected or k in ratings or row["source_key"]!=expected[k]:
            raise ValueError
        rate=normalized_rating(row["rating"])
        if needed is not None and rate is None:
            raise ValueError
        ratings[k]={"source_key":expected[k],"tenths":rate,"number_of_five_star_reviews":needed,"next_user_rating":next_user,"current_user_rating":current_user}
    return source,at,ratings


def rating_label(n):
    if n is None:
        return "—"
    return f"{n//10},{n%10}"


def render(at,rows,markup=True):
    def bold(value):
        return "<b>"+html.escape(value)+"</b>" if markup else value
    lines=[bold("⭐ Рейтинги ресторанов"),at.astimezone(MOSCOW).strftime("%d.%m.%Y")]
    for r in rows:
        lines.extend(("",bold(r["name"]),f"Яндекс Еда: {rating_label(r['vendor'])} · Яндекс Карты: {rating_label(r['maps'])}"))
        needed=r.get("number_of_five_star_reviews")
        next_user=r.get("next_user_rating")
        lines.append("До следующей оценки: "+(f"{needed} × 5 → {rating_label(next_user)}" if needed is not None and next_user is not None else "—"))
    if any(r[s] is None for r in rows for s in SOURCES):
        lines.extend(("","— нет актуальных подтверждённых данных."))
    msg="\n".join(lines)
    if markup and len(msg.encode("utf-16-le"))//2>4096:
        raise Conflict
    return msg


def binding(cur,uid,expected=None):
    cur.execute("SELECT * FROM wokker_yandex_ratings.binding WHERE singleton FOR UPDATE")
    b=cur.fetchone()
    if b and (b["owner_id"]!=uid or (expected is not None and str(b["revision"])!=expected)):
        raise Conflict
    return b


def due(b,now):
    if not b or not b["enabled_at"] or b["test_state"]!="sent":
        return None
    local=now.astimezone(MOSCOW)
    hh,mm=map(int,b["daily_time"].split(":"))
    at=local.replace(hour=hh,minute=mm,second=0,microsecond=0)
    return at if b["enabled_at"]<=at<=local else None


def report(cur,b,active,now):
    fresh={}
    statuses={s:None for s in SOURCES}
    if b:
        cur.execute("SELECT source,observed_at,ratings FROM wokker_yandex_ratings.snapshot WHERE revision=%s",(str(b["revision"]),))
        for s in cur.fetchall():
            at=s["observed_at"]
            usable=now-MAX_AGE<=at<=now and at.astimezone(MOSCOW).date()==now.astimezone(MOSCOW).date()
            statuses[s["source"]]={"observed_at":at.isoformat(),"fresh":usable,"count":len(s["ratings"])}
            if usable:
                fresh[s["source"]]=s["ratings"]
    rows=[]
    for p in active:
        row=dict(name=p["name"],number_of_five_star_reviews=None,next_user_rating=None)
        for src in SOURCES:
            val=fresh.get(src,{}).get(p["key"])
            source_key=b["mapping"].get(p["key"],{}).get(src) if b else None
            row[src]=val["tenths"] if val and source_key and val["source_key"]==source_key else None
            if src=="vendor" and row[src] is not None:
                row["number_of_five_star_reviews"]=val.get("number_of_five_star_reviews")
                row["next_user_rating"]=val.get("next_user_rating")
        rows.append(row)
    rows.sort(key=lambda r:(r["vendor"] is None,-(r["vendor"] or 0),r["name"].casefold()))
    return rows,statuses


def state(cur,uid):
    b=binding(cur,uid)
    active=points(cur)
    now=datetime.now(timezone.utc)
    rows,statuses=report(cur,b,active,now)
    cur.execute("SELECT report_date,state FROM wokker_yandex_ratings.dispatch ORDER BY report_date DESC LIMIT 1")
    last=cur.fetchone()
    return {"binding":None if not b else {
        "revision":str(b["revision"]),"topic_link":b["topic_link"],"daily_time":b["daily_time"],
        "mapping":b["mapping"],"test_state":b["test_state"],"enabled":b["enabled_at"] is not None},
        "points":active,"sources":statuses,"preview":render(now,rows,False),
        "last_dispatch":None if not last else {"date":last["report_date"].isoformat(),"state":last["state"]},
        "test_available":allow_tests(),"send_available":allow_sends(),"scheduler_enabled":worker_enabled(),
        "collector_connected":False}


def action(key,uid,op,body):
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        actor(cur,key,uid)
        locks(cur)
        if op=="read":
            fields(body,())
            return state(cur,uid)
        if op=="preview":
            fields(body,())
            b=binding(cur,uid)
            now=datetime.now(timezone.utc)
            rows,_=report(cur,b,points(cur),now)
            return card(now.astimezone(MOSCOW),rows)
        if op=="save":
            fields(body,("revision","topic_link","daily_time","mapping"))
            prev=body["revision"]
            if prev is not None:
                revision(prev)
            b=binding(cur,uid,prev)
            if (b is None)!=(prev is None):
                raise Conflict
            chat,topic=parse_link(body["topic_link"])
            if type(chat) is not int or not -2**63<chat<0:
                raise ValueError
            t=body["daily_time"]
            if type(t) is not str or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",t):
                raise ValueError
            mapping=parse_mapping(body["mapping"],points(cur))
            target_ok(cur,chat,topic)
            cur.execute("DELETE FROM wokker_yandex_ratings.snapshot")
            cur.execute("""INSERT INTO wokker_yandex_ratings.binding(singleton,revision,owner_id,chat_id,topic_id,topic_link,
                daily_time,mapping,test_state) VALUES(true,%s,%s,%s,%s,%s,%s,%s,'untested')
                ON CONFLICT(singleton) DO UPDATE SET revision=EXCLUDED.revision,owner_id=EXCLUDED.owner_id,
                chat_id=EXCLUDED.chat_id,topic_id=EXCLUDED.topic_id,topic_link=EXCLUDED.topic_link,
                daily_time=EXCLUDED.daily_time,mapping=EXCLUDED.mapping,test_state='untested',enabled_at=NULL""",
                (str(uuid4()),uid,chat,topic,body["topic_link"].strip(),t,Json(mapping)))
            return state(cur,uid)
        fields(body,("revision","snapshot") if op=="snapshot" else ("revision",))
        rev=revision(body["revision"])
        b=binding(cur,uid,rev)
        if not b:
            raise Conflict
        if op=="disable":
            cur.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NULL WHERE singleton")
            return state(cur,uid)
        target_ok(cur,b["chat_id"],b["topic_id"])
        if op=="test":
            if not allow_tests() or b["test_state"]!="untested" or b["enabled_at"]:
                raise Conflict
            cur.execute("UPDATE wokker_yandex_ratings.binding SET test_state='attempted' WHERE singleton")
            db.commit()
            return finish_test(key,uid,rev)
        if op=="enable":
            active=points(cur)
            if not worker_enabled() or b["test_state"]!="sent" or b["enabled_at"] or not active or not all(
                all(b["mapping"].get(p["key"],{}).get(src) for src in SOURCES) for p in active):
                raise Conflict
            cur.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=clock_timestamp() WHERE singleton")
            return state(cur,uid)
        if op=="snapshot":
            now=datetime.now(timezone.utc)
            src,at,ratings=parse_snapshot(body["snapshot"],now,b["mapping"],points(cur))
            cur.execute("""INSERT INTO wokker_yandex_ratings.snapshot(source,revision,observed_at,ratings)
                VALUES(%s,%s,%s,%s) ON CONFLICT(source) DO UPDATE SET revision=EXCLUDED.revision,
                observed_at=EXCLUDED.observed_at,ratings=EXCLUDED.ratings
                WHERE wokker_yandex_ratings.snapshot.observed_at<EXCLUDED.observed_at RETURNING source""",
                (src,rev,at,Json(ratings)))
            if not cur.fetchone():
                raise Conflict
            return state(cur,uid)
        raise ValueError


def finish_test(key,uid,rev):
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        actor(cur,key,uid)
        locks(cur)
        b=binding(cur,uid,rev)
        if not b or not allow_tests() or b["test_state"]!="attempted" or b["enabled_at"]:
            raise Conflict
        target_ok(cur,b["chat_id"],b["topic_id"])
        outcome="unconfirmed"
        try:
            client=api()
            private_topic(client,b["chat_id"])
            receipt=send(client,b["chat_id"],b["topic_id"],"WOKKER · Проверка отдельной темы рейтингов. Рабочие данные не отправлены.")
            if type(receipt) is int and receipt>0:
                outcome="sent"
        except Exception:
            pass
        cur.execute("UPDATE wokker_yandex_ratings.binding SET test_state=%s WHERE singleton",(outcome,))
        return state(cur,uid)


def tick(now):
    uid=owner()
    if not worker_enabled():
        return
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        locks(cur)
        owner_current(cur,uid)
        b=binding(cur,uid)
        at=due(b,now)
        if at is None:
            return
        day=at.date()
        cur.execute("SELECT 1 FROM wokker_yandex_ratings.dispatch WHERE report_date=%s",(day,))
        if cur.fetchone():
            return
        target_ok(cur,b["chat_id"],b["topic_id"])
        rows,status=report(cur,b,points(cur),now)
        # Grace for the second source. Stale or missing ratings never become zero.
        if not any(r[s] is not None for r in rows for s in SOURCES):
            return
        if now<at+GRACE and not all(status[s] and status[s]["fresh"] for s in SOURCES):
            return
        card(at,rows)
        client=api()
        private_topic(client,b["chat_id"])
        rev=str(b["revision"])
        cur.execute("""INSERT INTO wokker_yandex_ratings.dispatch(report_date,revision,scheduled_at,state)
            VALUES(%s,%s,%s,'attempted') ON CONFLICT DO NOTHING RETURNING report_date""",(day,rev,at))
        if not cur.fetchone():
            return
    # Commit the global day claim before contacting Telegram; never retry an uncertain call.
    finish_day(uid,rev,day,client)


def finish_day(uid,rev,day,client):
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        locks(cur)
        outcome="skipped"
        receipt=None
        try:
            now=datetime.now(timezone.utc)
            if not worker_enabled():
                raise Conflict
            owner_current(cur,uid)
            b=binding(cur,uid,rev)
            at=due(b,now)
            if not at or at.date()!=day:
                raise Conflict
            target_ok(cur,b["chat_id"],b["topic_id"])
            rows,status=report(cur,b,points(cur),now)
            if not any(r[s] is not None for r in rows for s in SOURCES):
                raise Conflict
            png=card(at,rows)
            private_topic(client,b["chat_id"])
        except (Conflict,PermissionError):
            pass
        except Exception:
            outcome="unconfirmed"
        else:
            outcome="unconfirmed"
            try:
                receipt=send_photo(client,b["chat_id"],b["topic_id"],png)
                if type(receipt) is int and receipt>0:
                    outcome="sent"
            except Exception:
                pass
        cur.execute("UPDATE wokker_yandex_ratings.dispatch SET state=%s,receipt=%s WHERE report_date=%s AND revision=%s AND state='attempted'",
                    (outcome,receipt if outcome=="sent" else None,day,rev))


async def worker():
    while True:
        try:
            await _run(tick,datetime.now(timezone.utc))
        except Exception as exc:
            logger.warning("Yandex ratings schedule: %s",type(exc).__name__)
        await asyncio.sleep(60)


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



@routes.post(PREFIX+"/{op:read|save|test|enable|disable|snapshot|preview}")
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
        result=await _run(action,key,uid,request.match_info["op"],body)
        if request.match_info["op"]=="preview":
            return web.Response(body=result,content_type="image/png",headers={"Cache-Control":"no-store"})
        return reply(result)
    except PermissionError:
        return reply({"error":"forbidden"},403)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        return reply({"error":"invalid_input"},400)
    except Conflict:
        return reply({"error":"conflict_or_not_ready"},409)
    except DatabaseError:
        return reply({"error":"database_unavailable"},503)


@routes.get("/admin/yandex-ratings")
async def page(request):
    try:
        key,uid=request_identity(request)
        await _run(verify_identity,key,uid)
    except PermissionError: raise web.HTTPNotFound()
    except DatabaseError: raise web.HTTPServiceUnavailable()
    return web.FileResponse(ROOT/"admin-yandex-ratings.html",headers={"Cache-Control":"no-store"})


@routes.get("/admin-yandex-ratings.js")
async def script(_request):
    return web.FileResponse(ROOT/"admin-yandex-ratings.js",headers={"Cache-Control":"no-store"})

