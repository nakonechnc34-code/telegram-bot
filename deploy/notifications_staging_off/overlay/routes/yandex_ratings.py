"""Opt-in daily Yandex rating digest. No source scraper, credentials or automatic migration."""
import asyncio
from datetime import datetime, timedelta, timezone
import html
import json
import logging
import os
from pathlib import Path
import re
from time import monotonic, sleep
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo
from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor, Json
from config import SESSION_TTL_DAYS
from db import _run
from utils.yandex_db import get_conn, Unavailable
from utils import ratings_schedule_runtime as runtime
from scripts.sales_telegram_demo import DemoError
from routes.portal_session import _request_db_key, is_mobile_portal_session, is_portal_same_origin
from utils.sales_telegram_schedule import api, parse_link, send, verify_group
from utils.yandex_rating_image import card, send_photo

routes = web.RouteTableDef()
ROOT = Path(__file__).resolve().parents[1] / "frontend"
PREFIX = "/api/admin/yandex-ratings"
MOSCOW = ZoneInfo("Europe/Moscow")
SOURCES = ("vendor","maps")
VENDOR_ONLY_SCHEDULE_ID = "WOKKER_YANDEX_RATINGS_VENDOR_ONLY_SCHEDULE_ID"
MAX_AGE = timedelta(minutes=90)
GRACE = timedelta(minutes=15)
LIMIT = 100
SCHEDULE_LIMIT = 100
MAX_PROVIDER_ATTEMPTS = 4
KINDS=("ratings","overview")
ACTIVE = """lower(btrim(COALESCE(force_status,'open'))) IN ('','open')
    AND lower(btrim(key)) NOT IN ('','office','офис')
    AND lower(btrim(name)) NOT IN ('','office','офис')"""
logger=logging.getLogger(__name__)


class Conflict(Exception):
    pass


def owner():
    raw=os.getenv("WOKKER_YANDEX_RATINGS_OWNER_ID","")
    return int(raw) if os.getenv("WOKKER_YANDEX_RATINGS_ADMIN")=="1" and re.fullmatch(r"[1-9][0-9]{0,17}",raw) else None


def rating_sources(binding=None):
    """Explicit one-schedule override; no schema or change to other owners/schedules."""
    raw=os.getenv(VENDOR_ONLY_SCHEDULE_ID)
    if not raw:return SOURCES
    try:
        if str(UUID(raw))!=raw:raise ValueError
    except (ValueError,TypeError,AttributeError):raise Conflict from None
    if binding is not None and str(binding["schedule_id"])==raw:
        # Never broaden the explicit territory-only report into a network report.
        if binding["territory_id"] is None:raise Conflict
        return ("vendor",)
    return SOURCES


# Exact selected schedule contract; no effect when the UUID is unset.
VENDOR_TERRITORY_KEYS=frozenset({"cdm","erevan_plaza","kuzminki_mall","moskva_city","okeaniya","shchelkovskaya"})
VENDOR_NETWORK_KEYS=VENDOR_TERRITORY_KEYS|frozenset({"belyaevo","mega_himki","mega_teplyy_stan","metropolis","polkovaya","shuka","tsvetnoy","vernadka"})
VENDOR_PERIODS={"0":[3,1],"2":[2,1],"4":[2,1]}


def vendor_schedule_contract(b,active,network,mapping):
    return bool(b["territory_id"] is not None and b["daily_time"]=="15:30"
        and b["weekdays"]==[0,2,4] and b["overview_periods"]==VENDOR_PERIODS
        and b["include_overview"] and len(active)==len(VENDOR_TERRITORY_KEYS)
        and len(network)==len(VENDOR_NETWORK_KEYS) and {p["key"] for p in active}==VENDOR_TERRITORY_KEYS
        and {p["key"] for p in network}==VENDOR_NETWORK_KEYS
        and mapping and all(mapping.get(p["key"],{}).get("vendor") for p in network))


def vendor_readiness(cur,b,active,network,v,now):
    from utils import yandex_review_digest as digest
    local=now.astimezone(MOSCOW)
    result={"scope_ready":False,"service_ready":False,"period":None,"aggregate_ready":False,
            "network_points":len(network),"territory_points":len(active),"ratings":0,"forecasts":0,"rating_snapshot_complete":False}
    result["scope_ready"]=vendor_schedule_contract(b,active,network,v["mapping"] if v else None)
    result["service_ready"]=overview_available() and digest.selected_service()==digest.ALL_SERVICES
    if not result["scope_ready"]:
        return result
    rows,status=report(cur,v,active,now,("vendor",),network=network)
    result["rating_snapshot_complete"]=bool(status["vendor"] and status["vendor"]["fresh"] and status["vendor"]["scope_complete"])
    result["ratings"]=sum(x["vendor"] is not None for x in rows)
    result["forecasts"]=sum(x["number_of_five_star_reviews"] is not None and x["next_user_rating"] is not None for x in rows)
    if local.weekday() in b["weekdays"]:
        start,end=period_for(b,now)
        result["period"]=[start.isoformat(),end.isoformat()]
        if result["service_ready"]:
            result["aggregate_ready"]=digest.read_overview(cur,active,now,start,end,all_points=network) is not None
    return result


