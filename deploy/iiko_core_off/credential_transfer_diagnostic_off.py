"""One-time OFF sealed corrected iiko credential candidate; no DB/provider."""
import base64
import ctypes
from datetime import datetime,timezone,timedelta
import getpass
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import socket
import resource
import stat
import subprocess as sp
import sys
import warnings
from uuid import UUID,uuid4

UID=10011
ALT_SHA="ae7d79578353108cb6c4cf3a95b2a2c188d815c260404ade41b0bfd12843fafa"
DOMAIN=b"wokker-iiko-transfer-v1\0"
CHALLENGE=b"wokker-api-key-compare-v1\0"
PUB_DOMAIN=b"wokker-rsa-oaep256-v1\0"
TARGET="iiko-corrected-credential-candidate"
STAGE=".iiko-corrected-candidate-"
AUTH="/api/v2/access_token"
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C"}
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(v):need(str(UUID(v))==v and UUID(v).int!=0);return v
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def utc(v):t=datetime.fromisoformat(v);need(t.utcoffset()==timedelta(0));return t
def now():return datetime.now(timezone.utc)
def file(p,owner=0,mode=0o400,expected=None,maxsize=65536):
    p=canonical(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==owner and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==mode and 0<s.st_size<=maxsize)
        b=f.read(maxsize+1)
    need(0<len(b)<=maxsize and (expected is None or sha(b)==pin(expected)));return b
def mode_dir(p,uidval,gidval,mode):
    p=canonical(p);s=p.stat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==uidval and s.st_gid==gidval and stat.S_IMODE(s.st_mode)==mode);return p
