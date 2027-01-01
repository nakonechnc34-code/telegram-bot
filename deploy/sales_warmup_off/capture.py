"""Root-local read-only target receipt capture. OFF default, no provider/IPC."""
from datetime import datetime, timedelta, timezone
from hashlib import sha1,sha256
from pathlib import Path
import json
import os
import re
import stat
import subprocess as sp
import sys

from deploy.sales_warmup_off import verify as v

FREEZE_BLOB="d26d43ce53ac9ad1fb727bc22fa52ce61a2906d5"
HERE=Path(__file__).resolve().parent
IDENTITY_FIELDS="db db_oid role version port socket data_dir system_id socket_dev socket_ino socket_uid"
GUARD=r"""
SELECT (
 current_database()=:'expected_db' AND session_user=current_user AND current_user=:'expected_role'
 AND current_setting('server_version_num')=:'expected_version'
 AND current_setting('port')=:'expected_port' AND current_setting('data_directory')=:'expected_data_dir'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_db_oid'
 AND current_setting('listen_addresses')='' AND inet_client_addr() IS NULL AND inet_server_addr() IS NULL
 AND current_setting('transaction_read_only')='on' AND current_setting('transaction_isolation')='repeatable read'
 AND :'expected_socket'=ANY(string_to_array(replace(current_setting('unix_socket_directories'),', ',','),','))
 AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_system_id'
 AND EXISTS(SELECT FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
 WHERE n.nspname='public' AND t.relname='restaurants' AND t.relkind='r')
) AS identity_ok
\gset
\if :identity_ok
SELECT 'DIRECTORY|'||coalesce(jsonb_agg(jsonb_build_object('restaurant',r.key,
 'active',true,'office',false) ORDER BY r.key COLLATE "C"),'[]'::jsonb)::text
FROM public.restaurants r
WHERE lower(btrim(COALESCE(r.force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
 AND lower(btrim(COALESCE(r.key,'')))<>'office'
 AND lower(btrim(COALESCE(r.name,'')))<>'офис';
"""

def freeze_query():
    raw=(HERE/"final_freeze_sales_protected.sql").read_bytes()
    v.need(sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==FREEZE_BLOB)
    marker=b"SET LOCAL lc_monetary='C';\n"
    v.need(raw.count(marker)==1 and raw.endswith(b"ROLLBACK;\n"))
    return raw[:-len(b"ROLLBACK;\n")].replace(marker,marker+GUARD.encode(),1)+b"\n\\else\nSELECT 'IDENTITY_HOLD';\n\\endif\nROLLBACK;\n"

def regular(path,pin,limit=1048576):
    p=Path(path);v.need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        v.need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_nlink==1
               and stat.S_IMODE(m.st_mode) in (0o400,0o600) and 0<m.st_size<=limit)
        raw=f.read(limit+1)
    v.need(len(raw)<=limit and sha256(raw).hexdigest()==v.pin(pin))
    return raw

