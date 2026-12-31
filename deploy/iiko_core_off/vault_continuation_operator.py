"""Owner-confirmed continuation operator. Default OFF; no reset/new grant.
Exact existing installer and independently pinned historical proof only.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import stat
import subprocess as sp
import sys
import time
from datetime import datetime,timezone,timedelta
from uuid import uuid4,UUID

UID=10011
REFRESH_SHA="fbd162666c6dc74423052b3779d8989be21dbc77e9dfca798b04fa7cbb80a407"
SOURCE_PINS={
 "credential_vault_operator.py":"06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0",
 "diagnose_identity_ledger.py":"003f4a6cbe5216f930c5fb44858a4b14ab547a4c06f1bb5d1dfa5fd914c7f426",
 "identity_phase_diagnostics.py":"4b4274f4f396aec6f66a292a4b5bbfb2ddf08053dc09f6e470f550471c9f4fa2",
 "identity_continuation_fixture.py":"90d804a7c7e16e04549ef77117ec8abd46e76f4ab38e2436f10c18616f44339a",
 "vault_continuation_client.py":"0bb6d412aef543363bedcb4134b8f0606d20c82bb22677dab1f2e2c69b9870ed"}
AUTH="/api/v2/access_token"
TREE="/api/inventory/v2/organizations/tree"
ANSWER="ALLOW TWO FRESH IIKO CALLS"
PROMPT=("Owner: confirm scope on the existing WOKKER app, same one control restaurant, no known "
        "other key clients, and use of the already provisioned encrypted existing credentials "
        "only for two NEW metadata requests (auth and exact point ID), unknown remaining quota. "
        "No reset/replay, no data report, no publication, stop on any error. "
        "Type ALLOW TWO FRESH IIKO CALLS: ")
PHRASE="FRESH_INDEPENDENT_FENCE_AND_OFFICIAL_POLICY_REVIEWED"
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}

def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(s):u=UUID(s);need(str(u)==s and u.int!=0);return s
def path(v):
    p=Path(v);need(p.is_absolute() and p.resolve()==p and p!=Path("/") and "," not in str(p));return p
def utc(v):
    t=datetime.fromisoformat(v);need(t.utcoffset()==timedelta(0));return t
def now():return datetime.now(timezone.utc)
def encoded(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def decode(raw):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(raw,object_pairs_hook=pairs)

def private(p,owner=0,expected=None,maxsize=65536):
    p=path(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid==m.st_gid==owner and m.st_nlink==1
             and stat.S_IMODE(m.st_mode) in (0o400,0o600) and 0<m.st_size<=maxsize)
        b=f.read(maxsize+1)
    need(0<len(b)<=maxsize and (expected is None or sha(b)==pin(expected)));return b

def put(p,b,owner=0,mode=0o600):
    if not isinstance(b,bytes):b=encoded(b)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:
        os.fchown(w.fileno(),owner,owner);os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
    return sha(b)
def module(p,h):
    p=path(p);s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin(h))
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def sources(src):
    src=path(src);need(src.stat().st_uid==0 and stat.S_IMODE(src.stat().st_mode) in (0o555,0o755)
                       and set(x.name for x in src.iterdir())==set(SOURCE_PINS))
    for n,h in SOURCE_PINS.items():
        p=src/n;s=p.lstat()
        need(stat.S_ISREG(s.st_mode) and p.resolve()==p and s.st_uid==0 and not s.st_mode&0o022
             and stat.S_IMODE(s.st_mode) in (0o444,0o644) and s.st_nlink==1 and sha(p.read_bytes())==h)
    return src
def output(*args,inp=None,timeout=60):
    p=sp.run([str(x) for x in args],env=ENV,input=inp,stdout=sp.PIPE,stderr=sp.PIPE,timeout=timeout)
    need(p.returncode==0);return p.stdout
def owner_authorize(oldpin,storepin):
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        out.write(PROMPT);out.flush();need(tty.readline(128).strip()==ANSWER)
    return dict(checked_at=now().isoformat(),prior_arm_sha256=oldpin,storage_receipt_sha256=storepin,
                prompt_sha256=sha(PROMPT.encode()),owner_authorized_existing_scope_two_new_stored_use=True)
def freshness(c,cut,doc):
    t=now()
    need(all(timedelta(0)<=t-v<timedelta(minutes=5) for v in (utc(cut),utc(doc)))
         and utc(c["quiet_since"])+timedelta(hours=1)<=t<utc(c["fence_until"]))
def old_records(old,arm):
    rec={}
    for k in ("cutover","authority","provider","gate","consent"):
        ref=arm[k];need(ref["path"]=="/qualification/"+k+".json")
        d=decode(private(old/(k+".json"),UID,ref["sha256"]))
        need(d["account"]==arm["account"] and d["revision"]==arm["revision"]);rec[k]=d
    need(all(rec["consent"][k+"_sha"]==arm[k]["sha256"] for k in ("cutover","authority","provider","gate")))
    need(rec["provider"]["exact_paths"]==[AUTH,TREE] and rec["provider"]["max_calls"]==2
         and tuple(rec["provider"][k] for k in ("account_seconds","bucket_seconds","lease_seconds","ledger_limit"))==(2,600,60,1000))
    return rec
def storage(v,c,luks,arm_pin,fp_pin):
    fd=v.vault_fd(c["vault"],luks)
    try:
        p=path(Path(c["vault"])/v.TARGET);s=p.stat()
        need(s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o750 and s.st_dev==os.fstat(fd).st_dev
             and {x.name for x in p.iterdir()}=={"credentials.json","receipt.json"})
        receipt=private(p/"receipt.json");d=decode(receipt)
        need(d["version"]==1 and d["action"]=="owner_one_time_encrypted_credential_storage_only"
             and d["prior_arm_sha256"]==arm_pin and d["prior_fingerprint_sha256"]==fp_pin
             and d["explicit_owner_storage_consent"] is True and d["provider_calls"]==d["grants_created"]==0
             and d["prompt_sha256"]==sha(v.PROMPT.encode()) and utc(d["approved_at"])<=now())
        f=p/"credentials.json";s=f.lstat()
        need(f.resolve()==f and stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==UID and s.st_nlink==1
             and stat.S_IMODE(s.st_mode)==0o400 and s.st_dev==os.fstat(fd).st_dev and 0<s.st_size<=16384)
        # Host root never reads the credential bundle. Only collector binds it.
        return f,(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns),sha(receipt)
    finally:os.close(fd)

def installed(r,c):
    m=r.stage_module(c["stage_helper"]);w=path(c["work"])
    m.source(path(c["bridge"]),False)
    need(output("git","-C",w/"source","rev-parse","HEAD").decode().strip()==m.REV
         and not output("git","-C",w/"source","status","--porcelain","--untracked-files=no")
         and not (w/"kit/empty.env").read_bytes())
    def docker(*a,**kw):return output("docker","--config",w/"cli","--host=unix:///var/run/docker.sock",*a,**kw)
    def eng(*a,**kw):return docker(*a,**kw).decode().strip()
    def stack(*a,**kw):return docker("compose","-p",m.PROJECT,"--env-file",w/"kit/empty.env","-f",w/"kit/compose.json",*a,**kw)
    need(eng("version","--format","{{.Server.Version}}")=="26.1.5+dfsg1"
         and eng("compose","version","--short").removeprefix("v")=="2.26.1-4" and not eng("ps","-aq"))
    ids=decode((w/"kit/images.json").read_bytes())
    m.config_check(w,ids,decode((w/"kit/compose.json").read_bytes()),decode(stack("--profile","off","config","--format","json")))
    for role,ident in ids.items():need(eng("image","inspect","-f","{{.Id}}",f"{m.PROJECT}/{role}:{m.REV}")==ident)
    data=path(Path(c["vault"])/"iiko-admission-off/ledger")
    need(data.stat().st_uid==999 and (data/"PG_VERSION").read_text().strip()=="17"
         and (data/".gate-installed").read_text().strip()=="wokker-iiko-off-v1" and data.stat().st_dev==Path(c["vault"]).stat().st_dev)
    vols={x["Name"]:x for x in decode(docker("volume","inspect",m.DATA,m.SOCKET))}
    need(all(v["Driver"]=="local" and v["Scope"]=="local" and v["Labels"]["wokker.iiko.off"]==m.REV for v in vols.values()))
    need(vols[m.DATA]["Options"]=={"type":"none","o":"bind","device":str(data)}
      and vols[m.SOCKET]["Options"]=={"type":"tmpfs","device":"tmpfs","o":"uid=999,gid=999,mode=0755,size=16m,nosuid,nodev,noexec"})
    return m,ids,docker,eng,stack

def snapshot(diag,stack,oid,arm,fp,prior):
    need(type(oid) is int and oid>0)
    def query(sql):
        return stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql",
                     "-d","wokker_iiko_qualification","-v","expected_oid="+str(oid),inp=sql.encode(),timeout=20)
    # First exact sanitized previous evidence independent of row digests.
    d=diag.validate(decode(query(diag.SQL)))
    need(dict(classification=diag.category(d),**d)==prior
         and prior["classification"]=="AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD")
    account,revision=uid(arm["account"]),uid(arm["revision"]);fingerprint=pin(fp["credential_fingerprint"])
    # Full private hashes are calculated entirely inside PG with same settings
    # and expressions as #992. No raw UUID/HMAC ever returned by this query.
    sql=f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
SELECT current_database()='wokker_iiko_qualification' AND current_user='postgres'
 AND inet_server_addr() IS NULL AND current_setting('listen_addresses')=''
 AND current_setting('server_version_num')='170012'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_oid'
 AND current_setting('transaction_read_only')='on' AS qualified \\gset
\\if :qualified
 SELECT jsonb_build_object(
 'same', (SELECT count(*)=1 AND bool_and(account='{account}'::uuid AND revision='{revision}'::uuid
   AND credential_fingerprint='{fingerprint}' AND active AND owner_verified AND shared_verified
   AND owner IS NULL AND request IS NULL AND lease_until IS NULL AND NOT held
   AND account_seconds=2 AND bucket_seconds=600 AND lease_seconds=60 AND ledger_limit=1000
   AND not_before<=clock_timestamp()) FROM wokker_iiko_admission.account),
 'cooldown', (SELECT count(*)=4 AND bool_and(not_before<=clock_timestamp()) FROM wokker_iiko_admission.method),
 'prior', (SELECT encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex') FROM wokker_iiko_admission.attempt a),
 'snapshot', encode(sha256(convert_to(jsonb_build_object(
   'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
   'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
   'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
 )::text,'UTF8')),'hex')
 );
\\endif
ROLLBACK;
"""
    value=decode(query(sql));need(set(value)=={"same","cooldown","prior","snapshot"}
                                and value["same"] is True and value["cooldown"] is True)
    for k in ("prior","snapshot"):pin(value[k])
    need(dict(classification=diag.category(d),**diag.validate(decode(query(diag.SQL))))==prior)
    return value

