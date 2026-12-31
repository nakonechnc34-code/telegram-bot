"""Owner-approved alternate two-prior identity requests OFF.
Same amended account, read-only qualification, no reset/new grant/report.
"""
import ctypes
from datetime import datetime,timezone,timedelta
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
from uuid import UUID,uuid4

OP_SHA="6fbbbb6991f110b01bd1b57f348fc63a9209c033fa8f8e4063b1e5fa6e141c68"
DIAG_SHA="7c50faa9b40faf5dbc6f41de8c62eb06273de2293f5c2564f0464c41eb4018dd"
AMEND_SHA="010198386ce4d94ff81a1d10d22b1088255bb0564fec220a73aa76ef4fe31b6e"
SOURCES={"alternate_two_prior.py":"c5823ca381e5afa3c353e0c488b30e25714f3c2f858527a7f41e90b753fceab6",
         "alternate_request_client.py":"a50df517e6613c5a999d4f9f3f4e41b5888e4bd19b5d304f1ecf18c531029cda"}
UID=10011
TARGET="iiko-alternative-request-evidence"
STAGE=".iiko-alt-request-stage-"
ANSWER="ALLOW TWO ALTERNATE METADATA CALLS"
PROMPT=("Owner: explicitly authorize use of the already prepared alternative existing app pair "
        "and the same company API key, after verified same-account amendment. Scope: one approved "
        "restaurant, maximum two NEW requests (auth and its exact identity), unknown remaining "
        "rate capacity, all known other callers fenced, no retry/reset/report/publication or "
        "scheduler. Type ALLOW TWO ALTERNATE METADATA CALLS: ")
PHRASE="FRESH_INDEPENDENT_FENCE_AND_OFFICIAL_POLICY_REVIEWED"
AUTH="/api/v2/access_token"
TREE="/api/inventory/v2/organizations/tree"
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}

def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(s):u=UUID(s);need(str(u)==s and u.int!=0);return s
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def encoded(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/") and "," not in str(p));return p
def utc(v):d=datetime.fromisoformat(v);need(d.utcoffset()==timedelta(0));return d
def now():return datetime.now(timezone.utc)
def module(p,h):
    p=canonical(p);s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin(h))
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def source_dir(p):
    p=canonical(p);need(p.stat().st_uid==0 and stat.S_IMODE(p.stat().st_mode) in (0o555,0o755)
                  and {x.name for x in p.iterdir()}==set(SOURCES))
    for n,h in SOURCES.items():
        f=p/n;s=f.lstat();need(f.resolve()==f and stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode) in (0o444,0o644)
          and s.st_nlink==1 and sha(f.read_bytes())==h)
    return p
def directory(p,owner,group,mode):
    p=canonical(p);s=p.stat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==owner and s.st_gid==group and stat.S_IMODE(s.st_mode)==mode);return p
def file_identity(p):
    s=p.lstat();need(p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o400 and s.st_nlink==1 and 0<s.st_size<=16384)
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns

