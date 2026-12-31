"""OFF exact corrected credential one AUTH host. No TREE/report/automation."""
from datetime import datetime,timezone,timedelta
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import socket
import stat
import subprocess as sp
import sys
import time
from uuid import uuid4

OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
HELD_SHA="db5fa7fb699af92f54e6a2447e713f090e451591b466190bd41a61b164f99813"
CORRECTION_SHA="375c9a96a74bbd9cb3a645e409a739030627aa20ef605b04ecf5586a82186e20"
WORKER_SHA="8290a4fee7c77558cf9aa8decdbe1d583a805f54b8e33ffdb7081f6a3cb3250e"
BRIDGE_SHA="7edae92ff992834bec93bfcbf70e86fe87f131f2a20742d2ad402a16baf166cd"
ALT_PINS={"alternate_two_prior.py":"c5823ca381e5afa3c353e0c488b30e25714f3c2f858527a7f41e90b753fceab6",
 "alternate_request_client.py":"a50df517e6613c5a999d4f9f3f4e41b5888e4bd19b5d304f1ecf18c531029cda"}
UID=10011
TARGET="iiko-corrected-auth-only-evidence"
STAGE=".iiko-corrected-auth-only-stage-"
AUTH="/api/v2/access_token"
PHRASE="FRESH_INDEPENDENT_FENCE_AND_OFFICIAL_POLICY_REVIEWED"
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}
PROMPT=("One AUTH only with the already corrected same company credentials. Owner confirms current key unblocked and Cloud API license active; "
        "independent provider status has NOT been verified. Remaining quota unknown. Any non-success stops; no TREE, report, scheduler, retry or token storage. "
        "All three prior attempts and cooldowns remain. Type 1 to approve ONE AUTH ONLY: ")
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v));return v
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/") and "," not in str(p));return p
def utc(v):d=datetime.fromisoformat(v);need(d.utcoffset()==timedelta(0));return d
def now():return datetime.now(timezone.utc)
def source(p,h):
    p=canonical(p);s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin(h));return p
def module(p,h):
    p=source(p,h);spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def source_dir(p):
    p=canonical(p);s=p.stat();need(s.st_uid==0 and stat.S_IMODE(s.st_mode) in (0o555,0o755) and {x.name for x in p.iterdir()}==set(ALT_PINS))
    for n,h in ALT_PINS.items():source(p/n,h)
    return p
def directory(p,u,g,m):
    p=canonical(p);s=p.stat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==u and s.st_gid==g and stat.S_IMODE(s.st_mode)==m);return p
def cred_meta(p):
    p=canonical(p);s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o400 and s.st_nlink==1 and 0<s.st_size<=16384)
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns
def owner(indexpin):
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        out.write(PROMPT);out.flush();need(tty.readline(16).strip()=="1")
    return dict(checked_at=now().isoformat(),correction_index_sha256=indexpin,prompt_sha256=sha(PROMPT.encode()),
                owner_attested_current_license_unblocked=True,independent_provider_license_unblock_verified=False,owner_approved_one_auth_only=True)
