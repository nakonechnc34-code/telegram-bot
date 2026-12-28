"""OFF operator-only fresh install proof for existing login/POST quota tables.

No application import, CLI, automatic provisioning, production role creation or
feature activation. Both existing manual SQL bodies remain canonical and pinned.
Caller must provide an idle explicit operator connection and verified runtime roles.
"""
import hashlib
from pathlib import Path
import re

from psycopg2 import sql
from psycopg2.extensions import TRANSACTION_STATUS_IDLE

SQL_ROOT = Path(__file__).resolve().parents[2] / "docs" / "sql"
CANONICAL = (
    ("wokker-login-shared-limit.sql", "55926dd5dd4cde60e5e13d61c74859d8c9bfead29cce8baac7c5b33506869d89"),
    ("wokker-post-shared-limit.sql", "660d4fb7b7a79262261431d61ff12fc2caee39e518766ddc8735c573a7d35367"),
)
TABLES = (
    "wokker_login_limit_config", "wokker_login_attempts",
    "wokker_post_limit_config", "wokker_post_attempts",
)
INDEXES = ("wokker_login_attempts_expiry", "wokker_post_attempts_expiry")
API_ROLES = ("anon", "authenticated", "service_role", "authenticator")
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE",
              "REFERENCES", "TRIGGER", "MAINTAIN")
ATTEMPT_GRANTS = frozenset(("SELECT","INSERT","UPDATE","DELETE"))
CONFIG_GRANTS = frozenset(("SELECT",))


class InstallStopped(ValueError):
    """Fixed diagnostic codes only; do not log role names, fingerprints or DSNs."""


def _stop(code):
    raise InstallStopped(code)


def _require_idle(conn):
    if conn.autocommit or conn.get_transaction_status() != TRANSACTION_STATUS_IDLE:
        _stop("idle_explicit_transaction_required")


def _canonical_body(filename, expected):
    data=(SQL_ROOT / filename).read_bytes()
    if hashlib.sha256(data).hexdigest()!=expected:
        _stop("canonical_ddl_hash_mismatch")
    src=data.decode("utf-8")
    # Execute exact DDL between pinned BEGIN/COMMIT lines, one operator tx.
    if src.count("\nBEGIN;\n")!=1 or not src.endswith("\nCOMMIT;\n"):
        _stop("canonical_ddl_transaction_boundary_mismatch")
    return src.split("\nBEGIN;\n",1)[1][:-len("\nCOMMIT;\n")]


def _role(cur, name):
    cur.execute("""SELECT oid,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication
        FROM pg_roles WHERE rolname=%s""",(name,))
    return cur.fetchone()