def rating_card(at,rows,sources):
    return card(at,rows,include_maps=False) if sources==("vendor",) else card(at,rows)


def allow_tests():
    return os.getenv("WOKKER_YANDEX_RATINGS_TEST")=="1"


def allow_sends():
    return os.getenv("WOKKER_YANDEX_RATINGS_SEND")=="1"


def worker_enabled():
    return bool(owner() and allow_sends() and os.getenv("WOKKER_YANDEX_RATINGS_WORKER")=="1")


def overview_available():
    if (os.getenv("WOKKER_YANDEX_OVERVIEW_ENABLE")!="1" or os.getenv("WOKKER_VENDOR_REVIEW_AGGREGATE")!="1"
            or os.getenv("WOKKER_VENDOR_REVIEW_ADMIN")!="1" or os.getenv("WOKKER_VENDOR_REVIEW_OWNER_ID")!=str(owner())):
        return False
    try:
        from utils import yandex_review_digest
        return callable(yandex_review_digest.overview_png)
    except (ImportError,AttributeError):
        return False


def reply(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})


def actor(cur, key, expected):
    cur.execute("""SELECT 1 WHERE wokker_yandex_acl.owner_session(%s,%s)""", (expected,key))
    if not cur.fetchone() or owner()!=expected:
        raise PermissionError



def owner_current(cur,uid):
    if owner()!=uid:
        raise PermissionError
    cur.execute("""SELECT 1 WHERE wokker_yandex_acl.owner_active(%s)""",(uid,))
    if not cur.fetchone():
        raise PermissionError


def locks(cur):
    # Shared topic registry lock, before each module's own lock.
    cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440190,))
    cur.execute("SELECT pg_advisory_xact_lock(%s)",(572440192,))


def target_ok(cur,chat,topic):
    cur.execute("""SELECT 1 WHERE wokker_yandex_acl.topic_conflict(%s,%s)""",(chat,topic))
    if cur.fetchone():
        raise Conflict
    cur.execute("SELECT to_regclass('wokker_vendor_reviews.binding') AS registry")
    if cur.fetchone()["registry"]:
        cur.execute("SELECT 1 FROM wokker_vendor_reviews.binding WHERE chat_id=%s AND topic_id=%s AND owner_id IS DISTINCT FROM %s",(chat,topic,owner()))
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


def points(cur,territory_id=None,include_scope=False):
    sql=("SELECT key,name,territory_manager_id" if include_scope else "SELECT key,name")+" FROM wokker_yandex_acl.active_points(NULL,%s) ORDER BY name,key LIMIT %s"
    cur.execute(sql,(territory_id,LIMIT+1))
    p=cur.fetchall()
    if len(p)>LIMIT:
        raise Conflict
    return [dict(row) for row in p]


def territories(cur):
    # Same point-assignment semantics as Sales; never infer territory from restaurant name.
    cur.execute("SELECT user_id,full_name FROM wokker_yandex_acl.territories() ORDER BY full_name,user_id LIMIT %s",(LIMIT+1,))
    data=cur.fetchall()
    if len(data)>LIMIT:
        raise Conflict
    return [{"id":str(x["user_id"]),"name":x["full_name"]} for x in data]


def scope_points(cur,territory_id):
    if territory_id is not None and str(territory_id) not in {x["id"] for x in territories(cur)}:
        return []
    return points(cur,territory_id)


def parse_territory(value):
    if value is None:
        return None
    if type(value) is not str or not re.fullmatch(r"[1-9][0-9]{0,17}",value):
        raise ValueError
    return int(value)


def parse_weekdays(values):
    if type(values) is not list or not 1<=len(values)<=7 or any(type(x) is not int or not 0<=x<=6 for x in values) or len(set(values))!=len(values):
        raise ValueError
    return sorted(values)


def parse_periods(values,weekdays):
    if type(values) is not dict or set(values)!={str(d) for d in weekdays}:
        raise ValueError
    cleaned={}
    for day in weekdays:
        pair=values[str(day)]
        if type(pair) is not list or len(pair)!=2 or any(type(n) is not int or not 1<=n<=7 for n in pair) or pair[0]<pair[1]:
            raise ValueError
        cleaned[str(day)]=pair
    return cleaned


def period_for(b,at):
    day=at.astimezone(MOSCOW).date()
    start,end=b["overview_periods"][str(day.weekday())]
    return day-timedelta(days=start),day-timedelta(days=end)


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
    lines=[bold("Рейтинг ресторанов"),at.astimezone(MOSCOW).strftime("%d.%m.%Y")]
    for r in rows:
        lines.extend(("",bold(r["name"]),f"Яндекс.Доставка: {rating_label(r['vendor'])} · Яндекс.Карты: {rating_label(r['maps'])}"))
        needed=r.get("number_of_five_star_reviews")
        next_user=r.get("next_user_rating")
        lines.append("Пятёрок для роста: "+(str(needed) if needed is not None and next_user is not None else "—"))
    if any(r[s] is None for r in rows for s in SOURCES):
        lines.extend(("","— нет актуальных подтверждённых данных."))
    msg="\n".join(lines)
    if markup and len(msg.encode("utf-16-le"))//2>4096:
        raise Conflict
    return msg


