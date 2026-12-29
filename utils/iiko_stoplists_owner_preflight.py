"""Operator-only OFF source qualification. No provider/Telegram/scheduler.

Input must be copied from an independently checked owner selection and a
separately approved source plan. This tool verifies equality and the HMAC
grant, never asserts provider permission, restaurant identity, freshness or
activation. No secret inputs are accepted as command-line arguments.
"""
import hmac
import json
import os
import sys
import re
from datetime import datetime, timezone

from utils import iiko_shared_admission as shared
from utils import iiko_stoplists_cloud as cloud
from utils import iiko_supabase_ca as ca_bundle


SELECTION_ENV="WOKKER_IIKO_STOPLIST_OWNER_SELECTED_RESTAURANTS"
_GRANT_CODES=frozenset({"grant_matches","grant_inactive","grant_held","grant_busy","grant_cooldown"})
_FIXED_FAILURES=frozenset({"source_must_be_off","store_unqualified","role_unqualified","acl_unqualified",
    "account_unqualified","cloud_scope_unqualified","coordination_unavailable","readonly_unqualified",
    "creator_unqualified","legacy_acl_unqualified","company_key_unqualified"})


def _selection():
    raw=os.getenv(SELECTION_ENV,"")
    if len(raw.encode())>16000:
        raise ValueError()
    items=json.loads(raw)
    if (type(items) is not list or not 1<=len(items)<=cloud.source.MAX_ORGS
            or any(type(v) is not str or not v or len(v)>128 or v.strip()!=v
                   or any(ord(c)<32 or ord(c)==127 for c in v) for v in items)
            or len(set(items))!=len(items)):
        raise ValueError()
    return frozenset(items)


def inspect(*, verify_grant=False, clock=lambda:datetime.now(timezone.utc)):
    result={"status":"unqualified","selected_restaurants":0,"planned_groups":0,
            "local_plan_matches_selection":False,"grant_verified":False,
            "provider_permissions_verified":False,"provider_calls":0,
            "pos_freshness_proven":0,"publication_allowed":False}
    if type(verify_grant) is not bool:
        return result
    if os.getenv(cloud.FLAG,"0") not in ("0",""):
        result["status"]="source_must_be_off"
        return result
    if os.getenv(cloud.AUTH_MODE_ENV)!="v2":
        result["status"]="dedicated_v2_required"
        return result
    try:
        selected=_selection()
    except Exception:
        result["status"]="selection_unqualified"
        return result
    try:
        a,plan,authorization,fp,plan_fp=cloud._scope_config(cloud.source._aware(clock()))
        if authorization[0]!=cloud.AUTH_V2:
            raise ValueError()
    except Exception:
        result["status"]="local_scope_unqualified"
        return result
    result.update(selected_restaurants=len(selected),planned_groups=len(plan.expected_scopes))
    if selected!=frozenset(key for _,key in plan.organizations):
        result["status"]="selection_mismatch"
        return result
    if os.getenv(cloud.FLAG,"0") not in ("0",""):
        result["status"]="source_must_be_off"
        return result
    result.update(status="local_plan_matches_selection",local_plan_matches_selection=True)
    if not verify_grant:
        return result
    try:
        binding=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY","")
        common=(shared.company_key_fingerprint(authorization[1]["apiKey"],binding) if shared.company_key_mode() else None)
        reused=(shared.credential_fingerprint(authorization[1],binding)
                if os.getenv(cloud.REUSE_ROSTER_ENV)=="1" else None)
        store=shared.Store(os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DSN",""),
            os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB",""),a,fp,cloud_plan=plan_fp,lane="stoplists",
            company_key=common,reused_roster=reused)
        code=store.inspect_cloud_grant_off()
        if code not in _GRANT_CODES:
            raise ValueError()
        result.update(status=code,grant_verified=True)
    except shared.AdmissionBlocked as exc:
        # Only the fixed known codes escape; no DB error, SQL, DSN or secret.
        result["status"]=str(exc) if str(exc) in _FIXED_FAILURES else "grant_unqualified"
    except Exception:
        result["status"]="grant_unqualified"
    return result


def common_grant_off(clock=lambda:datetime.now(timezone.utc)):
    """Read both full lane grants in a single repeatable-read runtime session.
    The proposed creator/company mode is inspection-only; never modifies env,
    never claims a permit, and cannot start source or interfere with legacy Sales.
    """
    result={"status":"unqualified","both_lanes_verified":False,
            "provider_calls":0,"publication_allowed":False}
    if (os.getenv(cloud.FLAG,"0") not in ("0","") or shared.enabled()
            or os.getenv(shared.COMPANY_MODE,"0") not in ("0","")
            or os.getenv(shared.CREATOR_MODE,"0") not in ("0","")):
        result["status"]="source_must_be_off"
        return result
    try:
        # This specific preflight is only for the existing attendance app reused
        # on the same company key and the explicitly reviewed creator model.
        if os.getenv(cloud.REUSE_ROSTER_ENV)!="1" or os.getenv(cloud.AUTH_MODE_ENV)!="v2":
            raise ValueError()
        selected=_selection()
        a,plan,authorization,fp,plan_fp=cloud._scope_config(cloud.source._aware(clock()),inspection_company=True)
        if selected!=frozenset(key for _,key in plan.organizations):
            result["status"]="selection_mismatch"
            return result
        binding=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY","")
        sales=shared._credentials("sales")
        roster=shared._credentials("roster")
        if authorization!=(cloud.AUTH_V2,roster) or not hmac.compare_digest(sales["apiKey"].encode(),roster["apiKey"].encode()):
            raise ValueError()
        common=shared.company_key_fingerprint(roster["apiKey"],binding)
        dsn=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DSN","")
        db=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB","")
        stop_store=shared.Store(dsn,db,a,fp,cloud_plan=plan_fp,lane="stoplists",
            company_key=common,reused_roster=shared.credential_fingerprint(roster,binding))
        sales_store=shared.Store(dsn,db,a,shared.credential_fingerprint(sales,binding),lane="sales",company_key=common)
        code=stop_store._inspect_grant_off(inspection_modes=(True,True),second_store=sales_store)
        if code not in _GRANT_CODES:
            raise ValueError()
        if (os.getenv(cloud.FLAG,"0") not in ("0","") or shared.enabled()
                or os.getenv(shared.COMPANY_MODE,"0") not in ("0","")
                or os.getenv(shared.CREATOR_MODE,"0") not in ("0","")):
            result["status"]="source_must_be_off"
            return result
        result.update(status=code,both_lanes_verified=True)
    except shared.AdmissionBlocked as exc:
        result["status"]=str(exc) if str(exc) in _FIXED_FAILURES else "grant_unqualified"
    except Exception:
        result["status"]="grant_unqualified"
    return result


