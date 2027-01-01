"""Network-none CORE identity-only two-call worker. Native owner arm required."""
import json
import logging
import os
from pathlib import Path
import socket
import stat
import sys
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone

if __name__=="__main__" and len(sys.argv)==1:
    print("CORE_IDENTITY_MAP_WORKER_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)

sys.path[:0]=["/opt/core","/identity","/bridge"]
from contract import need,private,decode,digest,hexvalue,utc,absolute,uid,public_ca,DB
import qualifier
from utils import iiko_shared_admission as admission
from utils.modular_iiko_kernel import Scope
from scripts import check_iiko_sales_access as access
import revenue_warmup_fixture as f
import core_revenue_release as r
import core_identity_map_contract as i
import private_tls_bridge as bridge

CRED="/reconciled/credentials.json"

@dataclass(frozen=True)
class Arm:
    path:Path;pin:str
    scope:Scope;cards:tuple;active_count:int;eligible_count:int;directory_pin:str
    expires:datetime;fingerprint:str;company_fingerprint:str;binding_pin:str
    ca_path:str;ca_pin:str;socket_dir:Path;port:int;socket_identity:tuple;db_oid:int
    limits:tuple;state_dir:Path
    prior_rows:tuple;applied_snapshot:str;receipt_sha:str;release_snapshot:str
    index_pin:str;scope_pin:str
    def current(self):need(load(self.path,self.pin)==self)

def load(path,pin):
    m=decode(private(path,pin));t=datetime.now(timezone.utc)
    need(set(m)==set("version mode expires_at account revision cards active_count eligible_count directory_evidence_sha256 credential_fingerprint company_fingerprint binding_sha256 ca_path ca_sha256 socket_dir port device inode socket_uid database_oid limits state_dir prior_rows before_ledger_sha256 release_snapshot_sha256 reconciliation_index_sha256 commit_receipt_sha256 scope_receipt_sha256 approval".split()))
    need(m["version"]==1 and m["mode"]=="all_eligible_two_reads_identity_only"
         and t<utc(m["expires_at"])<=t+timedelta(minutes=10) and m["limits"]==list(r.LIMITS))
    consent=m["approval"]
    need(set(consent)=={"checked_at","scope_sha256","reconciliation_index_sha256","phrase","max_calls","paths","no_retry","no_publication","residual_unknown_external_callers_accepted"}
         and t-timedelta(minutes=5)<=utc(consent["checked_at"])<=t
         and consent["scope_sha256"]==m["scope_receipt_sha256"] and consent["reconciliation_index_sha256"]==m["reconciliation_index_sha256"]
         and consent["phrase"]==i.PHRASE and consent["max_calls"]==2 and consent["paths"]==list(i.PATHS)
         and consent["no_retry"] is consent["no_publication"] is consent["residual_unknown_external_callers_accepted"] is True)
    account,revision=uid(m["account"]),uid(m["revision"]);cards=m["cards"]
    need(type(m["active_count"])is int and type(m["eligible_count"])is int and type(cards)is list
         and 1<=m["eligible_count"]==len(cards)<=m["active_count"]<=50)
    for c in cards:r.mapping_digest(c)
    need(len({c["key"] for c in cards})==len(cards)==len({(c["name"],c["code"]) for c in cards}))
    # Scope is only account/revision for admission; first key/digest is a
    # compatibility holder, never used to narrow or infer a report.
    scope=Scope(account,revision,cards[0]["key"],cards[0]["digest"])
    r.check_rows(m["prior_rows"])
    rows=tuple((x["digest"],x["lane"],x["method"],x["state"],x["limited_recorded"]) for x in m["prior_rows"])
    sd=absolute(m["socket_dir"]);need(str(sd)=="/run/postgresql" and m["port"]==5432)
    st=(sd/".s.PGSQL.5432").lstat();sid=(m["device"],m["inode"],m["socket_uid"])
    need(stat.S_ISSOCK(st.st_mode) and sid==(st.st_dev,st.st_ino,st.st_uid) and st.st_uid==999 and type(m["database_oid"])is int and m["database_oid"]>0)
    need(str(absolute(m["state_dir"]))=="/qualification/stage" and m["ca_path"]=="/qualification/provider-ca.pem")
    public_ca(m["ca_path"],m["ca_sha256"])
    return Arm(absolute(str(path)),hexvalue(pin),scope,tuple(cards),m["active_count"],m["eligible_count"],hexvalue(m["directory_evidence_sha256"]),
       utc(m["expires_at"]),hexvalue(m["credential_fingerprint"]),hexvalue(m["company_fingerprint"]),hexvalue(m["binding_sha256"]),
       m["ca_path"],hexvalue(m["ca_sha256"]),sd,5432,sid,m["database_oid"],r.LIMITS,absolute(m["state_dir"]),
       rows,hexvalue(m["before_ledger_sha256"]),hexvalue(m["commit_receipt_sha256"]),hexvalue(m["release_snapshot_sha256"]),
       hexvalue(m["reconciliation_index_sha256"]),hexvalue(m["scope_receipt_sha256"]))

class Store(f.Store):
    def checked_rows(self,cur,lock=False):
        rows=super().checked_rows(cur,lock)
        need(len(rows)<=2 and set(rows)<=set(i.PATHS));return rows

    def final(self):
        self.locked();conn=self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn,conn.cursor() as cur:
                self.verify(cur,False);rows=self.checked_rows(cur)
                need(set(rows)==set(i.PATHS) and all(v[3:]==("complete",False) for v in rows.values()))
                cur.execute("SELECT active AND owner IS NULL AND request IS NULL AND lease_until IS NULL AND NOT held FROM wokker_iiko_admission.account")
                need(cur.fetchall()==[(True,)])
                return f.ledger_snapshot(cur)
        finally:conn.close()

class Boundary(qualifier.Boundary):
    def validate(self,path,payload,token):
        need(self.calls<len(i.PATHS) and path==i.PATHS[self.calls]);super().validate(path,payload,token)
    def open(self,request,*,timeout):
        need(self.calls<len(i.PATHS));return super().open(request,timeout=timeout)

def bundle(a,path=CRED,*,mount=True):
    p=absolute(str(path));need(not mount or str(p)==CRED)
    if mount:
        mounts=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()]
        matches=[x for x in mounts if x[4]==str(p)]
        need(len(matches)==1 and "ro" in matches[0][5].split(",") and os.statvfs(p).f_flag&os.ST_RDONLY)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as file:
        st=os.fstat(file.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==os.getuid() and stat.S_IMODE(st.st_mode)==0o400
             and st.st_nlink==1 and 0<st.st_size<=16384)
        payload=decode(file.read(16385))
    need(set(payload)=={"binding","credentials"})
    values=payload["credentials"];binding=payload["binding"]
    need(type(binding)is str and len(binding)==64 and all(c in "0123456789abcdef" for c in binding)
         and digest(binding.encode())==a.binding_pin)
    need(type(values)is dict and set(values)=={"appId","clientSecret","apiKey"} and all(
         type(v)is str and v.isascii() and 1<=len(v)<=4096 and all(33<=ord(c)<127 for c in v) for v in values.values()))
    import hmac
    need(hmac.compare_digest(admission.credential_fingerprint(values,binding),a.fingerprint)
         and hmac.compare_digest(admission.company_key_fingerprint(values["apiKey"],binding),a.company_fingerprint))
    payload.clear();return values