def _verify_preflight(cur, *, expected_database, operator_role, login_role, post_role):
    if not all(type(v) is str and 0 < len(v.encode("utf-8")) <= 63 and "\x00" not in v
               for v in (expected_database,operator_role,login_role,post_role)):
        _stop("explicit_identity_required")
    cur.execute("SET LOCAL search_path TO pg_catalog, public")
    cur.execute("SET LOCAL lock_timeout='1000ms'")
    cur.execute("SET LOCAL statement_timeout='5000ms'")
    cur.execute("SELECT current_database(),current_user,session_user,current_setting('server_version_num')::integer")
    actual_db,actual_operator,session_operator,version=cur.fetchone()
    if (actual_db,actual_operator,session_operator)!=(expected_database,operator_role,operator_role):
        _stop("operator_identity_mismatch")
    if not 170000<=version<180000:
        _stop("unrehearsed_postgresql_version")
    cur.execute("SELECT has_schema_privilege(current_user,'public','CREATE')")
    if cur.fetchone()[0] is not True:
        _stop("operator_cannot_create")
    owner=_role(cur,operator_role)
    if owner is None:
        _stop("operator_role_missing")
    cur.execute("SELECT bool_or(to_regclass('public.'||name) IS NOT NULL) FROM unnest(%s::text[]) name",
                (list(TABLES+INDEXES),))
    if cur.fetchone()[0] is not False:
        _stop("quota_schema_not_fresh")

    # Read actual role graph, do not create or alter any role or membership.
    cur.execute("SELECT oid,rolname FROM pg_roles WHERE rolname=ANY(%s)",(list(API_ROLES),))
    api=dict((name,oid) for oid,name in cur.fetchall())
    selected={}
    for name in set((login_role,post_role)):
        r=_role(cur,name)
        if r is None or name==operator_role or name in API_ROLES or any(r[1:]):
            _stop("runtime_role_not_least_privilege")
        oid=r[0]
        cur.execute("""SELECT has_schema_privilege(%s::oid,'public','USAGE'),
            has_schema_privilege(%s::oid,'public','CREATE'),pg_has_role(%s::oid,%s::oid,'MEMBER')""",
            (oid,oid,oid,owner[0]))
        if cur.fetchone()!=(True,False,False):
            _stop("runtime_schema_or_owner_privileges")
        # A NOINHERIT membership can still permit SET ROLE; no role
        # memberships are required by the quota SQL capability.
        cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_roles r
            WHERE r.oid<>%s::oid AND pg_has_role(%s::oid,r.oid,'MEMBER'))""",
            (oid,oid))
        if cur.fetchone()[0]:
            _stop("runtime_outgoing_membership_not_isolated")
        # No unapproved ordinary role may assume/inherit the selected runtime.
        # Superusers are administrative by definition, not an isolation test.
        cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_roles r
            WHERE r.oid<>%s::oid AND NOT r.rolsuper AND pg_has_role(r.oid,%s::oid,'MEMBER'))""",
            (oid,oid))
        if cur.fetchone()[0]:
            _stop("runtime_role_membership_not_isolated")
        if api:
            cur.execute("""SELECT EXISTS(SELECT 1 FROM unnest(%s::oid[]) a
                WHERE pg_has_role(%s::oid,a,'MEMBER') OR pg_has_role(a,%s::oid,'MEMBER')
                   OR pg_has_role(a,%s::oid,'MEMBER'))""",
                (list(api.values()),oid,oid,owner[0]))
            if cur.fetchone()[0]:
                _stop("api_role_membership_not_isolated")
        selected[name]=oid
    # Canonical DDL and membership are verified before any write.
    for filename,digest in CANONICAL:
        _canonical_body(filename,digest)
    return owner[0],selected,api


def preflight(conn, *, expected_database, operator_role, login_role, post_role):
    """Read-only catalog verification. Returns fixed status only, no identifiers."""
    _require_idle(conn)
    with conn:
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            _verify_preflight(cur,expected_database=expected_database,operator_role=operator_role,
                              login_role=login_role,post_role=post_role)
    return "fresh_schema_and_roles_eligible"


def _relation(name):
    return sql.Identifier("public",name)


def _remove_default_grants(cur,name,owner):
    # Fresh relations are invisible outside this transaction. Remove *all*
    # explicit grantees from default ACL (not merely PUBLIC/API names).
    cur.execute("""SELECT DISTINCT a.grantee,r.rolname FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
        LEFT JOIN pg_roles r ON r.oid=a.grantee
        WHERE n.nspname='public' AND c.relname=%s AND a.grantee<>%s::oid""",(name,owner))
    for oid,role in cur.fetchall():
        if oid==0:
            recipient=sql.SQL("PUBLIC")
        elif role is not None:
            recipient=sql.Identifier(role)
        else:
            _stop("unexpected_acl_grantee")
        cur.execute(sql.SQL("REVOKE ALL PRIVILEGES ON TABLE {} FROM {}").format(_relation(name),recipient))


def _enable_contract(cur,name,role,config):
    q=_relation(name); r=sql.Identifier(role)
    cur.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(q))
    cur.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(q))
    if config:
        cur.execute(sql.SQL("GRANT SELECT ON TABLE {} TO {}").format(q,r))
        cur.execute(sql.SQL("CREATE POLICY quota_config_read ON {} FOR SELECT TO {} USING (true)").format(q,r))
    else:
        cur.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {} TO {}").format(q,r))
        cur.execute(sql.SQL("CREATE POLICY quota_attempts_runtime ON {} FOR ALL TO {} USING (true) WITH CHECK (true)").format(q,r))


