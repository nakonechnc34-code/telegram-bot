"""Network-none, grouped real read with exact old Sales identity and fields. No direct provider socket.

Only the root host operator can assemble the independently reviewed and
native-approved manifest, mount current UID10011 credential file read-only,
commit the one-shot gate release and expose a four-stream TLS relay.
"""
import json
import logging
import os
from pathlib import Path
import socket
import stat
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

if __name__=="__main__" and len(sys.argv)==1:
    print("CORE_NETWORK_REVENUE_WORKER_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)

sys.path[:0]=["/opt/core","/network","/diagnostic","/bridge"]
from contract import need,private,decode,digest,hexvalue,utc,absolute,uid,public_ca,DB
import qualifier
from utils import iiko_shared_admission as admission,iiko_sales
from utils.modular_iiko_kernel import Scope,CLOCK
from scripts import check_iiko_sales_access as access
import revenue_warmup_fixture as f
import core_network_revenue_release as r
import core_network_grouped as group
import core_identity_map_diagnostics as diag
from time import monotonic
import private_tls_bridge as bridge

CRED="/reconciled/credentials.json"

@dataclass(frozen=True)
class Arm:
    path:Path;pin:str
    scope:Scope;card:iiko_sales.RestaurantCard;department:str|None;cards:tuple;identity_evidence_pin:str
    days:tuple;expires:datetime;fingerprint:str;company_fingerprint:str;binding_pin:str
    ca_path:str;ca_pin:str;socket_dir:Path;port:int;socket_identity:tuple;db_oid:int
    limits:tuple;state_dir:Path
    prior_rows:tuple;applied_snapshot:str;receipt_sha:str;release_snapshot:str
    index_pin:str;identity_index_pin:str;scope_pin:str;diagnostic_index_pin:str;diagnostic_evidence_pin:str
    def current(self):need(load(self.path,self.pin)==self)

def load(path,pin):
    m=decode(private(path,pin));t=datetime.now(timezone.utc)
    need(set(m)==set("version mode expires_at account revision card department cards identity_evidence_sha256 dates credential_fingerprint company_fingerprint binding_sha256 ca_path ca_sha256 socket_dir port device inode socket_uid database_oid limits state_dir prior_rows before_ledger_sha256 release_snapshot_sha256 reconciliation_index_sha256 identity_index_sha256 commit_receipt_sha256 scope_receipt_sha256 diagnostic_index_sha256 diagnostic_evidence_sha256 approval".split()))
    need(m["version"]==1 and m["mode"]=="network_grouped_revenue_after_diagnostic"
         and t<utc(m["expires_at"])<=t+timedelta(minutes=10) and m["limits"]==list(r.LIMITS))
    consent=m["approval"]
    need(set(consent)=={"checked_at","scope_sha256","diagnostic_index_sha256","phrase","max_calls","paths","no_retry","no_publication","residual_unknown_external_callers_accepted"}
         and t-timedelta(minutes=5)<=utc(consent["checked_at"])<=t
         and consent["scope_sha256"]==m["scope_receipt_sha256"]
         and consent["diagnostic_index_sha256"]==m["diagnostic_index_sha256"]
         and consent["phrase"]==r.PHRASE and consent["max_calls"]==4 and consent["paths"]==list(r.FOUR)
         and consent["no_retry"] is consent["no_publication"] is True
         and consent["residual_unknown_external_callers_accepted"] is True)
    account,revision=uid(m["account"]),uid(m["revision"]);cardm=m["card"]
    need(set(cardm)=={"key","name","code","digest"} and r.valid_key(cardm["key"]))
    card=iiko_sales.RestaurantCard(cardm["key"],cardm["name"],cardm["code"])
    scope=Scope(account,revision,card.restaurant_key,r.mapping_digest(cardm));need(scope.mapping==hexvalue(cardm["digest"]))
    department=None if m["department"] is None else str(uid(m["department"]))
    cards=m["cards"];need(type(cards)is list and 1<=len(cards)<=50)
    for c in cards:r.mapping_digest(c)
    need(len({c["key"] for c in cards})==len(cards)==len({(c["name"],c["code"]) for c in cards}) and cardm in cards)
    today=t.astimezone(CLOCK).date();days=(today-timedelta(days=1),today)
    need(m["dates"]==[x.isoformat() for x in days])
    r.check_rows(m["prior_rows"])
    rows=tuple((x["digest"],x["lane"],x["method"],x["state"],x["limited_recorded"]) for x in m["prior_rows"])
    sd=absolute(m["socket_dir"]);need(str(sd)=="/run/postgresql" and m["port"]==5432)
    st=(sd/".s.PGSQL.5432").lstat();sid=(m["device"],m["inode"],m["socket_uid"])
    need(stat.S_ISSOCK(st.st_mode) and sid==(st.st_dev,st.st_ino,st.st_uid) and st.st_uid==999 and type(m["database_oid"])is int and m["database_oid"]>0)
    need(str(absolute(m["state_dir"]))=="/qualification/stage" and m["ca_path"]=="/qualification/provider-ca.pem")
    public_ca(m["ca_path"],m["ca_sha256"])
    return Arm(absolute(str(path)),hexvalue(pin),scope,card,department,tuple(cards),hexvalue(m["identity_evidence_sha256"]),days,utc(m["expires_at"]),
       hexvalue(m["credential_fingerprint"]),hexvalue(m["company_fingerprint"]),hexvalue(m["binding_sha256"]),
       m["ca_path"],hexvalue(m["ca_sha256"]),sd,5432,sid,m["database_oid"],r.LIMITS,
       absolute(m["state_dir"]),rows,hexvalue(m["before_ledger_sha256"]),hexvalue(m["commit_receipt_sha256"]),
       hexvalue(m["release_snapshot_sha256"]),hexvalue(m["reconciliation_index_sha256"]),hexvalue(m["identity_index_sha256"]),hexvalue(m["scope_receipt_sha256"]),hexvalue(m["diagnostic_index_sha256"]),hexvalue(m["diagnostic_evidence_sha256"]))

class Store(f.Store):
    def checked_rows(self, cur, lock=False):
        rows = f.attempt_rows(cur, lock)
        need(len(self.arm.prior_rows)==12 and 12<=len(rows)<=16)
        before=set(self.arm.prior_rows);need(len(before)==12 and before.issubset(set(rows)))
        new=[x for x in rows if x not in before]
        need(all(x[1]=="sales" and x[2] in r.FOUR and x[3] in ("claimed","complete","limited","uncertain") and type(x[4]) is bool for x in new))
        by={x[2]:x for x in new};need(len(by)==len(new) and set(by)==set(r.FOUR[:len(new)]))
        need(all(by[p][3:]==("complete",False) for p in r.FOUR[:max(0,len(new)-1)]))
        return by

    def preflight(self):
        # The same-account proof includes held snapshot BEFORE explicit release.
        # Parent checks released SQL matches rollback rehearsal. Runner pins
        # exact AFTER-release digest, then inherits all row/cooldown checks.
        super().preflight()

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


class Boundary(qualifier.Boundary):
    expected_payload=None
    def validate(self,path,payload,token):
        need(self.calls<len(r.FOUR) and path==r.FOUR[self.calls])
        if path!=r.FOUR[3]:return super().validate(path,payload,token)
        self.arm.current()
        need(not self.failed and monotonic()-self.started<70 and self.expected_payload is not None
             and payload==self.expected_payload)
        admission._bind_token(token,self.token_scope)
    def open(self,request,*,timeout):
        need(self.calls<len(r.FOUR));return super().open(request,timeout=timeout)

def final_prefix(store):
    store.locked();conn=store._connect()
    try:
        conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
        with conn,conn.cursor() as cur:
            store.verify(cur,False);rows=store.checked_rows(cur)
            need(2<=len(rows)<=4 and all(v[3:]==("complete",False) for v in rows.values()))
            cur.execute("SELECT active AND owner IS NULL AND request IS NULL AND lease_until IS NULL AND NOT held FROM wokker_iiko_admission.account")
            need(cur.fetchall()==[(True,)])
            return f.ledger_snapshot(cur),len(rows)
    finally:conn.close()

def collect(a,store,values,connect):
    """Use one admitted AUTH/TREE/META/OLAP, no extra requests or retries."""
    boundary=Boundary(a,store,values);previous=socket.create_connection
    checked={}
    access._manual_fields_cache=None;socket.create_connection=connect
    try:
        with qualifier.local_admission(boundary):
            token=access.report_token(access.iiko_request(boundary,0,values,timeout=8))
            tree=access.iiko_request(boundary,4,{},token,timeout=12)
            counts,entries=diag.diagnose_tree(tree,a.cards)
            checked["tree_diagnostics"]=counts;checked["cards"]=entries
            checked["selected"]=next(c for c in entries if c["key"]==a.scope.restaurant)
            days,coverage=group.unknown(entries,a.days)
            kind="TREE_DIAGNOSTIC_ONLY"
            try:
                need(all(e["state"] in ("EXACT_PAIR_UID","EXACT_PAIR_NO_UID") for e in entries))
                if a.department is not None:need(checked["selected"]["department"]==a.department)
                cols=access.sales_report_columns(boundary,token,timeout=12)
                kind="METADATA_DIAGNOSTIC_ONLY"
                _,entries,meta,payload=group.network_scope(tree,list(a.cards),cols,a.days)
                checked["metadata_diagnostics"]=meta;boundary.expected_payload=payload
                report=access.iiko_request(boundary,3,payload,token,timeout=16)
                kind="REPORT_DIAGNOSTIC_ONLY"
                days,coverage=group.parse_network(report,entries,meta,a.days)
                if any(days.values()):kind="NETWORK_SCOPED_REVENUE_ONLY"
            except Exception:
                # Any limited/uncertain physical request blocks final_prefix.
                # Any completed but malformed OLAP remains entirely private
                # UNKNOWN; never retain a partially parsed result.
                days,coverage=group.unknown(entries,a.days)
            final,count=final_prefix(store)
            need(count==boundary.calls)
            if count==2:kind="TREE_DIAGNOSTIC_ONLY"
            elif count==3:kind="METADATA_DIAGNOSTIC_ONLY"
            elif not any(days.values()):kind="REPORT_DIAGNOSTIC_ONLY"
            if kind!="NETWORK_SCOPED_REVENUE_ONLY":days={};coverage={}
            return checked,days,coverage,kind,final,count
    finally:
        socket.create_connection=previous
        access._manual_fields_cache=None;admission._TOKENS.clear();boundary.values.clear()

def stage(a,checked,days,coverage,kind,final,count):
    a.current();need(2<=count<=4 and kind in ("TREE_DIAGNOSTIC_ONLY","METADATA_DIAGNOSTIC_ONLY","REPORT_DIAGNOSTIC_ONLY","NETWORK_SCOPED_REVENUE_ONLY"))
    need((kind=="NETWORK_SCOPED_REVENUE_ONLY")==any(days.values()))
    selected=checked["selected"]
    doc=dict(format=group.FORMAT,account=str(a.scope.account),revision=str(a.scope.revision),
        restaurant=a.scope.restaurant,mapping=a.scope.mapping,department=selected["department"],
        identity_index_sha256=a.identity_index_pin,identity_evidence_sha256=a.identity_evidence_pin,
        diagnostic_index_sha256=a.diagnostic_index_pin,diagnostic_evidence_sha256=a.diagnostic_evidence_pin,
        arm_sha256=a.pin,reconciliation_index_sha256=a.index_pin,commit_receipt_sha256=a.receipt_sha,
        scope_receipt_sha256=a.scope_pin,release_snapshot_sha256=a.release_snapshot,complete_ledger_sha256=hexvalue(final),
        observed_at=datetime.now(timezone.utc).isoformat(),kind=kind,provider_calls=count,
        tree_diagnostics=checked["tree_diagnostics"],cards=checked["cards"],selected=selected,
        metadata_diagnostics=checked.get("metadata_diagnostics"),report_access_qualified=any(days.values()),
        report_scope_qualified=any(days.values()),organization_mapping_qualified=False,metrics_qualified=False,publication_allowed=False,days=days,coverage=coverage)
    raw=r.enc(doc);need(0<len(raw)<8000000);version=digest(raw)
    d=os.open(a.state_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fd=os.open(".diagnostic.tmp",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=d)
        with os.fdopen(fd,"wb") as file:file.write(raw);file.flush();os.fsync(file.fileno())
        os.link(".diagnostic.tmp",version+".json",src_dir_fd=d,dst_dir_fd=d,follow_symlinks=False)
        os.unlink(".diagnostic.tmp",dir_fd=d);os.fsync(d)
    finally:os.close(d)
    return version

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
                print("CORE_NETWORK_REVENUE_RELEASED_GATE_MATCH_NO_PROVIDER",flush=True);return 0
            need(mode=="--armed")
            meta=Path(bridge.BRIDGE).lstat()
            need(stat.S_ISSOCK(meta.st_mode) and meta.st_uid==0 and meta.st_gid==10011 and stat.S_IMODE(meta.st_mode)==0o660)
            fd=os.open(a.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
            checked,days,coverage,kind,final,count=collect(a,store,values,bridge.via_unix(bridge.BRIDGE))
            version=stage(a,checked,days,coverage,kind,final,count)
        print("CORE_NETWORK_REVENUE_PRIVATE_STAGED "+version+" "+kind+" "+str(count),flush=True);return 0
    finally:values.clear()

if __name__=="__main__":
    try:need(len(sys.argv)==4);raise SystemExit(client(*sys.argv[1:]))
    except SystemExit:raise
    except BaseException:print("CORE_NETWORK_REVENUE_WORKER_HOLD_NO_RETRY",flush=True);raise SystemExit(78) from None
