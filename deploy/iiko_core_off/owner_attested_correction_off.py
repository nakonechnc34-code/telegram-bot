"""OFF owner-attested correction of exact existing held account; no provider."""
import ctypes
from datetime import datetime,timezone,timedelta,date
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import socket
import stat
import sys
from uuid import UUID,uuid4
OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
HELD_SHA="db5fa7fb699af92f54e6a2447e713f090e451591b466190bd41a61b164f99813"
VAULT_SHA="06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0"
UID=10011
TARGET="iiko-corrected-authority-evidence"
CANDIDATE="iiko-corrected-credential-candidate"
STAGE=".iiko-corrected-authority-"
PROMPT=("This is an OFF correction of the existing held account only, not a provider request. "
        "Owner attests current key unblocked and Cloud API license active; independent provider status/support is NOT verified. "
        "The previous wrong-key AUTH was refused, its linked local lease expired and all three attempts/cooldowns remain unchanged. "
        "No new account, grant reset, scheduler, token or API call. Type 1 to approve this exact correction only: ")
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(v):need(str(UUID(v))==v and UUID(v).int!=0);return v
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/") and "," not in str(p));return p
def utc(v):t=datetime.fromisoformat(v);need(t.utcoffset()==timedelta(0));return t
def now():return datetime.now(timezone.utc)
def private(p,expected=None,owner=0,mode=(0o400,0o600),limit=65536):
    p=canonical(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==owner and m.st_nlink==1 and stat.S_IMODE(m.st_mode) in mode and 0<m.st_size<=limit)
        b=f.read(limit+1)
    need(0<len(b)<=limit and (expected is None or sha(b)==pin(expected)));return b
def module(p,h):
    p=canonical(p);m=p.lstat()
    need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and not m.st_mode&0o022 and m.st_nlink==1 and sha(p.read_bytes())==pin(h))
    spec=importlib.util.spec_from_file_location(p.stem,p);x=importlib.util.module_from_spec(spec);spec.loader.exec_module(x);return x
def meta_dir(p,u,g,m):
    p=canonical(p);s=p.stat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==u and s.st_gid==g and stat.S_IMODE(s.st_mode)==m);return p
def owner():
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        out.write(PROMPT);out.flush();need(tty.readline(16).strip()=="1")
    return dict(checked_at=now().isoformat(),prompt_sha256=sha(PROMPT.encode()),owner_correction_only_approved=True,
        independent_provider_license_unblock_verified=False,provider_calls_authorized=0)
def guard():
    need(os.geteuid()==os.getegid()==0 and {n for _,n in socket.if_nameindex()}=={"lo"}
         and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and len(Path("/proc/swaps").read_text().splitlines())==1
         and not(set(os.environ)-{"PATH","LANG","LC_ALL","TERM"}))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));need(ctypes.CDLL(None,use_errno=True).prctl(4,0,0,0,0)==0);os.umask(0o077)
