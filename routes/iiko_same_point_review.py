"""Explicit same-home, additive identity preparation; no employee or attendance mutation."""
from datetime import datetime, timedelta, timezone
import json
import os
from uuid import uuid4

from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor

from db import _run, get_conn
from routes import iiko_identity_review as admin, schedule_roster as roster
from routes.mobile_week import _norm
from routes.roster_coverage_eligibility import is_roster_position
from routes.portal_pilot import primary_enabled
from routes.portal_session import (_portal_secret, _request_db_key, is_mobile_portal_session,
                                   is_portal_same_origin)
from utils import iiko_identity_verify as source, iiko_link_base as authority, iiko_roster_link_review as store
from utils.iiko_link_handles import ReviewHandles
from utils import iiko_review_connection as restricted
from utils.auth_helpers import portal_admin_allowed, portal_admin_request

_HANDLES=ReviewHandles()
_TTL=timedelta(seconds=120)
_MAX_REVIEWABLE=100
# The authoritative map permits at most 50 points × 100 employees.
# Approved additions are globally unique (base_digest, staff_id), and each
# point's approval cap includes its base roster. This safe upper bound makes
# the split-query result equivalent to filtering before LIMIT 101.
_MAX_APPROVED=50*100


def admin_enabled():
    return (os.getenv(admin._FLAGS)=="1" and os.getenv(store.FLAG)=="1" and roster.enabled()
            and source.enabled() and bool(os.getenv("WOKKER_IIKO_ROSTER_LINK_BASE_GENERATION"))
            and _portal_secret() is not None)


def _actor(cur,session):
    row=admin._admin_actor(cur,session)
    if not row or row.get("is_fired") or row.get("is_super_admin") is not True or not portal_admin_allowed(row):
        raise PermissionError
    return row["user_id"]


def _current(key):
    b=authority.current(key,datetime.now(timezone.utc))
    if not b: raise store.ReviewRejected
    return b


def _scope(session,key,uid):
    if not admin_enabled(): raise PermissionError
    secret=_portal_secret();base=_current(key)
    digest=base.base.fingerprint(secret)
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("SET LOCAL statement_timeout='800ms'")
        cur.execute("SET LOCAL lock_timeout='150ms'")
        aid=_actor(cur,session)
        if not roster._read_restaurant(cur,key,True,aid): raise PermissionError
        eligible="""u.restaurant_key=%s AND NOT COALESCE(u.office_employee,FALSE)
             AND NOT COALESCE(u.is_fired,FALSE) AND u.full_name IS NOT NULL AND btrim(u.full_name)<>''
             AND regexp_replace(lower(btrim(COALESCE(u.position,''))), '[[:space:]]+', ' ', 'g')
                 NOT IN ('','тайный гость','специалист по стандартам')
             AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
             AND NULLIF(btrim(u.personnel_number),'') IS NOT NULL"""
        if uid is None:
            cur.execute(f"""SELECT u.user_id AS staff_id, u.position
                FROM users u WHERE {eligible} AND char_length(u.full_name)<=250
                AND NOT (u.user_id=ANY(%s::bigint[]))
                ORDER BY u.full_name,u.user_id LIMIT %s""",
                (key,list(base.local_ids),_MAX_APPROVED+_MAX_REVIEWABLE+1))
            rows=cur.fetchall()
            if len(rows)>_MAX_APPROVED+_MAX_REVIEWABLE:raise store.ReviewRejected
            # Actual high session/restaurant locks stay held while dedicated
            # role checks only IDs in this already-selected bounded list.
            # The global base+staff uniqueness survives transfers: no point
            # restriction can permit a second provider verification/proposal.
            local_ids={row["staff_id"] for row in rows if is_roster_position(row["position"])}
            with restricted.transaction(read_only=True,serializable=False,primary_cur=cur) as private_cur:
                private_cur.execute(f"""SELECT staff_id FROM {store.TABLE}
                    WHERE base_digest=%s AND staff_id=ANY(%s::bigint[]) LIMIT %s""",
                    (digest,sorted(local_ids),_MAX_APPROVED+1))
                approved=private_cur.fetchall()
                claimed={row["staff_id"] for row in approved}
                if (len(approved)>_MAX_APPROVED or len(claimed)!=len(approved)
                        or not claimed<=local_ids):raise store.ReviewRejected
            remaining=local_ids-claimed
            if len(remaining)>_MAX_REVIEWABLE:raise store.ReviewRejected
            if not remaining:return []
            # Do not bring approved workers' names out of PostgreSQL. Read
            # display labels only for the <=100 still-reviewable local cards,
            # from the same authorized REPEATABLE READ transaction.
            cur.execute("""SELECT user_id::text AS wokker_user_id, full_name AS display_name
                FROM users WHERE restaurant_key=%s AND user_id=ANY(%s::bigint[])
                ORDER BY full_name,user_id""",(key,sorted(remaining)))
            return cur.fetchall()
        if uid in base.local_ids: raise store.ReviewRejected
        cur.execute(f"""SELECT btrim(u.personnel_number) AS pn, u.position FROM users u
                        WHERE u.user_id=%s AND {eligible} FOR SHARE""",(uid,key))
        row=cur.fetchone()
        if not row or not is_roster_position(row["position"]): raise store.ReviewRejected
        number=row["pn"];store.code_fingerprint(secret,number)
        cur.execute("""SELECT user_id FROM users WHERE btrim(personnel_number)=%s
                        AND NOT COALESCE(is_fired,FALSE) LIMIT 2 FOR SHARE""",(number,))
        if [r["user_id"] for r in cur.fetchall()]!=[uid]: raise store.ReviewRejected
        with restricted.transaction(read_only=True,serializable=False,primary_cur=cur) as private_cur:
            private_cur.execute(f"SELECT 1 FROM {store.TABLE} WHERE base_digest=%s AND staff_id=%s",(digest,uid))
            if private_cur.fetchone():raise store.ReviewRejected
        return aid,base,number,digest


