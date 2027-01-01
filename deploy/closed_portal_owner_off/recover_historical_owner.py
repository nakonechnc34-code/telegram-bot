"""Recover a historical #969 owner binding, NOT a new approval or activation.

Root-only, exact target local read-only query; no raw identifiers, credentials,
or receipt contents emitted. A missing prior external manifest pin is an
explicit HOLD, never promoted to authority.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys

HEX=re.compile(r"[a-f0-9]{64}")
DIR="/mnt/wokker-db-secure/pgdata"
SOCKET="/mnt/wokker-db-secure/socket"
DB="postgres"
PORT=55432
VERSION="170012"

def require(ok):
    if not ok: raise ValueError("HOLD")
def digest(b):return hashlib.sha256(b).hexdigest()
def pairs(items):
    result={}
    for k,v in items:
        require(k not in result)
        result[k]=v
    return result
def keys(obj,names):
    require(type(obj) is dict and set(obj)==set(names.split()))
    return obj
def sha(x):
    require(type(x) is str and HEX.fullmatch(x) and x!="0"*64)
    return x
def timestamp(x):
    require(type(x) is str)
    t=datetime.fromisoformat(x)
    require(t.utcoffset() is not None)
    return t.astimezone(timezone.utc)

def open_private_dir(path):
    path=Path(path)
    require(path.is_absolute() and path.resolve(strict=True)==path)
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    st=os.fstat(fd)
    if st.st_uid!=0 or stat.S_IMODE(st.st_mode)&0o077:
        os.close(fd);raise ValueError("HOLD")
    return fd

def read_private(dirfd,name):
    require(name in {"manifest.json","manifest2.json","owner.json","owner2.json","consent.json","source.json"})
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=dirfd)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o600 and 0<st.st_size<=16384)
        raw=f.read(16385)
        after=os.fstat(f.fileno())
        require(len(raw)==st.st_size and (st.st_size,st.st_mtime_ns,st.st_ctime_ns)==
                (after.st_size,after.st_mtime_ns,after.st_ctime_ns))
    return raw

def find_receipt(fd,names,pin):
    hits=[]
    for name in names:
        try: raw=read_private(fd,name)
        except FileNotFoundError:continue
        if digest(raw)==pin:hits.append(raw)
    require(len(hits)>=1)
    return json.loads(hits[0],object_pairs_hook=pairs)

def parse_manifest(raw,expected_pin,system_id):
    pin=digest(raw)
    if expected_pin is not None:require(pin==sha(expected_pin))
    m=keys(json.loads(raw,object_pairs_hook=pairs),"version authority source proof")
    require(m["version"]=="closed-archive-owner-v1")
    a=keys(m["authority"],"principal current_owner_verified owner_authority_receipt_sha256 consent_receipt_sha256 checked_at expires_at")
    require(type(a["principal"]) is int and 0<a["principal"]<10**18 and a["current_owner_verified"] is True)
    sha(a["owner_authority_receipt_sha256"]);sha(a["consent_receipt_sha256"])
    checked,expires=timestamp(a["checked_at"]),timestamp(a["expires_at"])
    # Historic integrity only. Expired prior manifest cannot be re-armed.
    require(checked<expires<=checked+timedelta(minutes=30) and expires<=datetime.now(timezone.utc))
    s=keys(m["source"],"socket data_dir port db role version system_id source_identity_receipt_sha256")
    require((s["socket"],s["data_dir"],s["port"],s["db"],s["role"],s["version"],s["system_id"])==
            (SOCKET,DIR,PORT,DB,"postgres",VERSION,system_id))
    sha(s["source_identity_receipt_sha256"])
    p=keys(m["proof"],"plan plan_sha256 zip zip_sha256 source_manifest_sha256 expected_files prior_independent_catalog_verified")
    for x in ("plan_sha256","zip_sha256","source_manifest_sha256"):sha(p[x])
    require(type(p["expected_files"]) is int and 1<=p["expected_files"]<=50000 and p["prior_independent_catalog_verified"] is True)
    # No archive, plan or historical passwords read or re-executed.
    return m,pin

def load_chain(directory,name,external_pin,system_id):
    d=open_private_dir(directory)
    try:
        m,pin=parse_manifest(read_private(d,name),external_pin,system_id)
        a,s=m["authority"],m["source"]
        owner=find_receipt(d,("owner.json","owner2.json"),a["owner_authority_receipt_sha256"])
        consent=find_receipt(d,("consent.json",),a["consent_receipt_sha256"])
        source=find_receipt(d,("source.json",),s["source_identity_receipt_sha256"])
        require(type(owner) is dict and type(consent) is dict and type(source) is dict)
        canonical=[k for k in owner if k.startswith("canonical_session_")]
        require(len(canonical)==1)
        keys(owner,"active_staff checked_at current_owner method principal sales "+canonical[0])
        keys(consent,"checked_at owner_approval principal ready requalification scope")
        require(type(owner["principal"]) is int and owner["principal"]==a["principal"]
                and type(consent["principal"]) is int and consent["principal"]==a["principal"])
        require(all(owner[k] is True for k in ("active_staff","current_owner","sales",canonical[0])))
        require(type(owner["method"]) is str and owner["method"].strip()!="")
        require(all(type(consent[k]) is str and consent[k].strip()!="" for k in ("owner_approval","ready","requalification","scope")))
        for t in (owner["checked_at"],consent["checked_at"]):
            require(timestamp(t)<=timestamp(a["checked_at"]))
        keys(source,"approved archive_cipher_prior_and_current_equal checked_at current_schema_exact_equal data_dir ddl_lines device directory_identity note pg_version physical_control_sql_equal pid port prior_restore prior_schema_target_sha256 private_socket protected_mount public_owner_verified socket socket_identity source_acl_prior_match_except_preexisting_public_owner source_catalog_verified start_epoch system_id version")
        require(type(source.get("approved")) is str and source["approved"].strip()!=""
                and source.get("source_catalog_verified") is True
                and source.get("physical_control_sql_equal") is True
                and source.get("public_owner_verified") is True
                and str(source.get("system_id"))==system_id
                and source.get("data_dir")==DIR and source.get("socket")==SOCKET
                and str(source.get("port"))==str(PORT))
        lp=login_pin(canonical[0][len("canonical_session_"):])
        return m,pin,lp
    finally:os.close(d)

def login_pin(login):
    # This is canonical login, NOT password. No whitespace normalization;
    # exact old owner identity must match, not only casefold.
    require(type(login) is str and bool(login) and login.strip()==login and len(login)<=150 and login.isprintable())
    return digest(login.encode("utf-8"))

def query(uid,pin,system_id,oid):
    require(type(uid) is int and 0<uid<10**18 and type(oid) is int and 0<oid<2**32)
    sha(pin);require(re.fullmatch(r"[1-9][0-9]{0,19}",system_id) is not None)
    # Fixed local protected identity and exact #1005 active/unique predicate.
    return f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='3s';
SET LOCAL row_security=off;
SELECT (current_database()='postgres' AND current_user='postgres'
 AND current_setting('server_version_num')='170012'
 AND current_setting('transaction_read_only')='on'
 AND current_setting('port')='55432'
 AND inet_server_addr() IS NULL AND inet_client_addr() IS NULL
 AND current_setting('listen_addresses')=''
 AND current_setting('unix_socket_directories')='{SOCKET}'
 AND current_setting('data_directory')='{DIR}'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())='{oid}'
 AND (SELECT system_identifier::text FROM pg_control_system())='{system_id}') AS identity_ok
\\gset
\\if :identity_ok
WITH t AS MATERIALIZED(SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked
 FROM public.users WHERE user_id={uid}), a AS (
 SELECT * FROM t WHERE login IS NOT NULL AND btrim(login)=login AND login<>''
 AND encode(sha256(convert_to(login,'UTF8')),'hex')='{pin}'
 AND is_super_admin IS TRUE AND is_admin IS NOT NULL AND is_fired IS FALSE AND is_blocked IS FALSE
 AND position IS NOT NULL AND btrim(position)<>'' AND lower(btrim(position))<>'тайный гость')
SELECT CASE WHEN (SELECT count(*) FROM a)=1
 AND (SELECT count(*) FROM public.users u JOIN a ON lower(u.login)=lower(a.login))=1
 THEN 'OWNER_AGGREGATE_MATCH_ONLY' ELSE 'HOLD_OWNER_BINDING' END;
\\else
SELECT 'HOLD_TARGET_IDENTITY';
\\endif
ROLLBACK;
""".encode()