def inputs(op,v,h,c,oldproof,oldpin,oldfp,indexpin):
    root=canonical(c["vault"])
    authority=directory(root/"iiko-corrected-authority-evidence",0,0,0o700)
    need({x.name for x in authority.iterdir()}=={"intent.json","result.json","index.json"})
    ix=decode(op.private(authority/"index.json",0,indexpin));need(ix["classification"]=="CORRECTED_EXISTING_ACCOUNT_OFF" and ix["version"]==1)
    intent=decode(op.private(authority/"intent.json",0,ix["intent_sha256"]))
    ar=op.private(authority/"result.json",0,ix["result_sha256"]);a=decode(ar)
    need(a["classification"]=="OWNER_ATTESTED_SAME_ACCOUNT_CORRECTED_OFF_NO_PROVIDER" and a["intent_sha256"]==ix["intent_sha256"]
         and a["provider_calls"]==a["new_accounts"]==0 and a["provider_license_unblock_independently_verified"] is False and a["owner_attested_current_license_unblocked"] is True
         and intent["independent_provider_license_unblock_verified"] is False and intent["owner_attested_current_license_unblocked"] is True
         and intent["owner_consent"]["owner_correction_only_approved"] is True and intent["owner_consent"]["provider_calls_authorized"]==0
         and a["account"]==intent["meta"]["account"] and a["old_revision"]==intent["meta"]["revision"] and a["new_revision"]==intent["new_revision"]
         and a["new_credential_fingerprint"]==intent["new_credential_fingerprint"] and a["new_company_fingerprint"]==intent["new_company_fingerprint"]
         and a["candidate_receipt_sha256"]==intent["candidate_receipt_sha256"] and a["request_index_sha256"]==intent["meta"]["request_index_sha256"]
         and a["prior_attempt_sha256s"]==intent["meta"]["prior_attempt_sha256s"] and a["uncertain_third_attempt_sha256"]==intent["meta"]["uncertain_third_attempt_sha256"]
         and a["before_snapshot_sha256"]==intent["before"]["snapshot"] and a["after_snapshot_sha256"]==a["after"]["snapshot"] and a["before_snapshot_sha256"]!=a["after_snapshot_sha256"])
    meta=h.archive(root,a["request_index_sha256"]);need(meta==intent["meta"])
    old,fp,_=v.read_proof(oldproof,pin(oldpin),pin(oldfp));rec=op.old_records(canonical(oldproof),old)
    cand=directory(root/"iiko-corrected-credential-candidate",0,UID,0o750)
    need({x.name for x in cand.iterdir()}=={"credentials.json","receipt.json"})
    cr=op.private(cand/"receipt.json",0,a["candidate_receipt_sha256"]);r=decode(cr)
    need(r["action"]=="owner_sealed_corrected_credential_candidate_off" and r["active"] is False and r["provider_calls"]==r["db_writes"]==r["grants_amended"]==r["new_accounts"]==0
         and r["same_logical_company_owner_attested"] is True and r["company_key_bytes_corrected"] is True and r["account"]==old["account"]==a["account"]
         and r["binding_sha256"]==fp["binding_sha256"] and r["new_company_fingerprint"]==a["new_company_fingerprint"] and r["new_credential_fingerprint"]==a["new_credential_fingerprint"]
         and r["request_index_sha256"]==a["request_index_sha256"] and r["ledger_snapshot_sha256"]==a["before_snapshot_sha256"] and r["prior_attempt_sha256s"]==a["prior_attempt_sha256s"])
    credential=cand/"credentials.json";cid=cred_meta(credential)
    # Scope is still the exact prior frozen point; no point data requested.
    new=dict(old,revision=a["new_revision"]);newfp=dict(fp,credential_fingerprint=a["new_credential_fingerprint"],company_fingerprint=a["new_company_fingerprint"])
    q=dict(meta=meta,ledger=intent["before"])
    return old,rec,new,newfp,a,ar,r,cr,q,credential,cid
def read_current(amend,h,stack,q,r,a):
    x=amend.read_after(h,stack,q,r,a["new_revision"]);need(x==a["after"])
    t=now();times=[x["account_not_before_utc"]]+[v["not_before_utc"] for v in x["bucket_times"]]
    need(all(z=="-infinity" or utc(z)<=t for z in times));return x
