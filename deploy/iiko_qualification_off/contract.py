"""Independent, short-lived, operator-pinned source qualification only."""
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import stat
from uuid import UUID
from contextlib import contextmanager

import psycopg2
from scripts import check_iiko_sales_access as access
from utils import iiko_sales, iiko_shared_admission as admission
from utils.modular_iiko_collector import mapping_digest
from utils.modular_iiko_kernel import Scope, CLOCK
from utils.iiko_shared_admission_core import Authority

DB="wokker_iiko_qualification"
HEX=re.compile(r"[a-f0-9]{64}")
SHA=re.compile(r"[a-f0-9]{40}")
PATHS=tuple(access.CHECKS[i][0] for i in (0,4,2,3,3,3))
FIELDS={"appId","clientSecret","apiKey"}

def need(ok):
    if not ok:
        raise ValueError("qualification_hold")

def pairs(items):
    result={}
    for key,value in items:
        need(key not in result)
        result[key]=value
    return result

def decode(raw):
    return json.loads(raw,object_pairs_hook=pairs)

def exact(obj,keys):
    need(type(obj) is dict and set(obj)==set(keys.split()))

def digest(raw):
    return sha256(raw).hexdigest()

def hexvalue(value):
    need(type(value) is str and HEX.fullmatch(value) is not None)
    return value

def uid(value):
    result=UUID(value)
    need(str(result)==value and result.int!=0)
    return result

def utc(value):
    date=datetime.fromisoformat(value)
    need(type(date) is datetime and date.utcoffset()==timedelta(0))
    return date

def absolute(value):
    path=Path(value)
    need(type(value) is str and path.is_absolute() and path.resolve()==path)
    return path

def private(path,expected,limit=16384):
    path=absolute(str(path))
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as file:
        meta=os.fstat(file.fileno())
        need(stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid()
             and stat.S_IMODE(meta.st_mode) in (0o400,0o600) and meta.st_nlink==1 and 0<meta.st_size<=limit)
        data=file.read(limit+1)
    need(0<len(data)<=limit and hmac.compare_digest(digest(data),hexvalue(expected)))
    return data