def authorities(op,v,c,oldproof,oldpin,oldfp,authoritypin,luks):
    oldproof=canonical(oldproof)
    old,fp,_=v.read_proof(oldproof,pin(oldpin),pin(oldfp));rec=op.old_records(oldproof,old)
    root=canonical(c["vault"])
    authority=directory(root/"iiko-alternative-authority-evidence",0,0,0o700)
    need({x.name for x in authority.iterdir()}=={"intent.json","result.json","index.json"})
    idx=decode(op.private(authority/"index.json",0,authoritypin))
    need(idx["version"]==1 and idx["classification"]=="AMENDED_EXISTING_ACCOUNT_OFF")
    intent=decode(op.private(authority/"intent.json",0,idx["intent_sha256"]))
    ar=op.private(authority/"result.json",0,idx["result_sha256"]);a=decode(ar)
    need(a["classification"]=="SAME_ACCOUNT_AUTHORITY_AMENDED_OFF_NO_PROVIDER" and a["intent_sha256"]==idx["intent_sha256"]
         and a["account"]==old["account"]==intent["account"] and intent["old_revision"]==old["revision"] and a["new_revision"]==intent["new_revision"]
         and a["new_revision"]!=old["revision"] and a["new_credential_fingerprint"]==intent["new_credential_fingerprint"]
         and intent["old_credential_fingerprint"]==fp["credential_fingerprint"]
         and a["new_credential_fingerprint"]!=fp["credential_fingerprint"]
         and a["company_fingerprint"]==fp["company_fingerprint"]==intent["same_company_fingerprint"]
         and a["binding_sha256"]==fp["binding_sha256"]==intent["binding_sha256"]
         and a["before_snapshot_sha256"]==intent["before_snapshot_sha256"]
         and a["prior_attempt_sha256"]==intent["prior_attempt_sha256"] and a["second_attempt_sha256"]==intent["second_attempt_sha256"]
         and a["unchanged_components"]==intent["before_components"] and a["provider_calls"]==a["new_accounts"]==0
         and a["complete_auth_count"]==2 and a["tree_count"]==0 and intent["owner_consent"]["owner_authority_change_only"] is True)
    need(a["post400_index_sha256"]==intent["post400_index_sha256"] and a["alternate_receipt_sha256"]==intent["alternate_receipt_sha256"])
    post=directory(root/"iiko-auth400-evidence",0,0,0o700)
    postidx=decode(op.private(post/"index.json",0,a["post400_index_sha256"]))
    olddiag=decode(op.private(post/"two-auth-diagnostic.json",0,postidx["files"]["two-auth-diagnostic.json"]))
    need(olddiag["current_snapshot_sha256"]==a["before_snapshot_sha256"]
         and olddiag["old_prior_sha256"]==a["prior_attempt_sha256"] and olddiag["new_attempt_sha256"]==a["second_attempt_sha256"])
    original,oid,storagepin=op.storage(v,c,luks,oldpin,oldfp)
    alt=directory(root/"iiko-alternative-app-vault",0,UID,0o750)
    need({x.name for x in alt.iterdir()}=={"alternate-app.json","receipt.json"})
    pair=canonical(alt/"alternate-app.json");pid=file_identity(pair)
    alt_raw=op.private(alt/"receipt.json",0,a["alternate_receipt_sha256"]);altrec=decode(alt_raw)
    need(altrec["action"]=="owner_one_time_alternative_app_pair_prepared_off" and altrec["original_storage_receipt_sha256"]==storagepin
         and altrec["account"]==old["account"] and altrec["original_revision"]==old["revision"]
         and altrec["original_credential_fingerprint"]==fp["credential_fingerprint"]
         and altrec["alternative_credential_fingerprint"]==a["new_credential_fingerprint"]
         and altrec["company_fingerprint"]==fp["company_fingerprint"] and altrec["binding_sha256"]==fp["binding_sha256"]
         and altrec["same_company_key"] is True and altrec["owner_storage_consent"] is True)
    newfp=dict(fp,credential_fingerprint=pin(a["new_credential_fingerprint"]))
    newarm=dict(old,revision=uid(a["new_revision"]))
    return old,rec,fp,a,ar,alt_raw,newarm,newfp,original,oid,pair,pid

def owner(indexpin):
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        out.write(PROMPT);out.flush();need(tty.readline(128).strip()==ANSWER)
    return dict(checked_at=now().isoformat(),authority_index_sha256=indexpin,prompt_sha256=sha(PROMPT.encode()),
                owner_alternative_two_metadata_calls_once=True)

def current(diag,amend,stack,oid,newarm,newfp,a):
    q=diag.read_two_auth(stack,oid,newarm,newfp,a["prior_attempt_sha256"])
    facts=amend.components(stack,oid)
    need(q["snapshot"]==a["after_snapshot_sha256"] and q["new"]==a["second_attempt_sha256"] and facts==a["unchanged_components"])
    t=now()
    vals=[q["account_not_before_utc"],q["auth_not_before_utc"]]+[b["not_before_utc"] for b in facts["bucket_times"]]
    need(all(x=="-infinity" or utc(x)<=t for x in vals))
    return q

