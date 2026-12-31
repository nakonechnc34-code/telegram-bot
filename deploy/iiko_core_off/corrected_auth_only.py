"""OFF corrected candidate: exactly one AUTH, no TREE, never retain token."""
if __name__=="__main__":
    # Runtime dispatch is below; imports remain closed fixture-only unless armed.
    pass
from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
from pathlib import Path
import json
import logging
import os
import re
import socket
import stat
import sys
import urllib.error
from time import monotonic

# In the isolated existing collector image (not in public app).
if __name__=="__main__":
    if len(sys.argv)==1:print("CORRECTED_AUTH_ONLY_WORKER_OFF_NO_PROVIDER_NO_DATABASE");raise SystemExit(0)
    sys.path[:0]=["/opt/core","/bridge","/continuation","/alternate"]
from contract import need,private,decode,digest,exact,ref,fresh,hexvalue,utc,absolute,uid,public_ca,credentials_match,DB
import qualifier
import identity_only as identity
import identity_continuation_fixture as continuation
import identity_phase_diagnostics as phase
from utils import iiko_shared_admission as admission,iiko_sales
from utils.modular_iiko_kernel import Scope
from utils.modular_iiko_collector import mapping_digest
from scripts import check_iiko_sales_access as access
import private_tls_bridge as bridge

AUTH=identity.AUTH
LIMITS=(2,600,60,1000)
CANDIDATE="/corrected/credentials.json"

@dataclass(frozen=True)
class Arm:
    path:Path
    pin:str
    scope:Scope
    card:iiko_sales.RestaurantCard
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
    prior_hashes:tuple
    uncertain_hash:str
    snapshot_digest:str
    prior_account_times:tuple
    prior_bucket_times:tuple
    candidate_sha:str
    correction_sha:str
    app_id_sha:str
    def current(self):need(load(self.path,self.pin)==self)

