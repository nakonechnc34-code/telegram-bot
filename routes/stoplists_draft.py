"""Owner-only stop-list rehearsal, optional OFF draft storage. No source or sender."""
import os
import re
import asyncio
import asyncpg
from uuid import UUID
from psycopg2.extras import Json
from aiohttp import web
from psycopg2 import DatabaseError
from db import get_conn, get_pool, _run
from routes.portal_session import is_mobile_portal_session
from utils.auth_helpers import denied, get_admin_user, portal_admin_request
from utils import stoplists_plan_direct as direct_plan

routes = web.RouteTableDef()
FLAG = "WOKKER_STOPLIST_DRAFT_ADMIN"
PERSIST_FLAG = "WOKKER_STOPLIST_DRAFT_PERSISTENCE"
SOURCE_IDENTITY_FLAG = "WOKKER_STOPLIST_SOURCE_IDENTITY_DIAGNOSTIC"
GATE_PREFLIGHT_FLAG = "WOKKER_STOPLIST_COMMON_GATE_OFF_DIAGNOSTIC"
OPERATOR_TLS_FLAG = "WOKKER_STOPLIST_OPERATOR_TLS_DIAGNOSTIC"
DERIVED_OPERATOR_TLS_FLAG = "WOKKER_STOPLIST_DERIVED_OPERATOR_TLS_DIAGNOSTIC"
DIRECT_TLS_FLAG = "WOKKER_STOPLIST_DIRECT_TLS_DIAGNOSTIC"
LEGACY_TLS_FLAG = "WOKKER_STOPLIST_LEGACY_TLS_DIAGNOSTIC"
STRICT_TLS_FLAG = "WOKKER_STOPLIST_LEGACY_TLS_STRICT_PREFLIGHT"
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


# Storage uses an explicitly provisioned NOLOGIN role only after the existing
# authenticated owner/scope query and row locks. SET LOCAL retains those locks,
# and is reset by the same transaction's commit/rollback and pooled connection.
# This constrains new storage DML; the pre-existing app credential is still
# privileged and is not an independent DB identity for each portal owner.
PLAN_ROLE = "wokker_stoplist_plan_writer"
PLAN_OWNER = "wokker_stoplist_plan_owner"


def _plan_scope(cur, actor_id):
    if type(actor_id) is not int or not -(2**63) <= actor_id < 2**63 or actor_id == 0:
        raise PermissionError()
    cur.execute("SET LOCAL ROLE wokker_stoplist_plan_writer")
    cur.execute("""SELECT set_config('wokker.stoplists_actor', %s, true),
        current_user::text, session_user::text""", (str(actor_id),))
    actor, role, caller = cur.fetchone()
    if actor != str(actor_id) or role != PLAN_ROLE or caller == role:
        raise RuntimeError("draft storage role unavailable")
    cur.execute("""SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      JOIN pg_roles writer ON writer.rolname=%s JOIN pg_roles owner ON owner.rolname=%s
      JOIN pg_roles caller ON caller.rolname=session_user
      JOIN pg_auth_members m ON m.roleid=writer.oid AND m.member=caller.oid
      WHERE n.nspname='wokker_stoplists_plan' AND c.relname='plan_drafts' AND c.relkind='r'
        AND n.nspowner=owner.oid AND c.relowner=owner.oid
        AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(c.oid)
        AND NOT (writer.rolsuper OR writer.rolbypassrls OR writer.rolcanlogin OR writer.rolinherit
                 OR writer.rolcreaterole OR writer.rolcreatedb OR writer.rolreplication)
        AND NOT (owner.rolsuper OR owner.rolbypassrls OR owner.rolcanlogin OR owner.rolinherit
                 OR owner.rolcreaterole OR owner.rolcreatedb OR owner.rolreplication)
        AND NOT m.inherit_option AND m.set_option AND NOT m.admin_option
        AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member=writer.oid OR member=owner.oid)
        AND NOT has_schema_privilege(n.oid,'CREATE')
        AND NOT has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER,REFERENCES')
        AND NOT has_column_privilege(c.oid,'owner_user_id','UPDATE')
        AND NOT has_column_privilege(c.oid,'id','UPDATE')""", (PLAN_ROLE, PLAN_OWNER))
    if cur.fetchone() is None:
        raise RuntimeError("draft storage role unavailable")