def final_snapshot(stack,oid,arm,fp,prior_digest,expected):
    account,revision=uid(arm["account"]),uid(arm["revision"]);fingerprint=pin(fp["credential_fingerprint"])
    prior_digest,expected=pin(prior_digest),pin(expected)
    sql=f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL DateStyle='ISO, YMD';
SELECT current_database()='wokker_iiko_qualification' AND current_user='postgres'
 AND inet_server_addr() IS NULL AND current_setting('listen_addresses')=''
 AND current_setting('server_version_num')='170012'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_oid'
 AND current_setting('transaction_read_only')='on' AS qualified \\gset
\\if :qualified
 SELECT jsonb_build_object(
 'same', (SELECT count(*)=1 AND bool_and(account='{account}'::uuid AND revision='{revision}'::uuid
   AND credential_fingerprint='{fingerprint}' AND active AND owner_verified AND shared_verified
   AND owner IS NULL AND request IS NULL AND lease_until IS NULL AND NOT held
   AND account_seconds=2 AND bucket_seconds=600 AND lease_seconds=60 AND ledger_limit=1000)
   FROM wokker_iiko_admission.account),
 'prior', (SELECT count(*)=1 FROM wokker_iiko_admission.attempt a
   WHERE encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex')='{prior_digest}'),
 'three', (SELECT count(*)=3 AND count(*) FILTER(WHERE method='{AUTH}')=2
   AND count(*) FILTER(WHERE method='{TREE}')=1
   AND bool_and(state='complete' AND NOT limited_recorded AND lane='sales' AND account='{account}'::uuid)
   FROM wokker_iiko_admission.attempt),
 'snapshot', encode(sha256(convert_to(jsonb_build_object(
   'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
   'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
   'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
 )::text,'UTF8')),'hex')
 );
\\endif
ROLLBACK;
"""
    value=decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql",
                     "-d","wokker_iiko_qualification","-v","expected_oid="+str(oid),inp=sql.encode(),timeout=20))
    need(value==dict(same=True,prior=True,three=True,snapshot=expected))

def new_proof(r,c,old,oldarm,rec,fp,diag,prior,prior_raw,oldpin,storepin,cut,cutpin,doc,docpin,owner,stack,docker,m,ids):
    name="wokker-cont-"+uuid4().hex[:12]
    proof=Path("/dev/shm")/name;e=proof.with_name(name+"-evidence")
    proof.mkdir(mode=0o700);os.chown(proof,UID,UID);proof.chmod(0o700)
    for n in ("binding","fingerprint.json"):put(proof/n,private(old/n,UID),UID)
    raw=output("/usr/bin/python3","-I","-B",c["local_helper"],"--local",c["vault"],c["port"],c["oid"],c["system"],c["name"],c["key"],proof,e,timeout=90)
    need(raw.strip().endswith(b"LOCAL_EVIDENCE_READY_NO_PROVIDER_NO_GRANT"))
    cardraw=private(e/"card.json");card=decode(cardraw);cardproof=decode(private(e/"card-proof.json"))
    cap=decode(private(e/"ca-proof.json"));dns=decode(private(e/"dns-proof.json"))
    need(card=={k:oldarm["card"][k] for k in ("key","name","code")}
         and oldarm["card"]["digest"]==sha(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode())
         and cardproof["card_sha256"]==sha(cardraw) and cardproof["readonly"] is True and cardproof["unique_active_nonoffice"] is True
         and cap["fingerprint_file_sha256"]==sha(private(proof/"fingerprint.json",UID))
         and cap["local_extra_roots"] is False and cap["ca_sha256"]==sha((proof/"provider-ca.pem").read_bytes())
         and dns["host"]=="api-ru.iiko.services" and dns["port"]==443 and dns["dns_only"] is True)
    sys.path.insert(0,str(path(c["bridge"])))
    from private_tls_bridge import safe_ip
    ip=safe_ip(dns["selected_ipv4"])
    oid=rec["gate"]["database_oid"]
    snapshot_result=snapshot(diag,stack,oid,oldarm,fp,prior)
    seen=now()
    s=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
         "--user","10011:10011","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
         "--entrypoint","stat",ids["collector"],"-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
    device,inode,socket_uid=map(int,s.decode().strip().split("|"));need(device>0 and inode>0 and socket_uid==999)
    ownerpin=put(e/"owner-continuation.json",owner)
    fresh_times=[utc(x) for x in (cut,doc,owner["checked_at"],cardproof["checked_at"],cap["checked_at"],dns["checked_at"],seen.isoformat())]
    t=now();need(all(timedelta(0)<=t-v<timedelta(minutes=5) for v in fresh_times))
    expiry=min([v+timedelta(minutes=5) for v in fresh_times]+[utc(c["fence_until"])])
    need(t+timedelta(seconds=80)<expiry)
    end=expiry.isoformat();common=dict(account=oldarm["account"],revision=oldarm["revision"],expires_at=end)
    def save(n,obj):return dict(path="/qualification/"+n+".json",sha256=put(proof/(n+".json"),obj,UID))
    prior_meta=dict(checked_at=seen.isoformat(),prior_arm_sha256=oldpin,original_diagnostic_sha256=sha(prior_raw),
         prior_attempt_sha256=snapshot_result["prior"],initial_snapshot_sha256=snapshot_result["snapshot"],
         gate_socket=[device,inode,socket_uid],database_oid=oid,readonly=True,same_grant=True,cooldown_elapsed=True)
    prior_evidence=put(e/"private-prior-proof.json",prior_meta)
    values={}
    values["cutover"]=dict(rec["cutover"],**common,checked_at=cut,evidence_sha256=cutpin)
    values["authority"]=dict(rec["authority"],**common,checked_at=owner["checked_at"],
         evidence_sha256=sha(encoded(dict(owner_sha256=ownerpin,card_proof_sha256=sha(private(e/"card-proof.json"))))))
    values["provider"]=dict(rec["provider"],**common,checked_at=doc,ca_sha256=cap["ca_sha256"],
         evidence_sha256=sha(encoded(dict(official_policy_sha256=docpin,ca_sha256=sha(private(e/"ca-proof.json")),dns_sha256=sha(private(e/"dns-proof.json"))))))
    values["gate"]=dict(rec["gate"],**common,checked_at=seen.isoformat(),device=device,inode=inode,owner_uid=socket_uid,evidence_sha256=prior_evidence)
    refs={k:save(k,value) for k,value in values.items()}
    consent=dict(rec["consent"],**common,checked_at=owner["checked_at"])
    consent.update({k+"_sha":v["sha256"] for k,v in refs.items()})
    refs["consent"]=save("consent",consent)
    base=dict(oldarm,expires_at=end,**refs)
    basepin=put(proof/"manifest.json",base,UID)
    dgsha=put(proof/"prior-safe-diagnostic.json",prior_raw,UID)
    dgref=dict(path="/qualification/prior-safe-diagnostic.json",sha256=dgsha)
    pre=save("prior-review",dict(common,checked_at=seen.isoformat(),diagnostic_sha256=dgsha,
             prior_attempt_sha256=snapshot_result["prior"],initial_snapshot_sha256=snapshot_result["snapshot"],
             **fp,prior_method=AUTH,prior_state="complete",prior_limited_recorded=False,immutable_existing_grant=True,no_reset=True,evidence_sha256=prior_evidence))
    cs=save("continuation-consent",dict(common,checked_at=owner["checked_at"],base_sha=basepin,prior_sha=pre["sha256"],
          diagnostic_sha=dgsha,max_new_calls=2,approved_one_shot=True,immutable_prior=True,no_reset=True,no_retry=True,
          two_call_residual_risk_accepted=True,trusted_tty=True,no_screen_recording=True))
    cp=put(proof/"continuation.json",dict(version=1,mode="one_prior_auth_complete_two_new_reads",expires_at=end,
             base=dict(path="/qualification/manifest.json",sha256=basepin),prior=pre,diagnostic=dgref,consent=cs),UID)
    up=put(proof/"stored-use.json",dict(common,checked_at=owner["checked_at"],continuation_sha256=cp,storage_receipt_sha256=storepin,
             owner_approved_stored_values_once=True,no_retry=True,no_new_grant=True,no_reset=True),UID)
    op=put(proof/"relay-order.json",dict(version=1,host="api-ru.iiko.services",port=443,ipv4=ip,
             arm_sha256=basepin,expires_at=end,max_connections=2),0,0o400)
    print("CONTINUATION_FRESH_LOCAL_PROOFS_SAME_GRANT_PRIOR_PINNED_NO_PROVIDER",flush=True)
    return proof,e,cp,up,op,expiry,snapshot_result

def client(c,m,ids,src,proof,cred,cp,up,mode,name,egress=None):
    w=path(c["work"])
    args=["docker","--config",str(w/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","--name",name,"--pull","never",
       "--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true","--user","10011:10011",
       "--cpus","1","--memory","512m","--memory-swap","512m","--pids-limit","64","--ulimit","core=0:0","--log-driver","none",
       "--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
       "--mount",f"type=bind,src={proof},dst=/qualification","--mount",f"type=bind,src={c['bridge']},dst=/bridge,readonly",
       "--mount",f"type=bind,src={src},dst=/continuation,readonly","--mount",f"type=bind,src={cred},dst=/vault/credentials.json,readonly"]
    if egress:args+=["--mount",f"type=bind,src={egress},dst=/egress,readonly"]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/continuation/vault_continuation_client.py",mode,cp,up]
    p=sp.run(args,env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,timeout=85 if egress else 30)
    # Client emits strictly enumerated phase markers; stderr (libpq
    # warnings etc.) is intentionally not displayed or retained.
    lines=p.stdout.splitlines()
    for b in lines:
        need(re.fullmatch(rb"(CONTINUATION_VAULT_MATCH_AND_ONE_PRIOR_GATE_OK_NO_PROVIDER|CONTINUATION_LOCAL_PROOF_HOLD_NO_RETRY|CONTINUATION_PHASE [A-Z0-9_ ]{1,1000}|CONTINUATION_VAULT_TWO_NEW_MATCH_STAGED_NO_REPORT [a-f0-9]{64})",b))
        print(b.decode(),flush=True)
    if p.returncode==0:
        if mode=="--preflight":need(lines==[b"CONTINUATION_VAULT_MATCH_AND_ONE_PRIOR_GATE_OK_NO_PROVIDER"])
        else:need(len(lines)==2 and lines[0].startswith(b"CONTINUATION_PHASE ") and b"IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED" in lines[0]
                  and lines[1].startswith(b"CONTINUATION_VAULT_TWO_NEW_MATCH_STAGED_NO_REPORT "))
    return p.returncode

def check_host(refresh,cfg,cfgpin,src,old,oldpin,fppin,diagpath,diagpin,luks):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    src=sources(src);r=module(refresh,REFRESH_SHA);c=r.config(cfg,cfgpin)
    v=module(src/"credential_vault_operator.py",SOURCE_PINS["credential_vault_operator.py"])
    old=path(old);arm,fp,_=v.read_proof(old,pin(oldpin),pin(fppin));rec=old_records(old,arm)
    prior=decode(private(diagpath,expected=diagpin))
    need(prior["classification"]=="AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD")
    storage(v,c,luks,oldpin,fppin);installed(r,c)
    need(rec["cutover"]["legacy_deploy_sha"]==c["legacy_sha"])
    print("CONTINUATION_HOST_EXACT_OFF_VAULT_PRIOR_PROOF_MATCHED_NO_PROVIDER_NO_DATABASE",flush=True)

def execute(refresh,cfg,cfgpin,src,old,oldpin,fppin,diagpath,diagpin,luks,cut,cutpin,doc,docpin,phrase):
    need(phrase==PHRASE and os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    src=sources(src);r=module(refresh,REFRESH_SHA);c=r.config(cfg,cfgpin)
    v=module(src/"credential_vault_operator.py",SOURCE_PINS["credential_vault_operator.py"])
    diag=module(src/"diagnose_identity_ledger.py",SOURCE_PINS["diagnose_identity_ledger.py"])
    old=path(old);arm,fp,_=v.read_proof(old,pin(oldpin),pin(fppin));rec=old_records(old,arm)
    prior_raw=private(diagpath,expected=diagpin);prior=decode(prior_raw)
    need(prior["classification"]=="AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD")
    cred,credidentity,storepin=storage(v,c,luks,oldpin,fppin)
    need(rec["cutover"]["legacy_deploy_sha"]==c["legacy_sha"] and rec["cutover"]["quiet_since"]==c["quiet_since"]
         and rec["cutover"]["fence_until"]==c["fence_until"])
    freshness(c,cut,doc);pin(cutpin);pin(docpin)
    m,ids,docker,eng,stack=installed(r,c)
    owner=owner_authorize(oldpin,storepin)
    freshness(c,cut,doc)
    started=False;relay=None;egress=None;container="wokker-cont-one-shot-"+uuid4().hex[:10]
    gate_cid=None
    try:
        started=True
        stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
        fresh=dict(c);fresh.pop("ledger_cid",None)
        _,_,gate_cid,_,_=r.setup_gate(fresh)
        proof,e,cp,up,op,expiry,q=new_proof(r,fresh,old,arm,rec,fp,diag,prior,prior_raw,oldpin,storepin,cut,cutpin,doc,docpin,owner,stack,docker,m,ids)
        need(snapshot(diag,stack,rec["gate"]["database_oid"],arm,fp,prior)==q)
        s=cred.lstat();need((s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)==credidentity)
        need(client(fresh,m,ids,src,proof,cred,cp,up,"--preflight",container)==0)
        need(now()+timedelta(seconds=75)<expiry)
        egress=e.with_name(e.name+"-egress");egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
        log=e/"relay.log";fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as out:
            relay=sp.Popen(["/usr/bin/python3","-I","-B",str(path(c["bridge"])/"private_tls_bridge.py"),"--relay",
               str(proof/"relay-order.json"),op,str(proof),str(egress)],env=ENV,stdin=sp.DEVNULL,stdout=out,stderr=out)
            for _ in range(100):
                if b"PRIVATE_TLS_RELAY_READY" in log.read_bytes():break
                need(relay.poll() is None);time.sleep(.1)
            else:raise ValueError("HOLD")
            need(client(fresh,m,ids,src,proof,cred,cp,up,"--armed",container,egress)==0)
            need(relay.wait(timeout=5)==0 and b"PRIVATE_TLS_RELAY_TWO_STREAMS_CLOSED" in log.read_bytes())
        result=decode(private(proof/"stage/identity-continuation.json",UID))
        need(result["format"]=="IDENTITY_CONTINUATION_NOT_PUBLISHED" and result["arm_sha256"]==cp
             and result["prior_attempt_sha256"]==q["prior"] and result["account"]==arm["account"]
             and result["revision"]==arm["revision"] and result["mapping"]==arm["card"]["digest"] and uid(result["department"]))
        final_snapshot(stack,rec["gate"]["database_oid"],arm,fp,q["prior"],result["final_ledger_sha256"])
        print("CONTINUATION_TWO_NEW_EXACT_THREE_TOTAL_PRIOR_IMMUTABLE_NOT_PUBLISHED",flush=True)
    finally:
        try:
            if relay is not None and relay.poll() is None:relay.terminate();relay.wait(timeout=5)
            if egress is not None:
                sock=egress/"https.sock"
                if sock.exists():need(stat.S_ISSOCK(sock.lstat().st_mode));sock.unlink()
                egress.rmdir()
        finally:
            if started:
                # Remove only our exact named collector if interrupted; never
                # remove a volume, clear a held lease, reset or re-create a grant.
                try:
                    rows=eng("ps","-aq","--filter","name=^/"+container+"$")
                    if rows:
                        row,=decode(docker("inspect",rows))
                        need(row["Name"]=="/"+container and row["Image"]==ids["collector"] and not row["HostConfig"]["Privileged"])
                        docker("rm","-f",rows)
                    gate_cid=gate_cid or stack("ps","-q","ledger").decode().strip()
                    if gate_cid:
                        row,=decode(docker("inspect",gate_cid))
                        need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                        stack("stop","--timeout","30","ledger")
                        need(eng("inspect","-f","{{.State.ExitCode}}",gate_cid)=="0")
                        stack("down")
                    need(not eng("ps","-aq"))
                    print("CONTINUATION_DEDICATED_GATE_STOPPED_ALL_EVIDENCE_RETAINED",flush=True)
                except BaseException:print("CONTINUATION_CLEANUP_UNVERIFIED_HOLD",flush=True);raise

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("IDENTITY_CONTINUATION_OPERATOR_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            if len(sys.argv)==12 and sys.argv[1]=="--check-host":check_host(*sys.argv[2:])
            else:
                need(len(sys.argv)==17 and sys.argv[1]=="--execute")
                execute(*sys.argv[2:])
        except BaseException:
            print("IDENTITY_CONTINUATION_OPERATOR_HOLD_NO_RETRY_RETAIN_EVIDENCE",flush=True);raise SystemExit(78) from None
