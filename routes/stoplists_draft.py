"""Owner-only stop-list rehearsal, optional OFF draft storage. No source or sender."""
import os
import re
from uuid import UUID
from psycopg2.extras import Json
from aiohttp import web
from psycopg2 import DatabaseError
from db import get_conn, _run
from routes.portal_session import is_mobile_portal_session
from utils.auth_helpers import denied, get_admin_user, portal_admin_request

routes = web.RouteTableDef()
FLAG = "WOKKER_STOPLIST_DRAFT_ADMIN"
PERSIST_FLAG = "WOKKER_STOPLIST_DRAFT_PERSISTENCE"
ACTIVE = """lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
    AND lower(btrim(r.key)) NOT IN ('','office','офис')
    AND lower(btrim(r.name)) NOT IN ('','office','офис')"""


def catalog_rows(cur,actor_id,lock=False):
    # Re-check the current owner inside the same transaction.
    cur.execute("""SELECT 1 FROM public.users WHERE user_id=%s AND is_super_admin IS TRUE
            AND NOT COALESCE(is_fired,FALSE)
            AND lower(btrim(COALESCE(position,''))) <> 'тайный гость' FOR SHARE""", (actor_id,))
    if cur.fetchone() is None:
        raise PermissionError()
    cur.execute("""SELECT r.key,r.name,u.user_id,u.full_name
            FROM public.restaurants r LEFT JOIN public.users u
            ON r.territory_manager_id=u.user_id AND NOT COALESCE(u.is_fired,FALSE)
            AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
            WHERE """ + ACTIVE + " ORDER BY r.sort,r.name,r.key LIMIT 501"+(" FOR SHARE OF r" if lock else ""))
    rows = cur.fetchall()
    if len(rows) > 500:
        raise RuntimeError("catalog unavailable")
    return [{"key":key,"name":name,"territory":str(uid) if uid is not None else "",
                 "territory_name":full_name if uid is not None else "Без территории"}
                for key,name,uid,full_name in rows]


def catalog(actor_id):
    with get_conn() as db, db.cursor() as cur:
        return catalog_rows(cur,actor_id)


def validate_plan(body, points):
    if not isinstance(body,dict) or set(body) != {"territory","restaurants","chat","topic",
        "time","days","report","monitor"}:
        raise ValueError()
    territory = body["territory"]
    restaurants = body["restaurants"]
    if (type(territory) is not str or len(territory)>20 or type(restaurants) is not list
        or not 1<=len(restaurants)<=500 or any(type(x) is not str or not x or len(x)>128 for x in restaurants)
        or len(set(restaurants)) != len(restaurants)):
        raise ValueError()
    allowed={p["key"] for p in points if p["territory"]==territory}
    if not set(restaurants)<=allowed:
        raise ValueError()
    if (type(body["chat"]) is not str or not re.fullmatch(r"-[1-9][0-9]{0,15}",body["chat"])
        or type(body["topic"]) is not str or not re.fullmatch(r"(?:[1-9][0-9]{0,9})?",body["topic"])
        or type(body["time"]) is not str or not re.fullmatch(r"(?:(?:[01][0-9]|2[0-3]):[0-5][0-9])?",body["time"])
        or type(body["report"]) is not bool or type(body["monitor"]) is not bool):
        raise ValueError()
    days=body["days"]
    if (type(days) is not list or not 0<=len(days)<=7 or
        any(type(x) is not int or not 1<=x<=7 for x in days) or len(set(days))!=len(days)):
        raise ValueError()
    if body["report"] and (not days or not body["time"]):
        raise ValueError()
    return {"valid":True,"saved":False,"active":False,"restaurants":len(restaurants)}



class RevisionConflict(Exception):
    pass


def _route_id(value):
    if type(value) is not str or len(value)!=36:
        raise ValueError()
    uid=UUID(value)
    if not uid.int or str(uid)!=value:
        raise ValueError()
    return uid