def setting(cur,uid,lock=False):
    cur.execute("SELECT * FROM wokker_yandex_ratings.settings WHERE singleton"+(" FOR UPDATE NOWAIT" if lock else ""))
    v=cur.fetchone()
    if v and v["owner_id"]!=uid:
        raise Conflict
    return v


def schedule(cur,uid,schedule_id,expected=None,lock=False):
    cur.execute("SELECT * FROM wokker_yandex_ratings.binding WHERE schedule_id=%s"+(" FOR UPDATE NOWAIT" if lock else ""), (schedule_id,))
    b=cur.fetchone()
    if not b or b["owner_id"]!=uid or (expected is not None and str(b["revision"])!=expected):
        raise Conflict
    return b


def all_schedules(cur,uid):
    cur.execute("SELECT * FROM wokker_yandex_ratings.binding WHERE owner_id=%s ORDER BY daily_time,schedule_id LIMIT %s",(uid,SCHEDULE_LIMIT+1))
    data=cur.fetchall()
    if len(data)>SCHEDULE_LIMIT:
        raise Conflict
    return data


def due(b,now):
    if not b or not b["enabled_at"] or b["test_state"]!="sent":
        return None
    local=now.astimezone(MOSCOW)
    if local.weekday() not in b["weekdays"]:
        return None
    hh,mm=map(int,b["daily_time"].split(":"))
    at=local.replace(hour=hh,minute=mm,second=0,microsecond=0)
    return at if b["enabled_at"]<=at<=local else None


def previous_due(b,now):
    # The preceding *selected* Moscow weekday can be several days back.
    # Do not backfill a prior day or report dates before activation.
    local=now.astimezone(MOSCOW)
    for days in range(1,8):
        end_of_day=(local-timedelta(days=days)).replace(hour=23,minute=59,second=59,microsecond=999999)
        at=due(b,end_of_day)
        if at is not None:
            return at
    return None


def report(cur,v,active,now,sources=SOURCES,*,network=None):
    if sources not in (SOURCES,("vendor",)):raise ValueError
    fresh={}
    statuses={s:None for s in sources}
    if v:
        cur.execute("""SELECT source,observed_at,ratings FROM wokker_yandex_ratings.snapshot
            WHERE revision=%s AND report_date=%s AND source=ANY(%s::text[])""",(str(v["revision"]),now.astimezone(MOSCOW).date(),list(sources)))
        for s in cur.fetchall():
            at=s["observed_at"]
            usable=now-MAX_AGE<=at<=now and at.astimezone(MOSCOW).date()==now.astimezone(MOSCOW).date()
            source=s["source"]
            expected={p["key"]:v["mapping"].get(p["key"],{}).get(source) for p in (network if network is not None else active)}
            exact=bool(expected and all(expected.values()) and set(s["ratings"])==set(expected)
                       and all(s["ratings"][k].get("source_key")==a for k,a in expected.items())
                       and (network is None or all(x.get("tenths") is not None for x in s["ratings"].values())))
            statuses[source]={"observed_at":at.isoformat(),"fresh":usable,"count":len(s["ratings"]),"scope_complete":exact}
            if usable:
                fresh[s["source"]]=s["ratings"]
    rows=[]
    for p in active:
        row=dict(name=p["name"],number_of_five_star_reviews=None,next_user_rating=None)
        for src in sources:
            val=fresh.get(src,{}).get(p["key"])
            source_key=v["mapping"].get(p["key"],{}).get(src) if v else None
            row[src]=val["tenths"] if val and source_key and val["source_key"]==source_key else None
            if src=="vendor" and row[src] is not None:
                row["number_of_five_star_reviews"]=val.get("number_of_five_star_reviews")
                row["next_user_rating"]=val.get("next_user_rating")
        rows.append(row)
    rows.sort(key=lambda r:(r["vendor"] is None,-(r["vendor"] or 0),r["name"].casefold()))
    return rows,statuses