def module(p):
    p=canonical(p);s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and sha(p.read_bytes())==ALT_SHA)
    spec=importlib.util.spec_from_file_location("verified_alt",p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def evidence(m,v,c):
    root=canonical(c["vault"])
    # Exact original two AUTH archive and #993 storage HMAC, never mutate.
    values,binding,fp,arm,diag,origpin=m.original(v,root,pin(c["post400"]))
    try:
        alt=mode_dir(root/m.TARGET,0,UID,0o750)
        need({x.name for x in alt.iterdir()}=={"alternate-app.json","receipt.json"})
        pair=decode(file(alt/"alternate-app.json",UID));araw=file(alt/"receipt.json",0,0o600);ar=decode(araw);altpin=sha(araw)
        need(set(pair)=={"appId","clientSecret"} and pair["appId"]==uid(c["app_id"]) and pair["appId"]!=values["appId"])
        need(all(type(x) is str and x.isascii() and 1<=len(x)<=4096 and all(33<=ord(ch)<127 for ch in x) for x in pair.values()))
        need(ar["action"]=="owner_one_time_alternative_app_pair_prepared_off" and ar["same_company_key"] is True and ar["owner_storage_consent"] is True
             and ar["original_storage_receipt_sha256"]==origpin and ar["account"]==arm["account"] and ar["original_revision"]==arm["revision"]
             and ar["alternative_app_id_sha256"]==sha(pair["appId"].encode()) and ar["company_fingerprint"]==fp["company_fingerprint"]
             and ar["binding_sha256"]==fp["binding_sha256"] and ar["post400_index_sha256"]==c["post400"])
        old_alt=dict(pair,apiKey=values["apiKey"])
        need(hmac.compare_digest(hmac.new(binding.encode(),enc(old_alt),hashlib.sha256).hexdigest(),ar["alternative_credential_fingerprint"]))
        old_alt.clear()
        adm=mode_dir(root/"iiko-alternative-authority-evidence",0,0,0o700)
        ai=decode(file(adm/"index.json",expected=c["amendment"]))
        need(ai["classification"]=="AMENDED_EXISTING_ACCOUNT_OFF" and {x.name for x in adm.iterdir()}=={"index.json","intent.json","result.json"})
        result_raw=file(adm/"result.json",expected=ai["result_sha256"]);result=decode(result_raw)
        intent=file(adm/"intent.json",expected=ai["intent_sha256"])
        need(result["intent_sha256"]==sha(intent) and result["classification"]=="SAME_ACCOUNT_AUTHORITY_AMENDED_OFF_NO_PROVIDER"
             and result["account"]==arm["account"] and result["alternate_receipt_sha256"]==altpin
             and result["post400_index_sha256"]==c["post400"] and result["new_credential_fingerprint"]==ar["alternative_credential_fingerprint"]
             and result["prior_attempt_sha256"]==diag["old_prior_sha256"] and result["second_attempt_sha256"]==diag["new_attempt_sha256"])
        req=mode_dir(root/"iiko-alternative-request-evidence",0,0,0o700)
        ix=decode(file(req/"index.json",expected=c["request"]))
        need(ix["version"]==1 and ix["classification"]=="ALTERNATE_REQUEST_HOLD_NO_RETRY" and ix["contains_no_binding_or_credentials_or_raw_provider_body"] is True
             and type(ix["files"]) is dict and len(ix["files"])<=40 and {x.name for x in req.iterdir()}==set(ix["files"])|{"index.json"})
        data={}
        for name,h in ix["files"].items():
            need(re.fullmatch("[a-z0-9.\-]+",name) and name not in ("binding","credentials.json","relay-order.json"))
            data[name]=file(req/name,expected=h)
        need(data["proof-authority-result.json"]==result_raw and data["proof-alternative-receipt.json"]==araw)
        review=decode(data["proof-prior-review.json"]);afp=decode(data["proof-fingerprint.json"]);am=decode(data["proof-manifest.json"])
        need(review["authority_index_sha"]==c["amendment"] and review["current_snapshot_sha256"]==result["after_snapshot_sha256"]
             and am["account"]==arm["account"] and am["revision"]==result["new_revision"]
             and afp==dict(fp,credential_fingerprint=ar["alternative_credential_fingerprint"]))
        phase=data["client-fixed-phase.txt"].split()
        error=decode(data["private-auth-error-metadata.json"]);ledger=decode(data["dedicated-ledger-outcome.json"])
        need(b"AUTH_HTTP_401" in phase and b"AUTH_CLAIM_COMMITTED" in phase and not any(x.startswith(b"TREE_") for x in phase)
             and error["method"]=="AUTH" and error["http_status"]==401 and "private-tree-error-metadata.json" not in data
             and "private-identity-alternative.json" not in data)
        need(ledger["same"] is True and ledger["held"] is True and ledger["reserved"] is True
             and len(ledger["attempts"])==3 and all(r["method"]==AUTH and r["limited_recorded"] is False and r["scope_ok"] is True for r in ledger["attempts"]))
        hashes={pin(r["digest"]) for r in ledger["attempts"]}
        prior={result["prior_attempt_sha256"],result["second_attempt_sha256"]}
        need(len(hashes)==3 and prior<hashes and all(r["state"]==("complete" if r["digest"] in prior else "uncertain") for r in ledger["attempts"]))
        need(all(type(ledger[k]) is str and ledger[k] for k in ("account_not_before_utc","auth_not_before_utc")))
        facts=dict(original_storage_receipt_sha256=origpin,alternative_storage_receipt_sha256=altpin,
             old_company_fingerprint=fp["company_fingerprint"],old_original_credential_fingerprint=fp["credential_fingerprint"],
             old_alternative_credential_fingerprint=ar["alternative_credential_fingerprint"],binding_sha256=fp["binding_sha256"],
             account=arm["account"],revision=uid(result["new_revision"]),prior_attempt_sha256s=sorted(hashes),
             ledger_snapshot_sha256=pin(ledger["snapshot"]),held=True,reserved=True,uncertain_third_attempt_sha256=next(iter(hashes-prior)),
             account_not_before_utc=ledger["account_not_before_utc"],auth_not_before_utc=ledger["auth_not_before_utc"])
        return values,binding,pair,facts
    except BaseException:values.clear();raise
def check(c):
    pin(c["owner_scope_review_sha256"])
    m=module(c["alt_source"]);v=m.module(c["vault_source"]);v.environment();parent=v.vault_fd(c["vault"],c["luks"])
    values=pair=None
    try:
        need(TARGET not in os.listdir(parent) and not any(n.startswith(STAGE) for n in os.listdir(parent)))
        values,binding,pair,facts=evidence(m,v,c)
        # The authoritative Windows HMAC is known NOT to match the old key.
        need(not hmac.compare_digest(hmac.new(values["apiKey"].encode(),CHALLENGE+bytes.fromhex(pin(c["prior_nonce"])),hashlib.sha256).hexdigest(),pin(c["prior_proof"])))
        return m,v,parent,values,binding,pair,facts
    except BaseException:
        if values is not None:values.clear()
        if pair is not None:pair.clear()
        os.close(parent);raise
def cmd(*a,inp=None,timeout=30):
    return sp.run(["/usr/bin/openssl",*map(str,a)],input=inp,stdout=sp.PIPE,stderr=sp.DEVNULL,env=ENV,check=True,timeout=timeout).stdout
def write(p,b,mode=0o400):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
def public_order(d):
    c=d["config"]
    fields=(d["transfer_nonce"],d["key_id"],d["modulus"],c["prior_nonce"],c["prior_proof"],c["app_id"],d["expires_at"])
    need(all(type(x) is str and x.isascii() and "\n" not in x for x in fields))
    return b"wokker-sealed-public-v2\0"+"\n".join(fields).encode("ascii")
def synthetic_roundtrip(p,k,d):
    # Actual host RSA/openssl and exact parser, no owner key or secret.
    fakeapi=b"ABCDefgh1234ijklQRSTuvwx5678YZab";fakesecret=b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopq="
    need(len(fakeapi)==32 and len(fakesecret)==44)
    test=dict(d,config=dict(d["config"],prior_nonce="ab"*32,prior_proof=hmac.new(fakeapi,CHALLENGE+bytes.fromhex("ab"*32),hashlib.sha256).hexdigest()))
    pub=p/"public-selftest.pem";write(pub,cmd("pkey","-in",k,"-pubout"))
    try:
        msg=DOMAIN+bytes.fromhex(d["transfer_nonce"])+bytes.fromhex(d["key_id"])+d["config"]["app_id"].encode("ascii")+fakeapi+len(fakesecret).to_bytes(2,"big")+fakesecret
        cipher=cmd("pkeyutl","-encrypt","-pubin","-inkey",pub,"-pkeyopt","rsa_padding_mode:oaep","-pkeyopt","rsa_oaep_md:sha256","-pkeyopt","rsa_mgf1_md:sha256",inp=msg)
        got=recover(k,test,cipher)
        try:need(got==dict(appId=d["config"]["app_id"],apiKey=fakeapi.decode(),clientSecret=fakesecret.decode()))
        finally:got.clear()
    finally:pub.unlink()
    print("SEALED_HOST_SYNTHETIC_32_44_OAEP_ROUNDTRIP_OK",flush=True)
def prepare(*args):
    fields=("alt_source","vault_source","vault","luks","post400","amendment","request","prior_nonce","prior_proof","app_id","owner_scope_review_sha256")
    c=dict(zip(fields,args,strict=True))
    m,v,parent,values,binding,pair,facts=check(c)
    p=Path("/dev/shm")/("wokker-sealed-key-"+uuid4().hex)
    try:
        v.mount_record(Path("/dev/shm"),"tmpfs")
        p.mkdir(mode=0o700);k=p/"recipient.pem"
        cmd("genpkey","-algorithm","RSA","-pkeyopt","rsa_keygen_bits:4096","-pkeyopt","rsa_keygen_pubexp:65537","-out",k,timeout=45)
        k.chmod(0o400);file(k)
        mod=bytes.fromhex(cmd("rsa","-in",k,"-noout","-modulus").decode("ascii").strip().removeprefix("Modulus="))
        need(len(mod)==512 and mod[0]&128)
        keyid=sha(PUB_DOMAIN+mod+b"\x01\x00\x01")
        transfer_nonce=secrets.token_hex(32);created=now();expires=created+timedelta(minutes=30)
        manifest=dict(version=1,config=c,facts=facts,transfer_nonce=transfer_nonce,key_id=keyid,modulus=base64.b64encode(mod).decode(),
             recipient_sha256=sha(file(k)),created_at=created.isoformat(),expires_at=expires.isoformat())
        manifest["public_order_sha256"]=sha(public_order(manifest))
        synthetic_roundtrip(p,k,manifest)
        raw=enc(manifest);write(p/"manifest.json",raw)
        print("SEALED_TRANSFER_PUBLIC_READY_OFF_NO_PROVIDER_NO_DATABASE",flush=True)
        for label,value in (("SESSION",str(p)),("MANIFEST_SHA",sha(raw)),("TRANSFER_NONCE",transfer_nonce),("KEY_ID",keyid),
            ("EXPIRES_UTC",expires.isoformat()),("PUBLIC_ORDER_SHA",manifest["public_order_sha256"]),("PUBLIC_MODULUS",manifest["modulus"])):print(label+"="+value,flush=True)
    except BaseException:
        if p.exists():
            for f in p.iterdir():
                if f.name in ("recipient.pem","manifest.json","public-selftest.pem"):f.unlink()
            p.rmdir()
        raise
    finally:values.clear();pair.clear();os.close(parent)
def session(path,manifestpin):
    p=mode_dir(path,0,0,0o700)
    need(p.parent==Path("/dev/shm") and re.fullmatch("wokker-sealed-key-[a-f0-9]{32}",p.name)
         and {n.name for n in p.iterdir()}=={"recipient.pem","manifest.json"})
    d=decode(file(p/"manifest.json",expected=manifestpin))
    need(d["version"]==1 and utc(d["created_at"])<=now()<utc(d["expires_at"]) and utc(d["expires_at"])-utc(d["created_at"])==timedelta(minutes=30))
    need(d["public_order_sha256"]==sha(public_order(d)))
    k=p/"recipient.pem";return p,d,k
def paste():
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
        need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
        with warnings.catch_warnings():
            warnings.simplefilter("error",getpass.GetPassWarning)
            packet=getpass.getpass("Paste ciphertext packet (hidden, no raw key): ",stream=out).strip()
    return packet
def parse_packet(packet):
    parts=packet.split();need(len(parts)==2)
    digest,ciphertext=parts;pin(digest)
    need(re.fullmatch("[A-Za-z0-9+/]{683}=",ciphertext))
    body=base64.b64decode(ciphertext,validate=True)
    need(len(body)==512 and hmac.compare_digest(sha(body),digest));return body
def recover(k,d,cipher,mark=lambda phase:None):
    mark("OAEP_DECRYPT")
    raw=bytearray(cmd("pkeyutl","-decrypt","-inkey",k,"-pkeyopt","rsa_padding_mode:oaep","-pkeyopt","rsa_oaep_md:sha256","-pkeyopt","rsa_mgf1_md:sha256",inp=cipher))
    try:
        # Fixed public phase labels only; never output decrypted bytes or detailed errors.
        cursor=0
        for label,field in (("DOMAIN",DOMAIN),("TRANSFER_NONCE",bytes.fromhex(d["transfer_nonce"])),
                ("KEY_ID",bytes.fromhex(d["key_id"])),("APP_ID",d["config"]["app_id"].encode("ascii"))):
            mark("PAYLOAD_"+label)
            need(len(raw)>=cursor+len(field) and hmac.compare_digest(raw[cursor:cursor+len(field)],field))
            cursor+=len(field)
        mark("PAYLOAD_FORMAT")
        need(len(raw)>=cursor+35)
        api=bytes(raw[cursor:cursor+32]);n=int.from_bytes(raw[cursor+32:cursor+34],"big");client=bytes(raw[cursor+34:])
        need(n==len(client) and 1<=n<=256 and all(33<=b<=126 for b in api+client))
        c=d["config"];mark("PRIOR_HMAC")
        need(hmac.compare_digest(hmac.new(api,CHALLENGE+bytes.fromhex(c["prior_nonce"]),hashlib.sha256).hexdigest(),c["prior_proof"]))
        mark("PAYLOAD_VERIFIED")
        return dict(appId=uid(c["app_id"]),clientSecret=client.decode("ascii"),apiKey=api.decode("ascii"))
    finally:raw[:]=b"\0"*len(raw)
def publish(v,parent,values,receipt):
    need(TARGET not in os.listdir(parent) and not any(n.startswith(STAGE) for n in os.listdir(parent)))
    outer=STAGE+uuid4().hex;os.mkdir(outer,0o700,dir_fd=parent)
    sfd=os.open(outer,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent);pfd=None
    try:
        os.mkdir("publish",0o700,dir_fd=sfd);pfd=os.open("publish",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=sfd)
        v.write(pfd,"credentials.json",enc(values),UID,0o400);v.write(pfd,"receipt.json",enc(receipt),0,0o400)
        os.fchown(pfd,0,UID);os.fchmod(pfd,0o750);os.fsync(pfd);os.fsync(sfd)
        lib=ctypes.CDLL(None,use_errno=True);f=lib.renameat2
        f.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];f.restype=ctypes.c_int
        need(f(sfd,b"publish",parent,TARGET.encode(),1)==0);os.fsync(parent)
    finally:
        if pfd is not None:os.close(pfd)
        if "publish" in os.listdir(sfd):
            inner=os.open("publish",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=sfd)
            try:
                for n in os.listdir(inner):os.unlink(n,dir_fd=inner)
                os.fsync(inner)
            finally:os.close(inner)
            os.rmdir("publish",dir_fd=sfd)
        os.fsync(sfd);os.close(sfd);os.rmdir(outer,dir_fd=parent);os.fsync(parent)