def public_ca(path,expected):
    path=absolute(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as file:
        meta=os.fstat(file.fileno())
        need(stat.S_ISREG(meta.st_mode) and meta.st_uid in (0,os.getuid()) and not meta.st_mode&0o022
             and 0<meta.st_size<=2_000_000)
        data=file.read(2_000_001)
    need(len(data)<=2_000_000 and hmac.compare_digest(digest(data),hexvalue(expected)))
    return data.decode("ascii")

def ref(owner,field):
    value=owner[field]
    exact(value,"path sha256")
    return decode(private(value["path"],value["sha256"]))

def fresh(receipt,now,expires):
    observed=utc(receipt["checked_at"])
    own_expiry=utc(receipt["expires_at"])
    need(timedelta(0)<=now-observed<=timedelta(minutes=5)
         and now<expires<=own_expiry<=observed+timedelta(minutes=10))

@dataclass(frozen=True)
class Arm:
    path:Path
    pin:str
    scope:Scope
    card:iiko_sales.RestaurantCard
    department:str
    days:tuple
    expires:datetime
    fingerprint:str
    company_fingerprint:str
    binding_path:Path
    binding_pin:str
    ca_path:str
    ca_pin:str
    socket_dir:Path
    port:int
    socket_identity:tuple
    db_oid:int
    limits:tuple
    state_dir:Path

    def current(self):
        need(load(self.path,self.pin)==self)

def load(path,pin,now=None):
    now=now or datetime.now(timezone.utc)
    self=decode(private(path,pin))
    exact(self,"version mode account revision card department dates expires_at cutover authority provider gate consent binding state_dir")
    need(self["version"]==1 and self["mode"]=="single_point_two_dates_stage_only")
    account,revision=uid(self["account"]),uid(self["revision"])
    expires=utc(self["expires_at"])
    need(now<expires<=now+timedelta(minutes=10))
    card_data=self["card"]
    exact(card_data,"key name code digest")
    card=iiko_sales.RestaurantCard(card_data["key"],card_data["name"],card_data["code"])
    scope=Scope(account,revision,card.restaurant_key,mapping_digest(card))
    need(scope.mapping==hexvalue(card_data["digest"]))
    department=str(uid(self["department"]))
    today=now.astimezone(CLOCK).date()
    days=(today-timedelta(days=1),today)
    need(self["dates"]==[d.isoformat() for d in days])
    # Each record was independently reviewed and hash-pinned by the operator.
    # This code verifies bytes, scope and freshness; it cannot attest an
    # external host/provider from self-declared booleans. See operator runbook.
    common="checked_at expires_at account revision"
    cut=ref(self,"cutover")
    exact(cut,common+" legacy_deploy_sha replica_actual replica_desired integration_disconnected all_callers_fenced inflight_zero quiet_since max_inflight_seconds fence_until evidence_sha256")
    need(SHA.fullmatch(cut["legacy_deploy_sha"]) is not None and
        type(cut["replica_actual"]) is int and cut["replica_actual"]==0 and
        type(cut["replica_desired"]) is int and cut["replica_desired"]==0 and
        all(cut[k] is True for k in ("integration_disconnected","all_callers_fenced","inflight_zero"))
        and type(cut["max_inflight_seconds"]) is int and 300<=cut["max_inflight_seconds"]<=3600
        and utc(cut["quiet_since"])+timedelta(seconds=cut["max_inflight_seconds"])<=now
        and utc(cut["fence_until"])>=expires)
    hexvalue(cut["evidence_sha256"])
    auth=ref(self,"authority")
    exact(auth,common+" mapping department mapping_frozen active_not_office company_owner app_authorized credential_fingerprint company_fingerprint binding_sha256 evidence_sha256")
    need(auth["mapping"]==scope.mapping and auth["department"]==department and
        all(auth[k] is True for k in ("mapping_frozen","active_not_office","company_owner","app_authorized")))
    fp=hexvalue(auth["credential_fingerprint"])
    company_fp=hexvalue(auth["company_fingerprint"])
    hexvalue(auth["evidence_sha256"])
    binding=self["binding"]; exact(binding,"path sha256")
    need(binding["sha256"]==hexvalue(auth["binding_sha256"]))
    need(re.fullmatch(rb"[a-f0-9]{64}",private(binding["path"],binding["sha256"],128)) is not None)
    provider=ref(self,"provider")
    exact(provider,common+" origin official_source_verified exact_paths max_calls account_seconds bucket_seconds lease_seconds ledger_limit ca_path ca_sha256 evidence_sha256")
    need(provider["origin"]==access.ORIGIN=="https://api-ru.iiko.services" and
         provider["official_source_verified"] is True and provider["exact_paths"]==list(PATHS)
         and type(provider["max_calls"]) is int and provider["max_calls"]==6)
    limits=tuple(provider[k] for k in ("account_seconds","bucket_seconds","lease_seconds","ledger_limit"))
    need(all(type(v) is int for v in limits) and 1<=limits[0]<=300 and 1<=limits[1]<=3600
         and 30<=limits[2]<=300 and 1000<=limits[3]<=1000)
    hexvalue(provider["evidence_sha256"])
    public_ca(provider["ca_path"],provider["ca_sha256"])
    gate=ref(self,"gate")
    exact(gate,common+" dedicated_cluster peer_only no_tcp database socket_dir port device inode owner_uid database_oid evidence_sha256")
    need(all(gate[k] is True for k in ("dedicated_cluster","peer_only","no_tcp"))
         and gate["database"]==DB and type(gate["port"]) is int and 1024<=gate["port"]<=65535
         and all(type(gate[k]) is int and gate[k]>0 for k in ("device","inode","owner_uid","database_oid")))
    hexvalue(gate["evidence_sha256"])
    socket_dir=absolute(gate["socket_dir"])
    meta=(socket_dir/f".s.PGSQL.{gate['port']}").lstat()
    socket_identity=(gate["device"],gate["inode"],gate["owner_uid"])
    need(stat.S_ISSOCK(meta.st_mode) and (meta.st_dev,meta.st_ino,meta.st_uid)==socket_identity)
    consent=ref(self,"consent")
    exact(consent,common+" cutover_sha authority_sha provider_sha gate_sha one_shot approved trusted_tty no_screen_recording")
    need(all(consent[k] is True for k in ("one_shot","approved","trusted_tty","no_screen_recording")) and
         all(consent[k+"_sha"]==self[k]["sha256"] for k in ("cutover","authority","provider","gate")))
    for receipt in (cut,auth,provider,gate,consent):
        need(receipt["account"]==str(account) and receipt["revision"]==str(revision))
        fresh(receipt,now,expires)
    return Arm(absolute(str(path)),hexvalue(pin),scope,card,department,days,expires,fp,company_fp,
               absolute(binding["path"]),binding["sha256"],provider["ca_path"],provider["ca_sha256"],
               socket_dir,gate["port"],socket_identity,gate["database_oid"],limits,absolute(self["state_dir"]))

def credentials_match(arm,values):
    need(type(values) is dict and set(values)==FIELDS and all(type(v) is str and v.isascii()
         and 1<=len(v)<=4096 and all(33<=ord(c)<127 for c in v) for v in values.values()))
    binding=private(arm.binding_path,arm.binding_pin,128).decode("ascii")
    need(re.fullmatch(r"[a-f0-9]{64}",binding) is not None)
    need(hmac.compare_digest(admission.credential_fingerprint(values,binding),arm.fingerprint)
         and hmac.compare_digest(admission.company_key_fingerprint(values["apiKey"],binding),arm.company_fingerprint))

class UnixStore(admission.Store):
    """Reuse exact production gate ACL/grant verifier; local peer-only seam.
    No DDL, no data tables, no provider connection here.
    """
    def __init__(self,arm):
        self.arm=arm
        self.database=DB
        self.authority=Authority(arm.scope.account,arm.scope.revision,False,True,True)
        self.fingerprint=arm.fingerprint
        self.limits=None
        self.lane="sales"
        self.company_key=None
        self.cloud_plan=None
        self.reused_roster=None
        self.custom_pins=None
        self.batch_conn=None

    @contextmanager
    def batch(self):
        # Single registered account in this dedicated cluster; a session lock
        # spans the whole logical batch, not only individual durable permits.
        need(self.batch_conn is None)
        conn=self._connect()
        try:
            with conn,conn.cursor() as cur:
                self.verify(cur,False)
                cur.execute("SELECT pg_try_advisory_lock(6144,977)")
                need(cur.fetchone()==(True,))
            self.batch_conn=conn
            yield
        finally:
            self.batch_conn=None
            conn.close()

    def locked(self):
        need(self.batch_conn is not None and not self.batch_conn.closed)
        with self.batch_conn,self.batch_conn.cursor() as cur:
            cur.execute("""SELECT count(*)=1 FROM pg_locks WHERE locktype='advisory'
                AND pid=pg_backend_pid() AND classid=6144::oid AND objid=977::oid AND objsubid=2
                AND mode='ExclusiveLock' AND granted""")
            need(cur.fetchone()==(True,))

    def _connect(self):
        self.arm.current()
        return psycopg2.connect(host=str(self.arm.socket_dir),port=self.arm.port,dbname=DB,
            user=admission.ROLE,connect_timeout=3,application_name="wokker_iiko_single_qualification",
            passfile="/dev/null",gssencmode="disable")

    def verify(self,cur,lock):
        self.arm.current()
        cur.execute("SET LOCAL search_path=pg_catalog")
        cur.execute("SET LOCAL statement_timeout='1000ms'")
        cur.execute("SET LOCAL lock_timeout='500ms'")
        cur.execute("""SELECT current_database(),session_user,current_user,
           inet_server_addr() IS NULL, current_setting('listen_addresses'),
           current_setting('server_version_num')::int/10000,
           current_setting('port')::int,(SELECT oid::int8 FROM pg_database WHERE datname=current_database()),
           current_setting('unix_socket_directories')""")
        need(cur.fetchone()==(DB,admission.ROLE,admission.ROLE,True,"",17,self.arm.port,self.arm.db_oid,str(self.arm.socket_dir)))
        cur.execute("""SELECT NOT EXISTS(SELECT 1 FROM pg_namespace
            WHERE nspname NOT LIKE 'pg_%' AND nspname NOT IN ('information_schema','public','wokker_iiko_admission')),
            NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','S')),
            NOT EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'),
            NOT has_schema_privilege(current_user,'public','CREATE'),
            NOT has_database_privilege(current_user,current_database(),'CREATE,TEMP')""")
        need(cur.fetchone()==(True,True,True,True,True))
        self._verify(cur,lock_account=lock)
        need(self.limits==self.arm.limits)

    @contextmanager
    def transaction(self):
        need(admission.enabled())
        self.locked()
        conn=self._connect()
        try:
            with conn,conn.cursor() as cur:
                self.verify(cur,True)
                yield cur
                self.arm.current()
        finally:
            conn.close()

    def preflight(self):
        conn=self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn,conn.cursor() as cur:
                self.verify(cur,False)
                cur.execute("""SELECT active AND owner IS NULL AND NOT held AND not_before<=clock_timestamp(),
                    (SELECT count(*) FROM wokker_iiko_admission.attempt)=0
                    FROM wokker_iiko_admission.account""")
                need(cur.fetchall()==[(True,True)])
                cur.execute("""SELECT bucket,not_before<=clock_timestamp() FROM wokker_iiko_admission.method
                    WHERE account=%s ORDER BY bucket""",(str(self.arm.scope.account),))
                need(cur.fetchall()==[(v,True) for v in ("auth","dictionary","metadata","olap")])
        finally:
            conn.close()

    def active(self,path):
        self.locked()
        conn=self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn,conn.cursor() as cur:
                self.verify(cur,False)
                cur.execute("""SELECT count(*)=1 FROM wokker_iiko_admission.account a
                   JOIN wokker_iiko_admission.attempt r ON r.account=a.account AND r.owner=a.owner AND r.request=a.request
                   WHERE a.account=%s AND a.revision=%s AND a.active AND NOT a.held
                     AND a.lease_until>clock_timestamp() AND r.state='claimed'
                     AND r.lane='sales' AND r.method=%s""",
                   (str(self.arm.scope.account),str(self.arm.scope.revision),path))
                need(cur.fetchone()==(True,))
        finally:
            conn.close()

    def final(self):
        self.locked()
        conn=self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn,conn.cursor() as cur:
                self.verify(cur,False)
                cur.execute("SELECT active AND owner IS NULL AND NOT held FROM wokker_iiko_admission.account")
                need(cur.fetchall()==[(True,)])
                cur.execute("SELECT lane,method,state,limited_recorded FROM wokker_iiko_admission.attempt ORDER BY method")
                need(cur.fetchall()==[("sales",p,"complete",False) for p in sorted(PATHS)])
        finally:
            conn.close()