def load(path,pin,now=None):
    now=now or datetime.now(timezone.utc);m=decode(private(path,pin))
    exact(m,"version mode account revision card expires_at cutover authority provider gate consent binding state_dir correction candidate")
    need(m["version"]==1 and m["mode"]=="owner_attested_corrected_single_auth_only")
    account,revision=uid(m["account"]),uid(m["revision"]);expires=utc(m["expires_at"]);need(now<expires<=now+timedelta(minutes=10))
    c=m["card"];exact(c,"key name code digest")
    need(all(type(c[k]) is str and 0<len(c[k])<=200 and c[k]==c[k].strip() for k in ("key","name","code")))
    card=iiko_sales.RestaurantCard(c["key"],c["name"],c["code"]);scope=Scope(account,revision,card.restaurant_key,mapping_digest(card));need(scope.mapping==hexvalue(c["digest"]))
    common="checked_at expires_at account revision"
    cut=ref(m,"cutover");exact(cut,common+" legacy_deploy_sha replica_actual replica_desired integration_disconnected all_known_callers_fenced known_inflight_zero owner_no_known_external_callers unknown_external_callers_not_ruled_out quiet_since max_inflight_seconds fence_until evidence_sha256")
    need(re.fullmatch("[a-f0-9]{40}",cut["legacy_deploy_sha"]) and type(cut["replica_actual"]) is int and cut["replica_actual"]==0 and type(cut["replica_desired"]) is int and cut["replica_desired"]==0
         and all(cut[k] is True for k in ("integration_disconnected","all_known_callers_fenced","known_inflight_zero","owner_no_known_external_callers","unknown_external_callers_not_ruled_out"))
         and cut["max_inflight_seconds"]==3600 and utc(cut["quiet_since"])+timedelta(hours=1)<=now and utc(cut["fence_until"])>=expires)
    hexvalue(cut["evidence_sha256"])
    auth=ref(m,"authority");exact(auth,common+" mapping mapping_frozen active_not_office company_owner app_authorized credential_fingerprint company_fingerprint binding_sha256 evidence_sha256 corrected_authority_sha candidate_sha owner_attested_current_license_unblocked independent_provider_license_unblock_verified")
    need(auth["mapping"]==scope.mapping and all(auth[k] is True for k in ("mapping_frozen","active_not_office","company_owner","app_authorized","owner_attested_current_license_unblocked"))
         and auth["independent_provider_license_unblock_verified"] is False)
    fp,company=hexvalue(auth["credential_fingerprint"]),hexvalue(auth["company_fingerprint"]);hexvalue(auth["evidence_sha256"])
    binding=m["binding"];exact(binding,"path sha256")
    need(binding["sha256"]==hexvalue(auth["binding_sha256"]) and re.fullmatch(rb"[a-f0-9]{64}",private(binding["path"],binding["sha256"],128)))
    a=ref(m,"correction");r=ref(m,"candidate")
    need(auth["corrected_authority_sha"]==m["correction"]["sha256"] and auth["candidate_sha"]==m["candidate"]["sha256"]
         and a["classification"]=="OWNER_ATTESTED_SAME_ACCOUNT_CORRECTED_OFF_NO_PROVIDER" and a["account"]==str(account) and a["new_revision"]==str(revision)
         and a["new_credential_fingerprint"]==fp and a["new_company_fingerprint"]==company
         and a["provider_license_unblock_independently_verified"] is False and a["owner_attested_current_license_unblocked"] is True
         and a["provider_calls"]==a["new_accounts"]==0 and a["candidate_receipt_sha256"]==m["candidate"]["sha256"]
         and r["action"]=="owner_sealed_corrected_credential_candidate_off" and r["active"] is False and r["account"]==a["account"]
         and r["revision"]==a["old_revision"] and r["new_credential_fingerprint"]==fp and r["new_company_fingerprint"]==company
         and r["binding_sha256"]==binding["sha256"] and r["provider_calls"]==r["db_writes"]==r["grants_amended"]==r["new_accounts"]==0)
    hashes=tuple(hexvalue(x) for x in a["prior_attempt_sha256s"]);third=hexvalue(a["uncertain_third_attempt_sha256"])
    need(len(hashes)==3 and tuple(sorted(set(hashes)))==hashes and third in hashes and list(hashes)==r["prior_attempt_sha256s"] and third==r["uncertain_third_attempt_sha256"])
    after=a["after"];need(after["same"] is True and after["held"] is False and after["reserved"] is False and after["lease_until_utc"] is None
         and after["snapshot"]==a["after_snapshot_sha256"] and a["before_snapshot_sha256"]==r["ledger_snapshot_sha256"]
         and after["snapshot"]!=a["before_snapshot_sha256"] and len(after["attempts"])==3
         and sorted(x["digest"] for x in after["attempts"])==list(hashes)
         and all(x["scope_ok"] is True and x["method"]==AUTH and x["limited_recorded"] is False and x["state"]==("uncertain" if x["digest"]==third else "complete") for x in after["attempts"]))
    ac=(after["observed_at_utc"],after["account_not_before_utc"]);[utc(x) for x in ac]
    bt=tuple((b["bucket"],b["not_before_utc"]) for b in after["bucket_times"]);need(tuple(x[0] for x in bt)==("auth","dictionary","metadata","olap"))
    for _,x in bt:
        if x!="-infinity":utc(x)
    provider=ref(m,"provider");exact(provider,common+" origin official_source_verified exact_paths max_calls quota_policy_verified remaining_capacity_unknown account_seconds bucket_seconds lease_seconds ledger_limit ca_path ca_sha256 evidence_sha256 no_retry")
    need(provider["origin"]==access.ORIGIN=="https://api-ru.iiko.services" and provider["exact_paths"]==[AUTH] and provider["max_calls"]==1
         and all(provider[k] is True for k in ("official_source_verified","quota_policy_verified","remaining_capacity_unknown","no_retry")))
    limits=tuple(provider[k] for k in ("account_seconds","bucket_seconds","lease_seconds","ledger_limit"));need(limits==LIMITS and all(type(v) is int for v in limits))
    hexvalue(provider["evidence_sha256"]);public_ca(provider["ca_path"],provider["ca_sha256"])
    gate=ref(m,"gate");exact(gate,common+" dedicated_cluster peer_only no_tcp database socket_dir port device inode owner_uid database_oid evidence_sha256")
    need(all(gate[k] is True for k in ("dedicated_cluster","peer_only","no_tcp")) and gate["database"]==DB and type(gate["port"]) is int and 1024<=gate["port"]<=65535
         and all(type(gate[k]) is int and gate[k]>0 for k in ("device","inode","owner_uid","database_oid")))
    hexvalue(gate["evidence_sha256"]);sd=absolute(gate["socket_dir"]);st=(sd/f".s.PGSQL.{gate['port']}").lstat();sid=(gate["device"],gate["inode"],gate["owner_uid"])
    need(stat.S_ISSOCK(st.st_mode) and sid==(st.st_dev,st.st_ino,st.st_uid))
    consent=ref(m,"consent");exact(consent,common+" cutover_sha authority_sha provider_sha gate_sha correction_sha candidate_sha one_shot approved trusted_tty no_screen_recording single_auth_residual_risk_accepted owner_attests_license_unblocked independent_provider_license_unblock_verified max_new_calls no_tree no_token_retention no_retry no_automation")
    need(consent["max_new_calls"]==1 and consent["independent_provider_license_unblock_verified"] is False
         and all(consent[k] is True for k in ("one_shot","approved","trusted_tty","no_screen_recording","single_auth_residual_risk_accepted","owner_attests_license_unblocked","no_tree","no_token_retention","no_retry","no_automation"))
         and all(consent[k+"_sha"]==m[k]["sha256"] for k in ("cutover","authority","provider","gate","correction","candidate")))
    for record in (cut,auth,provider,gate,consent):
        need(record["account"]==str(account) and record["revision"]==str(revision));fresh(record,now,expires)
    return Arm(absolute(str(path)),hexvalue(pin),scope,card,expires,fp,company,absolute(binding["path"]),binding["sha256"],provider["ca_path"],provider["ca_sha256"],
        sd,gate["port"],sid,gate["database_oid"],limits,absolute(m["state_dir"]),hashes,third,hexvalue(after["snapshot"]),ac,bt,
        m["candidate"]["sha256"],m["correction"]["sha256"],hexvalue(r["app_id_sha256"]))