def prepare(op,diag,amend,c,oldproof,old,rec,a,ar,alt_raw,newarm,fp,authoritypin,cut,cutpin,doc,docpin,owner_e,stack,docker,m,ids):
    name="wokker-alt-run-"+uuid4().hex[:12];proof=Path("/dev/shm")/name;e=proof.with_name(name+"-evidence")
    proof.mkdir(mode=0o700);os.chown(proof,UID,UID);proof.chmod(0o700)
    op.put(proof/"binding",op.private(Path(oldproof)/"binding",UID),UID)
    op.put(proof/"fingerprint.json",fp,UID)
    raw=op.output("/usr/bin/python3","-I","-B",c["local_helper"],"--local",c["vault"],c["port"],c["oid"],c["system"],c["name"],c["key"],proof,e,timeout=90)
    need(raw.strip().endswith(b"LOCAL_EVIDENCE_READY_NO_PROVIDER_NO_GRANT"))
    cardraw=op.private(e/"card.json");card=decode(cardraw);cardproof=decode(op.private(e/"card-proof.json"))
    cap=decode(op.private(e/"ca-proof.json"));dns=decode(op.private(e/"dns-proof.json"))
    need(card=={k:old["card"][k] for k in ("key","name","code")}
         and old["card"]["digest"]==sha(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode())
         and cardproof["card_sha256"]==sha(cardraw) and cardproof["readonly"] is True and cardproof["unique_active_nonoffice"] is True
         and cap["fingerprint_file_sha256"]==sha(op.private(proof/"fingerprint.json",UID))
         and cap["local_extra_roots"] is False and cap["ca_sha256"]==sha((proof/"provider-ca.pem").read_bytes())
         and dns["host"]=="api-ru.iiko.services" and dns["port"]==443 and dns["dns_only"] is True)
    sys.path.insert(0,str(canonical(c["bridge"])))
    from private_tls_bridge import safe_ip
    ip=safe_ip(dns["selected_ipv4"])
    oid=rec["gate"]["database_oid"];q=current(diag,amend,stack,oid,newarm,fp,a);seen=now()
    s=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
         "--user","10011:10011","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
         "--entrypoint","stat",ids["collector"],"-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
    device,inode,socket_uid=map(int,s.decode().strip().split("|"));need(device>0 and inode>0 and socket_uid==999)
    ownerpin=op.put(e/"owner-alternate.json",owner_e)
    times=[utc(x) for x in (cut,doc,owner_e["checked_at"],cardproof["checked_at"],cap["checked_at"],dns["checked_at"],seen.isoformat())]
    t=now();need(all(timedelta(0)<=t-v<timedelta(minutes=5) for v in times))
    expiry=min([v+timedelta(minutes=5) for v in times]+[utc(c["fence_until"])]);need(t+timedelta(seconds=80)<expiry)
    end=expiry.isoformat();common=dict(account=newarm["account"],revision=newarm["revision"],expires_at=end)
    def save(n,obj):return dict(path="/qualification/"+n+".json",sha256=op.put(proof/(n+".json"),obj,UID))
    pe=op.put(e/"private-amended-prior-proof.json",dict(checked_at=seen.isoformat(),authority_index_sha256=authoritypin,
              prior_attempt_sha256=a["prior_attempt_sha256"],second_attempt_sha256=a["second_attempt_sha256"],current_snapshot_sha256=q["snapshot"],
              gate_socket=[device,inode,socket_uid],database_oid=oid,same_company_account=True,cooldown_elapsed=True,readonly=True))
    values={}
    values["cutover"]=dict(rec["cutover"],**common,checked_at=cut,evidence_sha256=cutpin)
    values["authority"]=dict(rec["authority"],**common,checked_at=owner_e["checked_at"],
         evidence_sha256=sha(encoded(dict(owner_sha256=ownerpin,card_proof_sha256=sha(op.private(e/"card-proof.json")),
                                         amended_authority_sha256=sha(ar),alternate_receipt_sha256=sha(alt_raw)))))
    values["authority"].update(fp)
    values["provider"]=dict(rec["provider"],**common,checked_at=doc,ca_sha256=cap["ca_sha256"],
        evidence_sha256=sha(encoded(dict(official_policy_sha256=docpin,ca_sha256=sha(op.private(e/"ca-proof.json")),dns_sha256=sha(op.private(e/"dns-proof.json"))))))
    values["gate"]=dict(rec["gate"],**common,checked_at=seen.isoformat(),device=device,inode=inode,owner_uid=socket_uid,evidence_sha256=pe)
    refs={k:save(k,val) for k,val in values.items()}
    consent=dict(rec["consent"],**common,checked_at=owner_e["checked_at"]);consent.update({k+"_sha":v["sha256"] for k,v in refs.items()})
    refs["consent"]=save("consent",consent)
    base=dict(newarm,expires_at=end,**refs)
    basepin=op.put(proof/"manifest.json",base,UID)
    aref=save("authority-result",ar);altref=save("alternative-receipt",alt_raw)
    pref=save("prior-review",dict(common,checked_at=seen.isoformat(),authority_result_sha=aref["sha256"],
          alternative_receipt_sha=altref["sha256"],authority_index_sha=authoritypin,
          prior_attempt_sha256=a["prior_attempt_sha256"],second_attempt_sha256=a["second_attempt_sha256"],
          current_snapshot_sha256=q["snapshot"],immutable_two_prior=True,same_company_account=True,no_reset=True,evidence_sha256=pe))
    cref=save("alternative-consent",dict(common,checked_at=owner_e["checked_at"],base_sha=basepin,prior_sha=pref["sha256"],
           authority_sha=aref["sha256"],alternative_sha=altref["sha256"],max_new_calls=2,owner_approved_alternative_stored_pair=True,
           one_shot=True,same_company_account=True,no_reset=True,no_retry=True,no_reports=True,no_publication=True,unknown_capacity_accepted=True,
           trusted_tty=True,no_screen_recording=True))
    rp=op.put(proof/"alternative-run.json",dict(version=1,mode="alternative_two_prior_two_new_reads",expires_at=end,
             base=dict(path="/qualification/manifest.json",sha256=basepin),prior=pref,authority=aref,alternative=altref,consent=cref),UID)
    order=op.put(proof/"relay-order.json",dict(version=1,host="api-ru.iiko.services",port=443,ipv4=ip,
             arm_sha256=basepin,expires_at=end,max_connections=2),0,0o400)
    print("ALTERNATE_FRESH_PROOFS_AMENDED_SAME_ACCOUNT_TWO_PRIOR_PINNED_NO_PROVIDER",flush=True)
    return proof,e,rp,order,expiry,q