def validate_records(q,c,a,qpin,cpin,archive_meta):
    t=now()
    need(q["version"]==1 and q["classification"]=="LOCAL_HELD_RESERVATION_EXPIRED_PROVIDER_AUTHORITY_STILL_HOLD"
         and q["readonly"] is True and q["local_no_running_containers"] is True and q["release_allowed"] is False
         and q["provider_no_pending_verified"] is False and q["provider_license_verified"] is False
         and timedelta(0)<=t-utc(q["checked_at"])<=timedelta(hours=1))
    meta=q["meta"];row=q["ledger"]
    need(archive_meta==meta and all(row[k] is True for k in ("same","held","reserved","lease_expired","reservation_matches_uncertain"))
         and row["snapshot"]==meta["ledger_snapshot_sha256"])
    need(c["version"]==1 and c["action"]=="owner_sealed_corrected_credential_candidate_off" and c["active"] is False
         and c["provider_calls"]==c["db_writes"]==c["grants_amended"]==c["new_accounts"]==0 and c["same_logical_company_owner_attested"] is True and c["company_key_bytes_corrected"] is True
         and c["account"]==meta["account"] and c["revision"]==meta["revision"] and c["old_alternative_credential_fingerprint"]==meta["old_credential_fingerprint"]
         and c["old_company_fingerprint"]==meta["old_company_fingerprint"] and c["binding_sha256"]==meta["binding_sha256"]
         and c["prior_attempt_sha256s"]==meta["prior_attempt_sha256s"] and c["uncertain_third_attempt_sha256"]==meta["uncertain_third_attempt_sha256"]
         and c["ledger_snapshot_sha256"]==meta["ledger_snapshot_sha256"] and c["held"] is True and c["reserved"] is True
         and c["request_index_sha256"]==meta["request_index_sha256"] and c["amendment_index_sha256"]==meta["authority_index_sha256"]
         and c["account_not_before_utc"]==meta["account_not_before_utc"] and c["auth_not_before_utc"]==meta["auth_not_before_utc"])
    need(pin(c["new_company_fingerprint"])!=pin(meta["old_company_fingerprint"]) and pin(c["new_credential_fingerprint"])!=pin(meta["old_credential_fingerprint"]))
    need(set(a)=={"version","action","checked_at","qualification_sha256","candidate_receipt_sha256","request_index_sha256",
          "official_protocol_final_denial_verified","official_protocol_evidence_sha256","owner_attested_current_key_unblocked_license_active",
          "owner_attested_existing_company_key","owner_attestation_evidence_sha256","prior_portal_key_active_until",
          "prior_portal_observation_evidence_sha256","independent_provider_license_unblock_verified","official_provider_support_response_obtained",
          "no_explicit_provider_block_observed","correction_only_no_new_account_no_provider"}
         and a["version"]==1 and a["action"]=="owner_attested_corrected_key_requalification_review"
         and timedelta(0)<=t-utc(a["checked_at"])<=timedelta(hours=2)
         and a["qualification_sha256"]==qpin and a["candidate_receipt_sha256"]==cpin and a["request_index_sha256"]==meta["request_index_sha256"]
         and all(a[k] is True for k in ("official_protocol_final_denial_verified","owner_attested_current_key_unblocked_license_active",
             "owner_attested_existing_company_key","no_explicit_provider_block_observed","correction_only_no_new_account_no_provider"))
         and a["independent_provider_license_unblock_verified"] is False and a["official_provider_support_response_obtained"] is False)
    for k in ("official_protocol_evidence_sha256","owner_attestation_evidence_sha256","prior_portal_observation_evidence_sha256"):pin(a[k])
    need(re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}",a["prior_portal_key_active_until"]) and date.fromisoformat(a["prior_portal_key_active_until"])>t.date())
    return meta,row
def inputs(held,root,qpath,qpin,cpin,attpath,attpin):
    q=decode(private(qpath,qpin));candidate=meta_dir(root/CANDIDATE,0,UID,0o750)
    need({x.name for x in candidate.iterdir()}=={"credentials.json","receipt.json"})
    c=decode(private(candidate/"receipt.json",cpin,mode=(0o400,)))
    a=decode(private(attpath,attpin))
    validate_records(q,c,a,qpin,cpin,held.archive(root,q["meta"]["request_index_sha256"]))
    need(candidate.stat().st_dev==root.stat().st_dev)
    # Existing immutable original binding and all current candidate credential
    # bytes checked in root's isolated memory only. Never return values.
    original=meta_dir(root/"iiko-credential-vault",0,UID,0o750)
    old=decode(private(original/"credentials.json",owner=UID,mode=(0o400,),limit=16384))
    need(original.stat().st_dev==root.stat().st_dev)
    values=old["credentials"];binding=old["binding"];del old
    corrected=decode(private(candidate/"credentials.json",owner=UID,mode=(0o400,),limit=16384))
    try:
        need(set(values)==set(corrected)=={"appId","clientSecret","apiKey"} and all(type(x) is str and x.isascii() and all(33<=ord(ch)<127 for ch in x) and 1<=len(x)<=4096 for x in list(values.values())+list(corrected.values())))
        need(re.fullmatch("[a-f0-9]{64}",binding) and sha(binding.encode())==c["binding_sha256"] and len(corrected["apiKey"])==32)
        key=binding.encode()
        def cred(d):return hmac.new(key,enc(d),hashlib.sha256).hexdigest()
        def company(d):return hmac.new(key,b"iiko-company-key-v1\0"+d["apiKey"].encode(),hashlib.sha256).hexdigest()
        need(hmac.compare_digest(cred(values),c["old_original_credential_fingerprint"]) and hmac.compare_digest(company(values),c["old_company_fingerprint"])
             and hmac.compare_digest(cred(corrected),c["new_credential_fingerprint"]) and hmac.compare_digest(company(corrected),c["new_company_fingerprint"])
             and sha(corrected["appId"].encode())==c["app_id_sha256"])
    finally:values.clear();corrected.clear()
    return q,c,a
def write(p,b,mode=0o600):
    p=canonical(p);fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
    return sha(b)
