"""Staff Schedule only: reuse the same pinned News/FCM account gate."""
import os
from uuid import uuid4

from utils import wokker_staff_provider_drain as local_drain
from utils import wokker_news_provider_gate as news_gate

FLAG = "WOKKER_PROVIDER_SCHEDULE_GATE"


def mode():
    raw=os.getenv(FLAG,"0")
    return "off" if raw in ("","0") else "on" if raw=="1" else "invalid"


def config():
    if mode() != "on":
        return None
    # Deliberately no second scope configuration: both FCM lanes share the
    # same exact News binding and generation when opted in.
    return news_gate.config()


def readiness_ok():
    return mode()=="off" or (config() is not None and local_drain.ledger.ready)


_CONTRACT = """
SELECT current_user='wokker_push_schedule_sender' AND session_user=current_user
 AND NOT has_schema_privilege('wokker_provider_quiescence_review','CREATE')
 AND EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcanlogin AND NOT
    (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls))
 AND (SELECT count(*)=3 AND bool_and(c.relrowsecurity AND c.relforcerowsecurity
    AND NOT has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
    AND NOT has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER'))
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='wokker_provider_quiescence_review' AND c.relkind='r'
      AND c.relname IN ('gate','permit','news_binding'))
 AND (SELECT count(*)=2 AND bool_and(p.prosecdef AND o.rolname='wokker_provider_schedule_definer'
    AND NOT (o.rolcanlogin OR o.rolsuper OR o.rolbypassrls OR o.rolcreaterole
             OR o.rolcreatedb OR o.rolreplication)
    AND NOT EXISTS(SELECT FROM pg_roles r WHERE r.oid<>o.oid AND pg_has_role(o.oid,r.oid,'MEMBER'))
    AND p.proconfig=ARRAY['search_path=pg_catalog']
    AND has_function_privilege(p.oid,'EXECUTE')
    AND NOT EXISTS(SELECT FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
        WHERE a.privilege_type='EXECUTE' AND a.grantee NOT IN
           (o.oid,(SELECT oid FROM pg_roles WHERE rolname=current_user))))
    FROM pg_proc p JOIN pg_roles o ON o.oid=p.proowner
    WHERE p.oid IN (to_regprocedure('wokker_provider_quiescence_review.schedule_reserve(uuid,uuid,uuid,uuid)'),
                    to_regprocedure('wokker_provider_quiescence_review.schedule_finish(uuid,uuid,uuid,uuid,text)')))
 AND NOT EXISTS(SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='wokker_provider_quiescence_review' AND
      p.oid NOT IN (to_regprocedure('wokker_provider_quiescence_review.schedule_reserve(uuid,uuid,uuid,uuid)'),
                    to_regprocedure('wokker_provider_quiescence_review.schedule_finish(uuid,uuid,uuid,uuid,text)'))
      AND has_function_privilege(p.oid,'EXECUTE'))
"""


class Permit(news_gate.Permit):
    async def reserve(self,conn):
        if await conn.fetchval(_CONTRACT,timeout=3) is not True:
            return False
        return await conn.fetchval(
            "SELECT wokker_provider_quiescence_review.schedule_reserve($1,$2,$3,$4)",
            *self.args,timeout=3) is True

    async def finish(self,conn,outcome):
        if await conn.fetchval(
            "SELECT wokker_provider_quiescence_review.schedule_finish($1,$2,$3,$4,$5)",
            *self.args,outcome,timeout=3) is not True:
            raise local_drain.AdmissionClosed("schedule provider permit finish not confirmed")


def new_permit(staff):
    if mode()=="off":
        return None
    scope=config()
    if not staff or scope is None or not local_drain.ledger.ready:
        raise local_drain.AdmissionClosed("schedule provider permit unavailable")
    return Permit(*scope,news_gate._OWNER,uuid4())
