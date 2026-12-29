"""OFF ordinary iiko admission boundary for the existing Sales transport.

No network client or token acquisition here. Existing approved paths only.
Dedicated DSN and reviewed, owner-provisioned grant are mandatory when ON.
"""
import asyncio
from contextlib import contextmanager
from hashlib import sha256
import hmac
import json
import os
import re
from threading import Lock
from time import monotonic, sleep
from uuid import UUID, uuid4

import psycopg2
from psycopg2.extensions import parse_dsn,make_dsn
from utils import iiko_supabase_ca as ca
from utils import dedicated_direct_pg as direct

from utils.iiko_shared_admission_core import Authority, GateCore, METHODS

FLAG="WOKKER_IIKO_SHARED_ADMISSION_ENABLED"
ROLE="wokker_iiko_gate_runtime"
OWNER="wokker_iiko_gate_owner"
CREATOR_MODE="WOKKER_IIKO_SHARED_ADMISSION_CREATOR_ADMIN_ONLY"
COMPANY_MODE="WOKKER_IIKO_SHARED_ADMISSION_COMPANY_KEY_MODE"
SCHEMA="wokker_iiko_admission"
POOLER_HOST="WOKKER_IIKO_SHARED_ADMISSION_POOLER_HOST"
POOLER_PROJECT="WOKKER_IIKO_SHARED_ADMISSION_POOLER_PROJECT_REF"
DIRECT_FLAG="WOKKER_IIKO_SHARED_ADMISSION_DIRECT_ENABLED"
HOST_PIN="WOKKER_IIKO_SHARED_ADMISSION_DIRECT_HOST"
DB_PIN="WOKKER_IIKO_SHARED_ADMISSION_DIRECT_DATABASE"
CA_PIN="WOKKER_IIKO_SHARED_ADMISSION_DIRECT_CA_SHA256"
_CREDENTIALS={"appId":"IIKO_CLOUD_APP_ID","clientSecret":"IIKO_CLOUD_CLIENT_SECRET","apiKey":"IIKO_CLOUD_API_KEY"}
_ROSTER_CREDENTIALS={"appId":"WOKKER_IIKO_ROSTER_ATTENDANCE_APP_ID","clientSecret":"WOKKER_IIKO_ROSTER_ATTENDANCE_CLIENT_SECRET","apiKey":"WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY"}
_TOKEN_SECRET=os.urandom(32)
_TOKENS={}
_LOCK=Lock()


class AdmissionBlocked(ValueError):
    """Fixed diagnostic codes only; never expose credentials, DSN or SQL."""


def enabled():
    return os.getenv(FLAG)=="1"


def company_key_mode():
    value=os.getenv(COMPANY_MODE,"0")
    if value not in ("0","","1"):
        raise AdmissionBlocked("company_key_unqualified")
    return value=="1"


def company_key_fingerprint(value,key):
    if (type(key) is not str or len(key)<32 or type(value) is not str or not value
            or len(value)>4096 or not value.isascii()
            or any(c.isspace() or ord(c)<33 or ord(c)==127 for c in value)):
        raise AdmissionBlocked("company_key_unqualified")
    return hmac.new(key.encode(),b"iiko-company-key-v1\0"+value.encode(),sha256).hexdigest()


def _id(name):
    value=UUID(os.getenv(name,""))
    if value.int==0:
        raise ValueError()
    return value


def _credentials(lane):
    names=_CREDENTIALS if lane=="sales" else _ROSTER_CREDENTIALS
    values={k:os.getenv(v,"").strip() for k,v in names.items()}
    if not all(values.values()):
        raise AdmissionBlocked("credential_scope_unqualified")
    return values


def credential_fingerprint(values,key):
    """Owner runs separately in authorized provisioning; no plaintext output."""
    if type(key) is not str or len(key)<32 or type(values) is not dict or set(values)!=set(_CREDENTIALS):
        raise AdmissionBlocked("credential_scope_unqualified")
    if any(type(x) is not str or not x for x in values.values()):
        raise AdmissionBlocked("credential_scope_unqualified")
    return hmac.new(key.encode(),json.dumps(values,sort_keys=True,separators=(",",":")).encode(),sha256).hexdigest()