class Store(continuation.ContinuationStore):
    def verified_rows(self,cur,lock=False):
        rows=continuation.attempt_rows(cur,lock);need(3<=len(rows)<=4)
        hashes=set(self.arm.prior_hashes)
        prior={r[0]:r for r in rows if r[0] in hashes}
        need(set(prior)==hashes and all(v[1:]==("sales",AUTH,"uncertain" if k==self.arm.uncertain_hash else "complete",False) for k,v in prior.items()))
        new=[r for r in rows if r[0] not in hashes]
        need(len(new)<=1 and all(v[1]=="sales" and v[2]==AUTH and v[3] in ("claimed","complete","limited","uncertain") and type(v[4]) is bool for v in new))
        return {r[2]:r for r in new}
    def final(self):
        self.locked();conn=self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn,conn.cursor() as cur:
                self.verify(cur,False);by=self.verified_rows(cur)
                need(set(by)=={AUTH} and by[AUTH][3:]==("complete",False))
                cur.execute("SELECT active AND owner IS NULL AND NOT held FROM wokker_iiko_admission.account")
                need(cur.fetchall()==[(True,)])
                return continuation.ledger_snapshot(cur)
        finally:conn.close()

def bundle(arm,path=CANDIDATE,mount=True):
    p=absolute(str(path));need(not mount or str(p)==CANDIDATE)
    if mount:
        mounts=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()]
        matches=[r for r in mounts if r[4]==str(p)];need(len(matches)==1 and "ro" in matches[0][5].split(",") and os.statvfs(p).f_flag&os.ST_RDONLY)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==os.getuid() and stat.S_IMODE(s.st_mode)==0o400 and s.st_nlink==1 and 0<s.st_size<=16384)
        b=f.read(16385)
    need(len(b)<=16384);v=decode(b);del b
    credentials_match(arm,v);need(digest(v["appId"].encode())==arm.app_id_sha and len(v["apiKey"])==32);return v