def _confirm(session,key,uid,handle):
    if not admin_enabled(): raise PermissionError
    secret=_portal_secret()
    # Existing high auth cursor is used only for scope/identity witness and
    # never queries approved links or writes durable state.
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as primary_cur:
        primary_cur.execute("SET LOCAL statement_timeout='800ms'")
        primary_cur.execute("SET LOCAL lock_timeout='150ms'")
        actor=_actor(primary_cur,session)
        if not roster._read_restaurant(primary_cur,key,True,actor):raise PermissionError
        # The restricted inner transaction owns every final auth/card lock
        # and immutable approval write, independently of outer read-only work.
        with restricted.transaction(read_only=False,serializable=True,primary_cur=primary_cur) as cur:
            proof=_HANDLES.take(handle,actor=actor,session_binding=store.session_fingerprint(secret,session),
                                restaurant=key,worker=uid)
            if not proof:return "recheck"
            status=store.approve_addition(cur,actor_uid=actor,session_key=session,evidence=proof,
                                          current_base=lambda:_current(key).base,secret=secret)
            if not admin_enabled():raise PermissionError
            return "approved" if status in ("approved","already_approved") else "recheck"

async def _handle(request,operation):
    response=admin._response
    if not admin_enabled() or not primary_enabled(request): return response({"error":"not_found"},404)
    if not portal_admin_request(request) or not is_portal_same_origin(request) or is_mobile_portal_session(request):
        return response({"error":"forbidden"},403)
    session=_request_db_key(request)
    if not session: return response({"error":"unauthorized"},401)
    if (request.content_type!="application/json" or not 0<(request.content_length or 0)<=1024
            or request.headers.getall("Content-Encoding",[]) not in ([],["identity"])):
        return response({"error":"invalid_request"},400)
    try:
        body=json.loads((await request.read()).decode("utf-8"),object_pairs_hook=admin._unique_pairs)
        fields={"restaurant"}
        if operation!="staff":fields.add("wokker_user_id")
        if operation=="approve":fields.add("review_handle")
        if type(body) is not dict or set(body)!=fields: raise ValueError
        key=admin._keys([body["restaurant"]])[0]
        uid=None
        if operation!="staff":
            raw=body["wokker_user_id"]
            if type(raw) is not str or len(raw)>19 or not raw.isascii() or not raw.isdigit(): raise ValueError
            uid=int(raw)
            if not 0<uid<2**63 or raw!=str(uid):raise ValueError
        if operation=="approve" and (type(body["review_handle"]) is not str or len(body["review_handle"])!=43):
            raise ValueError
    except (ValueError,TypeError,RecursionError): return response({"error":"invalid_request"},400)
    try:
        if operation=="approve":return response({"status":await _run(_confirm,session,key,uid,body["review_handle"])})
        ctx=await _run(_scope,session,key,uid)
        if operation=="staff":return response({"items":ctx} if ctx else {"status":"no_eligible"})
        aid,base,number,digest=ctx
        async def recheck():
            return ctx==await _run(_scope,session,key,uid)
        verified=await source.verify(base.point,number,recheck=recheck)
        if not await recheck():return response({"status":"recheck"})
        if verified.status!="verified":
            st=verified.status if verified.status in ("ambiguous","waiting","not_found") else "unavailable"
            return response({"status":st})
        if base.collision(uid,verified.employee_id):return response({"status":"conflict"})
        secret=_portal_secret()
        if secret is None:return response({"status":"recheck"})
        observed=verified.observed_at
        today=observed.astimezone(store.MSK).date()
        if today!=datetime.now(store.MSK).date():return response({"status":"recheck"})
        evidence=store.Evidence(str(uuid4()),aid,store.session_fingerprint(secret,session),digest,key,
                base.point.organization_id,uid,verified.employee_id,store.code_fingerprint(secret,number),
                observed,today,base.base.valid_until)
        token=_HANDLES.put(evidence)
        if not token:return response({"status":"unavailable"})
        return response({"status":"verified","review_handle":token,"expires_at":(observed+_TTL).isoformat()})
    except PermissionError:return response({"error":"forbidden"},403)
    except store.ReviewRejected:return response({"status":"conflict"})
    except (DatabaseError,restricted.DedicatedUnavailable,ValueError,KeyError,RecursionError,OverflowError,OSError):
        return response({"status":"unavailable"})


async def _staff(request):return await _handle(request,"staff")
async def _verify(request):return await _handle(request,"verify")
async def _approve(request):return await _handle(request,"approve")


def register_same_point_review(app):
    prefix=admin._PREFIX+"/same-point/"
    for name,handler in (("staff",_staff),("verify",_verify),("approve",_approve)):
        app.router.add_post(prefix+name,handler)
