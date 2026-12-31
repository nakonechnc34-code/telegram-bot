"""Test-only continuation of one complete AUTH on the SAME admission grant.
No live entrypoint, grant creation, reset, store mutation outside GateCore, or
external network: fixture transport is always pinned local loopback TLS.
"""
if __name__=="__main__":
    print("IDENTITY_CONTINUATION_FIXTURE_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import os
import socket
from uuid import UUID

from contract import need,private,decode,digest,exact,ref,fresh,hexvalue,utc,absolute,credentials_match
import identity_only as identity
import identity_phase_diagnostics as phase
import qualifier
from scripts import check_iiko_sales_access as access
from utils import iiko_shared_admission as admission

AUTH,TREE=identity.PATHS
FIX_ACCOUNT=UUID("cceeeee1-1111-4444-8888-111111111111")
FIX_REVISION=UUID("ddeeeee1-1111-4444-8888-222222222222")
FIX_FLAG="IDENTITY_CONTINUATION_SYNTHETIC"
PRIOR_CLASS="AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD"


@dataclass(frozen=True)
class ContinuationArm:
    path: Path
    pin: str
    base: identity.IdentityArm
    expires: datetime
    prior_digest: str
    snapshot_digest: str
    diagnostic_sha: str
    prior_account_times: tuple
    prior_bucket_times: tuple

    def __getattr__(self,name):
        return getattr(self.base,name)

    def current(self):
        need(load(self.path,self.pin)==self)


def diagnostic_match(report):
    exact(report,"classification account_count method_count attempt_count accounts attempts buckets")
    need(report["classification"]==PRIOR_CLASS and report["account_count"]==1 and report["method_count"]==4
         and report["attempt_count"]==1 and len(report["accounts"])==1 and len(report["attempts"])==1)
    a=report["accounts"][0]
    exact(a,"active held owner_reserved request_reserved lease_reserved lease_elapsed lease_until_utc observed_at_utc not_before_utc")
    need(a["active"] is True and a["lease_until_utc"] is None and all(a[k] is False for k in ("held","owner_reserved","request_reserved","lease_reserved","lease_elapsed")))
    utc(a["observed_at_utc"]);utc(a["not_before_utc"])
    need(report["attempts"]==[dict(method=AUTH,state="complete",limited_recorded=False,sales_lane=True,current_reservation=False)])
    need(sorted(b["bucket"] for b in report["buckets"])==["auth","dictionary","metadata","olap"])
    for b in report["buckets"]:
        exact(b,"bucket not_before_utc")
        if b["not_before_utc"]!="-infinity":utc(b["not_before_utc"])
    return (a["observed_at_utc"],a["not_before_utc"]),tuple(sorted((b["bucket"],b["not_before_utc"]) for b in report["buckets"]))


def load(path,pin,now=None):
    now=now or datetime.now(timezone.utc)
    x=decode(private(path,pin))
    exact(x,"version mode expires_at base prior diagnostic consent")
    need(x["version"]==1 and x["mode"]=="one_prior_auth_complete_two_new_reads")
    expires=utc(x["expires_at"])
    base_ref=x["base"];exact(base_ref,"path sha256")
    base=identity.load(base_ref["path"],base_ref["sha256"],now)
    need(now<expires<=base.expires<=now+timedelta(minutes=10) and base.limits==identity.LIMITS)
    diagnostic=ref(x,"diagnostic")
    account_times,bucket_times=diagnostic_match(diagnostic)
    prior=ref(x,"prior")
    common="checked_at expires_at account revision"
    exact(prior,common+" diagnostic_sha256 prior_attempt_sha256 initial_snapshot_sha256 credential_fingerprint company_fingerprint binding_sha256 prior_method prior_state prior_limited_recorded immutable_existing_grant no_reset evidence_sha256")
    need(prior["diagnostic_sha256"]==x["diagnostic"]["sha256"] and prior["prior_method"]==AUTH and prior["prior_state"]=="complete"
         and prior["prior_limited_recorded"] is False and prior["immutable_existing_grant"] is True and prior["no_reset"] is True
         and prior["credential_fingerprint"]==base.fingerprint and prior["company_fingerprint"]==base.company_fingerprint
         and prior["binding_sha256"]==base.binding_pin)
    pd,sd=hexvalue(prior["prior_attempt_sha256"]),hexvalue(prior["initial_snapshot_sha256"])
    hexvalue(prior["evidence_sha256"])
    consent=ref(x,"consent")
    exact(consent,common+" base_sha prior_sha diagnostic_sha max_new_calls approved_one_shot immutable_prior no_reset no_retry two_call_residual_risk_accepted trusted_tty no_screen_recording")
    need(consent["max_new_calls"]==2 and all(consent[k] is True for k in (
         "approved_one_shot","immutable_prior","no_reset","no_retry","two_call_residual_risk_accepted","trusted_tty","no_screen_recording"))
         and all(consent[k+"_sha"]==x[k]["sha256"] for k in ("base","prior","diagnostic")))
    for record in (prior,consent):
        need(record["account"]==str(base.scope.account) and record["revision"]==str(base.scope.revision))
        fresh(record,now,expires)
    return ContinuationArm(absolute(str(path)),hexvalue(pin),base,expires,pd,sd,hexvalue(x["diagnostic"]["sha256"]),account_times,bucket_times)


def stable_format(cur):
    # Deterministic canonical JSONB hashes are calculated entirely by PG.
    # Actual UUIDs, HMACs, owner/material never leave the SQL hash expression.
    cur.execute("SET LOCAL TIME ZONE 'UTC'")
    cur.execute("SET LOCAL DateStyle='ISO, YMD'")


def ledger_snapshot(cur):
    stable_format(cur)
    cur.execute("""SELECT encode(sha256(convert_to(jsonb_build_object(
        'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
        'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
        'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
        )::text,'UTF8')),'hex')""")
    value,=cur.fetchone()
    return hexvalue(value)


def attempt_rows(cur,lock=False):
    stable_format(cur)
    # Lock prior and all existing attempts on a mutable transaction. Original
    # GateCore also locks account and the whole session advisory fence. The
    # hash identifies the exact previous row without exposing its UUIDs.
    cur.execute("""SELECT encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex'),
        lane,method,state,limited_recorded
        FROM wokker_iiko_admission.attempt a ORDER BY request"""+(" FOR SHARE" if lock else ""))
    return cur.fetchall()


class ContinuationStore(identity.IdentityStore):
    def verified_rows(self,cur,lock=False):
        rows=attempt_rows(cur,lock)
        need(1<=len(rows)<=3)
        prior=[v for v in rows if v[0]==self.arm.prior_digest]
        need(prior==[(self.arm.prior_digest,"sales",AUTH,"complete",False)])
        new=[v for v in rows if v[0]!=self.arm.prior_digest]
        need(all(v[1]=="sales" and v[2] in (AUTH,TREE) and v[3] in ("claimed","complete","limited","uncertain")
                 and type(v[4]) is bool for v in new))
        by={v[2]:v for v in new}
        need(len(by)==len(new))
        if TREE in by:
            need(AUTH in by and by[AUTH][3:]==("complete",False))
        return by

    def verify(self,cur,lock):
        super().verify(cur,lock)
        self.verified_rows(cur,lock)

    def preflight(self):
        conn=self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn,conn.cursor() as cur:
                self.verify(cur,False)
                need(self.verified_rows(cur)=={} and ledger_snapshot(cur)==self.arm.snapshot_digest)
                cur.execute("SELECT observed_at::text,not_before::text FROM wokker_iiko_admission.account")
                need(cur.fetchall()==[self.arm.prior_account_times])
                cur.execute("SELECT bucket,not_before::text FROM wokker_iiko_admission.method ORDER BY bucket")
                need(tuple(cur.fetchall())==self.arm.prior_bucket_times)
                cur.execute("""SELECT active AND owner IS NULL AND NOT held AND not_before<=clock_timestamp()
                    FROM wokker_iiko_admission.account""")
                need(cur.fetchall()==[(True,)])
                cur.execute("""SELECT bucket,not_before<=clock_timestamp() FROM wokker_iiko_admission.method
                    WHERE account=%s ORDER BY bucket""",(str(self.arm.scope.account),))
                need(cur.fetchall()==[(v,True) for v in ("auth","dictionary","metadata","olap")])
        finally:
            conn.close()

    def final(self):
        self.locked()
        conn=self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn,conn.cursor() as cur:
                self.verify(cur,False)
                by=self.verified_rows(cur)
                need(set(by)=={AUTH,TREE} and all(v[3:]==("complete",False) for v in by.values()))
                cur.execute("SELECT active AND owner IS NULL AND NOT held FROM wokker_iiko_admission.account")
                need(cur.fetchall()==[(True,)])
                return ledger_snapshot(cur)
        finally:
            conn.close()


def stage(arm,department,final_digest):
    arm.current()
    raw=json.dumps({"format":"IDENTITY_CONTINUATION_NOT_PUBLISHED","arm_sha256":arm.pin,
         "base_arm_sha256":arm.base.pin,"prior_attempt_sha256":arm.prior_digest,"final_ledger_sha256":hexvalue(final_digest),
         "account":str(arm.scope.account),"revision":str(arm.scope.revision),"mapping":arm.scope.mapping,
         "department":department,"observed_at":datetime.now(timezone.utc).isoformat()},
         sort_keys=True,separators=(",",":")).encode()
    fd=os.open(arm.state_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        tmp=os.open(".continuation.tmp",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        with os.fdopen(tmp,"wb") as file:
            file.write(raw);file.flush();os.fsync(file.fileno())
        os.link(".continuation.tmp","identity-continuation.json",src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
        os.unlink(".continuation.tmp",dir_fd=fd);os.fsync(fd)
    finally:
        os.close(fd)
    return digest(raw)


@dataclass(frozen=True)
class FixtureProof:
    local_port:int
    synthetic_ca_sha:str


def qualify_fixture(arm,values,proof):
    # No production entrypoint or external route. Fixture constants cannot
    # accidentally bind the owner's grant; actual provider is local loopback.
    need(os.environ.get(FIX_FLAG)=="1" and type(proof) is FixtureProof
         and arm.scope.account==FIX_ACCOUNT and arm.scope.revision==FIX_REVISION
         and type(proof.local_port) is int and 1024<=proof.local_port<=65535
         and proof.synthetic_ca_sha==arm.ca_pin and {n for _,n in socket.if_nameindex()}=={"lo"})
    trace=phase.PhaseTrace()
    previous=socket.create_connection
    def connect(address,timeout=socket._GLOBAL_DEFAULT_TIMEOUT,source_address=None,*,all_errors=False):
        need(address==("api-ru.iiko.services",443) and source_address is None
             and type(timeout) in (int,float) and 0<timeout<=16)
        conn=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            conn.settimeout(timeout);conn.connect(("127.0.0.1",proof.local_port));return conn
        except BaseException:conn.close();raise
    socket.create_connection=connect
    try:
        with trace.observe():
            qualifier.check_env();qualifier.secure_local(arm);credentials_match(arm,values);arm.current()
            store=ContinuationStore(arm)
            with store.batch():
                store.preflight()
                need(not any(arm.state_dir.iterdir()))
                fd=os.open(arm.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
                os.close(fd)
                boundary=identity.IdentityBoundary(arm,store,values)
                try:
                    with qualifier.local_admission(boundary):
                        token=access.report_token(access.iiko_request(boundary,0,values,timeout=15))
                        tree=access.iiko_request(boundary,4,{},token,timeout=15)
                        need(not boundary.failed and boundary.calls==2)
                        department=identity.match(tree,arm.card)
                        del tree,token
                        final_digest=store.final()
                        result=stage(arm,department,final_digest)
                finally:
                    admission._TOKENS.clear();boundary.values.clear()
    except BaseException:
        try:arm.current()
        except BaseException:trace.add("PROOF_INVALID_AT_DIAGNOSTIC_CHECK")
        if "TREE_GATE_RETURNED" in trace.markers:trace.add("POST_TREE_IDENTITY_PROOF_HOLD")
        if not trace.markers:trace.add("PRECLAIM_LOCAL_HOLD")
        raise phase.PhaseHold(trace.markers) from None
    finally:
        socket.create_connection=previous
    trace.add("IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED")
    return result,tuple(trace.markers)
