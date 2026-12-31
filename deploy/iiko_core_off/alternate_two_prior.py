"""Two-prior alternative identity grant, same company account. OFF.
No independent entrypoint that can create a grant or start network.
"""
if __name__=="__main__":
    print("ALTERNATE_TWO_PRIOR_CONTRACT_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)

from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
from pathlib import Path
import json
import os

from contract import need,private,decode,digest,exact,ref,fresh,hexvalue,utc,absolute
import identity_only as identity
import identity_continuation_fixture as continuation
AUTH,TREE=identity.PATHS

@dataclass(frozen=True)
class TwoPrior:
    path:Path
    pin:str
    base:identity.IdentityArm
    expires:datetime
    prior_hashes:tuple
    snapshot_digest:str
    prior_account_times:tuple
    prior_bucket_times:tuple
    authority_result_sha:str
    alternative_receipt_sha:str
    alternative_receipt:tuple
    def __getattr__(self,name):return getattr(self.base,name)
    def current(self):need(load(self.path,self.pin)==self)

def load(path,pin,now=None):
    now=now or datetime.now(timezone.utc)
    x=decode(private(path,pin));exact(x,"version mode expires_at base prior authority alternative consent")
    need(x["version"]==1 and x["mode"]=="alternative_two_prior_two_new_reads")
    expires=utc(x["expires_at"]);br=x["base"];exact(br,"path sha256")
    base=identity.load(br["path"],br["sha256"],now)
    need(now<expires<=base.expires<=now+timedelta(minutes=10) and base.limits==identity.LIMITS)
    a=ref(x,"authority");r=ref(x,"alternative");p=ref(x,"prior");c=ref(x,"consent")
    need(a["classification"]=="SAME_ACCOUNT_AUTHORITY_AMENDED_OFF_NO_PROVIDER" and a["version"]==1
         and a["account"]==str(base.scope.account) and a["new_revision"]==str(base.scope.revision)
         and a["new_credential_fingerprint"]==base.fingerprint and a["company_fingerprint"]==base.company_fingerprint
         and a["binding_sha256"]==base.binding_pin and a["provider_calls"]==a["new_accounts"]==0
         and a["complete_auth_count"]==2 and a["tree_count"]==0)
    need(r["action"]=="owner_one_time_alternative_app_pair_prepared_off" and r["account"]==a["account"]
         and r["alternative_credential_fingerprint"]==base.fingerprint and r["company_fingerprint"]==base.company_fingerprint
         and r["binding_sha256"]==base.binding_pin and r["original_revision"]!=a["new_revision"]
         and r["same_company_key"] is True and r["owner_storage_consent"] is True
         and r["provider_calls"]==r["grants_created"]==r["grants_amended"]==0
         and a["alternate_receipt_sha256"]==x["alternative"]["sha256"] and a["post400_index_sha256"]==r["post400_index_sha256"])
    hashes=(hexvalue(a["prior_attempt_sha256"]),hexvalue(a["second_attempt_sha256"]))
    snapshot=hexvalue(a["after_snapshot_sha256"])
    need(hashes[0]!=hashes[1] and r["prior_attempt_sha256"]==hashes[0] and r["second_attempt_sha256"]==hashes[1]
         and r["current_snapshot_sha256"]==a["before_snapshot_sha256"] and snapshot!=a["before_snapshot_sha256"])
    common="checked_at expires_at account revision"
    exact(p,common+" authority_result_sha alternative_receipt_sha authority_index_sha prior_attempt_sha256 second_attempt_sha256 current_snapshot_sha256 immutable_two_prior same_company_account no_reset evidence_sha256")
    need(p["authority_result_sha"]==x["authority"]["sha256"] and p["alternative_receipt_sha"]==x["alternative"]["sha256"]
         and (p["prior_attempt_sha256"],p["second_attempt_sha256"])==hashes and p["current_snapshot_sha256"]==snapshot
         and all(p[k] is True for k in ("immutable_two_prior","same_company_account","no_reset")))
    hexvalue(p["authority_index_sha"]);hexvalue(p["evidence_sha256"])
    components=a["unchanged_components"];exact(components,"stable_account_sha256 methods_sha256 attempts_sha256 bucket_times account_times")
    for k in ("stable_account_sha256","methods_sha256","attempts_sha256"):hexvalue(components[k])
    ac=components["account_times"];exact(ac,"observed_at_utc not_before_utc");utc(ac["observed_at_utc"]);utc(ac["not_before_utc"])
    bt=components["bucket_times"];need([b["bucket"] for b in bt]==["auth","dictionary","metadata","olap"])
    for b in bt:
        exact(b,"bucket not_before_utc")
        if b["not_before_utc"]!="-infinity":utc(b["not_before_utc"])
    exact(c,common+" base_sha prior_sha authority_sha alternative_sha max_new_calls owner_approved_alternative_stored_pair one_shot same_company_account no_reset no_retry no_reports no_publication unknown_capacity_accepted trusted_tty no_screen_recording")
    need(c["max_new_calls"]==2 and all(c[k] is True for k in ("owner_approved_alternative_stored_pair","one_shot","same_company_account","no_reset","no_retry","no_reports","no_publication","unknown_capacity_accepted","trusted_tty","no_screen_recording"))
         and all(c[k+"_sha"]==x[k]["sha256"] for k in ("base","prior","authority","alternative")))
    for record in (p,c):
        need(record["account"]==str(base.scope.account) and record["revision"]==str(base.scope.revision));fresh(record,now,expires)
    alt=tuple(hexvalue(r[k]) for k in ("original_credential_fingerprint","original_app_id_sha256","alternative_app_id_sha256"))
    return TwoPrior(absolute(str(path)),hexvalue(pin),base,expires,hashes,snapshot,(ac["observed_at_utc"],ac["not_before_utc"]),
         tuple((b["bucket"],b["not_before_utc"]) for b in bt),hexvalue(x["authority"]["sha256"]),hexvalue(x["alternative"]["sha256"]),alt)

class TwoPriorStore(continuation.ContinuationStore):
    def verified_rows(self,cur,lock=False):
        rows=continuation.attempt_rows(cur,lock);need(2<=len(rows)<=4)
        hashes=set(self.arm.prior_hashes)
        prior={v[0]:v for v in rows if v[0] in hashes}
        need(set(prior)==hashes and all(v[1:]==("sales",AUTH,"complete",False) for v in prior.values()))
        new=[v for v in rows if v[0] not in hashes]
        need(all(v[1]=="sales" and v[2] in (AUTH,TREE) and v[3] in ("claimed","complete","limited","uncertain")
                 and type(v[4]) is bool for v in new))
        by={v[2]:v for v in new};need(len(by)==len(new))
        if TREE in by:need(AUTH in by and by[AUTH][3:]==("complete",False))
        return by

def stage(arm,department,final_digest):
    arm.current()
    raw=json.dumps(dict(format="ALTERNATIVE_IDENTITY_NOT_PUBLISHED",arm_sha256=arm.pin,base_arm_sha256=arm.base.pin,
         authority_result_sha256=arm.authority_result_sha,alternative_receipt_sha256=arm.alternative_receipt_sha,
         prior_attempt_sha256s=list(arm.prior_hashes),final_ledger_sha256=hexvalue(final_digest),
         account=str(arm.scope.account),revision=str(arm.scope.revision),mapping=arm.scope.mapping,
         department=department,observed_at=datetime.now(timezone.utc).isoformat()),sort_keys=True,separators=(",",":")).encode()
    fd=os.open(arm.state_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        f=os.open(".alternate.tmp",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=fd)
        with os.fdopen(f,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
        os.link(".alternate.tmp","identity-alternative.json",src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
        os.unlink(".alternate.tmp",dir_fd=fd);os.fsync(fd)
    finally:os.close(fd)
    return digest(raw)