class Boundary(qualifier.Boundary):
    def validate(self,path,payload,token):
        self.arm.current()
        need(not self.failed and self.calls==0 and path==AUTH and token is None and type(payload) is dict and payload==self.values and monotonic()-self.started<70)
    def open(self,request,*,timeout):
        need(self.calls==0 and request.full_url==access.ORIGIN+AUTH)
        try:return super().open(request,timeout=timeout)
        except urllib.error.HTTPError as error:
            # Reuse the exact pinned bounded allowlist-only metadata sanitizer.
            from alternate_request_client import capture,store_error
            try:store_error(self.arm.state_dir,capture(error,"AUTH"))
            except BaseException:pass
            raise

def stage(arm,snapshot):
    arm.current()
    raw=json.dumps(dict(format="AUTH_ONLY_TOKEN_ACCEPTED_NOT_RETAINED",arm_sha256=arm.pin,prior_attempt_sha256s=list(arm.prior_hashes),
        final_ledger_sha256=hexvalue(snapshot),token_retained=False,tree_calls=0),sort_keys=True,separators=(",",":")).encode()
    fd=os.open(arm.state_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        f=os.open("auth-only.json",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=fd)
        with os.fdopen(f,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
        os.fsync(fd)
    finally:os.close(fd)
    return digest(raw)
def run(arm,values,connect):
    trace=phase.PhaseTrace();previous=socket.create_connection;socket.create_connection=connect
    try:
        with trace.observe():
            qualifier.check_env();qualifier.secure_local(arm);credentials_match(arm,values);arm.current()
            store=Store(arm)
            with store.batch():
                store.preflight();need(not any(arm.state_dir.iterdir()))
                fd=os.open(arm.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
                boundary=Boundary(arm,store,values)
                try:
                    with qualifier.local_admission(boundary):
                        token=access.report_token(access.iiko_request(boundary,0,values,timeout=15))
                        del token
                        need(not boundary.failed and boundary.calls==1);result=stage(arm,store.final())
                finally:admission._TOKENS.clear();boundary.values.clear()
    except BaseException:
        if not trace.markers:trace.add("PRECLAIM_LOCAL_HOLD")
        raise phase.PhaseHold(trace.markers) from None
    finally:socket.create_connection=previous
    trace.add("AUTH_ONLY_TOKEN_ACCEPTED_NOT_RETAINED");return result,tuple(trace.markers)
def client(mode,path,pin):
    need(os.getuid()==10011 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and {n for _,n in socket.if_nameindex()}=={"lo"}
         and not Path("/var/run/docker.sock").exists() and not Path("/var/lib/postgresql/data").exists()
         and not os.access("/run/postgresql",os.W_OK))
    qualifier.check_env();arm=load(path,pin);qualifier.secure_local(arm);values=bundle(arm)
    logging.disable(logging.CRITICAL)
    try:
        if mode=="--preflight":
            need(not any(arm.state_dir.iterdir()));Store(arm).preflight();print("CORRECTED_AUTH_LOCAL_GATE_CANDIDATE_MATCH_NO_PROVIDER",flush=True);return 0
        need(mode=="--armed");m=Path(bridge.BRIDGE).lstat();need(stat.S_ISSOCK(m.st_mode) and m.st_uid==0 and m.st_gid==10011 and stat.S_IMODE(m.st_mode)==0o660)
        result,markers=run(arm,values,bridge.via_unix(bridge.BRIDGE))
        print("CORRECTED_AUTH_PHASE "+" ".join(markers),flush=True);print("CORRECTED_AUTH_SUCCESS_NO_TOKEN_NO_TREE "+result,flush=True);return 0
    except phase.PhaseHold as e:print("CORRECTED_AUTH_PHASE "+" ".join(e.markers),flush=True);return 78
    finally:values.clear()
if __name__=="__main__":
    try:need(len(sys.argv)==4);sys.exit(client(*sys.argv[1:]))
    except SystemExit:raise
    except BaseException:print("CORRECTED_AUTH_LOCAL_HOLD_NO_RETRY",flush=True);sys.exit(78)