def _token_digest(token):
    if (type(token) is not str or not token or len(token)>16384 or not token.isascii()
        or any(c.isspace() or ord(c)<33 or ord(c)==127 for c in token)):
        raise AdmissionBlocked("token_unqualified")
    return hmac.new(_TOKEN_SECRET,token.encode(),sha256).digest()


def _bind_token(token,scope,*,remember=False):
    key=_token_digest(token)
    with _LOCK:
        now=monotonic()
        for k,(_,end) in tuple(_TOKENS.items()):
            if end<=now:
                del _TOKENS[k]
        if remember:
            if len(_TOKENS)>=256 and key not in _TOKENS:
                raise AdmissionBlocked("token_registry_full")
            _TOKENS[key]=(scope,now+300)
        elif _TOKENS.get(key,(None,0))[0]!=scope:
            raise AdmissionBlocked("token_unqualified")


def _dsn_role_matches(cfg,*,custom=False):
    """Exact owner-configured Supabase session pooler or direct dedicated login."""
    host=os.getenv(POOLER_HOST,"")
    project=os.getenv(POOLER_PROJECT,"")
    if custom:
        return cfg.get("user")==ROLE and not host and not project
    if cfg.get("user")==ROLE:
        return (not host and bool(re.fullmatch(r"db\.[a-z0-9]{20}\.supabase\.co",cfg.get("host","")))
                and (not project or (bool(re.fullmatch(r"[a-z0-9]{20}",project))
                    and cfg.get("host")=="db."+project+".supabase.co")))
    return (bool(re.fullmatch(r"[a-z0-9]{20}",project))
            and bool(re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com",host))
            and cfg.get("host")==host and cfg.get("user")==ROLE+"."+project
            and cfg.get("port","5432")=="5432" and bool(cfg.get("sslrootcert"))
            and not cfg.get("hostaddr"))


def _custom_pins(cfg):
    flag=os.getenv(DIRECT_FLAG,"0")
    pins=tuple(os.getenv(k,"") for k in (HOST_PIN,DB_PIN,CA_PIN))
    if flag not in ("0","","1") or (flag!="1" and any(pins)):
        raise ValueError()
    if flag!="1":
        return None
    if (os.getenv(POOLER_HOST) or os.getenv(POOLER_PROJECT) or os.getenv(ca.FILE_ENV)
            or os.getenv(CREATOR_MODE,"0") not in ("","0") or cfg.get("user")!=ROLE
            or cfg.get("port")!="5432" or not cfg.get("sslrootcert","").startswith("/")
            or set(cfg)-{"host","port","dbname","user","password","sslmode","sslrootcert"}
            or not cfg.get("password")):
        raise ValueError()
    direct.validate_pins(*pins,actual_host=cfg.get("host"),actual_db=cfg.get("dbname"))
    return pins


class Store:
    def __init__(self,dsn,database,authority,fingerprint,*,cloud_plan=None,lane=None,company_key=None,reused_roster=None):
        try:
            cfg=parse_dsn(dsn)
            self.custom_pins=_custom_pins(cfg)
            if os.getenv(ca.FILE_ENV):
                approved=ca.validated_path()
                if cfg.get("sslrootcert")=="bundled" and os.getenv(ca.FILE_ENV)==ca.BUNDLE_SELECTOR:
                    dsn=make_dsn(dsn,sslrootcert=approved)
                    cfg=parse_dsn(dsn)
                elif cfg.get("sslrootcert")!=approved:
                    raise ValueError()
            elif cfg.get("sslrootcert")=="bundled":
                raise ValueError()
            if (not database or cfg.get("dbname")!=database or not _dsn_role_matches(cfg,custom=self.custom_pins is not None)
                or cfg.get("service") or cfg.get("options") or cfg.get("hostaddr") or cfg.get("sslmode")!="verify-full"
                or not cfg.get("host") or "," in cfg.get("host","")):
                raise ValueError()
        except Exception:
            raise AdmissionBlocked("store_unqualified") from None
        self.dsn,self.database,self.authority,self.fingerprint=dsn,database,authority,fingerprint
        self.limits=None
        self.cloud_plan=cloud_plan
        self.lane,self.company_key,self.reused_roster=lane,company_key,reused_roster

    def _connect(self):
        if _custom_pins(parse_dsn(self.dsn))!=self.custom_pins:
            raise AdmissionBlocked("store_unqualified")
        if self.custom_pins is None:
            return psycopg2.connect(self.dsn,connect_timeout=3)
        cfg=parse_dsn(self.dsn)
        with direct.pinned_ca(cfg["sslrootcert"],self.custom_pins[2]) as rootcert:
            return psycopg2.connect(self.dsn,sslrootcert=rootcert,gssencmode="disable",connect_timeout=3)

    @contextmanager
    def transaction(self):
        if not enabled() or (self.cloud_plan is not None and os.getenv("WOKKER_IIKO_STOPLIST_CLOUD_READ")!="1"):
            raise AdmissionBlocked("admission_off")
        try:
            conn=self._connect()
            try:
                with conn,conn.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout='1000ms'")
                    cur.execute("SET LOCAL lock_timeout='500ms'")
                    if self.custom_pins is not None:
                        direct.require_backend_tls(cur)
                    self._verify(cur)
                    yield cur
                    if _custom_pins(parse_dsn(self.dsn))!=self.custom_pins:
                        raise AdmissionBlocked("store_unqualified")
            finally:
                conn.close()
        except AdmissionBlocked:
            raise
        except Exception:
            raise AdmissionBlocked("coordination_unavailable") from None

    def inspect_cloud_grant_off(self):
        if self.cloud_plan is None:
            raise AdmissionBlocked("source_must_be_off")
        return self._inspect_grant_off()

    def _inspect_grant_off(self,*,inspection_modes=None,second_store=None):
        """Operator inspection, no provider permit, row lock or data mutation.
        The observation is not permission to start any source or worker.
        """
        stopflag="WOKKER_IIKO_STOPLIST_CLOUD_READ"
        if os.getenv(stopflag,"0") not in ("0",""):
            raise AdmissionBlocked("source_must_be_off")
        try:
            conn=self._connect()
            try:
                conn.set_session(readonly=True,isolation_level="REPEATABLE READ",autocommit=False)
                with conn,conn.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout='1000ms'")
                    cur.execute("SET LOCAL lock_timeout='500ms'")
                    if self.custom_pins is not None:
                        direct.require_backend_tls(cur)
                    cur.execute("SHOW transaction_read_only")
                    if cur.fetchone()!=("on",):
                        raise AdmissionBlocked("readonly_unqualified")
                    cur.execute("SHOW transaction_isolation")
                    if cur.fetchone()!=("repeatable read",):
                        raise AdmissionBlocked("readonly_unqualified")
                    self._verify(cur,lock_account=False,inspection_modes=inspection_modes)
                    if second_store is not None:
                        if (inspection_modes!=(True,True) or self.lane!="stoplists" or second_store.lane!="sales"
                                or self.dsn!=second_store.dsn or self.authority!=second_store.authority):
                            raise AdmissionBlocked("readonly_unqualified")
                        second_store._verify(cur,lock_account=False,inspection_modes=inspection_modes)
                    cur.execute("""SELECT active,owner IS NOT NULL,held,
                        not_before>clock_timestamp() FROM wokker_iiko_admission.account
                        WHERE account=%s AND revision=%s""",
                        (str(self.authority.account),str(self.authority.revision)))
                    row=cur.fetchone()
                    if row is None or any(type(v) is not bool for v in row):
                        raise AdmissionBlocked("account_unqualified")
                    if os.getenv(stopflag,"0") not in ("0",""):
                        raise AdmissionBlocked("source_must_be_off")
                    active,busy,held,cooldown=row
                    return ("grant_inactive" if not active else "grant_held" if held else
                            "grant_busy" if busy else "grant_cooldown" if cooldown else "grant_matches")
            finally:
                conn.close()
        except AdmissionBlocked:
            raise
        except Exception:
            raise AdmissionBlocked("coordination_unavailable") from None

    def _verify_membership(self,cur,role,creator_mode):
        if not creator_mode:
            cur.execute("""SELECT NOT EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r
                ON m.member=r.oid OR m.roleid=r.oid WHERE r.rolname=%s)""",(role,))
            if cur.fetchone()!=(True,):
                raise AdmissionBlocked("role_unqualified")
            return
        # PG16+ non-super role creator receives one automatic ADMIN-only grant
        # from bootstrap superuser. No SET/INHERIT, transitive membership or
        # additional edges are accepted. Strict zero-membership remains default.
        cur.execute("""SELECT m.roleid=r.oid,m.member=(SELECT oid FROM pg_roles WHERE rolname='postgres'),
            m.admin_option,m.inherit_option,m.set_option,m.grantor=10
            FROM pg_auth_members m JOIN pg_roles r ON (m.roleid=r.oid OR m.member=r.oid)
            WHERE r.rolname=%s""",(role,))
        if cur.fetchall()!=[(True,True,True,False,False,True)]:
            raise AdmissionBlocked("role_unqualified")

    def _verify_creator_scope(self,cur):
        cur.execute("""SELECT r.rolcanlogin AND r.rolcreaterole AND NOT r.rolsuper
            AND d.datdba=r.oid AND current_setting('server_version_num')::int>=160000
            FROM pg_roles r JOIN pg_database d ON d.datname=current_database()
            WHERE r.rolname='postgres'""")
        if cur.fetchone()!=(True,):
            raise AdmissionBlocked("creator_unqualified")
        # No direct gate access for legacy postgres, notwithstanding its
        # deliberately retained ADMIN option and ability to obtain future SET.
        cur.execute("""SELECT has_schema_privilege('postgres',%s,'USAGE,CREATE') OR EXISTS(
            SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f')
              AND (has_table_privilege('postgres',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                   OR has_any_column_privilege('postgres',c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))""",(SCHEMA,SCHEMA))
        if cur.fetchone()!=(False,):
            raise AdmissionBlocked("creator_unqualified")
        # Both new roles must lack legacy app/private relation access, schema
        # creation and callable external SECURITY DEFINER functions. Never
        # revoke unrelated ACLs automatically to satisfy this precondition.
        for role in (OWNER,ROLE):
            cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_namespace n
                WHERE n.nspname<>%s AND n.nspname<>'information_schema' AND n.nspname NOT LIKE 'pg_%%'
                  AND has_schema_privilege(%s,n.oid,'CREATE')) OR EXISTS(
                SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname<>%s AND n.nspname<>'information_schema' AND n.nspname NOT LIKE 'pg_%%'
                  AND c.relkind IN ('r','p','v','m','f')
                  AND (has_table_privilege(%s,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                       OR has_any_column_privilege(%s,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))) OR EXISTS(
                SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                WHERE n.nspname<>%s AND n.nspname<>'information_schema' AND n.nspname NOT LIKE 'pg_%%'
                  AND p.prosecdef AND has_function_privilege(%s,p.oid,'EXECUTE'))""",
                (SCHEMA,role,SCHEMA,role,role,SCHEMA,role))
            if cur.fetchone()!=(False,):
                raise AdmissionBlocked("legacy_acl_unqualified")

    def _verify(self,cur,*,lock_account=True,inspection_modes=None):
        configured=os.getenv(CREATOR_MODE,"0")
        if configured not in ("0","","1"):
            raise AdmissionBlocked("creator_unqualified")
        creator_mode=configured=="1"
        company_mode=company_key_mode()
        if inspection_modes is not None:
            if lock_account or inspection_modes!=(True,True):
                raise AdmissionBlocked("readonly_unqualified")
            creator_mode,company_mode=inspection_modes
        if self.reused_roster is not None and (not company_mode or self.lane!="stoplists" or type(self.reused_roster) is not str):
            raise AdmissionBlocked("company_key_unqualified")
        if company_mode and (self.lane not in ("sales","roster","stoplists")
                or (self.lane=="stoplists")!=(self.cloud_plan is not None)
                or type(self.company_key) is not str or not re.fullmatch(r"[0-9a-f]{64}",self.company_key)):
            raise AdmissionBlocked("company_key_unqualified")
        cur.execute("""SELECT current_database(),current_user,session_user,
             NOT r.rolsuper AND NOT r.rolbypassrls AND NOT r.rolcreaterole AND NOT r.rolcreatedb
             AND NOT r.rolreplication AND r.rolcanlogin AND (NOT %s OR NOT r.rolinherit),
             has_schema_privilege(current_user,%s,'USAGE'),
             has_schema_privilege(current_user,%s,'CREATE')
             FROM pg_roles r WHERE r.rolname=current_user""",(creator_mode,SCHEMA,SCHEMA))
        if cur.fetchone()!=(self.database,ROLE,ROLE,True,True,False):
            raise AdmissionBlocked("role_unqualified")
        self._verify_membership(cur,ROLE,creator_mode)
        cur.execute("""SELECT NOT o.rolcanlogin AND NOT o.rolsuper AND NOT o.rolbypassrls
               AND NOT o.rolcreaterole AND NOT o.rolcreatedb AND NOT o.rolreplication
               AND (NOT %s OR NOT o.rolinherit),
               pg_get_userbyid(n.nspowner),
               NOT EXISTS(SELECT 1 FROM aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a
                          WHERE a.grantee=0 OR a.grantee IN (SELECT oid FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')))
             FROM pg_namespace n JOIN pg_roles o ON o.oid=n.nspowner WHERE n.nspname=%s""",(creator_mode,SCHEMA))
        if cur.fetchone()!=(True,OWNER,True):
            raise AdmissionBlocked("acl_unqualified")
        self._verify_membership(cur,OWNER,creator_mode)
        if creator_mode:
            self._verify_creator_scope(cur)
        cur.execute("""SELECT tablename,policyname,roles::text,cmd,permissive,qual,with_check
            FROM pg_policies WHERE schemaname=%s ORDER BY tablename,policyname""",(SCHEMA,))
        expected_policies=[(table,table+"_"+suffix,"{"+role+"}","ALL","PERMISSIVE","true","true")
            for table in ("account","attempt","method") for suffix,role in (("owner",OWNER),("runtime",ROLE))]
        if cur.fetchall()!=expected_policies:
            raise AdmissionBlocked("acl_unqualified")
        cur.execute("""SELECT t.relname,pg_get_userbyid(t.relowner),t.relrowsecurity,
               t.relforcerowsecurity,has_table_privilege(current_user,t.oid,'SELECT'),
               has_table_privilege(current_user,t.oid,'INSERT'),
               has_table_privilege(current_user,t.oid,'UPDATE'),
               has_table_privilege(current_user,t.oid,'DELETE'),
               has_table_privilege(current_user,t.oid,'TRUNCATE'),
               EXISTS(SELECT 1 FROM aclexplode(coalesce(t.relacl,acldefault('r',t.relowner))) a
                      WHERE a.grantee=0 OR a.grantee IN (SELECT oid FROM pg_roles
                                                        WHERE rolname IN ('anon','authenticated','service_role')))
             FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
             WHERE n.nspname=%s AND t.relkind='r' ORDER BY t.relname""",(SCHEMA,))
        expected=[("account",OWNER,True,True,True,False,False,False,False,False),
                  ("attempt",OWNER,True,True,True,True,False,False,False,False),
                  ("method",OWNER,True,True,True,False,False,False,False,False)]
        if cur.fetchall()!=expected:
            raise AdmissionBlocked("acl_unqualified")
        # No UPDATE privilege on grant identity, revision, limits or authority.
        update_columns={
            "account":{"owner","request","lease_until","observed_at","not_before","held"},
            "attempt":{"state","limited_recorded"},"method":{"not_before"},
        }
        cur.execute("""SELECT t.relname,c.attname FROM pg_class t
            JOIN pg_namespace n ON n.oid=t.relnamespace
            JOIN pg_attribute c ON c.attrelid=t.oid AND c.attnum>0 AND NOT c.attisdropped
            WHERE n.nspname=%s AND t.relkind='r' AND has_column_privilege(current_user,t.oid,c.attnum,'UPDATE')""",(SCHEMA,))
        actual={k:set() for k in update_columns}
        for table,column in cur.fetchall():
            if table not in actual:
                raise AdmissionBlocked("acl_unqualified")
            actual[table].add(column)
        if actual!=update_columns:
            raise AdmissionBlocked("acl_unqualified")
        # One owner-approved account; grant validation and actual claim use same
        # row lock in one short transaction. No credential material is stored.
        cur.execute("""SELECT account::text,revision::text,credential_fingerprint,
            owner_verified,shared_verified,account_seconds,bucket_seconds,lease_seconds,ledger_limit
            FROM wokker_iiko_admission.account"""+(" FOR UPDATE" if lock_account else ""))
        rows=cur.fetchall()
        if len(rows)!=1:
            raise AdmissionBlocked("account_unqualified")
        account,rev,fingerprint,owner,shared,gap,bucket,lease,cap=rows[0]
        if (account!=str(self.authority.account) or rev!=str(self.authority.revision)
            or (self.cloud_plan is None and (not company_mode or self.lane=="sales")
                and (type(fingerprint) is not str or not hmac.compare_digest(fingerprint,self.fingerprint)))
            or owner is not True or shared is not True
            or not all(type(x) is int for x in (gap,bucket,lease,cap))
            or not 1<=gap<=300 or not 1<=bucket<=3600 or not 30<=lease<=300
            or not 1000<=cap<=1000000):
            raise AdmissionBlocked("account_unqualified")
        self.limits=(gap,bucket,lease,cap)
        if creator_mode:
            cur.execute("""SELECT creator_admin_only FROM wokker_iiko_admission.account
                WHERE account=%s""",(account,))
            if cur.fetchone()!=(True,):
                raise AdmissionBlocked("creator_unqualified")
        # New shared-company mode must be an explicit owner-written grant.
        # Older strict installations without these columns remain strict.
        cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_attribute c JOIN pg_class t ON t.oid=c.attrelid
            JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname=%s AND t.relname='account'
            AND c.attname='company_key_verified' AND c.attnum>0 AND NOT c.attisdropped)""",(SCHEMA,))
        has_company=cur.fetchone()==(True,)
        if company_mode and not has_company:
            raise AdmissionBlocked("company_key_unqualified")
        if has_company:
            cur.execute("""SELECT company_key_verified,company_key_fingerprint,roster_credential_fingerprint
                FROM wokker_iiko_admission.account WHERE account=%s""",(account,))
            company=cur.fetchone()
            if company is None or company[0] is not company_mode:
                raise AdmissionBlocked("company_key_unqualified")
            if company_mode and (type(company[1]) is not str or not hmac.compare_digest(company[1],self.company_key)
                    or type(company[2]) is not str
                    or (self.lane=="roster" and not hmac.compare_digest(company[2],self.fingerprint))
                    or (self.reused_roster is not None and not hmac.compare_digest(company[2],self.reused_roster))):
                raise AdmissionBlocked("company_key_unqualified")
        if self.cloud_plan is not None:
            cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_attribute c JOIN pg_class t ON t.oid=c.attrelid
                JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname=%s AND t.relname='account'
                AND c.attname='cloud_reuses_roster_verified' AND c.attnum>0 AND NOT c.attisdropped)""",(SCHEMA,))
            has_reuse=cur.fetchone()==(True,)
            if self.reused_roster is not None and not has_reuse:
                raise AdmissionBlocked("cloud_scope_unqualified")
            if has_reuse:
                cur.execute("SELECT cloud_reuses_roster_verified FROM wokker_iiko_admission.account WHERE account=%s",(account,))
                if cur.fetchone()!=(self.reused_roster is not None,):
                    raise AdmissionBlocked("cloud_scope_unqualified")
            cur.execute("""SELECT cloud_credential_fingerprint,cloud_plan_fingerprint,
                cloud_owner_verified FROM wokker_iiko_admission.account WHERE account=%s""",
                        (account,))
            cloud=cur.fetchone()
            if (cloud is None or cloud[2] is not True
                or type(cloud[0]) is not str or type(cloud[1]) is not str
                or not hmac.compare_digest(cloud[0],self.fingerprint)
                or not hmac.compare_digest(cloud[1],self.cloud_plan)):
                raise AdmissionBlocked("cloud_scope_unqualified")


def _prepare(lane,path,payload,token):
    if lane not in ("sales","roster") or type(path) is not str or (lane,path) not in METHODS:
        raise AdmissionBlocked("unsupported")
    try:
        values=_credentials(lane)
        binding=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY","")
        fp=credential_fingerprint(values,binding)
        common=company_key_fingerprint(values["apiKey"],binding) if company_key_mode() else None
        a=Authority(_id("WOKKER_IIKO_SHARED_ADMISSION_SCOPE"),_id("WOKKER_IIKO_SHARED_ADMISSION_REVISION"),
                    False,True,True)
        scope=(a.account,a.revision,fp)
        auth=path=="/api/v2/access_token"
        if auth:
            if (token is not None or type(payload) is not dict or set(payload)!=set(values)
                or any(type(payload[k]) is not str or not hmac.compare_digest(payload[k].encode(),values[k].encode()) for k in values)):
                raise AdmissionBlocked("credential_scope_unqualified")
        else:
            _bind_token(token,scope)
        store=Store(os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DSN",""),
                    os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB",""),a,fp,lane=lane,company_key=common)
        return GateCore(store,fixture_only=False,enabled=enabled),a,scope,auth
    except AdmissionBlocked:
        raise
    except Exception:
        raise AdmissionBlocked("admission_unqualified") from None


def _claim_sync(gate,a,lane,path):
    request=uuid4()
    deadline=monotonic()+3
    for _ in range(7):
        status,p=gate.claim(a,lane,path,request,short_wait=True)
        if status=="granted" and p is not None:
            return p
        # Wait only for a short proven *pre-claim* cooldown. No retries on
        # busy/uncertain/long hold/DB errors or on any provider outcome.
        remaining=deadline-monotonic()
        if status!="cooldown" or remaining<=0:
            raise AdmissionBlocked(status)
        sleep(min(.5,remaining))
    raise AdmissionBlocked("cooldown")


async def _claim_async(gate,a,lane,path):
    request=uuid4()
    deadline=monotonic()+3
    for _ in range(7):
        # If cancelled while the DB thread is in-flight its permit may be
        # committed, but this coroutine never starts HTTP. The lease remains
        # fenced and expires into held/uncertain; never assume rollback.
        status,p=await asyncio.to_thread(gate.claim,a,lane,path,request,short_wait=True)
        if status=="granted" and p is not None:
            return p
        remaining=deadline-monotonic()
        if status!="cooldown" or remaining<=0:
            raise AdmissionBlocked(status)
        await asyncio.sleep(min(.5,remaining))
    raise AdmissionBlocked("cooldown")


def roster_token_known(token):
    """Only for preserving the existing in-process cache with the new grant."""
    try:
        values=_credentials("roster")
        fp=credential_fingerprint(values,os.getenv("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY",""))
        scope=(_id("WOKKER_IIKO_SHARED_ADMISSION_SCOPE"),_id("WOKKER_IIKO_SHARED_ADMISSION_REVISION"),fp)
        _bind_token(token,scope)
        return True
    except (AdmissionBlocked,ValueError):
        return False


def sales_boundary(path,payload,token,call,classify,extract_token):
    """One exact legacy call after committed lease; return only after fenced finish."""
    if not enabled():
        return call()
    gate,a,scope,auth=_prepare("sales",path,payload,token)
    p=_claim_sync(gate,a,"sales",path)
    try:
        result=call()
    except BaseException as error:
        # Cancel/unknown provider outcome retains ownership; don't leak errors
        # originating from the gate. Preserve the existing transport error only
        # if the outcome has been durably recorded.
        try:
            outcome,retry=classify(error)
            done=gate.finish(a,p,outcome,retry_after=retry)
            if done not in ("complete","limited","uncertain"):
                raise AdmissionBlocked("completion_unconfirmed")
        except Exception:
            raise AdmissionBlocked("completion_unconfirmed") from None
        raise
    done=gate.finish(a,p,"complete")
    if done!="complete":
        raise AdmissionBlocked("completion_unconfirmed")
    if auth:
        _bind_token(extract_token(result),scope,remember=True)
    return result


async def roster_boundary(path,payload,token,call,classify,extract_token):
    """Actual async read transport: DB work in threads, no loop blocking.

    Cancellation while awaiting the provider records unknown outcome if
    possible; a lost/cancelled completion never frees ownership.
    """
    if not enabled():
        return await call()
    gate,a,scope,auth=_prepare("roster",path,payload,token)
    p=await _claim_async(gate,a,"roster",path)
    try:
        result=await call()
    except BaseException as error:
        try:
            outcome,retry=classify(error)
            done=await asyncio.shield(asyncio.to_thread(gate.finish,a,p,outcome,retry_after=retry))
            if done not in ("complete","limited","uncertain"):
                raise AdmissionBlocked("completion_unconfirmed")
        except Exception:
            raise AdmissionBlocked("completion_unconfirmed") from None
        raise
    done=await asyncio.to_thread(gate.finish,a,p,"complete")
    if done!="complete":
        raise AdmissionBlocked("completion_unconfirmed")
    if auth:
        _bind_token(extract_token(result),scope,remember=True)
    return result
