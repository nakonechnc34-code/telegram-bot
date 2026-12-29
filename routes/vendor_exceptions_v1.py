"""Owner-only V1 review exceptions: SELECT-only application projection.

Uses existing attested V1 runtime role (write-capable); no SQL writes or
sender, provider, claim, disposition, DDL, or startup migration.
"""
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
from aiohttp import web
from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor
from db import _run
from routes import vendor_reviews as v
from routes.portal_session import is_portal_same_origin
from utils import vendor_observation_transport as obs
from utils import vendor_observation_territories as territorial
from utils import vendor_attempted_hold as hold
from utils import vendor_cutover_quarantine as quarantine
from routes import yandex_ratings as ratings

FLAG="WOKKER_VENDOR_V1_EXCEPTION_ADMIN"
PAGE="/admin/vendor-exceptions"
API="/api/admin/vendor-exceptions/read"
ROOT=Path(__file__).resolve().parents[1]/"routes"/"vendor_v1_exception_assets"
routes=web.RouteTableDef()
STATES=("pending_unclaimed","attempted","unconfirmed","unqualified_witness","inconsistent")
MAX_ROWS=200


def enabled():return os.getenv(FLAG)=="1"


def mount(app):
    if enabled():app.add_routes(routes)


def _filters(body):
    if type(body) is not dict or set(body)!={"route","state","limit"}:raise ValueError
    route,state,limit=body["route"],body["state"],body["limit"]
    if route not in (None,"primary","secondary") or state not in (None,*STATES,"unknown_result"):raise ValueError
    if type(limit) is not int or not 1<=limit<=100:raise ValueError
    return route,state,limit


def _iso(x):return None if x is None else x.isoformat()


