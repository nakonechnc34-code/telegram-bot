"""Read-only local card + CA/DNS evidence. No grant, credentials or provider API."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import subprocess as sp
import sys
from datetime import datetime, timezone

SQL=r"""
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SELECT current_database()='postgres' AND session_user='postgres' AND current_user='postgres'
 AND inet_server_addr() IS NULL AND current_setting('listen_addresses')=''
 AND current_setting('server_version_num')='170012'
 AND current_setting('port')=:'expected_port' AND current_setting('data_directory')=:'expected_data'
 AND current_setting('unix_socket_directories')=:'expected_socket'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_oid'
 AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_system'
 AND current_setting('transaction_read_only')='on' AS cluster_ok \gset
\if :cluster_ok
 SELECT count(*)=6 AND bool_and(data_type IN ('text','character varying','character')
 OR (table_name='restaurant_integrations' AND column_name='iiko_code' AND data_type IN ('integer','bigint','smallint')))
 AS columns_ok FROM information_schema.columns WHERE table_schema='public' AND
 ((table_name='restaurants' AND column_name IN ('key','name','force_status')) OR
 (table_name='restaurant_integrations' AND column_name IN ('restaurant_key','iiko_name','iiko_code'))) \gset
 \if :columns_ok
  WITH candidates AS (SELECT key,name,force_status FROM public.restaurants
   WHERE lower(btrim(name))=lower(:'approved_name')),
  point AS (SELECT key FROM candidates WHERE (SELECT count(*) FROM candidates)=1
   AND btrim(name)=:'approved_name' AND key=:'approved_key'
   AND lower(btrim(key))<>'office' AND lower(btrim(name))<>(chr(1086)||chr(1092)||chr(1080)||chr(1089))
   AND lower(btrim(coalesce(force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')),
  matches AS (SELECT i.restaurant_key AS key,i.iiko_name::text AS name,i.iiko_code::text AS code
   FROM public.restaurant_integrations i JOIN point p ON i.restaurant_key=p.key)
  SELECT json_build_object('key',m.key,'name',m.name,'code',m.code) FROM matches m
   WHERE (SELECT count(*) FROM matches)=1 AND nullif(btrim(m.name),'') IS NOT NULL
   AND nullif(btrim(m.code),'') IS NOT NULL AND
   (SELECT count(*) FROM public.restaurant_integrations i WHERE i.iiko_name::text=m.name AND i.iiko_code::text=m.code)=1;
 \endif
\endif
ROLLBACK;
"""
HOST="api-ru.iiko.services"
UID=10011
ENV={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C","PGCONNECT_TIMEOUT":"5",
     "PGOPTIONS":"-c default_transaction_read_only=on -c statement_timeout=5000 -c lock_timeout=1000"}

def need(ok):
    if not ok: raise ValueError("HOLD")
def run(*args,inp=None,timeout=30):
    p=sp.run([str(x) for x in args],input=inp,stdout=sp.PIPE,stderr=sp.PIPE,env=ENV,timeout=timeout)
    need(p.returncode==0)
    return p.stdout
def out(*args):
    return run(*args).decode().strip()
def path(value):
    p=Path(value);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def digest(raw):return hashlib.sha256(raw).hexdigest()
def atime():return datetime.now(timezone.utc).isoformat()
def put(p,raw,owner=0,mode=0o600):
    if not isinstance(raw,bytes):raw=json.dumps(raw,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as file:
        os.fchown(file.fileno(),owner,owner);os.fchmod(file.fileno(),mode)
        file.write(raw);file.flush();os.fsync(file.fileno())
    return digest(raw)
def psql_args(port,data,sock,oid,system,name,key):
    return ["-XAtq","-w","-v","ON_ERROR_STOP=1","-h",str(sock),"-p",str(port),"-U","postgres","-d","postgres",
            "-v","expected_port="+str(port),"-v","expected_data="+str(data),"-v","expected_socket="+str(sock),
            "-v","expected_oid="+str(oid),"-v","expected_system="+str(system),
            "-v","approved_name="+name,"-v","approved_key="+key]
def card_value(raw,key):
    obj=json.loads(raw)
    need(type(obj) is dict and set(obj)=={"key","name","code"} and obj["key"]==key
         and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",key)
         and all(type(obj[k]) is str and 0<len(obj[k])<=n and obj[k].strip()==obj[k] and obj[k].isprintable()
                 for k,n in (("name",150),("code",40))))
    return obj
def pem_set(raw):
    certs=re.findall(rb"-----BEGIN CERTIFICATE-----\s+.*?-----END CERTIFICATE-----",raw,re.S)
    need(bool(certs))
    return {digest(ssl.PEM_cert_to_DER_cert(c.decode("ascii"))) for c in certs}
def ca_evidence():
    # The Debian trust bundle must exactly match enabled packaged trust roots.
    # No extra locally installed trust roots, no regeneration or downloads.
    need(not out("dpkg","-V","ca-certificates"))
    root=path("/usr/share/ca-certificates")
    config=Path("/etc/ca-certificates.conf")
    need(config.stat().st_uid==0 and not config.stat().st_mode&0o022)
    enabled=set()
    for line in config.read_text().splitlines():
        s=line.strip()
        if not s or s.startswith(("#","!")):continue
        p=root/s
        need(p.resolve()==p and root in p.parents and p.is_file() and p.stat().st_uid==0 and not p.stat().st_mode&0o022)
        enabled.update(pem_set(p.read_bytes()))
    bundle=path("/etc/ssl/certs/ca-certificates.crt")
    need(bundle.stat().st_uid==0 and not bundle.stat().st_mode&0o022 and 0<bundle.stat().st_size<=2_000_000)
    raw=bundle.read_bytes()
    need(enabled and pem_set(raw)==enabled)
    return raw,dict(checked_at=atime(),ca_sha256=digest(raw),packaged_enabled_roots=len(enabled),
                    package_version=out("dpkg-query","-W","-f=\x24{Version}","ca-certificates"),local_extra_roots=False)
def resolve():
    infos=socket.getaddrinfo(HOST,443,socket.AF_INET,socket.SOCK_STREAM)
    ips=sorted({x[4][0] for x in infos},key=ipaddress.IPv4Address)
    need(ips and all((a:=ipaddress.IPv4Address(v)).is_global and not a.is_multicast and not a.is_reserved for v in ips))
    return dict(checked_at=atime(),host=HOST,port=443,public_ipv4=ips,selected_ipv4=ips[0],dns_only=True)

def main():
    phase="ARGUMENTS"
    try:
        need(len(sys.argv)==10 and sys.argv[1]=="--local" and os.geteuid()==0 and sys.flags.isolated and __debug__)
        vault,port,oid,system,name,key,proof,evidence=sys.argv[2:]
        vault,proof,evidence=map(path,(vault,proof,evidence))
        need(port.isdecimal() and 1024<=int(port)<=65535 and oid.isdecimal() and system.isdecimal()
             and name and name.strip()==name and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",key))
        need(proof.parent==evidence.parent==Path("/dev/shm") and proof!=evidence
             and proof.stat().st_uid==UID and stat.S_IMODE(proof.stat().st_mode)==0o700 and not evidence.exists())
        need(len(Path("/proc/swaps").read_text().splitlines())==1 and
             any(l.split()[1:3]==["/dev/shm","tmpfs"] for l in Path("/proc/mounts").read_text().splitlines()))
        phase="RESTORED_HOST"
        need(out("findmnt","-rn","--target",vault,"-o","TARGET")==str(vault) and
             out("findmnt","-rn","--target",vault,"-o","FSTYPE")=="ext4")
        source=Path(out("findmnt","-rn","--target",vault,"-o","SOURCE"))
        need(source.is_absolute())
        need(stat.S_ISBLK(source.stat().st_mode) and out("lsblk","-dnro","TYPE",source)=="crypt" and
             len(re.findall(r"(?m)^\s*type:\s+LUKS2\s*$",out("cryptsetup","status",source)))==1)
        data,sock=path(str(vault/"pgdata")),path(str(vault/"socket"))
        pguid=int(out("id","-u","postgres"))
        need(data.stat().st_dev==sock.stat().st_dev==vault.stat().st_dev and data.stat().st_uid==pguid
             and (data/"PG_VERSION").read_text().strip()=="17")
        sm=(sock/f".s.PGSQL.{port}").lstat()
        need(stat.S_ISSOCK(sm.st_mode) and sm.st_uid==pguid)
        ctl=out("/usr/lib/postgresql/17/bin/pg_controldata",data)
        need(re.findall(r"(?m)^Database system identifier:\s+(\d+)\s*$",ctl)==[system])
        pidfile=(data/"postmaster.pid").read_text().splitlines()
        need(len(pidfile)>=6 and pidfile[0].isdecimal() and pidfile[1]==str(data) and pidfile[3]==port
             and pidfile[4]==str(sock))
        pid=pidfile[0]
        need(Path("/proc/"+pid+"/exe").resolve()==Path("/usr/lib/postgresql/17/bin/postgres"))
        phase="CARD"
        raw=run("runuser","-u","postgres","--","/usr/lib/postgresql/17/bin/psql",
                *psql_args(port,data,sock,oid,system,name,key),inp=SQL.encode())
        card=card_value(raw,key)
        evidence.mkdir(mode=0o700)
        ch=put(evidence/"card.json",card)
        proofrow=dict(checked_at=atime(),card_sha256=ch,cluster_identity_verified=True,local_unix_no_tcp=True,
                      pg_version="17.12",readonly=True,unique_active_nonoffice=True,exact_mapping_columns=True)
        ph=put(evidence/"card-proof.json",proofrow)
        print("LOCAL_CARD_UNIQUE_READ_ONLY_OK "+ch+" "+ph,flush=True)
        phase="CA"
        raw,cap=ca_evidence()
        ca=proof/"provider-ca.pem"
        if ca.exists():
            need(ca.resolve()==ca and ca.stat().st_uid==0 and not ca.stat().st_mode&0o022 and ca.read_bytes()==raw)
        else:put(ca,raw,0,0o444)
        stage=proof/"stage"
        if not stage.exists():stage.mkdir(mode=0o700);os.chown(stage,UID,UID)
        need(stage.resolve()==stage and stage.is_dir() and stage.stat().st_uid==UID and
             stat.S_IMODE(stage.stat().st_mode)==0o700 and not any(stage.iterdir()))
        f=proof/"fingerprint.json"
        need(f.resolve()==f and f.is_file() and f.stat().st_uid==UID and stat.S_IMODE(f.stat().st_mode)==0o600 and f.stat().st_nlink==1)
        cap["fingerprint_file_sha256"]=digest(f.read_bytes())
        ah=put(evidence/"ca-proof.json",cap)
        print("DEBIAN_CA_PACKAGED_ROOTS_ONLY_OK "+ah,flush=True)
        phase="DNS"
        dh=put(evidence/"dns-proof.json",resolve())
        print("OFFICIAL_HOST_DNS_ONLY_OK "+dh,flush=True)
        print("LOCAL_EVIDENCE_READY_NO_PROVIDER_NO_GRANT",flush=True)
        return 0
    except BaseException:
        print("LOCAL_EVIDENCE_HOLD_"+phase,flush=True)
        return 78
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("LOCAL_EVIDENCE_OFF")
    else:raise SystemExit(main())