def state(cur,uid):
    v=setting(cur,uid)
    with_scope=points(cur,include_scope=True)
    active=[{"key":p["key"],"name":p["name"]} for p in with_scope]
    now=datetime.now(timezone.utc)
    rows,statuses=report(cur,v,active,now)
    available=territories(cur)
    valid_ids={int(t["id"]) for t in available}
    today=now.astimezone(MOSCOW).date()
    bases=all_schedules(cur,uid)
    cur.execute("""SELECT DISTINCT ON (d.schedule_id,d.kind) d.schedule_id,d.kind,d.report_date,d.state
        FROM wokker_yandex_ratings.dispatch d JOIN wokker_yandex_ratings.binding b USING(schedule_id)
        WHERE b.owner_id=%s ORDER BY d.schedule_id,d.kind,d.scheduled_at DESC""",(uid,))
    latest={(str(r["schedule_id"]),r["kind"]):{"date":r["report_date"].isoformat(),"state":r["state"]} for r in cur.fetchall()}
    cur.execute("""SELECT d.schedule_id,d.kind,d.scheduled_at FROM wokker_yandex_ratings.dispatch d
        JOIN wokker_yandex_ratings.binding b USING(schedule_id) WHERE b.owner_id=%s AND d.report_date>=%s AND d.report_date<%s""",(uid,today-timedelta(days=7),today))
    prior={(str(r["schedule_id"]),r["kind"],r["scheduled_at"]) for r in cur.fetchall()}
    schedules=[]
    for b in bases:
        sid=str(b["schedule_id"])
        territory=b["territory_id"]
        scoped=active if territory is None else [p for p in with_scope if territory in valid_ids and p["territory_manager_id"]==territory]
        sources=rating_sources(b)
        ready=bool(v and scoped and all(all(v["mapping"].get(p["key"],{}).get(src) for src in sources) for p in scoped))
        at=previous_due(b,now)
        vendor_status=vendor_readiness(cur,b,scoped,active,v,now) if sources==("vendor",) else None
        schedules.append({"schedule_id":sid,"revision":str(b["revision"]),
            "territory_id":None if territory is None else str(territory),
            "topic_link":b["topic_link"],"daily_time":b["daily_time"],"weekdays":b["weekdays"],"overview_periods":b["overview_periods"],
            "test_state":b["test_state"],"enabled":b["enabled_at"] is not None,"scope_count":len(scoped),
            "mapping_ready":ready,"include_overview":b["include_overview"],"include_maps":"maps" in sources,"vendor_readiness":vendor_status,
            "last_dispatch":{kind:latest.get((sid,kind)) for kind in KINDS},
            "previous_scheduled_day":at.date().isoformat() if at else None,
            "missed_previous_day":{kind:bool(at and (sid,kind,at) not in prior) for kind in KINDS if kind=="ratings" or b["include_overview"]}})
    recovery=None
    if os.getenv("WOKKER_YANDEX_REPORT_RECOVERY")=="1":
        from utils import yandex_report_recovery
        recovery=yandex_report_recovery.available(now)
    return {"mapping_revision":str(v["revision"]) if v else None,"mapping":v["mapping"] if v else {},
        "schedules":schedules,"territories":available,"points":active,"sources":statuses,
        "preview":render(now,rows,False),"test_available":allow_tests(),"send_available":allow_sends(),
        "scheduler_enabled":worker_enabled(),"overview_available":overview_available(),"collector_connected":False,
        "correction_available":os.getenv("WOKKER_YANDEX_RATINGS_CORRECTION")=="1",
        "recovery_available":recovery}


def set_short_lock_timeout(cur):
    # No administration HTTP call waits for a slow in-flight provider request.
    cur.execute("SET LOCAL lock_timeout='1500ms'")


def accept_snapshot(cur,uid,body,now):
    fields(body,("mapping_revision","snapshot"))
    v=setting(cur,uid,True)
    if not v or str(v["revision"])!=revision(body["mapping_revision"]):
        raise Conflict
    src,at,ratings=parse_snapshot(body["snapshot"],now,v["mapping"],points(cur))
    cur.execute("""INSERT INTO wokker_yandex_ratings.snapshot(source,report_date,revision,observed_at,ratings)
        VALUES(%s,%s,%s,%s,%s) ON CONFLICT(source,report_date) DO UPDATE SET revision=EXCLUDED.revision,
        observed_at=EXCLUDED.observed_at,ratings=EXCLUDED.ratings
        WHERE wokker_yandex_ratings.snapshot.observed_at<EXCLUDED.observed_at RETURNING source""",
        (src,at.astimezone(MOSCOW).date(),str(v["revision"]),at,Json(ratings)))
    if not cur.fetchone():
        raise Conflict
    return len(ratings)


