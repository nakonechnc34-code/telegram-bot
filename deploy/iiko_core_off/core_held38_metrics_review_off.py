"""Read-only exact successful held38 lineage proof, no DB/provider."""
from pathlib import Path
import hashlib,importlib.util,os,stat,sys
MATERIAL_SHA="f5773a1e975310b741520ee67f2dff37528797a03a1c23d34baf6c057aaafbdc"
ROOT=Path("/mnt/wokker-db-secure")
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def load(path):
    p=Path(path);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and sha(p.read_bytes())==MATERIAL_SHA)
    spec=importlib.util.spec_from_file_location("closed_materializer",p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def qualify(m,r,root,held32_file,held32_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin):
    proof,data=m.qualify(r,root,held32_file,held32_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,m.now())
    p=root/m.EVIDENCE;state=p/"state";ints=list(state.glob("*.intent"));need(len(ints)==1)
    raw,_=m.read(state/(ints[0].stem+".result"),m.UID,(0o600,));result=r.decode(raw)
    need(result["outcome"]=="SUCCESS" and len(result["history"])==38 and proof["attempts_total"]==38
      and result["candidate_sha256"]==proof["candidate_sha256"] and proof["recorded_cycles"][0]["result_sha256"]==sha(raw))
    held,_=m.root_doc(r,p/"reheld-result.json",reheld_pin)
    policy,_=m.root_doc(r,p/"combined-refresh-policy.json",policy_pin,m.UID)
    prior,_=m.root_doc(r,Path(held32_file),held32_pin)
    need(held["held"] is True and held["reserved"] is False and held["attempts"]==m.stripped(result["history"])
      and all(policy[k]==prior[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256","database_oid","cards","anchor")))
    return dict(version=1,action="CORE_HELD38_EXACT_REVIEW_NO_PROVIDER_NO_DATABASE",held32_review_sha256=held32_pin,scope_sha256=scope_pin,
       root_intent_sha256=intent_pin,closed_sha256=closed_pin,reheld_sha256=reheld_pin,policy_sha256=policy_pin,source_review_sha256=sha(r.enc(proof)),
       account=policy["account"],revision=policy["revision"],credential_fingerprint=policy["credential_fingerprint"],company_fingerprint=policy["company_fingerprint"],binding_sha256=policy["binding_sha256"],database_oid=policy["database_oid"],
       network_index_sha256=prior["network_index_sha256"],reconciliation_index_sha256=prior["reconciliation_index_sha256"],cards=policy["cards"],anchor=policy["anchor"],
       prior_rows=result["history"],held_snapshot_sha256=held["snapshot"],previous_owner_reference=policy["owner_reference"],previous_approved_calls=6,previous_consumed_calls=6,
       provider_allowed=False,publication_allowed=False)
def main(material,release,held32_file,held32_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and ROOT.resolve()==ROOT and ROOT.is_mount() and len(Path("/proc/swaps").read_text().splitlines())==1)
    m=load(material);r=m.source(release);d=qualify(m,r,ROOT,held32_file,held32_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin)
    p=Path(output);need(p.parent==Path("/dev/shm"));print("CORE_HELD38_EXACT_REVIEW_READY_NO_DATABASE_NO_PROVIDER",m.put(p,r.enc(d)),flush=True)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_HELD38_REVIEW_OFF")
    else:
        try:need(len(sys.argv)==13 and sys.argv[1]=="--review");main(*sys.argv[2:])
        except BaseException:print("CORE_HELD38_REVIEW_HOLD_NO_PROVIDER",flush=True);raise SystemExit(78) from None