def operator_transport_off(dsn,*,detailed=False):
    """Fixed read-only actual legacy operator transport qualification.
    No plaintext or host/cert/role details are returned. No fallback connection.
    """
    result={"dsn_matches":False,"ca_matches":False,"tls_verified":False,
            "operator_role_verified":False,"provider_calls":0,"publication_allowed":False}
    def finish(reason):
        if detailed:result["reason"]=reason
        return result
    if (os.getenv(cloud.FLAG,"0") not in ("0","") or shared.enabled()
            or os.getenv(shared.COMPANY_MODE,"0") not in ("0","")
            or os.getenv(shared.CREATOR_MODE,"0") not in ("0","")):
        return finish("flags_not_off")
    try:
        cfg=shared.parse_dsn(dsn)
        project=os.getenv(shared.POOLER_PROJECT,"")
        host=os.getenv(shared.POOLER_HOST,"")
        ca=str(ca_bundle.candidate_path())
        if (not re.fullmatch(r"[a-z0-9]{20}",project)
                or cfg.get("sslrootcert")!=ca or cfg.get("sslmode")!="verify-full"
                or cfg.get("port","5432")!="5432" or cfg.get("options") or cfg.get("service")
                or cfg.get("hostaddr") or cfg.get("dbname")!=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB","")):
            return finish("strict_config_unqualified")
        direct=(not host and cfg.get("host")=="db."+project+".supabase.co" and cfg.get("user")=="postgres")
        pooler=(bool(re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com",host)) and cfg.get("host")==host
                and cfg.get("user")=="postgres."+project)
        if not (direct or pooler):
            return finish("strict_endpoint_unqualified")
        result["dsn_matches"]=True
        try:
            if ca_bundle.validated_path()!=ca:
                raise ValueError()
        except Exception:
            return finish("ca_unqualified")
        result["ca_matches"]=True
        # The SSL parameters above are verified before opening the connection.
        try:
            conn=shared.psycopg2.connect(dsn,connect_timeout=3)
        except Exception:
            return finish("connection_unavailable")
        try:
            if conn.info.ssl_in_use is not True:
                return finish("client_tls_unqualified")
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ",autocommit=False)
            with conn,conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout='1000ms'")
                cur.execute("SET LOCAL lock_timeout='500ms'")
                cur.execute("SHOW transaction_read_only")
                if cur.fetchone()!=("on",):
                    return finish("readonly_unqualified")
                cur.execute("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
                row=cur.fetchone()
                if row==(False,):
                    return finish("backend_tls_false")
                if row!=(True,):
                    return finish("backend_tls_unqualified")
                result["tls_verified"]=True
                cur.execute("""SELECT current_user='postgres' AND session_user='postgres'
                   AND r.rolcanlogin AND r.rolcreaterole AND NOT r.rolsuper
                   AND d.datdba=r.oid AND current_setting('server_version_num')::int>=160000
                   FROM pg_roles r JOIN pg_database d ON d.datname=current_database()
                   WHERE r.rolname='postgres'""")
                result["operator_role_verified"]=cur.fetchone()==(True,)
                return finish("verified" if result["operator_role_verified"] else "role_unqualified")
        finally:
            conn.close()
    except Exception:
        return finish("inspection_unavailable")


def credential_relations():
    """Local identity-only check. No credential material or hashes returned."""
    sales=roster=None
    try:sales=shared._credentials("sales")
    except Exception:pass
    try:roster=shared._credentials("roster")
    except Exception:pass
    same_key=same_full=None
    if sales is not None and roster is not None:
        same_key=hmac.compare_digest(sales["apiKey"].encode(),roster["apiKey"].encode())
        same_full=all(hmac.compare_digest(sales[k].encode(),roster[k].encode()) for k in sales)
    return {"sales_configured":sales is not None,"roster_configured":roster is not None,
            "same_company_key":same_key,"same_full_credential":same_full,
            "stoplist_permission_verified":False,"provider_calls":0,"publication_allowed":False}


if __name__=="__main__":
    # No argparse error echoing, no credential CLI options or arbitrary paths.
    args=sys.argv[1:]
    if args not in ([],["--verify-grant"],["--credential-relations"],["--common-grant-off"]):
        print(json.dumps({"status":"invalid_arguments","provider_calls":0,
                          "publication_allowed":False},sort_keys=True))
        raise SystemExit(2)
    print(json.dumps(credential_relations() if args==["--credential-relations"] else
                     common_grant_off() if args==["--common-grant-off"] else inspect(verify_grant=bool(args)),sort_keys=True))
