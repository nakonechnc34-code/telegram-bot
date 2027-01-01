#!/usr/bin/env python3
"""One-shot private owner password transport; root RSA key, no plaintext file."""
import argparse
import base64
from datetime import datetime,timedelta,timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import resource
import secrets
import stat
import subprocess
import sys
SMOKE_SHA="325fbb0c836dfd69921cfb0e8814332ee59e6954f59b6bea8ba19ac0b24bacbc"
EXP=b"\x01\x00\x01"
class Hold(Exception):pass
def need(ok):
    if not ok:raise Hold("HOLD_SEALED_OWNER_INPUT")
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def read(path,mode=0o600,gid=None,limit=32768):
    q=Path(path);need(q.is_absolute() and q.resolve()==q)
    fd=os.open(q,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==mode
           and (gid is None or st.st_gid==gid) and 0<st.st_size<=limit and st.st_nlink==1)
        b=f.read(limit+1);need(len(b)==st.st_size);return b
def private_dir(path,empty=False):
    q=Path(path);st=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISDIR(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o700)
    if empty:need(not list(q.iterdir()))
    return q
def save(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
def command(argv,data=None,timeout=30):
    r=subprocess.run(argv,input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,
        env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C","PGPASSFILE":"/dev/null","PGCONNECT_TIMEOUT":"3"})
    need(r.returncode==0);return r.stdout
def load_smoke(path):
    need(sha(read(path))==SMOKE_SHA)
    spec=importlib.util.spec_from_file_location("approved_smoke",path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def runtime(path):
    q=Path(path);d=q.parent.lstat()
    need(stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==19001 and stat.S_IMODE(d.st_mode)==0o750)
    b=read(q,0o440,19001);v=json.loads(b)
    need(v["format"]=="WOKKER_OWNER_PRIVATE_RUNTIME_V1" and v["mode"]=="PRIVATE_OWNER_SMOKE_ONLY"
      and v["runtime_uid"]==v["runtime_gid"]==19001 and v["public_ingress"] is v["module_writes"] is False
      and type(v["owner_uid"]) is int and v["owner_uid"]>0)
    end=datetime.fromisoformat(v["expires_at"]);need(end.utcoffset() is not None and datetime.now(timezone.utc)<end)
    return b,v,end
def zero_sessions():
    need(command(["runuser","-u","postgres","--","psql","-X","-w","-qAt","-v","ON_ERROR_STOP=1",
        "-h","/mnt/wokker-db-secure/socket","-p","55432","-U","postgres","-d","postgres",
        "-c","BEGIN READ ONLY; SELECT count(*)=0 FROM central_pilot.web_sessions; ROLLBACK;"]).strip()==b"t")
def context(v):
    m=load_smoke(v.smoke)
    login,rsha=m.login_identity(v.owner_recovery,v.historical_dir)
    r=json.loads(read(v.owner_recovery));rb,rv,end=runtime(v.runtime_receipt)
    need(rv["owner_uid"]==r["owner_uid"])
    identity=m.socket_identity()
    def ask(*a,**kw):
        need(m.socket_identity()==identity)
        response=m.request(*a,**kw)
        need(m.socket_identity()==identity)
        return response
    m.preauth(ask);zero_sessions()
    return m,login,rsha,rb,end,identity,ask
def prepare(v):
    d=private_dir(v.challenge_dir,True)
    _m,_login,rsha,rb,rt_end,identity,_ask=context(v)
    now=datetime.now(timezone.utc);end=min(rt_end-timedelta(seconds=20),now+timedelta(minutes=5))
    need(end-now>=timedelta(seconds=60))
    key=d/"private.pem"
    command(["/usr/bin/openssl","genpkey","-algorithm","RSA","-pkeyopt","rsa_keygen_bits:4096",
             "-pkeyopt","rsa_keygen_pubexp:65537","-out",str(key)],timeout=45)
    os.chmod(key,0o600)
    ksha=sha(read(key))
    if end-datetime.now(timezone.utc)<timedelta(seconds=30):
        cleanup_key(d,ksha);raise Hold("HOLD_SEALED_OWNER_CHALLENGE_EXPIRES")
    output=command(["/usr/bin/openssl","rsa","-in",str(key),"-noout","-modulus"]).decode("ascii").strip()
    need(re.fullmatch(r"Modulus=[0-9A-Fa-f]{1024}",output))
    modulus=bytes.fromhex(output.split("=",1)[1]);nonce=secrets.token_hex(32)
    pub={"format":"WOKKER_OWNER_RSA_OAEP_SHA256_V1","nonce":nonce,"modulus_b64":base64.b64encode(modulus).decode("ascii"),
         "exponent_b64":"AQAB","public_key_sha256":sha(modulus+EXP),"expires_utc":end.isoformat()}
    challenge={"public":pub,"owner_recovery_sha256":rsha,"runtime_receipt_sha256":sha(rb),
               "socket_device":identity[0],"socket_inode":identity[1],"private_key_sha256":ksha}
    save(d/"challenge.json",canon(challenge))
    print("SEALED_OWNER_PUBLIC_CHALLENGE",json.dumps(pub,separators=(",",":")))
def cleanup_key(d,expected):
    key=d/"private.pem"
    if key.exists():
        need(sha(read(key))==expected);key.unlink()
def consume(v):
    need(v.approved_one_attempt)
    d=private_dir(v.challenge_dir);need(not (d/"used.json").exists())
    challenge_raw=read(d/"challenge.json");ch=json.loads(challenge_raw);pub=ch["public"]
    end=datetime.fromisoformat(pub["expires_utc"]);need(datetime.now(timezone.utc)<end)
    # Check live listener/anonymous access and exact owner/receipt before decrypt.
    m,login,rsha,rb,_rt_end,identity,ask=context(v)
    need(rsha==ch["owner_recovery_sha256"] and sha(rb)==ch["runtime_receipt_sha256"]
         and list(identity)==[ch["socket_device"],ch["socket_inode"]])
    packet=read(v.packet_file,limit=4096).decode("ascii").strip().split()
    need(len(packet)==3 and packet[0]=="OWNER_SEALED_PACKET" and packet[1]==pub["nonce"])
    cipher=base64.b64decode(packet[2],validate=True);need(len(cipher)==512)
    key=d/"private.pem";need(sha(read(key))==ch["private_key_sha256"])
    # Atomic one-shot reservation, before RSA decrypt. Never reuse this key.
    save(d/"used.json",canon({"challenge_sha256":sha(challenge_raw),"packet_sha256":sha(cipher),"status":"ONE_SHOT_RESERVED"}))
    try:
        with m.reserve(v.receipt) as out:
            result={"format":"WOKKER_PRIVATE_OWNER_LOGIN_SMOKE_V1","owner_recovery_sha256":rsha,
                "socket_device":identity[0],"socket_inode":identity[1],"checked_at":datetime.now(timezone.utc).isoformat(),
                "outcome":"PENDING_NO_RETRY_WITHOUT_VERIFICATION","activation":"HOLD","sealed_challenge_sha256":sha(challenge_raw)}
            m.write(out,result)
            plain=bytearray(command(["/usr/bin/openssl","pkeyutl","-decrypt","-inkey",str(key),
                          "-pkeyopt","rsa_padding_mode:oaep","-pkeyopt","rsa_oaep_md:sha256","-pkeyopt","rsa_mgf1_md:sha256"],cipher))
            try:
                need(32<len(plain)<=432 and secrets.compare_digest(bytes(plain[:32]),bytes.fromhex(pub["nonce"])))
                password=bytes(plain[32:]).decode("utf-8","strict")
                need(bool(password))
            finally:
                for i in range(len(plain)):plain[i]=0
                del plain
            try:
                points,present,unknown=m.smoke(login,password,ask=ask,preflight=False)
            finally:del password
            result.update(outcome="PRIVATE_OWNER_NATIVE_LOGIN_WORKSPACE_LOGOUT_REVOKE_OK",
                sales_outcome="PRIVATE_OWNER_SALES_COMBINED_NATIVE_SMOKE_PASS",
                sales_scope_counts={"points":points,"present":present,"unknown":unknown},public_ingress=False,publication_allowed=False)
            m.write(out,result)
        print("PRIVATE_OWNER_NATIVE_LOGIN_WORKSPACE_LOGOUT_REVOKE_OK")
        print("PRIVATE_OWNER_SALES_COMBINED_NATIVE_SMOKE_PASS",points,present,unknown,"ONE_LOGIN_LOGOUT_REVOKED")
    except m.Hold as exc:
        # Only known fixed smoke diagnostics; no body, credential or exception text from elsewhere.
        print(str(exc));raise Hold("HOLD_SEALED_OWNER_ATTEMPT_CONSUMED_NO_RETRY") from None
    finally:cleanup_key(d,ch["private_key_sha256"])
def cancel(v):
    d=private_dir(v.challenge_dir)
    ch=json.loads(read(d/"challenge.json"))
    cleanup_key(d,ch["private_key_sha256"])
    print("SEALED_OWNER_KEY_REMOVED_NO_LOGIN")
def main():
    need(os.geteuid()==0);os.umask(0o077);resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("prepare","consume","cancel"))
    for name in ("smoke","owner-recovery","historical-dir","runtime-receipt","challenge-dir","packet-file","receipt"):
        a.add_argument("--"+name)
    a.add_argument("--approved-one-attempt",action="store_true");v=a.parse_args()
    try:{"prepare":prepare,"consume":consume,"cancel":cancel}[v.mode](v)
    except Hold as exc:print(str(exc));return 78
    except Exception:print("HOLD_SEALED_OWNER_INPUT_NO_RETRY");return 78
    return 0
if __name__=="__main__":raise SystemExit(main())