def action(key,uid,op,body):
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        set_short_lock_timeout(cur)
        actor(cur,key,uid)
        if op=="scope":
            fields(body,())
            return {"allowed":True}
        if op=="read":
            fields(body,())
            return state(cur,uid)
        if op=="preview":
            fields(body,("schedule_id","kind"))
            if body["kind"] not in KINDS:
                raise ValueError
            b=schedule(cur,uid,revision(body["schedule_id"])) if body["schedule_id"] is not None else None
            now=datetime.now(timezone.utc)
            if rating_sources(b)==("vendor",):
                local=now.astimezone(MOSCOW)
                if local.weekday() not in b["weekdays"]:
                    raise Conflict
                png=ready_payload(cur,b,local,now,body["kind"])
                if png is None:
                    raise Conflict
                return png
            active=scope_points(cur,b["territory_id"]) if b else points(cur)
            if body["kind"]=="overview":
                # Preview only current chosen weekday. Config displays future period dates without manufacturing future data.
                if b and now.astimezone(MOSCOW).weekday() not in b["weekdays"]:
                    raise Conflict
                start,end=period_for(b,now) if b else (now.astimezone(MOSCOW).date()-timedelta(days=3),now.astimezone(MOSCOW).date()-timedelta(days=1))
                png=overview_payload(cur,active,now,start,end)
                if png is None:
                    raise Conflict
                return png
            sources=rating_sources(b)
            rows,_=report(cur,setting(cur,uid),active,now)
            return rating_card(now.astimezone(MOSCOW),rows,sources)
        locks(cur)
        if op=="save_mapping":
            fields(body,("mapping_revision","mapping"))
            v=setting(cur,uid,True)
            prev=body["mapping_revision"]
            if prev is not None:
                revision(prev)
            if (v is None)!=(prev is None) or (v and str(v["revision"])!=prev):
                raise Conflict
            mapping=parse_mapping(body["mapping"],points(cur))
            cur.execute("""INSERT INTO wokker_yandex_ratings.settings(singleton,owner_id,revision,mapping)
                VALUES(true,%s,%s,%s) ON CONFLICT(singleton) DO UPDATE SET revision=EXCLUDED.revision,mapping=EXCLUDED.mapping""",
                (uid,str(uuid4()),Json(mapping)))
            # Changing identity mappings invalidates eligibility until owner reviews and enables again.
            cur.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NULL WHERE owner_id=%s",(uid,))
            return state(cur,uid)
        if op=="snapshot":
            accept_snapshot(cur,uid,body,datetime.now(timezone.utc))
            return state(cur,uid)
        if op=="save_schedule":
            fields(body,("schedule_id","revision","topic_link","daily_time","weekdays","territory_id","include_overview","overview_periods"))
            sid,prev=body["schedule_id"],body["revision"]
            if (sid is None)!=(prev is None):
                raise ValueError
            b=schedule(cur,uid,revision(sid),revision(prev),True) if sid is not None else None
            if not b and len(all_schedules(cur,uid))>=SCHEDULE_LIMIT:
                raise Conflict
            territory_id=parse_territory(body["territory_id"])
            # Retain exact scoped selection for the explicitly Vendor-only schedule.
            if b and rating_sources(b)==("vendor",) and territory_id!=b["territory_id"]:
                raise Conflict
            if not scope_points(cur,territory_id):
                raise Conflict
            chat,topic=parse_link(body["topic_link"])
            if type(chat) is not int or not -2**63<chat<0:
                raise ValueError
            t=body["daily_time"]
            if type(t) is not str or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",t):
                raise ValueError
            weekdays=parse_weekdays(body["weekdays"])
            periods=parse_periods(body["overview_periods"],weekdays)
            overview=body["include_overview"]
            if type(overview) is not bool or (overview and not overview_available()):
                raise ValueError
            target_ok(cur,chat,topic)
            # Same target/slot is one eligible schedule. Merge weekdays in that existing entry.
            cur.execute("""SELECT 1 FROM wokker_yandex_ratings.binding WHERE chat_id=%s AND topic_id=%s
                AND daily_time=%s AND (%s::uuid IS NULL OR schedule_id<>%s::uuid)""",(chat,topic,t,sid,sid))
            if cur.fetchone():
                raise Conflict
            test_state="untested"
            if b and b["chat_id"]==chat and b["topic_id"]==topic and b["territory_id"]==territory_id and b["test_state"]=="sent":
                test_state="sent"
            cur.execute("""INSERT INTO wokker_yandex_ratings.binding(schedule_id,revision,owner_id,territory_id,chat_id,topic_id,
                topic_link,daily_time,weekdays,overview_periods,include_overview,test_state) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(schedule_id) DO UPDATE SET revision=EXCLUDED.revision,territory_id=EXCLUDED.territory_id,
                chat_id=EXCLUDED.chat_id,topic_id=EXCLUDED.topic_id,topic_link=EXCLUDED.topic_link,
                daily_time=EXCLUDED.daily_time,weekdays=EXCLUDED.weekdays,overview_periods=EXCLUDED.overview_periods,include_overview=EXCLUDED.include_overview,test_state=EXCLUDED.test_state,enabled_at=NULL""",
                (sid or str(uuid4()),str(uuid4()),uid,territory_id,chat,topic,body["topic_link"].strip(),t,weekdays,Json(periods),overview,test_state))
            return state(cur,uid)
        fields(body,("schedule_id","revision"))
        sid,rev=revision(body["schedule_id"]),revision(body["revision"])
        b=schedule(cur,uid,sid,rev,True)
        if op=="disable":
            cur.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NULL WHERE schedule_id=%s",(sid,))
            return state(cur,uid)
        target_ok(cur,b["chat_id"],b["topic_id"])
        if op=="test":
            if not allow_tests() or b["test_state"]!="untested" or b["enabled_at"]:
                raise Conflict
            cur.execute("UPDATE wokker_yandex_ratings.binding SET test_state='attempted' WHERE schedule_id=%s",(sid,))
            db.commit()
            return finish_test(key,uid,sid,rev)
        if op=="enable":
            v=setting(cur,uid)
            active=scope_points(cur,b["territory_id"])
            if not worker_enabled() or (b["include_overview"] and not overview_available()) or b["test_state"]!="sent" or b["enabled_at"] or not v or not active or not all(
                all(v["mapping"].get(p["key"],{}).get(src) for src in rating_sources(b)) for p in active):
                raise Conflict
            cur.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=clock_timestamp() WHERE schedule_id=%s",(sid,))
            return state(cur,uid)
        raise ValueError


