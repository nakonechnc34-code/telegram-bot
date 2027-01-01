"""CORE active restaurant card export; exact protected restored PG read-only.

No iiko HTTP, app writes, credentials, names/IDs to stdout or roster changes.
Private root-owned directory evidence only; root authorizes separate TREE.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
from datetime import datetime,timezone

HELPER_SHA="4c8e0f17896b2aaed045cd4103e8d0d989778d28834281071b743ff4925a309f"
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
  WITH active AS (
    SELECT key FROM public.restaurants
    WHERE lower(btrim(key))<>'office' AND lower(btrim(name))<>(chr(1086)||chr(1092)||chr(1080)||chr(1089))
      AND lower(btrim(coalesce(force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
  ), eligible AS (
    SELECT a.key AS key,i.iiko_name::text AS name,i.iiko_code::text AS code
    FROM active a JOIN public.restaurant_integrations i ON i.restaurant_key=a.key
    WHERE (SELECT count(*) FROM public.restaurant_integrations j WHERE j.restaurant_key=a.key)=1
      AND nullif(btrim(i.iiko_name::text),'') IS NOT NULL AND nullif(btrim(i.iiko_code::text),'') IS NOT NULL
      AND (SELECT count(*) FROM public.restaurant_integrations j WHERE j.iiko_name::text=i.iiko_name::text AND j.iiko_code::text=i.iiko_code::text)=1
  ) SELECT json_build_object('active_count',(SELECT count(*) FROM active),
      'active_keys_unique',(SELECT count(*)=count(DISTINCT key COLLATE "C") FROM active),
      'cards',coalesce((SELECT json_agg(json_build_object('key',key,'name',name,'code',code) ORDER BY key COLLATE "C") FROM eligible),'[]'::json));
 \endif
\endif
ROLLBACK;
"""
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def decode(raw):
    def pairs(xs):d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw,object_pairs_hook=pairs)

def card(c):
    need(type(c)is dict and set(c)=={"key","name","code"}
         and type(c["key"])is str and re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}",c["key"])
         and c["key"].lower()!="office")
    need(all(type(c[k])is str and 0<len(c[k])<=lim and c[k]==c[k].strip() and c[k].isprintable()
             for k,lim in (("name",150),("code",40))))
    return dict(c,digest=sha(json.dumps([c["key"],c["name"],c["code"]],ensure_ascii=False,separators=(",",":")).encode()))

def parse(raw):
    v=decode(raw);need(set(v)=={"active_count","active_keys_unique","cards"} and v["active_keys_unique"] is True
        and type(v["active_count"])is int and 1<=v["active_count"]<=50 and type(v["cards"])is list
        and 1<=len(v["cards"])<=v["active_count"])
    cards=[card(c) for c in v["cards"]]
    need(len({c["key"] for c in cards})==len(cards)==len({(c["name"],c["code"]) for c in cards}))
    return dict(version=1,action="CORE_PRIVATE_ACTIVE_NONOFFICE_DIRECTORY_CARDS_READ_ONLY",checked_at=datetime.now(timezone.utc).isoformat(),
        cluster_identity_verified=True,local_unix_no_tcp=True,readonly=True,exact_mapping_columns=True,office_closed_excluded=True,
        active_count=v["active_count"],eligible_count=len(cards),unmapped_count=v["active_count"]-len(cards),cards=cards)

def export(helper,vault,port,oid,system,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__)
    p=Path(helper);st=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0
        and not st.st_mode&0o022 and st.st_nlink==1 and sha(p.read_bytes())==HELPER_SHA)
    spec=importlib.util.spec_from_file_location(p.stem,p);h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
    vault,output=h.path(vault),h.path(output)
    need(port.isdecimal() and 1024<=int(port)<=65535 and oid.isdecimal() and system.isdecimal()
         and output.parent==Path("/dev/shm") and not output.exists()
         and len(Path("/proc/swaps").read_text().splitlines())==1 and any(l.split()[1:3]==["/dev/shm","tmpfs"] for l in Path("/proc/mounts").read_text().splitlines()))
    need(h.out("findmnt","-rn","--target",vault,"-o","TARGET")==str(vault) and h.out("findmnt","-rn","--target",vault,"-o","FSTYPE")=="ext4")
    source=Path(h.out("findmnt","-rn","--target",vault,"-o","SOURCE"))
    need(source.is_absolute() and stat.S_ISBLK(source.stat().st_mode) and h.out("lsblk","-dnro","TYPE",source)=="crypt"
         and len(re.findall(r"(?m)^\s*type:\s+LUKS2\s*$",h.out("cryptsetup","status",source)))==1)
    data,sock=h.path(str(vault/"pgdata")),h.path(str(vault/"socket"));pguid=int(h.out("id","-u","postgres"))
    need(data.stat().st_dev==sock.stat().st_dev==vault.stat().st_dev and data.stat().st_uid==pguid
         and (data/"PG_VERSION").read_text().strip()=="17")
    sm=(sock/f".s.PGSQL.{port}").lstat();need(stat.S_ISSOCK(sm.st_mode) and sm.st_uid==pguid)
    ctl=h.out("/usr/lib/postgresql/17/bin/pg_controldata",data)
    need(re.findall(r"(?m)^Database system identifier:\s+(\d+)\s*$",ctl)==[system])
    pidfile=(data/"postmaster.pid").read_text().splitlines()
    need(len(pidfile)>=6 and pidfile[0].isdecimal() and pidfile[1]==str(data) and pidfile[3]==port and pidfile[4]==str(sock))
    need(Path("/proc/"+pidfile[0]+"/exe").resolve()==Path("/usr/lib/postgresql/17/bin/postgres"))
    raw=h.run("runuser","-u","postgres","--","/usr/lib/postgresql/17/bin/psql",
          *h.psql_args(port,data,sock,oid,system,"unused","unused"),inp=SQL.encode())
    doc=parse(raw);digest=h.put(output,enc(doc),0,0o400)
    print("CORE_LOCAL_ACTIVE_DIRECTORY_CARDS_READ_ONLY",doc["active_count"],doc["eligible_count"],doc["unmapped_count"],digest,flush=True)

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_LOCAL_DIRECTORY_EXPORT_OFF")
    else:
        try:need(len(sys.argv)==8 and sys.argv[1]=="--export");export(*sys.argv[2:])
        except BaseException:print("CORE_LOCAL_DIRECTORY_EXPORT_HOLD_NO_IDENTIFIERS",flush=True);raise SystemExit(78) from None