def client(c,m,ids,src,altsrc,proof,original,pair,rp,mode,name,egress=None):
    w=canonical(c["work"])
    args=["docker","--config",str(w/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","--name",name,"--pull","never",
       "--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true","--user","10011:10011",
       "--cpus","1","--memory","512m","--memory-swap","512m","--pids-limit","64","--ulimit","core=0:0","--log-driver","none",
       "--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
       "--mount",f"type=bind,src={proof},dst=/qualification","--mount",f"type=bind,src={c['bridge']},dst=/bridge,readonly",
       "--mount",f"type=bind,src={src},dst=/continuation,readonly","--mount",f"type=bind,src={altsrc},dst=/alternate,readonly",
       "--mount",f"type=bind,src={original},dst=/vault/credentials.json,readonly",
       "--mount",f"type=bind,src={pair},dst=/alternative/alternate-app.json,readonly"]
    if egress:args+=["--mount",f"type=bind,src={egress},dst=/egress,readonly"]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/alternate/alternate_request_client.py",mode,rp]
    p=sp.run(args,env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,timeout=85 if egress else 30)
    lines=p.stdout.splitlines()
    for b in lines:
        need(re.fullmatch(rb"(ALTERNATE_TWO_PRIOR_VAULT_MATCH_GATE_OK_NO_PROVIDER|ALTERNATE_LOCAL_PROOF_HOLD_NO_RETRY|ALTERNATE_PHASE [A-Z0-9_ ]{1,1000}|ALTERNATE_TWO_NEW_MATCH_STAGED_NO_REPORT [a-f0-9]{64})",b))
        print(b.decode(),flush=True)
    if p.returncode==0:
        if mode=="--preflight":need(lines==[b"ALTERNATE_TWO_PRIOR_VAULT_MATCH_GATE_OK_NO_PROVIDER"])
        else:need(len(lines)==2 and lines[0].startswith(b"ALTERNATE_PHASE ") and b"IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED" in lines[0]
                  and lines[1].startswith(b"ALTERNATE_TWO_NEW_MATCH_STAGED_NO_REPORT "))
    return p.returncode,b"\n".join(lines)+b"\n"

def outcome(stack,oid,newarm,fp,a):
    account,revision=uid(newarm["account"]),uid(newarm["revision"]);fingerprint=pin(fp["credential_fingerprint"])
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
   AND account_seconds=2 AND bucket_seconds=600 AND lease_seconds=60 AND ledger_limit=1000)
   FROM wokker_iiko_admission.account),
 'held',(SELECT held FROM wokker_iiko_admission.account),
 'reserved',(SELECT owner IS NOT NULL OR request IS NOT NULL OR lease_until IS NOT NULL FROM wokker_iiko_admission.account),
 'attempts',(SELECT jsonb_agg(jsonb_build_object(
   'digest',encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex'),
   'method',method,'state',state,'limited_recorded',limited_recorded,'scope_ok',account='{account}'::uuid AND lane='sales'
 ) ORDER BY request) FROM wokker_iiko_admission.attempt t),
 'snapshot',encode(sha256(convert_to(jsonb_build_object(
  'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
  'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
  'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
 )::text,'UTF8')),'hex'),
 'account_not_before_utc',(SELECT not_before::text FROM wokker_iiko_admission.account),
 'auth_not_before_utc',(SELECT not_before::text FROM wokker_iiko_admission.method WHERE bucket='auth')
 );