def finish_test(key,uid,sid,rev):
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        set_short_lock_timeout(cur)
        actor(cur,key,uid)
        b=schedule(cur,uid,sid,rev,True)
        if not allow_tests() or b["test_state"]!="attempted" or b["enabled_at"]:
            raise Conflict
        target_ok(cur,b["chat_id"],b["topic_id"])
        outcome="unconfirmed"
        try:
            client=api()
            private_topic(client,b["chat_id"])
            receipt=send(client,b["chat_id"],b["topic_id"],"WOKKER · Проверка темы рейтингов. Рабочие данные не отправлены.")
            if type(receipt) is int and receipt>0:
                outcome="sent"
        except Exception:
            pass
        cur.execute("UPDATE wokker_yandex_ratings.binding SET test_state=%s WHERE schedule_id=%s",(outcome,sid))
        return state(cur,uid)


def ready_report(cur,b,at,now):
    sources=rating_sources(b);v=setting(cur,b["owner_id"]);active=scope_points(cur,b["territory_id"])
    if sources==("vendor",):
        network=points(cur)
        if not vendor_schedule_contract(b,active,network,v["mapping"] if v else None):
            return None
        # Verify network and render the territory from the same SQL result.
        rows,status=report(cur,v,active,now,sources,network=network)
        snapshot=status["vendor"]
        if not snapshot or not snapshot["fresh"] or not snapshot["scope_complete"]:
            return None
        if not all(row["vendor"] is not None and row["number_of_five_star_reviews"] is not None
                   and row["next_user_rating"] is not None for row in rows):
            return None
        return rows
    rows,status=report(cur,v,active,now)
    # A temporarily unavailable source must not prevent a confirmed different source forever.
    if not any(r[s] is not None for r in rows for s in sources):
        return None
    if now<at+GRACE:
        if not all(status[s] and status[s]["fresh"] for s in sources):return None
    return rows


def overview_payload(cur,active,now,start,end):
    if not overview_available() or not active:
        return None
    from utils import yandex_review_digest
    result=yandex_review_digest.overview_png(cur,active,now,start,end)
    if result is None:
        return None
    if type(result) is not bytes or not result.startswith(b"\x89PNG\r\n\x1a\n") or len(result)>5_000_000:
        raise ValueError
    return result


def vendor_overview_payload(cur,b,active,now,start,end):
    from utils import yandex_review_digest as digest
    network=points(cur);v=setting(cur,b["owner_id"])
    if not vendor_schedule_contract(b,active,network,v["mapping"] if v else None) or not overview_available():
        return None
    data=digest.read_overview(cur,active,now,start,end,all_points=network)
    return digest.render_png(data) if data else None


def ready_payload(cur,b,at,now,kind):
    if kind=="overview":
        if not b["include_overview"]:
            return None
        active=scope_points(cur,b["territory_id"])
        if rating_sources(b)==("vendor",):
            return vendor_overview_payload(cur,b,active,now,*period_for(b,at))
        return overview_payload(cur,active,now,*period_for(b,at))
    rows=ready_report(cur,b,at,now)
    return None if rows is None else rating_card(at,rows,rating_sources(b))


def check_due(cur,uid,sid,rev,now,kind,lock=False):
    owner_current(cur,uid)
    b=schedule(cur,uid,sid,rev,lock)
    at=due(b,now)
    if at is None:
        raise Conflict
    target_ok(cur,b["chat_id"],b["topic_id"])
    cur.execute("""SELECT 1 FROM wokker_yandex_ratings.dispatch
        WHERE kind=%s AND ((schedule_id=%s AND scheduled_at=%s) OR (chat_id=%s AND topic_id=%s AND scheduled_at=%s))
        LIMIT 1""",(kind,sid,at,b["chat_id"],b["topic_id"],at))
    if cur.fetchone():
        raise Conflict
    png=ready_payload(cur,b,at,now,kind)
    return b,at,png


_DISPATCH_PHASES=frozenset({"candidate_read","provider_preflight","claim_transaction","finish_claimed",
    "finish_connection","finish_setup","revalidate","send_photo","finalize_update","finalize_commit"})
_DISPATCH_PROVIDER=frozenset({"not_called","send_photo_called_unknown","validated_receipt_returned"})