def review(held_script,vault_script,root,luks,qpath,qpin,cpin,attpath,attpin,dest):
    root=canonical(root);v=module(vault_script,VAULT_SHA);fd=v.vault_fd(root,luks)
    try:q,c,a=inputs(module(held_script,HELD_SHA),root,qpath,pin(qpin),pin(cpin),attpath,pin(attpin))
    finally:os.close(fd)
    h=module(held_script,HELD_SHA)
    path=canonical(dest);need(path.parent==Path("/dev/shm") and re.fullmatch("wokker-corrected-review-[a-z0-9.\-]+",path.name) and not path.exists())
    newrev=str(uuid4());sql=h.render(q["meta"],q["ledger"],c,newrev).encode()
    manifest=dict(version=1,action="owner_attested_same_account_rollback_review_only",held_script=str(canonical(held_script)),vault=str(canonical(root)),
         qualification_path=str(canonical(qpath)),qualification_sha256=qpin,candidate_receipt_sha256=cpin,
         attestation_path=str(canonical(attpath)),attestation_sha256=attpin,new_revision=newrev,sql_sha256=sha(sql))
    path.mkdir(mode=0o700);write(path/"review.sql",sql);mp=write(path/"manifest.json",enc(manifest))
    print("OWNER_ATTESTED_CORRECTION_ROLLBACK_REVIEW_ONLY_NO_PROVIDER "+mp,flush=True)
def commit_from_review(h,q,c,r,sql):
    need(sql==h.render(q["meta"],q["ledger"],c,uid(r["new_revision"])).encode() and sql.endswith(b"ROLLBACK;\n"))
    return sql[:-len(b"ROLLBACK;\n")].replace(b"HELD401_EXISTING_ACCOUNT_CORRECTION_THREE_UNCERTAIN_IMMUTABLE_ROLLBACK",b"HELD401_EXISTING_ACCOUNT_CORRECTION_THREE_UNCERTAIN_IMMUTABLE_COMMIT")+b"COMMIT;\n"
def review_bundle(path,p,root):
    d=meta_dir(path,0,0,0o700);need(d.parent==Path("/dev/shm") and {x.name for x in d.iterdir()}=={"review.sql","manifest.json"})
    r=decode(private(d/"manifest.json",p));need(r["version"]==1 and r["action"]=="owner_attested_same_account_rollback_review_only")
    need(canonical(r["vault"])==root)
    h=module(r["held_script"],HELD_SHA);q,c,a=inputs(h,root,r["qualification_path"],r["qualification_sha256"],r["candidate_receipt_sha256"],r["attestation_path"],r["attestation_sha256"])
    sql=private(d/"review.sql",r["sql_sha256"])
    commit=commit_from_review(h,q,c,r,sql)
    return h,r,q,c,a,commit
def read_after(h,stack,q,c,revision):
    meta=dict(q["meta"],revision=uid(revision),old_credential_fingerprint=c["new_credential_fingerprint"])
    row=decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",h.DB,
         "-v","expected_oid="+str(meta["database_oid"]),inp=h.ledger_sql(meta).encode(),timeout=20))
    before=q["ledger"]
    need(row["same"] is True and row["held"] is False and row["reserved"] is False and row["reservation_matches_uncertain"] is False and row["lease_until_utc"] is None
         and row["snapshot"]!=before["snapshot"] and all(row[k]==before[k] for k in ("attempts","bucket_times","observed_at_utc","account_not_before_utc")))
    pin(row["snapshot"]);return row
def intent_publish(root,parent,intent):
    need(TARGET not in os.listdir(parent) and not any(x.startswith(STAGE) for x in os.listdir(parent)))
    d=canonical(root)/(STAGE+uuid4().hex);d.mkdir(mode=0o700)
    try:
        ip=write(d/"intent.json",enc(intent),0o400)
        fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
        lib=ctypes.CDLL(None,use_errno=True);f=lib.renameat2
        f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
        need(f(parent,d.name.encode(),parent,TARGET.encode(),1)==0);os.fsync(parent)
        return root/TARGET,ip
    finally:
        if d.exists():
            for n in d.iterdir():n.unlink()
            d.rmdir();os.fsync(parent)