\\endif
ROLLBACK;
"""
    value=decode(stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql",
                     "-d","wokker_iiko_qualification","-v","expected_oid="+str(oid),inp=sql.encode(),timeout=20))
    need(value["same"] is True and type(value["held"]) is bool and type(value["reserved"]) is bool)
    pin(value["snapshot"]);rows=value["attempts"];need(2<=len(rows)<=4)
    hashes={pin(a["prior_attempt_sha256"]),pin(a["second_attempt_sha256"])}
    prior={r["digest"]:r for r in rows if r["digest"] in hashes}
    need(set(prior)==hashes and all(r==dict(digest=k,method=AUTH,state="complete",limited_recorded=False,scope_ok=True) for k,r in prior.items()))
    new=[r for r in rows if r["digest"] not in hashes]
    need(all(r["scope_ok"] is True and r["method"] in (AUTH,TREE) and r["state"] in ("claimed","complete","limited","uncertain")
             and type(r["limited_recorded"]) is bool and pin(r["digest"]) for r in new))
    by={r["method"]:r for r in new};need(len(by)==len(new))
    if TREE in by:need(AUTH in by and by[AUTH]["state"]=="complete" and not by[AUTH]["limited_recorded"])
    return value

def archive(op,parent,vault,proof,e,lines,observed,success):
    # Only protected proof metadata, bounded private machine codes/correlation
    # ID and ledger hashes. No root stdout of raw body or UUID.
    need(TARGET not in os.listdir(parent) and not any(n.startswith(STAGE) for n in os.listdir(parent)))
    names=("manifest.json","fingerprint.json","cutover.json","authority.json","provider.json","gate.json","consent.json",
           "authority-result.json","alternative-receipt.json","prior-review.json","alternative-consent.json","alternative-run.json")
    files={"proof-"+n:op.private(proof/n,UID) for n in names}
    for n in ("owner-alternate.json","private-amended-prior-proof.json","card.json","card-proof.json","ca-proof.json","dns-proof.json"):
        files["evidence-"+n]=op.private(e/n,0)
    files["client-fixed-phase.txt"]=lines if lines else b"NO_CLIENT_OUTPUT_RETAIN_HOLD\n"
    files["dedicated-ledger-outcome.json"]=encoded(observed)
    for label in ("AUTH","TREE"):
        p=proof/"stage"/(label.lower()+"-error-metadata.json")
        if p.exists():
            b=op.private(p,UID);d=decode(b)
            need(set(d)=={"version","method","http_status","machine_code","correlation_id","capture"} and d["version"]==1 and d["method"]==label
                 and type(d["http_status"]) is int and 400<=d["http_status"]<=599
                 and d["machine_code"] in ("OTHER","AMBIGUOUS","INVALID_BODY_JSON_FORMAT","MODULE_ID_NOT_FOUND","ORGANIZATION_DENIED")
                 and d["capture"] in ("UNAVAILABLE","NOT_JSON_OR_ENCODING","SIZE_OR_LENGTH_HOLD","INVALID_JSON_SHAPE","PARSED_ALLOWLIST_ONLY"))
            if d["correlation_id"] is not None:uid(d["correlation_id"])
            files["private-"+p.name]=b
            print("ALTERNATE_"+label+"_ERROR_METADATA_PRIVATE_ARCHIVED "+d["machine_code"],flush=True)
    candidate=proof/"stage/identity-alternative.json"
    if candidate.exists() and success:files["private-identity-alternative.json"]=op.private(candidate,UID)
    stage=STAGE+uuid4().hex;os.mkdir(stage,0o700,dir_fd=parent);d=Path(vault)/stage
    try:
        index=encoded(dict(version=1,classification="ALTERNATE_MATCH_NOT_PUBLISHED" if success else "ALTERNATE_REQUEST_HOLD_NO_RETRY",
             files={n:sha(b) for n,b in files.items()},contains_no_binding_or_credentials_or_raw_provider_body=True))
        for n,b in files.items():op.put(d/n,b,0,0o400)
        op.put(d/"index.json",index,0,0o400)
        fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
        lib=ctypes.CDLL(None,use_errno=True);f=lib.renameat2
        f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
        need(f(parent,stage.encode(),parent,TARGET.encode(),1)==0);os.fsync(parent)
        print("ALTERNATE_PRIVATE_REQUEST_EVIDENCE_RETAINED "+sha(index),flush=True)
    finally:
        if d.exists():
            for n in d.iterdir():n.unlink()
            d.rmdir();os.fsync(parent)

def execute(mode,operator,refresh,cfg,cfgpin,src,altsrc,diag_script,amend_script,oldproof,oldpin,oldfp,authoritypin,luks,*fresh_args):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
         and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    op=module(operator,OP_SHA);diag=module(diag_script,DIAG_SHA);amend=module(amend_script,AMEND_SHA)
    src=op.sources(src);altsrc=source_dir(altsrc);r=op.module(refresh,op.REFRESH_SHA);c=r.config(cfg,cfgpin)
    v=op.module(src/"credential_vault_operator.py",op.SOURCE_PINS["credential_vault_operator.py"])
    parent=v.vault_fd(c["vault"],luks)
    try:
        need(TARGET not in os.listdir(parent) and not any(x.startswith(STAGE) for x in os.listdir(parent)))
        old,rec,oldfp_data,a,ar,alt_raw,newarm,fp,original,original_id,pair,pair_id=authorities(op,v,c,oldproof,oldpin,oldfp,pin(authoritypin),luks)
        m,ids,docker,eng,stack=op.installed(r,c)
        if mode=="--check-host":
            need(not fresh_args);print("ALTERNATE_HOST_AMENDED_ACCOUNT_EXACT_VAULTS_OFF_NO_PROVIDER_NO_DATABASE",flush=True);return
        need(mode=="--execute" and len(fresh_args)==5)
        cut,cutpin,doc,docpin,phrase=fresh_args
        need(phrase==PHRASE and rec["cutover"]["legacy_deploy_sha"]==c["legacy_sha"]
             and rec["cutover"]["quiet_since"]==c["quiet_since"] and rec["cutover"]["fence_until"]==c["fence_until"])
        op.freshness(c,cut,doc);pin(cutpin);pin(docpin)
        owner_e=owner(authoritypin);op.freshness(c,cut,doc)
        started=False;cid=None;relay=None;egress=None;attempted=False;success=False;proof=e=None;lines=b""
        observed=dict(verification="UNVERIFIED_RETAIN_HOLD")
        container="wokker-alt-one-shot-"+uuid4().hex[:10]
        try:
            started=True
            stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
            fresh=dict(c);fresh.pop("ledger_cid",None)
            _,_,cid,_,_=r.setup_gate(fresh)
            proof,e,rp,order,expiry,q=prepare(op,diag,amend,fresh,oldproof,old,rec,a,ar,alt_raw,newarm,fp,authoritypin,cut,cutpin,doc,docpin,owner_e,stack,docker,m,ids)
            oid=rec["gate"]["database_oid"]
            need(current(diag,amend,stack,oid,newarm,fp,a)==q and file_identity(original)==original_id and file_identity(pair)==pair_id)
            rc,_=client(fresh,m,ids,src,altsrc,proof,original,pair,rp,"--preflight",container);need(rc==0)
            need(now()+timedelta(seconds=75)<expiry)
            egress=e.with_name(e.name+"-egress");egress.mkdir(mode=0o750);os.chown(egress,0,UID);egress.chmod(0o750)
            log=e/"relay.log";fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"wb") as out:
                relay=sp.Popen(["/usr/bin/python3","-I","-B",str(canonical(c["bridge"])/"private_tls_bridge.py"),"--relay",
                     str(proof/"relay-order.json"),order,str(proof),str(egress)],env=ENV,stdin=sp.DEVNULL,stdout=out,stderr=out)
                for _ in range(100):
                    if b"PRIVATE_TLS_RELAY_READY" in log.read_bytes():break
                    need(relay.poll() is None);time.sleep(.1)
                else:raise ValueError("HOLD")
                attempted=True
                rc,lines=client(fresh,m,ids,src,altsrc,proof,original,pair,rp,"--armed",container,egress)
                need(rc==0 and relay.wait(timeout=5)==0 and b"PRIVATE_TLS_RELAY_TWO_STREAMS_CLOSED" in log.read_bytes())
            result=decode(op.private(proof/"stage/identity-alternative.json",UID))
            observed=outcome(stack,oid,newarm,fp,a)
            oldhashes={a["prior_attempt_sha256"],a["second_attempt_sha256"]}
            new=[x for x in observed["attempts"] if x["digest"] not in oldhashes]
            need(len(new)==2 and all(x["state"]=="complete" and x["limited_recorded"] is False for x in new)
                 and observed["held"] is False and observed["reserved"] is False
                 and result["format"]=="ALTERNATIVE_IDENTITY_NOT_PUBLISHED" and result["arm_sha256"]==rp
                 and set(result["prior_attempt_sha256s"])==oldhashes and result["final_ledger_sha256"]==observed["snapshot"]
                 and result["account"]==newarm["account"] and result["revision"]==newarm["revision"] and result["mapping"]==newarm["card"]["digest"]
                 and uid(result["department"]))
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
                            row,=decode(docker("inspect",rows))
                            need(row["Name"]=="/"+container and row["Image"]==ids["collector"] and not row["HostConfig"]["Privileged"]);docker("rm","-f",rows)
                        if attempted and not success:
                            try:observed=outcome(stack,rec["gate"]["database_oid"],newarm,fp,a)
                            except BaseException:observed=dict(verification="UNVERIFIED_RETAIN_HOLD")
                        cid=cid or stack("ps","-q","ledger").decode().strip()
                        if cid:
                            row,=decode(docker("inspect",cid))
                            need(row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT)
                            stack("stop","--timeout","30","ledger");need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0");stack("down")
                        need(not eng("ps","-aq"));print("ALTERNATE_DEDICATED_GATE_STOPPED_EVIDENCE_RETAINED",flush=True)
                    finally:
                        if attempted:archive(op,parent,c["vault"],proof,e,lines,observed,success)
        need(success);print("ALTERNATE_TWO_NEW_EXACT_FOUR_TOTAL_NOT_PUBLISHED",flush=True)
    finally:os.close(parent)

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("ALTERNATE_REQUEST_OPERATOR_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            need((len(sys.argv)==15 and sys.argv[1]=="--check-host") or (len(sys.argv)==20 and sys.argv[1]=="--execute"))
            execute(*sys.argv[1:])
        except BaseException:print("ALTERNATE_REQUEST_HOLD_NO_RETRY_RETAIN_EVIDENCE",flush=True);raise SystemExit(78) from None