def _dispatch_diagnostic(kind,phase,exc,provider="not_called"):
    # Fixed categories only. No schedule/chat/topic, receipt ID, payload,
    # credentials, exception text or raw provider response. A validated
    # receipt marker is local evidence only, not a committed dispatch.
    if kind not in KINDS or phase not in _DISPATCH_PHASES or provider not in _DISPATCH_PROVIDER:
        return
    if isinstance(exc,Unavailable): reason="database_unavailable"
    elif isinstance(exc,DatabaseError):
        code=getattr(exc,"pgcode",None)
        if code in ("55P03","57014"): reason="timeout_or_lock"
        elif code=="25P02": reason="aborted_transaction"
        elif code in ("25P03","25P04"): reason="transaction_timeout"
        elif code=="42501": reason="database_permission"
        elif isinstance(code,str) and code.startswith("08"): reason="database_connection"
        else: reason="database_error"
    elif isinstance(exc,DemoError): reason="provider_error"
    elif isinstance(exc,Conflict): reason="conflict"
    elif isinstance(exc,PermissionError): reason="permission"
    elif isinstance(exc,TimeoutError): reason="timeout"
    elif isinstance(exc,OSError): reason="network"
    else: reason="other"
    logger.warning("Yandex ratings dispatch diagnostic kind=%s phase=%s reason=%s provider=%s",
                   kind,phase,reason,provider)


def tick(now,retry_after=None,execution="inline"):
    if not worker_enabled() or runtime.mode()!=execution:
        return
    try:
        with runtime.admission(execution,get_conn,owner()) as db:
            _tick(now,retry_after)
            runtime.record(db,"cycle_complete")
    except runtime.Denied:
        return


def _tick(now,retry_after=None):
    uid=owner()
    if not worker_enabled():
        return
    if retry_after is None:
        retry_after={}
    for key,until in tuple(retry_after.items()):
        if until<=now:
            del retry_after[key]
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        set_short_lock_timeout(cur)
        runtime.fence(cur)
        owner_current(cur,uid)
        candidates=[(str(b["schedule_id"]),str(b["revision"]),kind) for b in all_schedules(cur,uid) if due(b,now)
            for kind in KINDS if kind=="ratings" or (b["include_overview"] and overview_available())]
    budget=MAX_PROVIDER_ATTEMPTS
    for sid,rev,kind in candidates:
        if budget<=0:
            break
        if (sid,rev,kind) in retry_after:
            continue
        phase="candidate_read"
        try:
            with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
                set_short_lock_timeout(cur)
                runtime.fence(cur)
                b,at,png=check_due(cur,uid,sid,rev,now,kind)
                if png is None:
                    continue
            budget-=1
            phase="provider_preflight"
            # Only the operator-control row is locked during preflight, not business rows.
            with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
                set_short_lock_timeout(cur)
                runtime.fence(cur)
                client=api()
                private_topic(client,b["chat_id"])
            phase="claim_transaction"
            with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
                set_short_lock_timeout(cur)
                runtime.fence(cur)
                locks(cur)
                b,at,png=check_due(cur,uid,sid,rev,datetime.now(timezone.utc),kind,True)
                if png is None:
                    continue
                period=period_for(b,at) if kind=="overview" else (None,None)
                cur.execute("""INSERT INTO wokker_yandex_ratings.dispatch(schedule_id,report_date,revision,scheduled_at,chat_id,topic_id,kind,period_from,period_through,state)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'attempted') ON CONFLICT DO NOTHING RETURNING report_date""",
                    (sid,at.date(),rev,at,b["chat_id"],b["topic_id"],kind,*period))
                if not cur.fetchone():
                    continue
            # Durable claim before upload, global target/date slot uniqueness. No retries after uncertain send.
            phase="finish_claimed"
            finish_day(uid,sid,rev,at,kind,client)
        except runtime.Denied:
            raise
        except (Conflict,PermissionError):
            continue
        except Exception as exc:
            retry_after[(sid,rev,kind)]=now+timedelta(minutes=5)
            # finish_day records the more precise phase itself.
            if phase!="finish_claimed":
                _dispatch_diagnostic(kind,phase,exc)
            logger.warning("Yandex ratings preflight/dispatch: %s",type(exc).__name__)


# Only synchronous, same-process retries of the exact newly committed claim.
# A known pre-send SQL lock/statement error must leave its transaction entirely;
# never keep using its aborted cursor or retry after a provider call.
_FINISH_RETRY_DELAYS=(0.25,0.75)
_FINISH_RETRY_WINDOW=10.0
_PRE_SEND_RETRYABLE=frozenset({"55P03","57014"})


class _PreSendRetry(Exception):
    """Propagates only after a known pre-upload DB error and full rollback."""


def finish_day(uid,sid,rev,at,kind,client):
    deadline=monotonic()+_FINISH_RETRY_WINDOW
    for attempt,delay in enumerate((0.0,*_FINISH_RETRY_DELAYS)):
        if attempt:
            if monotonic()+delay>=deadline:
                break
            sleep(delay)
            if monotonic()>=deadline:
                break
        try:
            return _finish_day_once(uid,sid,rev,at,kind,client,
                                    retry_deadline=deadline if attempt else None)
        except _PreSendRetry:
            # The dedicated connection context rolled back before this
            # private exception reached us. If rollback/connection outcome
            # was ambiguous it raises Unavailable instead, never this marker.
            continue
    # The exact claim may be closed as skipped only after a new successful
    # complete verification, with no possible send_photo invocation in this
    # sequence. Persistent lock/change/failure leaves attempted untouched.
    return _finish_day_once(uid,sid,rev,at,kind,client,no_send=True)


