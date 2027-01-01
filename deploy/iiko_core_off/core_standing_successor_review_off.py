"""Read-only generic successor proof from exact closed held38 standing run."""
from pathlib import Path
import hashlib,importlib.util,os,stat,sys
MATERIAL_SHA="f7568dea537eccb6d6eed4fc79c98a6ff43425da9fcb5a844752577bf6b510bf"
ROOT=Path("/mnt/wokker-db-secure")
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def load(path):
    p=Path(path);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and sha(p.read_bytes())==MATERIAL_SHA)
    spec=importlib.util.spec_from_file_location("closed_standing_materializer",p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def qualify(m,r,root,held38_file,held38_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin):
    index,artifacts=m.qualify(r,root,held38_file,held38_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,m.now())
    p=root/m.EVIDENCE;state=p/"state";entries=[]
    for f in state.glob("*.intent"):
        raw,tm=m.read(f,m.UID,(0o600,));obj=r.decode(raw)
        rr,rt=m.read(state/(f.stem+".result"),m.UID,(0o600,));res=r.decode(rr);entries.append((obj["intent"]["batch"],rt,res,sha(rr)))
    entries.sort(key=lambda x:x[0]);need(1<=len(entries)<=5 and [x[0] for x in entries]==list(range(len(entries))))
    # Initial standing renewal only after clean all-success closure; old
    # historical uncertain attempts stay preserved, no new uncertain retry.
    need(all(x[2]["outcome"]=="SUCCESS" for x in entries))
    rows=entries[-1][2]["history"];n=38+6*len(entries);need(len(rows)==n==index["final_run_attempts_total"] and m.exact_rows(r,rows,n)==rows)
    held,_=m.root_doc(r,p/"reheld-result.json",reheld_pin)
    policy,_=m.root_doc(r,p/"combined-standing-policy.json",policy_pin,m.UID)
    prev,_=m.root_doc(r,Path(held38_file),held38_pin)
    need(held["held"] is True and held["reserved"] is False and held["attempts"]==m.stripped(rows)
      and all(policy[k]==prev[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256","database_oid","cards","anchor")))
    # Conservative prior hour accounting. No per-attempt timestamp on old
    # rows: place each exact six-read generation at its observed receipt,
    # and old prefix at known previous policy start rather than invent times.
    prior_recent=[dict(count=38,completed_at=policy["checked_at"])]
    prior_recent +=[dict(count=6,completed_at=rt.isoformat()) for _,rt,_,_ in entries]
    return dict(version=1,action="CORE_STANDING_SUCCESSOR_EXACT_REVIEW_NO_PROVIDER_NO_DATABASE",held38_review_sha256=held38_pin,scope_sha256=scope_pin,
       root_intent_sha256=intent_pin,closed_sha256=closed_pin,reheld_sha256=reheld_pin,policy_sha256=policy_pin,source_index_sha256=sha(r.enc(index)),
       account=policy["account"],revision=policy["revision"],credential_fingerprint=policy["credential_fingerprint"],company_fingerprint=policy["company_fingerprint"],binding_sha256=policy["binding_sha256"],database_oid=policy["database_oid"],
       network_index_sha256=prev["network_index_sha256"],reconciliation_index_sha256=prev["reconciliation_index_sha256"],cards=policy["cards"],anchor=policy["anchor"],
       prior_rows=rows,initial_count=n,held_snapshot_sha256=held["snapshot"],prior_recent=prior_recent,previous_owner_reference=policy["owner_reference"],previous_approved_calls=30,previous_consumed_calls=6*len(entries),
       provider_allowed=False,publication_allowed=False)
def main(material,release,held38_file,held38_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and ROOT.resolve()==ROOT and ROOT.is_mount() and len(Path("/proc/swaps").read_text().splitlines())==1)
    m=load(material);r=m.source(release);d=qualify(m,r,ROOT,held38_file,held38_pin,scope_file,scope_pin,intent_pin,closed_pin,reheld_pin,policy_pin)
    p=Path(output);need(p.parent==Path("/dev/shm"));print("CORE_STANDING_SUCCESSOR_REVIEW_READY_NO_DATABASE_NO_PROVIDER",m.put(p,r.enc(d)),d["initial_count"],flush=True)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_STANDING_SUCCESSOR_REVIEW_OFF")
    else:
        try:need(len(sys.argv)==13 and sys.argv[1]=="--review");main(*sys.argv[2:])
        except BaseException:print("CORE_STANDING_SUCCESSOR_REVIEW_HOLD_NO_PROVIDER",flush=True);raise SystemExit(78) from None