def _verify_contract(cur,owner,selected,api,assignment):
    for name,(role,config) in assignment.items():
        expected=CONFIG_GRANTS if config else ATTEMPT_GRANTS
        target=selected[role]
        cur.execute("""SELECT c.oid,c.relowner,c.relrowsecurity,c.relforcerowsecurity
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relname=%s AND c.relkind='r'""",(name,))
        row=cur.fetchone()
        if row is None or row[1:]!=(owner,True,True):
            _stop("quota_table_security_contract_invalid")
        oid=row[0]
        cur.execute("""SELECT a.grantee,a.privilege_type,a.is_grantable
            FROM pg_class c CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
            WHERE c.oid=%s::oid AND a.grantee<>%s::oid""",(oid,owner))
        if set(cur.fetchall())!={(target,p,False) for p in expected}:
            _stop("quota_table_acl_not_exact")
        cur.execute("""SELECT polname,polcmd,polpermissive,polroles::oid[] AS roles,
            pg_get_expr(polqual,polrelid),pg_get_expr(polwithcheck,polrelid)
            FROM pg_policy WHERE polrelid=%s::oid""",(oid,))
        policy=("quota_config_read","r",True,[target],"true",None) if config else (
            "quota_attempts_runtime","*",True,[target],"true","true")
        if cur.fetchall()!=[policy]:
            _stop("quota_table_rls_policy_not_exact")
        # Explicit and inherited effective privileges, including PG17 MAINTAIN.
        for candidate in set(selected.values()) | set(api.values()):
            cur.execute("SELECT privilege,has_table_privilege(%s::oid,%s::oid,privilege) FROM unnest(%s::text[]) privilege",
                        (candidate,oid,list(PRIVILEGES)))
            actual={p for p,allowed in cur.fetchall() if allowed}
            if actual!=(expected if candidate==target else set()):
                _stop("effective_quota_privileges_not_exact")


def install_four_tables(conn, *, expected_database, operator_role, login_role, post_role,
                        login_fingerprint, post_fingerprint, post_limit, apply=False):
    """Separate explicitly approved fresh installation only, no automatic drop.

    Any validation/DDL/ACL error rolls back all four tables in one transaction.
    A lost commit acknowledgement must be resolved by read-only catalog checks,
    never by reapplying or deleting. Fingerprints are not raw keys.
    """
    if apply is not True:
        _stop("explicit_apply_required")
    if (not all(type(v) is str and re.fullmatch(r"[a-f0-9]{64}",v)
                for v in (login_fingerprint,post_fingerprint))
            or login_fingerprint==post_fingerprint
            or type(post_limit) is not int or not 1<=post_limit<=10000):
        _stop("invalid_config_binding")
    _require_idle(conn)
    with conn:
        with conn.cursor() as cur:
            owner,selected,api=_verify_preflight(cur,expected_database=expected_database,
                operator_role=operator_role,login_role=login_role,post_role=post_role)
            for filename,digest in CANONICAL:
                cur.execute(_canonical_body(filename,digest))
            for name in TABLES:
                _remove_default_grants(cur,name,owner)
            # Seed both exact config rows before FORCE RLS on the fresh,
            # still-uncommitted relation. A non-BYPASS owner can seed in this
            # private transaction even though canonical POST DDL is FORCE-RLS.
            cur.execute("ALTER TABLE public.wokker_post_limit_config NO FORCE ROW LEVEL SECURITY")
            cur.execute("""INSERT INTO public.wokker_login_limit_config(key_fingerprint)
                           VALUES(%s)""",(login_fingerprint,))
            cur.execute("""INSERT INTO public.wokker_post_limit_config(key_fingerprint,requests_per_minute)
                           VALUES(%s,%s)""",(post_fingerprint,post_limit))
            cur.execute("SELECT count(*) FROM public.wokker_login_limit_config")
            login_count=cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM public.wokker_post_limit_config")
            post_count=cur.fetchone()[0]
            if login_count!=1 or post_count!=1:
                _stop("quota_config_seed_mismatch")
            assignment={TABLES[0]:(login_role,True),TABLES[1]:(login_role,False),
                        TABLES[2]:(post_role,True),TABLES[3]:(post_role,False)}
            for name,(role,config) in assignment.items():
                _enable_contract(cur,name,role,config)
            _verify_contract(cur,owner,selected,api,assignment)
    return "four_tables_installed_off"