def prepare(op,amend,h,c,oldproof,old,rec,new,fp,a,ar,r,cr,q,indexpin,cut,cutpin,doc,docpin,consent,stack,docker,m,ids):
    name="wokker-corrected-auth-"+uuid4().hex[:12];proof=Path("/dev/shm")/name;e=proof.with_name(name+"-evidence")
    proof.mkdir(mode=0o700);os.chown(proof,UID,UID);proof.chmod(0o700)
    binding=op.private(Path(oldproof)/"binding",UID,fp["binding_sha256"]);op.put(proof/"binding",binding,UID);del binding
    op.put(proof/"fingerprint.json",fp,UID)
    raw=op.output("/usr/bin/python3","-I","-B",c["local_helper"],"--local",c["vault"],c["port"],c["oid"],c["system"],c["name"],c["key"],proof,e,timeout=90)
    need(raw.strip().endswith(b"LOCAL_EVIDENCE_READY_NO_PROVIDER_NO_GRANT"))
    cardraw=op.private(e/"card.json");card=decode(cardraw);cardproof=decode(op.private(e/"card-proof.json"))
    cap=decode(op.private(e/"ca-proof.json"));dns=decode(op.private(e/"dns-proof.json"))
    need(card=={k:old["card"][k] for k in ("key","name","code")} and cardproof["card_sha256"]==sha(cardraw) and cardproof["readonly"] is True and cardproof["unique_active_nonoffice"] is True
         and cap["fingerprint_file_sha256"]==sha(op.private(proof/"fingerprint.json",UID)) and cap["local_extra_roots"] is False and cap["ca_sha256"]==sha((proof/"provider-ca.pem").read_bytes())
         and dns["host"]=="api-ru.iiko.services" and dns["port"]==443 and dns["dns_only"] is True)
    b=module(Path(c["bridge"])/"private_tls_bridge.py",BRIDGE_SHA);ip=b.safe_ip(dns["selected_ipv4"])
    actual=read_current(amend,h,stack,q,r,a);seen=now()
    st=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
         "--user","10011:10011","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly","--entrypoint","stat",ids["collector"],"-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
    dev,ino,suid=map(int,st.decode().strip().split("|"));need(dev>0 and ino>0 and suid==999)
    ownerpin=op.put(e/"owner-single-auth.json",consent)
    times=[utc(x) for x in (cut,doc,consent["checked_at"],cardproof["checked_at"],cap["checked_at"],dns["checked_at"],seen.isoformat())]
    t=now();need(all(timedelta(0)<=t-v<timedelta(minutes=5) for v in times))
    expiry=min([v+timedelta(minutes=5) for v in times]+[utc(c["fence_until"])]);need(t+timedelta(seconds=70)<expiry)
    end=expiry.isoformat();common=dict(account=new["account"],revision=new["revision"],expires_at=end)
    def save(n,obj):return dict(path="/qualification/"+n+".json",sha256=op.put(proof/(n+".json"),obj,UID))
    refs={}
    refs["correction"]=save("correction-result",ar);refs["candidate"]=save("corrected-candidate-receipt",cr)
    refs["cutover"]=save("cutover",dict(rec["cutover"],**common,checked_at=cut,evidence_sha256=cutpin))
    refs["authority"]=save("authority",dict(common,checked_at=consent["checked_at"],mapping=old["card"]["digest"],mapping_frozen=True,active_not_office=True,
          company_owner=True,app_authorized=True,**fp,corrected_authority_sha=refs["correction"]["sha256"],candidate_sha=refs["candidate"]["sha256"],
          owner_attested_current_license_unblocked=True,independent_provider_license_unblock_verified=False,
          evidence_sha256=sha(enc(dict(owner_sha256=ownerpin,card_proof_sha256=sha(op.private(e/"card-proof.json")),correction_index_sha256=indexpin)))))
    refs["provider"]=save("provider",dict(rec["provider"],**common,checked_at=doc,exact_paths=[AUTH],max_calls=1,no_retry=True,ca_sha256=cap["ca_sha256"],
          evidence_sha256=sha(enc(dict(official_policy_sha256=docpin,ca_sha256=sha(op.private(e/"ca-proof.json")),dns_sha256=sha(op.private(e/"dns-proof.json")))))))
    gateproof=op.put(e/"private-corrected-three-prior-proof.json",dict(checked_at=seen.isoformat(),current_snapshot_sha256=actual["snapshot"],
          correction_index_sha256=indexpin,prior_attempt_sha256s=a["prior_attempt_sha256s"],same_account=True,cooldown_elapsed=True))
    refs["gate"]=save("gate",dict(rec["gate"],**common,checked_at=seen.isoformat(),device=dev,inode=ino,owner_uid=suid,evidence_sha256=gateproof))
    refs["consent"]=save("consent",dict(common,checked_at=consent["checked_at"],**{k+"_sha":v["sha256"] for k,v in refs.items()},
          one_shot=True,approved=True,trusted_tty=True,no_screen_recording=True,single_auth_residual_risk_accepted=True,owner_attests_license_unblocked=True,
          independent_provider_license_unblock_verified=False,max_new_calls=1,no_tree=True,no_token_retention=True,no_retry=True,no_automation=True))
    arm=dict(version=1,mode="owner_attested_corrected_single_auth_only",account=new["account"],revision=new["revision"],card=old["card"],expires_at=end,
             **refs,binding=old["binding"],state_dir=old["state_dir"])
    mp=op.put(proof/"manifest.json",arm,UID)
    order=op.put(proof/"relay-order.json",dict(version=1,host="api-ru.iiko.services",port=443,ipv4=ip,arm_sha256=mp,expires_at=end,max_connections=1),0,0o400)
    print("CORRECTED_AUTH_FRESH_LOCAL_PROOFS_SINGLE_ONLY_NO_PROVIDER",flush=True);return proof,e,mp,order,expiry,actual