def list_drafts(actor_id):
    with get_conn() as db, db.cursor() as cur:
        points=catalog_rows(cur,actor_id)
        cur.execute("""SELECT id::text,revision,plan FROM public.stoplists_plan_drafts
            WHERE owner_user_id=%s ORDER BY updated_at DESC,id LIMIT 101""",(actor_id,))
        rows=cur.fetchall()
        if len(rows)>100:
            raise RuntimeError("drafts unavailable")
        result=[]
        for uid,revision,plan in rows:
            valid=True
            try:
                validate_plan(plan,points)
            except ValueError:
                valid=False
            result.append({"id":uid,"revision":revision,"plan":plan,"needs_recheck":not valid})
        return {"drafts":result,"active":False}


def save_draft(actor_id,body):
    if type(body) is not dict or set(body)!={"id","revision","plan"}:
        raise ValueError()
    uid=body["id"]
    revision=body["revision"]
    if type(revision) is not int or not 0<=revision<2147483647:
        raise ValueError()
    new_id=str(_route_id(uid))
    plan=body["plan"]
    with get_conn() as db, db.cursor() as cur:
        # Keep the owner and live restaurant scope stable through the write.
        points=catalog_rows(cur,actor_id,lock=True)
        validate_plan(plan,points)
        if revision==0:
            # Serialize cap checks / creates for this owner without upgrading
            # the shared role lock. Stable client ID makes an exact retry safe.
            cur.execute("SELECT pg_advisory_xact_lock(794810,%s)",(int(actor_id)%2147483647,))
            cur.execute("SELECT revision,plan FROM public.stoplists_plan_drafts WHERE id=%s AND owner_user_id=%s",(new_id,actor_id))
            prior=cur.fetchone()
            if prior is not None:
                if prior[0]==1 and prior[1]==plan:
                    return {"id":new_id,"revision":1,"saved":True,"active":False}
                raise RevisionConflict()
            cur.execute("SELECT count(*) FROM public.stoplists_plan_drafts WHERE owner_user_id=%s",(actor_id,))
            if cur.fetchone()[0]>=100:
                raise RuntimeError("draft limit")
            cur.execute("""INSERT INTO public.stoplists_plan_drafts(id,owner_user_id,revision,plan)
                VALUES(%s,%s,1,%s) ON CONFLICT(id) DO NOTHING RETURNING revision""",(new_id,actor_id,Json(plan)))
        else:
            cur.execute("""UPDATE public.stoplists_plan_drafts SET revision=revision+1,plan=%s,
                updated_at=clock_timestamp() WHERE id=%s AND owner_user_id=%s AND revision=%s
                RETURNING revision""",(Json(plan),new_id,actor_id,revision))
        row=cur.fetchone()
        if row is None:
            raise RevisionConflict()
        return {"id":new_id,"revision":row[0],"saved":True,"active":False}


def response(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})


@routes.post("/api/admin/stoplists-draft/{operation:read|validate|list|save}")
async def handle_draft(request):
    if os.getenv(FLAG)!="1":
        return response({"error":"stoplists_draft_unavailable"},404)
    operation=request.match_info["operation"]
    persist=os.getenv(PERSIST_FLAG)=="1"
    if operation in ("list","save") and not persist:
        return response({"error":"stoplists_draft_unavailable"},404)
    if not portal_admin_request(request) or is_mobile_portal_session(request):
        return response({"error":"forbidden"},403)
    admin,err=await get_admin_user(request)
    if err:
        result=denied(err)
        result.headers["Cache-Control"]="no-store"
        return result
    if not admin or admin.get("is_super_admin") is not True:
        return response({"error":"forbidden"},403)
    try:
        if request.content_type!="application/json" or request.content_length is None or not 0<request.content_length<=65536:
            raise ValueError()
        body=await request.json()
        if operation=="save":
            return response({"data":await _run(save_draft,admin["user_id"],body)})
        if operation=="list":
            if body!={}: raise ValueError()
            return response({"data":await _run(list_drafts,admin["user_id"])})
        points=await _run(catalog,admin["user_id"])
        if operation=="validate":
            return response({"data":validate_plan(body,points)})
        if body!={}:
            raise ValueError()
        return response({"data":{"draft":True,"active":False,"points":points,"persistence":persist}})
    except (ValueError,TypeError):
        return response({"error":"invalid_plan"},400)
    except RevisionConflict:
        return response({"error":"revision_conflict"},409)
    except PermissionError:
        return response({"error":"forbidden"},403)
    except (DatabaseError,RuntimeError):
        return response({"error":"stoplists_draft_unavailable"},503)