class RevisionConflict(Exception):
    pass


def _route_id(value):
    if type(value) is not str or len(value)!=36:
        raise ValueError()
    uid=UUID(value)
    if not uid.int or str(uid)!=value:
        raise ValueError()
    return uid


def _plan_transaction(cur):
    # Hold the existing legacy scope locks and restricted writer role in one
    # connection/transaction. No network calls, waits/retries or separate commit.
    cur.execute("SET LOCAL lock_timeout = '1s'")
    cur.execute("SET LOCAL statement_timeout = '4s'")
    cur.execute("SET LOCAL idle_in_transaction_session_timeout = '8s'")


def _persistence_connection():
    return direct_plan.connection() if direct_plan.enabled() else get_conn()


def _persistence_catalog(cur,actor_id,lock=False):
    if direct_plan.enabled():
        return direct_plan.catalog_rows(cur,actor_id,lock)
    return catalog_rows(cur,actor_id,lock)


def list_drafts(actor_id):
    with _persistence_connection() as db, db.cursor() as cur:
        _plan_transaction(cur)
        points=_persistence_catalog(cur,actor_id)
        _plan_scope(cur,actor_id)
        cur.execute("""SELECT id::text,revision,plan FROM wokker_stoplists_plan.plan_drafts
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
    with _persistence_connection() as db, db.cursor() as cur:
        # Keep the owner and live restaurant scope stable through the write.
        _plan_transaction(cur)
        points=_persistence_catalog(cur,actor_id,lock=True)
        validate_plan(plan,points)
        _plan_scope(cur,actor_id)
        if revision==0:
            # Serialize cap checks / creates for this owner without upgrading
            # the shared role lock. Stable client ID makes an exact retry safe.
            cur.execute("SELECT pg_advisory_xact_lock(794810,%s)",(int(actor_id)%2147483647,))
            cur.execute("SELECT revision,plan FROM wokker_stoplists_plan.plan_drafts WHERE id=%s AND owner_user_id=%s",(new_id,actor_id))
            prior=cur.fetchone()
            if prior is not None:
                if prior[0]==1 and prior[1]==plan:
                    return {"id":new_id,"revision":1,"saved":True,"active":False}
                raise RevisionConflict()
            cur.execute("SELECT count(*) FROM wokker_stoplists_plan.plan_drafts WHERE owner_user_id=%s",(actor_id,))
            if cur.fetchone()[0]>=100:
                raise RuntimeError("draft limit")
            cur.execute("""INSERT INTO wokker_stoplists_plan.plan_drafts(id,owner_user_id,revision,plan)
                VALUES(%s,%s,1,%s) ON CONFLICT(id) DO NOTHING RETURNING revision""",(new_id,actor_id,Json(plan)))
        else:
            cur.execute("""UPDATE wokker_stoplists_plan.plan_drafts SET revision=revision+1,plan=%s,
                updated_at=clock_timestamp() WHERE id=%s AND owner_user_id=%s AND revision=%s
                RETURNING revision""",(Json(plan),new_id,actor_id,revision))
        row=cur.fetchone()
        if row is None:
            raise RevisionConflict()
        return {"id":new_id,"revision":row[0],"saved":True,"active":False}

# Explicit owner-only, preview-only runtime identity attestation. This does
# not inspect a DSN, role passwords, employee rows or settings values.
_ID_OWNER = """SELECT 1 FROM public.users WHERE user_id=%s AND is_super_admin IS TRUE
    AND NOT COALESCE(is_fired,FALSE)
    AND lower(btrim(COALESCE(position,''))) <> 'тайный гость'"""
_ID_QUERY = """SELECT current_user::text AS role_name,session_user::text AS session_name,
    current_database()::text AS database_identity,current_setting('server_version_num')::integer AS pg_version,
    r.rolcanlogin AS can_login,r.rolsuper AS superuser,r.rolbypassrls AS bypass_rls,
    r.rolcreaterole AS create_role,r.rolcreatedb AS create_database,r.rolreplication AS replication,
    has_database_privilege(d.oid,'CREATE') AS database_create,
    has_database_privilege(d.oid,'CREATE WITH GRANT OPTION') AS database_create_grantable,
    d.datdba=r.oid AS database_owner,
    EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid) AS has_direct_memberships
    FROM pg_catalog.pg_roles r JOIN pg_catalog.pg_database d ON d.datname=current_database()
    WHERE r.rolname=current_user"""
_ID_FLAGS = ("can_login","superuser","bypass_rls","create_role","create_database","replication",
             "database_create","database_create_grantable","database_owner","has_direct_memberships")
_ID_KEYS = ("role_name","session_name","database_identity","pg_version",*_ID_FLAGS)


def _identity_sync(actor_id):
    # Same actual legacy sync pool used by this route, not a separate probe DSN.
    with get_conn() as db:
        try:
            with db.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '2s'")
                cur.execute("SET LOCAL lock_timeout = '1s'")
                cur.execute("SET LOCAL search_path = pg_catalog")
                cur.execute(_ID_OWNER,(actor_id,))
                if cur.fetchone() is None:
                    raise PermissionError()
                cur.execute(_ID_QUERY)
                row=cur.fetchone()
                return dict(zip(_ID_KEYS,row,strict=True)) if row is not None else None
        finally:
            db.rollback()


async def _identity_async(actor_id,pool):
    if pool is None:
        raise RuntimeError("runtime identity unavailable")
    async with pool.acquire(timeout=3) as conn, conn.transaction(isolation="repeatable_read",readonly=True):
        await conn.execute("SET LOCAL statement_timeout = '2s'",timeout=3)
        await conn.execute("SET LOCAL lock_timeout = '1s'",timeout=3)
        await conn.execute("SET LOCAL search_path = pg_catalog",timeout=3)
        if await conn.fetchval(_ID_OWNER.replace("%s","$1"),actor_id,timeout=3) is None:
            raise PermissionError()
        row=await conn.fetchrow(_ID_QUERY,timeout=3)
        return dict(row) if row is not None else None


def _identity_result(sync,asynchronous):
    # Database identity compared internally; never returned. Only a strictly
    # shaped, equal direct session may disclose its sanitized SQL role identifier.
    def valid(row):
        return (type(row) is dict and set(row)==set(_ID_KEYS)
            and all(type(row[k]) is str and 0<len(row[k])<=128 for k in ("role_name","session_name","database_identity"))
            and type(row["pg_version"]) is int and 100000<=row["pg_version"]<=999999
            and all(type(row[k]) is bool for k in _ID_FLAGS))
    if (not valid(sync) or not valid(asynchronous) or sync!=asynchronous
        or sync["role_name"]!=sync["session_name"]
        or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}",sync["role_name"])):
        return {"status":"identity_unverified","identity_confirmed":False,"active":False}
    return {"status":"identity_confirmed","identity_confirmed":True,"active":False,
            "runtime_role":sync["role_name"],"postgres_version_num":sync["pg_version"],
            "role":{k:sync[k] for k in _ID_FLAGS}}


async def _runtime_identity(actor_id,pool):
    # Bound total diagnostic time, no retries or background operation.
    async def inspect_paths():
        sync=await _run(_identity_sync,actor_id)
        asynchronous=await _identity_async(actor_id,pool)
        return _identity_result(sync,asynchronous)
    return await asyncio.wait_for(inspect_paths(),timeout=10)


def _source_identity(actor_id,*,common_gate=False,operator_tls=False,derived_operator=False):
    # Re-check the current owner without reading any actual settings or
    # credentials from the database. Only the local process compares them.
    with get_conn() as db:
        try:
            with db.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '2s'")
                cur.execute("SET LOCAL lock_timeout = '1s'")
                cur.execute(_ID_OWNER,(actor_id,))
                if cur.fetchone() is None:
                    raise PermissionError()
                from utils.iiko_stoplists_owner_preflight import credential_relations,common_grant_off,operator_transport_off
                if operator_tls or derived_operator:
                    from config import DB_URL
                    if derived_operator:
                        from utils.iiko_gate_provision_once import derived_operator_transport_off
                        return derived_operator_transport_off(DB_URL,detailed=True)
                    return operator_transport_off(DB_URL)
                return common_grant_off() if common_gate else credential_relations()
        finally:
            db.rollback()


def _direct_tls_owner(actor_id):
    """Same owner recheck as other diagnostics; no new DB credential access."""
    with get_conn() as db:
        try:
            with db.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '2s'")
                cur.execute("SET LOCAL lock_timeout = '1s'")
                cur.execute(_ID_OWNER,(actor_id,))
                if cur.fetchone() is None:
                    raise PermissionError()
                return True
        finally:
            db.rollback()



# Legacy pools are inspected in place, never reconfigured or restarted.
# asyncpg has no supported public negotiated-TLS accessor; report unverified.
_LEGACY_TLS_MODES=frozenset(("disable","allow","prefer","require","verify-ca","verify-full","unspecified","unverified"))
_LEGACY_TLS_QUERY="""SELECT current_database()::text,current_user::text,session_user::text,
    (SELECT ssl FROM pg_catalog.pg_stat_ssl WHERE pid=pg_backend_pid()),
    current_setting('transaction_read_only')='on'"""

def _legacy_mode():
    try:
        from config import DB_URL
        from psycopg2.extensions import parse_dsn
        mode=parse_dsn(DB_URL).get("sslmode","unspecified")
        return mode if mode in _LEGACY_TLS_MODES else "unverified"
    except Exception:
        return "unverified"

def _legacy_tls_state(value):
    return "yes" if value is True else "no" if value is False else "unverified"

def _legacy_tls_sync(actor_id):
    with get_conn() as db:
        try:
            with db.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '2s'")
                cur.execute("SET LOCAL lock_timeout = '1s'")
                cur.execute(_ID_OWNER,(actor_id,))
                if cur.fetchone() is None:raise PermissionError()
                cur.execute(_LEGACY_TLS_QUERY)
                row=cur.fetchone()
                try:
                    client=_legacy_tls_state(db.info.ssl_in_use)
                    mode=db.info.dsn_parameters.get("sslmode","unspecified")
                    if mode not in _LEGACY_TLS_MODES:mode="unverified"
                except Exception:
                    client=mode="unverified"
                return row,client,mode
        finally:
            db.rollback()

async def _legacy_tls_async(actor_id,pool):
    if pool is None:raise RuntimeError("legacy TLS unavailable")
    async with pool.acquire(timeout=3) as conn, conn.transaction(isolation="repeatable_read",readonly=True):
        await conn.execute("SET LOCAL statement_timeout = '2s'",timeout=3)
        await conn.execute("SET LOCAL lock_timeout = '1s'",timeout=3)
        if await conn.fetchval(_ID_OWNER.replace("%s","$1"),actor_id,timeout=3) is None:
            raise PermissionError()
        row=await conn.fetchrow(_LEGACY_TLS_QUERY,timeout=3)
        return tuple(row) if row is not None else None

def _legacy_tls_result(sync,asynchronous,configured):
    row,client,effective=sync
    def valid(value):
        return (type(value) in (tuple,list) and len(value)==5 and
                all(type(x) is str and 0<len(x)<=128 for x in value[:3]) and
                (value[3] is None or type(value[3]) is bool) and value[4] is True)
    if not valid(row) or not valid(asynchronous):
        raise RuntimeError("legacy TLS unavailable")
    return {"configured_sslmode":configured,"sync_effective_sslmode":effective,
            "sync_client_tls":client,"async_client_tls":"unverified",
            "sync_backend_tls":_legacy_tls_state(row[3]),
            "async_backend_tls":_legacy_tls_state(asynchronous[3]),
            "database_names_match":row[0]==asynchronous[0],
            "principal_names_match":row[1]==row[2]==asynchronous[1]==asynchronous[2],
            "provider_calls":0,"publication_allowed":False}

async def _legacy_tls_compatibility(actor_id,pool):
    async def inspect_paths():
        sync=await _run(_legacy_tls_sync,actor_id)
        asynchronous=await _legacy_tls_async(actor_id,pool)
        return _legacy_tls_result(sync,asynchronous,_legacy_mode())
    return await asyncio.wait_for(inspect_paths(),timeout=10)

def response(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})


@routes.post("/api/admin/stoplists-draft/{operation:read|validate|list|save|readiness|source-identity|common-gate-off|operator-transport|derived-operator-transport|direct-tls-probe|legacy-tls-compatibility|legacy-tls-strict-preflight}")
async def handle_draft(request):
    if os.getenv(FLAG)!="1":
        return response({"error":"stoplists_draft_unavailable"},404)
    operation=request.match_info["operation"]
    persist=os.getenv(PERSIST_FLAG)=="1" and direct_plan.declared_ready()
    diagnostic=persist and os.getenv(SOURCE_IDENTITY_FLAG)=="1"
    common_gate=persist and os.getenv(GATE_PREFLIGHT_FLAG)=="1"
    operator_tls=persist and os.getenv(OPERATOR_TLS_FLAG)=="1"
    derived_tls=persist and os.getenv(DERIVED_OPERATOR_TLS_FLAG)=="1"
    direct_tls=persist and os.getenv(DIRECT_TLS_FLAG)=="1"
    legacy_tls=persist and os.getenv(LEGACY_TLS_FLAG)=="1"
    strict_tls=legacy_tls and os.getenv(STRICT_TLS_FLAG)=="1"
    if operation=="legacy-tls-strict-preflight" and not strict_tls:
        return response({"error":"stoplists_draft_unavailable"},404)
    if operation=="legacy-tls-compatibility" and not legacy_tls:
        return response({"error":"stoplists_draft_unavailable"},404)
    if operation=="direct-tls-probe" and not direct_tls:
        return response({"error":"stoplists_draft_unavailable"},404)
    if operation=="derived-operator-transport" and not derived_tls:
        return response({"error":"stoplists_draft_unavailable"},404)
    if operation=="operator-transport" and not operator_tls:
        return response({"error":"stoplists_draft_unavailable"},404)
    if (operation=="common-gate-off" and not common_gate):
        return response({"error":"stoplists_draft_unavailable"},404)
    if (operation in ("list","save") and not persist) or (operation=="readiness" and persist) or (operation=="source-identity" and not diagnostic):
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
        if operation=="readiness":
            if body!={}: raise ValueError()
            return response({"data":await _runtime_identity(admin["user_id"],get_pool(request.app))})
        if operation=="legacy-tls-strict-preflight":
            if body!={}:raise ValueError()
            if await asyncio.wait_for(_run(_direct_tls_owner,admin["user_id"]),timeout=4) is not True:
                raise PermissionError()
            from config import DB_URL
            from utils import legacy_pool_tls as strict
            if strict.enabled():return response({"error":"stoplists_draft_unavailable"},404)
            result=await asyncio.wait_for(strict.preflight(DB_URL,admin["user_id"],_ID_OWNER),timeout=15)
            booleans={"configuration_qualified","sync_verified","async_verified","principal_verified"}
            states={"sync_backend_tls","async_backend_tls"}
            if (type(result) is not dict or set(result)!=booleans|states|{"reason","provider_calls","publication_allowed"}
                    or any(type(result[k]) is not bool for k in booleans)
                    or any(result[k] not in ("yes","no","unverified") for k in states)
                    or type(result["reason"]) is not str or result["reason"] not in strict._REASONS
                    or (result["reason"]=="verified")!=all(result[k] for k in booleans)
                    or type(result["provider_calls"]) is not int or result["provider_calls"]!=0
                    or result["publication_allowed"] is not False):
                raise RuntimeError("legacy TLS proof unavailable")
            if (os.getenv(FLAG)!="1" or os.getenv(PERSIST_FLAG)!="1" or os.getenv(LEGACY_TLS_FLAG)!="1"
                    or os.getenv(STRICT_TLS_FLAG)!="1" or strict.enabled()):
                return response({"error":"stoplists_draft_unavailable"},404)
            return response({"data":result})
        if operation=="legacy-tls-compatibility":
            if body!={}:raise ValueError()
            result=await _legacy_tls_compatibility(admin["user_id"],get_pool(request.app))
            mode_keys={"configured_sslmode","sync_effective_sslmode"}
            state_keys={"sync_client_tls","async_client_tls","sync_backend_tls","async_backend_tls"}
            bool_keys={"database_names_match","principal_names_match"}
            if (type(result) is not dict or set(result)!=mode_keys|state_keys|bool_keys|{"provider_calls","publication_allowed"}
                    or any(type(result[k]) is not str or result[k] not in _LEGACY_TLS_MODES for k in mode_keys)
                    or any(result[k] not in ("yes","no","unverified") for k in state_keys)
                    or any(type(result[k]) is not bool for k in bool_keys)
                    or result["async_client_tls"]!="unverified"
                    or type(result["provider_calls"]) is not int or result["provider_calls"]!=0
                    or result["publication_allowed"] is not False):
                raise RuntimeError("legacy TLS unavailable")
            if os.getenv(FLAG)!="1" or os.getenv(PERSIST_FLAG)!="1" or os.getenv(LEGACY_TLS_FLAG)!="1":
                return response({"error":"stoplists_draft_unavailable"},404)
            return response({"data":result})
        if operation=="direct-tls-probe":
            if body!={}:raise ValueError()
            if await asyncio.wait_for(_run(_direct_tls_owner,admin["user_id"]),timeout=4) is not True:
                raise PermissionError()
            from utils.iiko_direct_tls_probe import direct_tls_probe,REASONS
            result=await asyncio.wait_for(direct_tls_probe(),timeout=13)
            booleans={"dns_resolved","tcp_connected","ssl_negotiation_accepted","tls_verified","credentials_sent","publication_allowed"}
            if (type(result) is not dict or set(result)!=booleans|{"reason","address_family","database_queries","provider_calls"}
                    or any(type(result[k]) is not bool for k in booleans)
                    or result["credentials_sent"] is not False or result["publication_allowed"] is not False
                    or any(type(result[k]) is not int or result[k]!=0 for k in ("database_queries","provider_calls"))
                    or type(result["reason"]) is not str or result["reason"] not in REASONS
                    or result["address_family"] not in ("none","ipv4","ipv6")
                    or (result["reason"]=="tls_verified")!=result["tls_verified"]
                    or (result["tls_verified"] and not result["ssl_negotiation_accepted"])
                    or (result["ssl_negotiation_accepted"] and not result["tcp_connected"])
                    or (result["tcp_connected"] and not result["dns_resolved"])):
                raise RuntimeError("direct TLS proof unavailable")
            if (os.getenv(FLAG)!="1" or os.getenv(PERSIST_FLAG)!="1" or os.getenv(DIRECT_TLS_FLAG)!="1"):
                return response({"error":"stoplists_draft_unavailable"},404)
            return response({"data":result})
        if operation in ("operator-transport","derived-operator-transport"):
            if body!={}:raise ValueError()
            derived=operation=="derived-operator-transport"
            result=await asyncio.wait_for(_run(lambda:_source_identity(admin["user_id"],operator_tls=not derived,derived_operator=derived)),timeout=8)
            booleans={"dsn_matches","ca_matches","tls_verified","operator_role_verified"}
            keys=booleans|{"provider_calls","publication_allowed"}|({"reason"} if derived else set())
            reasons={"flags_not_off","legacy_dsn_unparseable","legacy_pins_unqualified","legacy_credential_unqualified",
                "legacy_parameters_unqualified","legacy_endpoint_unqualified","ca_unqualified","strict_config_unqualified",
                "strict_endpoint_unqualified","connection_unavailable","client_tls_unqualified","readonly_unqualified",
                "backend_tls_false","backend_tls_unqualified","role_unqualified","inspection_unavailable","verified"}
            if (type(result) is not dict or set(result)!=keys
                    or any(type(result[k]) is not bool for k in booleans)
                    or type(result["provider_calls"]) is not int or result["provider_calls"]!=0
                    or result["publication_allowed"] is not False
                    or (derived and (type(result["reason"]) is not str or result["reason"] not in reasons
                        or (result["reason"]=="verified")!=all(result[k] for k in booleans)))):
                raise RuntimeError("operator proof unavailable")
            if (os.getenv(FLAG)!="1" or os.getenv(PERSIST_FLAG)!="1" or os.getenv(DERIVED_OPERATOR_TLS_FLAG if derived else OPERATOR_TLS_FLAG)!="1"):
                return response({"error":"stoplists_draft_unavailable"},404)
            return response({"data":result})
        if operation=="common-gate-off":
            if body!={}:raise ValueError()
            result=await asyncio.wait_for(_run(lambda:_source_identity(admin["user_id"],common_gate=True)),timeout=8)
            if (type(result) is not dict or set(result)!={"status","both_lanes_verified","provider_calls","publication_allowed"}
                    or type(result["both_lanes_verified"]) is not bool or type(result["status"]) is not str
                    or result["status"] not in {"unqualified","source_must_be_off","selection_mismatch","grant_unqualified",
                        "grant_matches","grant_inactive","grant_held","grant_busy","grant_cooldown","store_unqualified",
                        "role_unqualified","acl_unqualified","account_unqualified","cloud_scope_unqualified",
                        "coordination_unavailable","readonly_unqualified","creator_unqualified","legacy_acl_unqualified","company_key_unqualified"}
                    or type(result["provider_calls"]) is not int or result["provider_calls"]!=0
                    or result["publication_allowed"] is not False):
                raise RuntimeError("gate proof unavailable")
            if (os.getenv(FLAG)!="1" or os.getenv(PERSIST_FLAG)!="1" or os.getenv(GATE_PREFLIGHT_FLAG)!="1"):
                return response({"error":"stoplists_draft_unavailable"},404)
            return response({"data":result})
        if operation=="source-identity":
            if body!={}:raise ValueError()
            result=await asyncio.wait_for(_run(_source_identity,admin["user_id"]),timeout=6)
            keys={"sales_configured","roster_configured","same_company_key","same_full_credential",
                  "stoplist_permission_verified","provider_calls","publication_allowed"}
            if (type(result) is not dict or set(result)!=keys
                    or any(type(result[k]) is not bool for k in ("sales_configured","roster_configured"))
                    or any(result[k] is not None and type(result[k]) is not bool
                           for k in ("same_company_key","same_full_credential"))
                    or result["stoplist_permission_verified"] is not False
                    or type(result["provider_calls"]) is not int or result["provider_calls"]!=0
                    or result["publication_allowed"] is not False):
                raise RuntimeError("source identity unavailable")
            # Flag withdrawal while the operator check runs prevents disclosure.
            if (os.getenv(FLAG)!="1" or os.getenv(PERSIST_FLAG)!="1"
                    or os.getenv(SOURCE_IDENTITY_FLAG)!="1"):
                return response({"error":"stoplists_draft_unavailable"},404)
            return response({"data":result})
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
        data={"draft":True,"active":False,"points":points,"persistence":persist}
        if diagnostic:data["source_identity_diagnostic"]=True
        if common_gate:data["common_gate_off_diagnostic"]=True
        if operator_tls:data["operator_tls_diagnostic"]=True
        if derived_tls:data["derived_operator_tls_diagnostic"]=True
        if direct_tls:data["direct_tls_diagnostic"]=True
        if legacy_tls:data["legacy_tls_diagnostic"]=True
        if strict_tls:data["legacy_tls_strict_preflight"]=True
        return response({"data":data})
    except (ValueError,TypeError):
        return response({"error":"invalid_plan"},400)
    except RevisionConflict:
        return response({"error":"revision_conflict"},409)
    except PermissionError:
        return response({"error":"forbidden"},403)
    except (DatabaseError,RuntimeError,asyncpg.PostgresError,asyncpg.InterfaceError,asyncio.TimeoutError):
        return response({"error":"stoplists_draft_unavailable"},503)