def apply(mode,operator,refresh,cfg,cfgpin,src,luks,review_path,review_pin):
    op=module(operator,OP_SHA);src=op.sources(src);rr=op.module(refresh,op.REFRESH_SHA);config=rr.config(cfg,cfgpin)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    root=canonical(config["vault"]);parent=v.vault_fd(root,luks)
    try:
        need(TARGET not in os.listdir(parent) and not any(x.startswith(STAGE) for x in os.listdir(parent)))
        h,r,q,c,a,commit=review_bundle(review_path,pin(review_pin),root)
        need(canonical(r["vault"])==root)
        m,ids,docker,eng,stack=op.installed(rr,config)
        if mode=="--check":print("OWNER_ATTESTED_CORRECTION_CHECK_OK_OFF_NO_PROVIDER_NO_DATABASE",flush=True);return
        approval=owner()
        _,r2,q2,c2,a2,commit2=review_bundle(review_path,review_pin,root)
        need((r,q,c,a,commit)==(r2,q2,c2,a2,commit2))
        cid=None;started=False;indexpin=None
        try:
            started=True;stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
            fresh=dict(config);fresh.pop("ledger_cid",None);_,_,cid,_,_=rr.setup_gate(fresh)
            before=h.read_ledger(stack,q["meta"]);need(before==q["ledger"] and h.read_ledger(stack,q["meta"])==before)
            intent=dict(version=1,action="owner_attested_exact_same_account_corrected_credentials",review_manifest_sha256=review_pin,
                review_sql_sha256=r["sql_sha256"],commit_sql_sha256=sha(commit),qualification_sha256=r["qualification_sha256"],
                candidate_receipt_sha256=r["candidate_receipt_sha256"],attestation_sha256=r["attestation_sha256"],meta=q["meta"],
                before=before,new_revision=r["new_revision"],new_credential_fingerprint=c["new_credential_fingerprint"],new_company_fingerprint=c["new_company_fingerprint"],
                official_protocol_final_denial_verified=True,owner_attested_current_license_unblocked=True,independent_provider_license_unblock_verified=False,
                owner_consent=approval,provider_calls=0,new_accounts=0)
            target,ip=intent_publish(root,parent,intent)
            print("OWNER_ATTESTED_DURABLE_CORRECTION_INTENT_OFF_NO_PROVIDER",flush=True)
            out=stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",h.DB,inp=commit,timeout=30)
            need(out.strip()==b"HELD401_EXISTING_ACCOUNT_CORRECTION_THREE_UNCERTAIN_IMMUTABLE_COMMIT")
            after=read_after(h,stack,q,c,r["new_revision"]);need(read_after(h,stack,q,c,r["new_revision"])==after)
            result=dict(version=1,classification="OWNER_ATTESTED_SAME_ACCOUNT_CORRECTED_OFF_NO_PROVIDER",intent_sha256=ip,account=q["meta"]["account"],
                old_revision=q["meta"]["revision"],new_revision=r["new_revision"],new_credential_fingerprint=c["new_credential_fingerprint"],new_company_fingerprint=c["new_company_fingerprint"],
                candidate_receipt_sha256=r["candidate_receipt_sha256"],request_index_sha256=q["meta"]["request_index_sha256"],
                prior_attempt_sha256s=q["meta"]["prior_attempt_sha256s"],uncertain_third_attempt_sha256=q["meta"]["uncertain_third_attempt_sha256"],
                before_snapshot_sha256=before["snapshot"],after_snapshot_sha256=after["snapshot"],after=after,
                provider_license_unblock_independently_verified=False,owner_attested_current_license_unblocked=True,
                provider_calls=0,new_accounts=0,committed_at=now().isoformat())
            rp=write(target/"result.json",enc(result),0o400)
            indexpin=write(target/"index.json",enc(dict(version=1,classification="CORRECTED_EXISTING_ACCOUNT_OFF",intent_sha256=ip,result_sha256=rp)),0o400)
            fd=os.open(target,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
            os.fsync(parent)
        finally:
            if started:
                cid=cid or stack("ps","-q","ledger").decode().strip()
                if cid:
                    row,=decode(docker("inspect",cid));need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                    stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                need(not eng("ps","-aq"));print("OWNER_ATTESTED_CORRECTION_GATE_STOPPED_OFF_NO_PROVIDER",flush=True)
        need(indexpin is not None)
        print("OWNER_ATTESTED_SAME_ACCOUNT_CORRECTED_PRIOR_THREE_IMMUTABLE_OFF "+indexpin,flush=True)
    finally:os.close(parent)
def main(args):
    if not args:print("OWNER_ATTESTED_CORRECTION_OFF_NO_PROVIDER_NO_DATABASE");return 0
    try:
        guard()
        if len(args)==11 and args[0]=="--review":review(*args[1:])
        elif len(args)==9 and args[0] in ("--check","--apply"):apply(*args)
        else:raise ValueError("HOLD")
        return 0
    except BaseException:print("OWNER_ATTESTED_CORRECTION_HOLD_NO_RETRY_NO_PROVIDER",flush=True);return 78
if __name__=="__main__":sys.exit(main(sys.argv[1:]))