def parse_groups(raw,*,target):
    v.need(type(raw) is bytes and 0<len(raw)<=1048576)
    result={};dispatch={};directory=None
    for line in raw.decode("utf-8").splitlines():
        p=line.split("|")
        if p[0]=="DIRECTORY" and target:
            v.need(directory is None and len(p)==2)
            directory=json.loads(p[1],object_pairs_hook=v.pairs,parse_constant=lambda _:v.need(False))
        elif p[0]=="PROTECTED":
            v.need(len(p)==4 and p[1] in v.GROUPS and p[1] not in result and re.fullmatch(r"[0-9]+",p[2]))
            result[p[1]]=dict(count=int(p[2]),sha256=v.pin(p[3]))
        elif p[0]=="DISPATCH":
            v.need(len(p)==5 and (p[1],p[2]) not in dispatch and re.fullmatch(r"[0-9]+",p[3])
                   and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",p[1]) and re.fullmatch(r"[a-z_]{1,32}",p[2]))
            dispatch[p[1],p[2]]=(int(p[3]),v.pin(p[4]))
        else:
            raise ValueError("unexpected_receipt_line")
    v.need(set(result)==v.GROUPS and (directory is not None)==target)
    return directory,result,dispatch

def validate_arm(a,auth_pin,source_pin,now):
    v.exact(a,"format company source_identity target_identity source_freeze_sha256 authority_sha256 checked_at expires_at identity")
    v.need(a["format"]=="SALES_ACTUAL_TARGET_ARM_V1" and a["source_freeze_sha256"]==source_pin
           and a["authority_sha256"]==auth_pin and v.pin(a["source_identity"])!=v.pin(a["target_identity"]))
    v.pin(a["company"])
    checked,expires=v.utc(a["checked_at"]),v.utc(a["expires_at"])
    v.need(checked<=now<expires<=checked+timedelta(minutes=30))
    i=a["identity"];v.exact(i,IDENTITY_FIELDS)
    v.need(i["role"]=="postgres" and i["version"]=="170012" and type(i["db"]) is str
           and re.fullmatch(r"[a-z_][a-z0-9_]{0,62}",i["db"]) and type(i["port"]) is int and 1024<=i["port"]<=65535
           and type(i["system_id"]) is str and re.fullmatch(r"[0-9]{10,30}",i["system_id"])
           and all(type(i[k]) is int and i[k]>0 for k in ("db_oid","socket_dev","socket_ino","socket_uid")))
    for k in ("socket","data_dir"):
        p=Path(i[k]);v.need(p.is_absolute() and p.resolve(strict=True)==p and p.is_dir())
    metadata=(Path(i["socket"])/f".s.PGSQL.{i['port']}").lstat()
    v.need(stat.S_ISSOCK(metadata.st_mode) and (metadata.st_dev,metadata.st_ino,metadata.st_uid)==
           (i["socket_dev"],i["socket_ino"],i["socket_uid"]))
    return i

def identity_args(i):
    return [arg for k in ("db","db_oid","role","version","port","socket","data_dir","system_id")
            for arg in ("-v",f"expected_{k}={i[k]}")]

def local_execute(i):
    v.need(os.getuid()==os.geteuid()==0)
    # No generic DSN, TCP or remote provider. PG starts read-only even before the
    # explicit transaction; \\if identity guard skips all private rows on mismatch.
    env={"PATH":"/usr/bin:/usr/sbin:/bin","LC_ALL":"C.UTF-8","PGCLIENTENCODING":"UTF8",
         "PGPASSFILE":"/dev/null","PGCONNECT_TIMEOUT":"3","PGOPTIONS":"-c default_transaction_read_only=on"}
    result=sp.run(["/usr/sbin/runuser","-u","postgres","--","/usr/bin/psql","-XqAtw","-v","ON_ERROR_STOP=1",
         "-h",i["socket"],"-p",str(i["port"]),"-U",i["role"],"-d",i["db"],*identity_args(i)],
         input=freeze_query(),stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=100,env=env)
    v.need(result.returncode==0 and len(result.stdout)<=1048576)
    return result.stdout

def create_evidence(arm,auth,source_raw,target_raw,*,now):
    v.exact(auth,"format company account revision checked_at expires_at active_count provider approved provider_receipt mapping_receipt")
    v.need(auth["format"]=="SALES_INDEPENDENT_CORE_MAPPING_V1" and auth["company"]==arm["company"])
    checked,expires=v.utc(auth["checked_at"]),v.utc(auth["expires_at"])
    v.need(checked<=now<expires<=checked+timedelta(minutes=30) and now<v.utc(arm["expires_at"]))
    v.uid(auth["account"]);v.uid(auth["revision"])
    v.pin(auth["provider_receipt"]);v.pin(auth["mapping_receipt"])
    _,source,source_dispatch=parse_groups(source_raw,target=False)
    directory,target,target_dispatch=parse_groups(target_raw,target=True)
    v.check_frozen(source,target)
    v.mapping(directory,auth["provider"],auth["approved"],auth["active_count"])
    # The protected group and directory evidence can be compared only if
    # same frozen dispatch journals, no replay/reconciliation here.
    v.need(source_dispatch==target_dispatch)
    m=dict(format="SALES_APPROVED_MAPPING_V1",company=auth["company"],account=auth["account"],
         revision=auth["revision"],checked_at=checked.isoformat(),
         expires_at=min(expires,v.utc(arm["expires_at"])).isoformat(),active_count=auth["active_count"],directory=directory,
         provider=auth["provider"],approved=auth["approved"],provider_receipt=auth["provider_receipt"],
         mapping_receipt=auth["mapping_receipt"],
         directory_receipt=sha256(target_raw).hexdigest())
    f=dict(format="SALES_FROZEN_PROTECTED_V1",company=auth["company"],source_identity=arm["source_identity"],
         target_identity=arm["target_identity"],source=source,target=target)
    return m,f

def output(dest,all_evidence):
    p=Path(dest);v.need(p.is_absolute() and p.resolve()==p and not p.exists())
    m=p.parent.lstat()
    v.need(stat.S_ISDIR(m.st_mode) and m.st_uid==0 and stat.S_IMODE(m.st_mode)==0o700)
    p.mkdir(mode=0o700)
    for name,value in zip(("mapping.json","freeze.json"),all_evidence,strict=True):
        raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
        with os.fdopen(os.open(p/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as fd:
            fd.write(raw);fd.flush();os.fsync(fd.fileno())
        print(name,sha256(raw).hexdigest())

def main():
    if len(sys.argv)==1: print("SALES_TARGET_CAPTURE_OFF");return 0
    try:
        v.need(os.getuid()==os.geteuid()==0 and len(sys.argv)==9 and sys.argv[1]=="--capture-private")
        a=json.loads(regular(sys.argv[2],sys.argv[3]),object_pairs_hook=v.pairs)
        auth=json.loads(regular(sys.argv[4],sys.argv[5]),object_pairs_hook=v.pairs)
        source=regular(sys.argv[6],sys.argv[7])
        i=validate_arm(a,sys.argv[5],sys.argv[7],datetime.now(timezone.utc))
        target=local_execute(i)
        v.need(validate_arm(a,sys.argv[5],sys.argv[7],datetime.now(timezone.utc))==i)
        evidence=create_evidence(a,auth,source,target,now=datetime.now(timezone.utc))
        # Recheck immutable independent inputs; local output only.
        v.need(regular(sys.argv[2],sys.argv[3]) and regular(sys.argv[4],sys.argv[5]) and regular(sys.argv[6],sys.argv[7])==source)
        output(sys.argv[8],evidence)
        print("SALES_TARGET_CAPTURED_PRIVATE_OFF");return 0
    except Exception:
        print("SALES_TARGET_CAPTURE_HOLD");return 78

if __name__=="__main__": raise SystemExit(main())