def client(c,m,ids,src,altsrc,worker,proof,credential,mp,mode,name,egress=None):
    w=canonical(c["work"]);args=["docker","--config",str(w/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","--name",name,"--pull","never",
       "--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true","--user","10011:10011","--cpus","1",
       "--memory","512m","--memory-swap","512m","--pids-limit","64","--ulimit","core=0:0","--log-driver","none","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
       "--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly","--mount",f"type=bind,src={proof},dst=/qualification",
       "--mount",f"type=bind,src={c['bridge']},dst=/bridge,readonly","--mount",f"type=bind,src={src},dst=/continuation,readonly",
       "--mount",f"type=bind,src={altsrc},dst=/alternate,readonly","--mount",f"type=bind,src={worker},dst=/corrected-run/worker.py,readonly",
       "--mount",f"type=bind,src={credential},dst=/corrected/credentials.json,readonly"]
    if egress:args+=["--mount",f"type=bind,src={egress},dst=/egress,readonly"]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/corrected-run/worker.py",mode,"/qualification/manifest.json",mp]
    p=sp.run(args,env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,timeout=45 if egress else 30)
    lines=p.stdout.splitlines()
    for b in lines:
        need(re.fullmatch(rb"(CORRECTED_AUTH_LOCAL_GATE_CANDIDATE_MATCH_NO_PROVIDER|CORRECTED_AUTH_LOCAL_HOLD_NO_RETRY|CORRECTED_AUTH_PHASE [A-Z0-9_ ]{1,1000}|CORRECTED_AUTH_SUCCESS_NO_TOKEN_NO_TREE [a-f0-9]{64})",b));print(b.decode(),flush=True)
    if p.returncode==0:
        if mode=="--preflight":need(lines==[b"CORRECTED_AUTH_LOCAL_GATE_CANDIDATE_MATCH_NO_PROVIDER"])
        else:need(len(lines)==2 and lines[0].startswith(b"CORRECTED_AUTH_PHASE ") and b"AUTH_ONLY_TOKEN_ACCEPTED_NOT_RETAINED" in lines[0] and lines[1].startswith(b"CORRECTED_AUTH_SUCCESS_NO_TOKEN_NO_TREE "))
    return p.returncode,b"\n".join(lines)+b"\n"
def serve(bridge_script,order_path,orderpin,proof,egress):
    need(os.geteuid()==0 and sys.flags.isolated and __debug__ and not os.environ.get("SSLKEYLOGFILE") and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));b=module(bridge_script,BRIDGE_SHA)
    order=b.private(order_path,orderpin,0)
    need(set(order)=={"version","host","port","ipv4","arm_sha256","expires_at","max_connections"} and order["version"]==1
         and order["host"]==b.HOST and order["port"]==443 and order["max_connections"]==1)
    t=now();expiry=utc(order["expires_at"]);need(t<expiry<=t+timedelta(minutes=10));ip=b.safe_ip(order["ipv4"])
    proof=directory(proof,UID,UID,0o700);need(proof.parent==Path("/dev/shm"))
    arm=b.private(proof/"manifest.json",order["arm_sha256"],UID)
    need(arm["mode"]=="owner_attested_corrected_single_auth_only" and t<expiry<=utc(arm["expires_at"]))
    def ref(k):
        x=arm[k];path=Path(x["path"]);need(path.parent==Path("/qualification") and path.name not in ("binding","fingerprint.json"));return b.private(proof/path.name,x["sha256"],UID)
    provider,consent=ref("provider"),ref("consent")
    need(provider["origin"]==b.ORIGIN and provider["official_source_verified"] is True and provider["exact_paths"]==[AUTH] and provider["max_calls"]==1
         and provider["quota_policy_verified"] is True and provider["remaining_capacity_unknown"] is True and provider["no_retry"] is True)
    need(consent["max_new_calls"]==1 and consent["independent_provider_license_unblock_verified"] is False
         and all(consent[k] is True for k in ("approved","one_shot","trusted_tty","no_screen_recording","single_auth_residual_risk_accepted","owner_attests_license_unblocked","no_tree","no_token_retention","no_retry","no_automation"))
         and all(consent[k+"_sha"]==arm[k]["sha256"] for k in ("cutover","authority","provider","gate","correction","candidate")))
    for r in (provider,consent):need(t-timedelta(minutes=5)<=utc(r["checked_at"])<=t<expiry<=utc(r["expires_at"]) and r["account"]==arm["account"] and r["revision"]==arm["revision"])
    need(ip in {x[4][0] for x in socket.getaddrinfo(b.HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
    directory_path=directory(egress,0,UID,0o750);need(directory_path.parent==Path("/dev/shm") and not any(directory_path.iterdir()))
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        path=directory_path/"https.sock";listener.bind(str(path));os.chown(path,0,UID);os.chmod(path,0o660);listener.listen(1)
        os.setgroups([]);os.setgid(65534);os.setuid(65534);need(os.geteuid()==65534)
        print("PRIVATE_ONE_AUTH_RELAY_READY",flush=True)
        deadline=time.monotonic()+(expiry-now()).total_seconds();need(b.run_tls_relay(listener,(ip,443),deadline,UID,1)==1)
        print("PRIVATE_ONE_AUTH_RELAY_ONE_STREAM_CLOSED",flush=True)
def outcome(h,stack,q,r,a):
    meta=dict(q["meta"],revision=a["new_revision"],old_credential_fingerprint=r["new_credential_fingerprint"])
    x=decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",h.DB,
         "-v","expected_oid="+str(meta["database_oid"]),inp=h.ledger_sql(meta).encode(),timeout=20))
    need(x["same"] is True and type(x["held"]) is bool and type(x["reserved"]) is bool and 3<=len(x["attempts"])<=4)
    old={j["digest"]:j for j in a["after"]["attempts"]};prior={j["digest"]:j for j in x["attempts"] if j["digest"] in old}
    need(prior==old)
    new=[j for j in x["attempts"] if j["digest"] not in old]
    need(len(new)<=1 and all(j["method"]==AUTH and j["scope_ok"] is True and j["state"] in ("claimed","complete","uncertain","limited") and type(j["limited_recorded"]) is bool and pin(j["digest"]) for j in new))
    pin(x["snapshot"]);return x,new
def intent_publish(op,parent,root,intent):
    need(TARGET not in os.listdir(parent) and not any(n.startswith(STAGE) for n in os.listdir(parent)))
    d=canonical(root)/(STAGE+uuid4().hex);d.mkdir(mode=0o700)
    try:
        ip=op.put(d/"intent.json",intent,0,0o400);fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
        lib=ctypes.CDLL(None,use_errno=True);f=lib.renameat2;f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
        need(f(parent,d.name.encode(),parent,TARGET.encode(),1)==0);os.fsync(parent);return root/TARGET,ip
    finally:
        if d.exists():
            for n in d.iterdir():n.unlink()
            d.rmdir();os.fsync(parent)
def archive(op,target,ip,proof,e,lines,observed,success):
    names=("manifest.json","fingerprint.json","cutover.json","authority.json","provider.json","gate.json","consent.json","correction-result.json","corrected-candidate-receipt.json")
    files={"proof-"+n:op.private(proof/n,UID) for n in names}
    for n in ("owner-single-auth.json","private-corrected-three-prior-proof.json","card.json","card-proof.json","ca-proof.json","dns-proof.json"):files["evidence-"+n]=op.private(e/n)
    files["client-fixed-phase.txt"]=lines if lines else b"NO_CLIENT_OUTPUT_RETAIN_HOLD\n";files["dedicated-ledger-outcome.json"]=enc(observed)
    p=proof/"stage/auth-error-metadata.json"
    if p.exists():
        b=op.private(p,UID);d=decode(b);need(set(d)=={"version","method","http_status","machine_code","correlation_id","capture"} and d["method"]=="AUTH"
            and 400<=d["http_status"]<=599 and d["machine_code"] in ("OTHER","AMBIGUOUS","INVALID_BODY_JSON_FORMAT","MODULE_ID_NOT_FOUND","ORGANIZATION_DENIED"))
        files["private-auth-error-metadata.json"]=b;print("CORRECTED_AUTH_ERROR_METADATA_PRIVATE "+d["machine_code"],flush=True)
    if success:files["auth-only.json"]=op.private(proof/"stage/auth-only.json",UID)
    pins={n:op.put(target/n,b,0,0o400) for n,b in files.items()}
    idx=op.put(target/"index.json",dict(version=1,classification="CORRECTED_AUTH_SUCCESS_NO_TOKEN_NO_TREE" if success else "CORRECTED_AUTH_HOLD_NO_RETRY",intent_sha256=ip,files=pins,contains_no_binding_credentials_token_or_raw_provider_body=True),0,0o400)
    fd=os.open(target,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
    print("CORRECTED_AUTH_ONLY_PRIVATE_EVIDENCE_RETAINED "+idx,flush=True)
def execute(mode,operator,correction,held,refresh,cfg,cfgpin,src,altsrc,worker,oldproof,oldpin,oldfp,indexpin,luks,*fresh_args):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    op=module(operator,OP_SHA);amend=module(correction,CORRECTION_SHA);h=module(held,HELD_SHA)
    src=op.sources(src);altsrc=source_dir(altsrc);worker=source(worker,WORKER_SHA)
    rr=op.module(refresh,op.REFRESH_SHA);c=rr.config(cfg,cfgpin);root=canonical(c["vault"])
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"]);parent=v.vault_fd(root,luks)
    try:
        need(TARGET not in os.listdir(parent) and not any(x.startswith(STAGE) for x in os.listdir(parent)))
        old,rec,new,fp,a,ar,r,cr,q,cred,cidmeta=inputs(op,v,h,c,oldproof,oldpin,oldfp,pin(indexpin))
        m,ids,docker,eng,stack=op.installed(rr,c)
        if mode=="--check-host":need(not fresh_args);print("CORRECTED_AUTH_ONLY_HOST_READY_OFF_NO_PROVIDER_NO_DATABASE",flush=True);return
        need(mode=="--execute" and len(fresh_args)==5)
        cut,cutpin,doc,docpin,phrase=fresh_args;need(phrase==PHRASE and rec["cutover"]["legacy_deploy_sha"]==c["legacy_sha"]
             and rec["cutover"]["quiet_since"]==c["quiet_since"] and rec["cutover"]["fence_until"]==c["fence_until"])
        op.freshness(c,cut,doc);pin(cutpin);pin(docpin)
        consent=owner(indexpin);op.freshness(c,cut,doc)
        started=False;cid=None;relay=None;egress=None;target=None;ip=None;success=False;proof=e=None;lines=b""
        observed=dict(verification="UNVERIFIED_RETAIN_HOLD");container="wokker-corrected-auth-"+uuid4().hex[:10]
        try:
            started=True;stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
            fresh=dict(c);fresh.pop("ledger_cid",None);_,_,cid,_,_=rr.setup_gate(fresh)
            proof,e,mp,order,expiry,actual=prepare(op,amend,h,fresh,oldproof,old,rec,new,fp,a,ar,r,cr,q,indexpin,cut,cutpin,doc,docpin,consent,stack,docker,m,ids)
            need(read_current(amend,h,stack,q,r,a)==actual and cred_meta(cred)==cidmeta)
            rc,_=client(fresh,m,ids,src,altsrc,worker,proof,cred,mp,"--preflight",container);need(rc==0)
            need(now()+timedelta(seconds=60)<expiry)
            target,ip=intent_publish(op,parent,root,dict(version=1,action="owner_one_corrected_auth_only",correction_index_sha256=indexpin,
                candidate_receipt_sha256=a["candidate_receipt_sha256"],arm_sha256=mp,expires_at=expiry.isoformat(),consent=consent,
                before_snapshot_sha256=actual["snapshot"],prior_attempt_sha256s=a["prior_attempt_sha256s"],max_calls=1,no_retry=True,no_tree=True,no_token_retention=True))
            print("CORRECTED_AUTH_DURABLE_ONE_SHOT_INTENT",flush=True)
            egress=e.with_name(e.name+"-egress");egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
            log=e/"relay.log";fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"wb") as out:
                relay=sp.Popen(["/usr/bin/python3","-I","-B",str(Path(__file__).resolve()),"--relay",str(canonical(c["bridge"])/"private_tls_bridge.py"),
                     str(proof/"relay-order.json"),order,str(proof),str(egress)],env=ENV,stdin=sp.DEVNULL,stdout=out,stderr=out)
                for _ in range(100):
                    if b"PRIVATE_ONE_AUTH_RELAY_READY" in log.read_bytes():break
                    need(relay.poll() is None);time.sleep(.1)
                else:raise ValueError("HOLD")
                rc,lines=client(fresh,m,ids,src,altsrc,worker,proof,cred,mp,"--armed",container,egress)
                need(rc==0 and relay.wait(timeout=5)==0 and b"PRIVATE_ONE_AUTH_RELAY_ONE_STREAM_CLOSED" in log.read_bytes())
            result=decode(op.private(proof/"stage/auth-only.json",UID));observed,newrows=outcome(h,stack,q,r,a)
            need(len(newrows)==1 and newrows[0]["state"]=="complete" and newrows[0]["limited_recorded"] is False and observed["held"] is False and observed["reserved"] is False
                 and result["format"]=="AUTH_ONLY_TOKEN_ACCEPTED_NOT_RETAINED" and result["arm_sha256"]==mp and result["prior_attempt_sha256s"]==a["prior_attempt_sha256s"]
                 and result["final_ledger_sha256"]==observed["snapshot"] and result["token_retained"] is False and result["tree_calls"]==0)
            success=True
        finally:
            try:
                if relay is not None and relay.poll() is None:relay.terminate();relay.wait(timeout=5)
                if egress is not None:
                    sock=egress/"https.sock"
                    if sock.exists():need(stat.S_ISSOCK(sock.lstat().st_mode));sock.unlink()
                    egress.rmdir()
            finally:
                if started:
                    try:
                        rows=eng("ps","-aq","--filter","name=^/"+container+"$")
                        if rows:
                            row,=decode(docker("inspect",rows));need(row["Name"]=="/"+container and row["Image"]==ids["collector"] and not row["HostConfig"]["Privileged"]);docker("rm","-f",rows)
                        if target is not None and not success:
                            try:observed,_=outcome(h,stack,q,r,a)
                            except BaseException:observed=dict(verification="UNVERIFIED_RETAIN_HOLD")
                        cid=cid or stack("ps","-q","ledger").decode().strip()
                        if cid:
                            row,=decode(docker("inspect",cid));need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                            stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                        need(not eng("ps","-aq"));print("CORRECTED_AUTH_ONLY_GATE_STOPPED_OFF",flush=True)
                    finally:
                        if target is not None:archive(op,target,ip,proof,e,lines,observed,success)
        need(success);print("CORRECTED_SINGLE_AUTH_SUCCEEDED_NO_TOKEN_NO_TREE_OFF",flush=True)
    finally:os.close(parent)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORRECTED_AUTH_ONLY_OPERATOR_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            if len(sys.argv)==7 and sys.argv[1]=="--relay":serve(*sys.argv[2:])
            elif (len(sys.argv)==16 and sys.argv[1]=="--check-host") or (len(sys.argv)==21 and sys.argv[1]=="--execute"):execute(*sys.argv[1:])
            else:raise ValueError("HOLD")
        except BaseException:print("CORRECTED_AUTH_ONLY_HOLD_NO_RETRY_RETAIN_EVIDENCE",flush=True);raise SystemExit(78) from None