def stage(path,manifestpin,packet_input=paste):
    phase="SESSION_PRECHECK"
    def mark(name):
        nonlocal phase
        phase=name;print("SEALED_STAGE_"+phase,flush=True)
    p,d,k=session(path,pin(manifestpin));c=d["config"]
    m,v,parent,values,binding,pair,facts=check(c)
    try:
        need(facts==d["facts"]);file(k,expected=d["recipient_sha256"])
        mark("SEAL_CHECKSUM")
        # Malformed transport does not consume session; a valid checksum
        # consumes it before the sole decryption. No retries on decryption.
        body=parse_packet(packet_input());need(now()<utc(d["expires_at"]))
        write(p/"consumed",b"SEALED_TRANSFER_ONE_USE\n");mark("ONE_USE_CONSUMED")
        corrected=None
        try:
            corrected=recover(k,d,body,mark)
            mark("CORRECTION_DISTINCT")
            need(corrected["appId"]==pair["appId"] and not hmac.compare_digest(corrected["apiKey"],values["apiKey"]))
            mark("FINGERPRINTS")
            newkey=binding.encode()
            company=hmac.new(newkey,b"iiko-company-key-v1\0"+corrected["apiKey"].encode(),hashlib.sha256).hexdigest()
            credential=hmac.new(newkey,enc(corrected),hashlib.sha256).hexdigest()
            need(company!=facts["old_company_fingerprint"] and credential!=facts["old_alternative_credential_fingerprint"])
            receipt=dict(version=1,action="owner_sealed_corrected_credential_candidate_off",checked_at=now().isoformat(),
                **facts,new_company_fingerprint=company,new_credential_fingerprint=credential,
                same_logical_company_owner_attested=True,owner_scope_review_sha256=c["owner_scope_review_sha256"],company_key_bytes_corrected=True,app_id_sha256=sha(pair["appId"].encode()),
                alternate_client_secret_unchanged=hmac.compare_digest(corrected["clientSecret"],pair["clientSecret"]),
                post400_index_sha256=c["post400"],amendment_index_sha256=c["amendment"],request_index_sha256=c["request"],
                transfer_manifest_sha256=manifestpin,recipient_key_id=d["key_id"],prior_challenge_proof_sha256=sha(c["prior_proof"].encode()),
                ciphertext_sha256=sha(body),provider_calls=0,db_writes=0,grants_amended=0,new_accounts=0,active=False)
            mark("ATOMIC_PUBLISH")
            publish(v,parent,corrected,receipt)
            mark("CANDIDATE_COMMITTED")
            print("SEALED_CORRECTED_CREDENTIAL_CANDIDATE_OFF_NO_PROVIDER_NO_DATABASE "+sha(enc(receipt)),flush=True)
        finally:
            if corrected is not None:corrected.clear()
            k.unlink(missing_ok=True)
    except BaseException:
        print("SEALED_STAGE_HOLD_"+phase,flush=True);raise
    finally:values.clear();pair.clear();os.close(parent)
def main(args):
    if not args:print("SEALED_TRANSFER_OFF_NO_PROVIDER_NO_DATABASE");return 0
    try:
        need(os.geteuid()==os.getegid()==0 and {name for _,name in socket.if_nameindex()}=={"lo"} and len(Path("/proc/swaps").read_text().splitlines())==1
             and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and not(set(os.environ)-{"PATH","LANG","LC_ALL","TERM"}))
        resource.setrlimit(resource.RLIMIT_CORE,(0,0));need(ctypes.CDLL(None,use_errno=True).prctl(4,0,0,0,0)==0);os.umask(0o077)
        if args[0]=="--prepare" and len(args)==12:prepare(*args[1:])
        elif args[0]=="--stage" and len(args)==3:stage(*args[1:])
        else:raise ValueError("HOLD")
        return 0
    except BaseException:print("SEALED_TRANSFER_HOLD_NO_PROVIDER_NO_DATABASE",flush=True);return 78
if __name__=="__main__":sys.exit(main(sys.argv[1:]))