def stage(a,rows,final):
    a.current();need(len(rows)==a.eligible_count)
    matched=sum(x["state"]=="EXACT_DEPARTMENT" for x in rows)
    doc=dict(format=i.FORMAT,account=str(a.scope.account),revision=str(a.scope.revision),
        arm_sha256=a.pin,reconciliation_index_sha256=a.index_pin,commit_receipt_sha256=a.receipt_sha,
        scope_receipt_sha256=a.scope_pin,release_snapshot_sha256=a.release_snapshot,complete_ledger_sha256=hexvalue(final),
        directory_evidence_sha256=a.directory_pin,observed_at=datetime.now(timezone.utc).isoformat(),
        publication_allowed=False,organization_mapping_qualified=False,report_access_qualified=False,
        active_count=a.active_count,eligible_count=a.eligible_count,matched_count=matched,cards=rows)
    raw=r.enc(doc);need(0<len(raw)<150000);version=digest(raw)
    d=os.open(a.state_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fd=os.open(".identity.tmp",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=d)
        with os.fdopen(fd,"wb") as file:file.write(raw);file.flush();os.fsync(file.fileno())
        os.link(".identity.tmp",version+".json",src_dir_fd=d,dst_dir_fd=d,follow_symlinks=False)
        os.unlink(".identity.tmp",dir_fd=d);os.fsync(d)
    finally:os.close(d)
    return version,matched

def client(mode,path,pin):
    need(os.getuid()==10011 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and {n for _,n in socket.if_nameindex()}=={"lo"}
         and not Path("/var/run/docker.sock").exists() and not Path("/var/lib/postgresql/data").exists()
         and not os.access("/run/postgresql",os.W_OK))
    qualifier.check_env();a=load(path,pin);qualifier.secure_local(a)
    values=bundle(a);logging.disable(logging.CRITICAL)
    try:
        class GateView:
            def __getattr__(self,key):
                if key=="applied_snapshot":return a.release_snapshot
                return getattr(a,key)
        store=Store(GateView())
        with store.batch():
            store.preflight();need(not any(a.state_dir.iterdir()))
            if mode=="--preflight":
                print("CORE_IDENTITY_RELEASED_GATE_MATCH_NO_PROVIDER",flush=True);return 0
            need(mode=="--armed")
            meta=Path(bridge.BRIDGE).lstat()
            need(stat.S_ISSOCK(meta.st_mode) and meta.st_uid==0 and meta.st_gid==10011 and stat.S_IMODE(meta.st_mode)==0o660)
            fd=os.open(a.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
            boundary=Boundary(a,store,values);previous=socket.create_connection
            socket.create_connection=bridge.via_unix(bridge.BRIDGE)
            try:
                with qualifier.local_admission(boundary):
                    token=access.report_token(access.iiko_request(boundary,0,values,timeout=15))
                    tree=access.iiko_request(boundary,4,{},token,timeout=15)
                    del token
                    need(not boundary.failed and boundary.calls==2)
                    rows=i.department_map(tree,a.cards);del tree
                    version,matched=stage(a,rows,store.final())
            finally:socket.create_connection=previous;admission._TOKENS.clear();boundary.values.clear()
        print("CORE_IDENTITY_PRIVATE_TWO_READS_STAGED "+version+" "+str(matched)+" "+str(a.eligible_count)+" "+str(a.active_count),flush=True);return 0
    finally:values.clear()

if __name__=="__main__":
    try:need(len(sys.argv)==4);raise SystemExit(client(*sys.argv[1:]))
    except SystemExit:raise
    except BaseException:print("CORE_IDENTITY_WORKER_HOLD_NO_RETRY",flush=True);raise SystemExit(78) from None