def _finish_day_once(uid,sid,rev,at,kind,client,*,no_send=False,retry_deadline=None):
    phase="finish_connection"
    provider="not_called"
    try:
        with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
            phase="finish_setup"
            set_short_lock_timeout(cur)
            runtime.fence(cur)
            outcome="skipped"
            receipt=None
            phase="revalidate"
            try:
                now=datetime.now(timezone.utc)
                if not worker_enabled():
                    raise Conflict
                owner_current(cur,uid)
                b=schedule(cur,uid,sid,rev,True)
                if due(b,now)!=at:
                    raise Conflict
                target_ok(cur,b["chat_id"],b["topic_id"])
                period=period_for(b,at) if kind=="overview" else (None,None)
                cur.execute("""SELECT period_from,period_through,chat_id,topic_id,report_date
                    FROM wokker_yandex_ratings.dispatch
                    WHERE schedule_id=%s AND scheduled_at=%s AND revision=%s AND kind=%s AND state='attempted'""",(sid,at,rev,kind))
                claim=cur.fetchone()
                if (not claim or (claim["period_from"],claim["period_through"])!=period
                        or (claim["chat_id"],claim["topic_id"],claim["report_date"])!=(b["chat_id"],b["topic_id"],at.date())):
                    raise Conflict
                png=ready_payload(cur,b,at,now,kind)
                if png is None:
                    raise Conflict
                # The schedule row and owner role are protected while making the one bounded upload.
                # No shared module-wide advisory lock is held during the provider call.
            except (Conflict,PermissionError) as exc:
                _dispatch_diagnostic(kind,phase,exc,provider)
                if no_send or retry_deadline is not None:
                    raise
            except DatabaseError as exc:
                _dispatch_diagnostic(kind,phase,exc,provider)
                if no_send:
                    raise
                if getattr(exc,"pgcode",None) in _PRE_SEND_RETRYABLE:
                    # Do not execute anything else in the aborted transaction.
                    # Non-DB control exception exits both connection contexts;
                    # failed rollback/connection drift masks it as Unavailable.
                    raise _PreSendRetry() from None
                if retry_deadline is not None:
                    raise
                outcome="unconfirmed"
            except Exception as exc:
                _dispatch_diagnostic(kind,phase,exc,provider)
                if no_send or retry_deadline is not None:
                    raise
                outcome="unconfirmed"
            else:
                # A freshly revalidated retry may have consumed the remaining
                # retry window while establishing its dedicated connection.
                # This is now a verified no-send settlement, never a late I/O.
                if retry_deadline is not None and monotonic()>=retry_deadline:
                    no_send=True
                if not no_send:
                    runtime.fence(cur)
                    outcome="unconfirmed"
                    phase="send_photo"
                    provider="send_photo_called_unknown"
                    try:
                        receipt=send_photo(client,b["chat_id"],b["topic_id"],png)
                        if type(receipt) is int and receipt>0:
                            outcome="sent"
                            provider="validated_receipt_returned"
                    except Exception as exc:
                        _dispatch_diagnostic(kind,phase,exc,provider)
            phase="finalize_update"
            try:
                cur.execute("""UPDATE wokker_yandex_ratings.dispatch SET state=%s,receipt=%s
                    WHERE schedule_id=%s AND scheduled_at=%s AND revision=%s AND kind=%s AND state='attempted'""",
                            (outcome,receipt if outcome=="sent" else None,sid,at,rev,kind))
                if no_send and cur.rowcount!=1:
                    raise Conflict
            except DatabaseError as exc:
                # The dedicated connection wrapper normalizes SQLSTATEs into
                # Unavailable. Record this fixed classification before that
                # boundary, then let the original error roll back unchanged.
                _dispatch_diagnostic(kind,phase,exc,provider)
                raise
            phase="finalize_commit"
    except _PreSendRetry:
        raise
    except Exception as exc:
        _dispatch_diagnostic(kind,phase,exc,provider)
        raise


async def worker(execution="inline"):
    retry_after={}
    while worker_enabled() and runtime.mode()==execution:
        try:
            await _run(tick,datetime.now(timezone.utc),retry_after,execution)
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



@routes.post(PREFIX+"/{op:scope|read|save_mapping|save_schedule|test|enable|disable|snapshot|preview|correction_preview|correct_ratings|recovery_preview|recover_report}")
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
        op=request.match_info["op"]
        if op in ("correction_preview","correct_ratings","recovery_preview","recover_report"):
            if (request.query or request.headers.getall("Authorization",[]) or request.headers.getall("X-Token",[])
                or request.headers.getall("X-Wokker-Portal",[])!=["admin"]):
                raise PermissionError
            if op in ("recovery_preview","recover_report"):
                from utils import yandex_report_recovery
                result=await _run(yandex_report_recovery.action,key,uid,op,body)
            else:
                from utils import yandex_rating_correction
                result=await _run(yandex_rating_correction.action,key,uid,op,body)
        else:
            result=await _run(action,key,uid,op,body)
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