def read(key,uid,filters,now=None):
    if not enabled():raise PermissionError
    now=now or datetime.now(timezone.utc)
    selected,selection,limit=_filters(filters)
    cfg=obs._configured_pins(os.environ)
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        v.actor(cur,key,uid)
        actual,b,mapping,names,allowed=obs.locked_context(cur,cfg)
        if actual!=uid:raise PermissionError
        cur.execute("""SELECT owner_id,generation,binding_revision,mapping_revision,scope,display_day,observed_at
          FROM wokker_vendor_reviews.order_observation_feed WHERE singleton""")
        feed=cur.fetchone();obs.check_feed(feed,uid,cfg,obs.expected_scope(mapping,cfg[4]))
        plan=territorial.routing(cur,b,allowed)
        if plan is None:
            current=v.observation_delivery_territory(cur,b)
            if not current["ready"]:raise v.Conflict
            plan={"primary":{"binding":b,"territory_id":int(current["territory_id"]),"points":allowed}}
        if selected is not None and selected not in plan:raise ValueError
        held=set(hold.hashes(cur,cfg,uid))
        quarantined=set(quarantine.hashes(cur,cfg,uid))
        from utils import vendor_terminal_unknown as terminal
        auto_unknown=set(terminal.hashes(cur,cfg,uid))
        # Query only state, point, rating, date/observation proof metadata plus
        # internal opaque identity and exact route binding. Never select order,
        # comment, receipt value, source token, chat/topic or external ID for output.
        cur.execute("""SELECT s.observation_hash,s.restaurant_key,s.rating,s.state,s.first_seen,s.display_day,s.visible,
            (s.receipt IS NOT NULL) AS has_receipt,r.binding_revision,r.territory_id,r.chat_id,r.topic_id,
            d.proof_state,d.reason,d.checked_at,
            EXISTS(SELECT 1 FROM wokker_vendor_reviews.order_observation_alert_claim c WHERE c.observation_hash=s.observation_hash)
            OR EXISTS(SELECT 1 FROM wokker_vendor_reviews.order_observation_cutover_claim c WHERE c.observation_hash=s.observation_hash) AS claimed
          FROM wokker_vendor_reviews.order_observation_seen s
          LEFT JOIN wokker_vendor_reviews.order_observation_route r USING(observation_hash)
          LEFT JOIN wokker_vendor_reviews.order_observation_deferred_comment d USING(observation_hash)
          WHERE s.state IN('pending','attempted','unconfirmed')
          ORDER BY s.first_seen DESC,s.observation_hash LIMIT %s""",(MAX_ROWS+1,))
        raw=cur.fetchall()
        if len(raw)>MAX_ROWS:raise v.Conflict
        lanes={k:{"route_key":k,**{state:0 for state in STATES}} for k in plan}
        rows=[];outside=0
        for x in raw:
            point=x["restaurant_key"]; matches=[]
            for lane,p in plan.items():
                target=p["binding"]
                if point not in p["points"]:continue
                if x["binding_revision"] is None:
                    # Legacy single-territory feed had no per-record route.
                    if len(plan)==1 and lane=="primary":matches.append(lane)
                elif (str(x["binding_revision"])==str(target["revision"])
                      and x["territory_id"]==p["territory_id"]
                      and x["chat_id"]==target["chat_id"] and x["topic_id"]==target["topic_id"]):
                    matches.append(lane)
            if len(matches)!=1:
                outside+=1;continue
            lane=matches[0]
            if type(x["rating"]) is not int or not 1<=x["rating"]<=5:raise v.Conflict
            state=x["state"]; ident=x["observation_hash"]
            if x["has_receipt"] or (state=="pending" and x["claimed"]):
                state="inconsistent";reason="inconsistent_evidence_stop"
            elif state in ("attempted","unconfirmed"):
                reason="owner_hold_unknown" if ident in held else "owner_quarantine_unknown" if ident in quarantined else "auto_terminal_unknown" if ident in auto_unknown else "previous_delivery_unknown_never_retry"
            else:
                state="pending_unclaimed"
                if not x["visible"]:reason="current_presence_missing"
                elif x["display_day"]!=now.astimezone(v.MOSCOW).date():reason="date_not_current"
                elif x["proof_state"]=="unverified":reason="comment_proof_unverified"
                else:reason="source_lease_or_proof_stale"
            lanes[lane][state]+=1
            if selected is not None and selected!=lane:continue
            if selection is not None and selection!=state and not (selection=="unknown_result" and state in ("attempted","unconfirmed","inconsistent")):continue
            rows.append({"restaurant_key":names[point],"rating":x["rating"],"route_key":lane,
                "state":state,"reason":reason,"first_seen":_iso(x["first_seen"]),"display_day":_iso(x["display_day"]),
                "manual_claim_allowed":False,"never_retry":state in ("attempted","unconfirmed","inconsistent")})
        # Same locked, attested owner/config throughout; no source permission is conferred.
        v.actor(cur,key,uid)
        if not enabled() or cfg!=obs._configured_pins(os.environ):raise PermissionError
        return {"staged_read_only":True,"manual_claim_allowed":False,"short_order_available":False,
            "source_permission_active":False,"outside_scope_count":outside,
            "total":len(rows),"truncated":len(rows)>limit,"lanes":list(lanes.values()),"rows":rows[:limit]}


@routes.post(API)
async def read_route(request):
    if not enabled():return v.reply({"error":"unavailable"},404)
    if not is_portal_same_origin(request):return v.reply({"error":"forbidden"},403)
    try:
        key,uid=v.request_identity(request)
        if request.content_type!="application/json":raise ValueError
        raw=bytearray()
        async for part in request.content.iter_chunked(1024):
            raw.extend(part)
            if len(raw)>2048:raise ValueError
        body=json.loads(raw,object_pairs_hook=v.unique_pairs)
        return v.reply(await _run(read,key,uid,body))
    except PermissionError:return v.reply({"error":"forbidden"},403)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):return v.reply({"error":"invalid_input"},400)
    except (obs.Reject,v.Conflict,ratings.Conflict):return v.reply({"error":"conflict_or_not_ready"},409)
    except DatabaseError:return v.reply({"error":"database_unavailable"},503)


async def _asset(request,name):
    if not enabled():raise web.HTTPNotFound()
    try:
        key,uid=v.request_identity(request)
        await _run(v.verify_identity,key,uid)
    except PermissionError:raise web.HTTPNotFound()
    except DatabaseError:raise web.HTTPServiceUnavailable()
    return web.FileResponse(ROOT/name,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})


@routes.get(PAGE)
async def page(request):return await _asset(request,"index.html")


@routes.get(PAGE+".css")
async def css(request):return await _asset(request,"page.css")


@routes.get(PAGE+".js")
async def script(request):return await _asset(request,"page.js")