def execute(q):
    cmd=["/usr/sbin/runuser","-u","postgres","--","/usr/bin/psql","-XqAtw","-v","ON_ERROR_STOP=1",
         "-h",SOCKET,"-p",str(PORT),"-U","postgres","-d",DB]
    env={"PATH":"/usr/bin:/usr/sbin:/bin","LC_ALL":"C","PGPASSFILE":"/dev/null","PGCONNECT_TIMEOUT":"3",
         "PGOPTIONS":"-c default_transaction_read_only=on"}
    r=sp.run(cmd,input=q,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=12,env=env)
    require(r.returncode==0 and r.stdout in {b"OWNER_AGGREGATE_MATCH_ONLY\n",b"HOLD_OWNER_BINDING\n",b"HOLD_TARGET_IDENTITY\n"})
    return r.stdout.decode().strip()

def save_private(path,receipt):
    path=Path(path)
    require(path.name and path.name not in {".",".."})
    d=open_private_dir(path.parent)
    try:
        fd=os.open(path.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=d)
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(receipt,f,sort_keys=True,separators=(",",":"));f.write("\n");f.flush();os.fsync(f.fileno())
    finally:os.close(d)

def main():
    parser=argparse.ArgumentParser(description="Historical owner identity recovery, no activation")
    parser.add_argument("--directory",required=True)
    parser.add_argument("--manifest",choices=("manifest.json","manifest2.json"),default="manifest2.json")
    parser.add_argument("--expected-manifest-sha",default=None)
    parser.add_argument("--target-system-id",required=True)
    parser.add_argument("--target-db-oid",required=True,type=int)
    parser.add_argument("--receipt",required=True)
    v=parser.parse_args()
    require(os.getuid()==os.geteuid()==0)
    os.umask(0o077)
    m,manifest_sha,lp=load_chain(v.directory,v.manifest,v.expected_manifest_sha,v.target_system_id)
    login_source="old_owner_receipt_canonical_session_key"
    a=m["authority"]
    outcome=execute(query(a["principal"],lp,v.target_system_id,v.target_db_oid))
    receipt=dict(format="HISTORICAL_OWNER_CHAIN_READONLY_V1",manifest_sha256=manifest_sha,
        external_manifest_pin_verified=v.expected_manifest_sha is not None,
        owner_authority_receipt_sha256=a["owner_authority_receipt_sha256"],
        prior_only_consent_receipt_sha256=a["consent_receipt_sha256"],
        source_identity_receipt_sha256=m["source"]["source_identity_receipt_sha256"],
        owner_uid=a["principal"],owner_login_pin=lp,login_source=login_source,
        historical_manifest_expired=True,aggregate_target_outcome=outcome,
        authority_for_new_pilot=False,policy_provenance_verified=False,
        activation="HOLD",checked_at=datetime.now(timezone.utc).isoformat())
    save_private(v.receipt,receipt)
    print("HISTORICAL_CHAIN_PIN_MATCH" if receipt["external_manifest_pin_verified"] else "HISTORICAL_CHAIN_SELF_MATCH_ONLY")
    print(outcome)
    print("HOLD_FRESH_OWNER_AUTHORITY_POLICY_PROVENANCE_AND_NATIVE_ROLE_PLAN")
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except (ValueError,TypeError,KeyError,OSError,sp.SubprocessError,json.JSONDecodeError):
        print("HOLD_HISTORICAL_CHAIN_OR_TARGET_PREFLIGHT")
        raise SystemExit(78)
