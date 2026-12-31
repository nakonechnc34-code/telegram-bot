"""Explicit local OFF legacy workbook review. Only enum output; no DB writes.

Requires previously verified private archive catalog and exact accepted restored
identity. No credentials, archive extraction, runtime app/startup or external
provider. The XLSX parser runs in a separate empty network namespace.
"""
from pathlib import Path
from datetime import date, datetime
from decimal import Decimal
import argparse
import base64
import hashlib
import io
import json
import os
import re
import socket
import stat
import subprocess as sp
import sys
import zipfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(HERE.parent/"offline_operator"))
from protected_dump import open_protected, inspect_mount

FOLDER="data/uploads/sales"  # existing generic application storage convention
PREFIX="/data/"+FOLDER+"/"
BASENAME=re.compile(r"[0-9]{8}_[0-9]{6}_[a-f0-9]{8}\.(xlsx|csv)")
HEX=re.compile(r"[0-9a-f]{64}")
CLASSIFY_SHA="22b3674a3e34cf0558cd0ef56e9eab0a9bd2188f3cd82ada20f1de1999650fa5"


def no_duplicates(pairs):
    out={}
    for k,v in pairs:
        if k in out:
            raise ValueError()
        out[k]=v
    return out


def safe_read_plan(path,sha):
    if (not path.is_absolute() or path.resolve(strict=True)!=path or not HEX.fullmatch(sha)):
        raise ValueError()
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>8192:
            raise ValueError()
        raw=f.read(8193)
    if len(raw)>8192 or hashlib.sha256(raw).hexdigest()!=sha:
        raise ValueError()
    p=json.loads(raw,object_pairs_hook=no_duplicates)
    if type(p) is not dict or p.get("reference_approved") is not True:
        raise ValueError()
    for name in ("approved_name", "source_label"):
        value=p.get(name,p.get("approved_name"))
        if type(value) is not str or not re.fullmatch(r"[\w .-]{1,150}",value) or value!=value.strip():
            raise ValueError()
    day=date.fromisoformat(p["approved_day"])
    at=datetime.fromisoformat(p["archive_at"])
    if at.utcoffset() is None or day>=at.date():
        raise ValueError()
    total=p["expected_total"]
    if type(total) is not str or not re.fullmatch(r"[0-9]{1,14}\.[0-9]{2}",total) or Decimal(total)<=0:
        raise ValueError()
    groups=p["expected_groups"]
    if type(groups) is not int or not 1<=groups<=4096:
        raise ValueError()
    if "approved_key" in p and (type(p["approved_key"]) is not str or not re.fullmatch(r"[\w .-]{1,150}",p["approved_key"])):
        raise ValueError()
    return p


def catalog(z,expected_count,known_sha=None):
    """Actual archive format: exact folder, exact basename members, no inference."""
    entries=z.infolist()
    if not 1<=expected_count<=50000 or len(entries)!=expected_count+1:
        raise ValueError()
    names=[x.filename for x in entries]
    if len({n.casefold() for n in names})!=len(names) or "MANIFEST.json" not in names:
        raise ValueError()
    for x in entries:
        mode=stat.S_IFMT(x.external_attr>>16)
        if x.is_dir() or mode not in (0,stat.S_IFREG) or x.flag_bits & 1:
            raise ValueError()
        if x.filename!="MANIFEST.json" and not BASENAME.fullmatch(x.filename):
            raise ValueError()
    if z.getinfo("MANIFEST.json").file_size>8*1024*1024:
        raise ValueError()
    raw=z.read("MANIFEST.json")
    if known_sha is not None and (not HEX.fullmatch(known_sha) or hashlib.sha256(raw).hexdigest()!=known_sha):
        raise ValueError()
    m=json.loads(raw,object_pairs_hook=no_duplicates)
    if type(m) is not dict or set(m)!={"files","folder"} or m["folder"]!=FOLDER or type(m["files"]) is not dict:
        raise ValueError()
    files=m["files"]
    if set(files)!=set(names)-{"MANIFEST.json"} or len(files)!=expected_count:
        raise ValueError()
    result={}
    for name,e in files.items():
        if (type(e) is not dict or set(e)!={"size","sha256"} or type(e["size"]) is not int
            or not 1<=e["size"]<=10*1024*1024 or e["size"]!=z.getinfo(name).file_size
            or type(e["sha256"]) is not str or not HEX.fullmatch(e["sha256"])):
            raise ValueError()
        if name.endswith(".xlsx"):
            result[PREFIX+name]=(name,e["size"],e["sha256"])
    return result


def query_sql(plan,identity,allowed_paths):
    """One RR read-only transaction: identity, exact manifested DB path, #957 group evidence."""
    values={k:plan[k] for k in ("approved_name","approved_day","expected_total","expected_groups","archive_at")}
    values.update(identity)
    values.update(approved_key=plan.get("approved_key",""),verified_paths=json.dumps(sorted(allowed_paths),ensure_ascii=True),
                  include_evidence="true")
    if any("'" in str(v) or "\\" in str(v) or "\r" in str(v) or "\n" in str(v) or "\0" in str(v) for v in values.values()):
        raise ValueError()
    prefix="".join("\\set "+k+" '"+str(v)+"'\n" for k,v in values.items())
    raw=(HERE/"classify.sql").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=CLASSIFY_SHA:
        raise ValueError()
    marker="WITH candidates AS ("
    head,tail=raw.decode().split(marker,1)
    if "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;" not in head or tail.count("ROLLBACK;")!=1:
        raise ValueError()
    guard="""SELECT (
      current_database()=:'expected_db' AND current_user=:'expected_role' AND session_user=current_user
      AND current_setting('server_version_num')=:'expected_version'
      AND current_setting('data_directory')=:'expected_data_dir'
      AND current_setting('port')=:'expected_port' AND current_setting('listen_addresses')=''
      AND current_setting('transaction_read_only')='on'
      AND inet_server_addr() IS NULL AND inet_client_addr() IS NULL
      AND :'expected_socket'=ANY(string_to_array(replace(current_setting('unix_socket_directories'),', ',','),','))
      AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_system_id'
    ) AS identity_ok
\\gset
\\if :identity_ok
WITH c AS (
 SELECT key,name,force_status FROM public.restaurants WHERE lower(btrim(name))=lower(:'approved_name')
), k AS (
 SELECT key FROM c WHERE (SELECT count(*) FROM c)=1 AND btrim(name)=:'approved_name'
 AND (:'approved_key'='' OR key=:'approved_key')
 AND lower(btrim(key))<>'office' AND lower(btrim(name))<>'офис'
 AND lower(btrim(coalesce(force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
 AND :'approved_day'::date < (now() AT TIME ZONE 'Europe/Moscow')::date
), a AS (
 SELECT min(import_id) import_id FROM public.sales_records
 WHERE restaurant_key=(SELECT key FROM k) AND sale_date=:'approved_day'::date
 HAVING count(*)>0 AND count(import_id)=count(*) AND count(DISTINCT import_id)=1
)
SELECT i.file_path AS expected_db_path FROM a JOIN public.sales_imports i ON i.id=a.import_id
 WHERE i.status='completed' AND (:'verified_paths'::jsonb ? i.file_path)
\\gset
SELECT :'expected_db_path';
"""
    # On a failed identity, no business query runs.
    return (prefix+head+guard+marker+tail+"\n\\else\nROLLBACK;\n\\endif\n").encode()


def parser_child():
    # The parent launches under unshare --net; do not accept a fallback.
    raw=sys.stdin.buffer.read(15*1024*1024+1)
    if len(raw)>15*1024*1024:
        return "HOLD"
    m=json.loads(raw,object_pairs_hook=no_duplicates)
    if (os.stat("/proc/self/ns/net").st_ino==m["parent_netns"]
            or {n for _,n in socket.if_nameindex()}!={"lo"}):
        return "HOLD"
    data=base64.b64decode(m["workbook"],validate=True)
    from archive_group import review_archive
    phase=review_archive(data,expected_sha=m["expected_sha"],query_result=m["evidence"],
        approved_name=m["name"],source_label=m["source_label"],day=date.fromisoformat(m["day"]))
    return phase if phase=="HISTORICAL_FILE_GROUP_MATCH_ONLY" else "HOLD"


def parse_isolated(data,sha,evidence,plan):
    blob=json.dumps(dict(parent_netns=os.stat("/proc/self/ns/net").st_ino,
        workbook=base64.b64encode(data).decode(),expected_sha=sha,evidence=evidence,
        name=plan["approved_name"],source_label=plan.get("source_label",plan["approved_name"]),
        day=plan["approved_day"])).encode()
    env={"PATH":"/usr/bin:/usr/sbin:/bin","PYTHONPATH":str(ROOT),"PYTHONDONTWRITEBYTECODE":"1",
         "PYTHON_DOTENV_DISABLED":"1","HOME":"/tmp","DATABASE_URL":"postgresql://fixture@127.0.0.1:1/unreachable",
         "ADMIN_PASSWORD":"unused-fixture-only"}
    out=sp.run(["/usr/bin/unshare","--net","--",sys.executable,str(Path(__file__).resolve()),"--internal-parser"],
        input=blob,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=60,env=env,cwd=ROOT)
    if out.returncode!=0 or out.stdout.strip()!=b"HISTORICAL_FILE_GROUP_MATCH_ONLY":
        raise ValueError()
    return "HISTORICAL_FILE_GROUP_MATCH_ONLY"


def review(z,mapping,plan,identity,execute):
    # All real DB path and group digest output lives in this process only.
    out=execute(query_sql(plan,identity,mapping)).decode("utf-8").splitlines()
    if len(out)!=2 or out[0] not in mapping or not re.fullmatch(r"HISTORICAL_MATCH_FILE_METADATA_ONLY\|[0-9a-f]{64}",out[1]):
        raise ValueError()
    member,size,sha=mapping[out[0]]
    data=z.read(member)
    if len(data)!=size or hashlib.sha256(data).hexdigest()!=sha:
        raise ValueError()
    return parse_isolated(data,sha,out[1],plan)


def identity_args(args):
    # Only existing local peer PostgreSQL, never a network host or DSN.
    for p in (args.socket,args.data_dir):
        if not p.is_absolute() or p.resolve(strict=True)!=p or not p.is_dir():
            raise ValueError()
    if not stat.S_ISSOCK((args.socket/f".s.PGSQL.{args.port}").stat().st_mode):
        raise ValueError()
    if not 1<=args.port<=65535 or not re.fullmatch(r"17[0-9]{4}",args.version):
        raise ValueError()
    if any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,62}",v) for v in (args.db,args.role)):
        raise ValueError()
    if not re.fullmatch(r"[0-9]{1,20}",args.system_id):
        raise ValueError()
    return dict(expected_db=args.db,expected_role=args.role,expected_version=args.version,
        expected_data_dir=str(args.data_dir),expected_socket=str(args.socket),expected_port=args.port,
        expected_system_id=args.system_id)


def operator(args):
    if os.getuid()!=0 or os.geteuid()!=0 or not args.prior_independent_catalog_verified:
        raise ValueError()
    plan=safe_read_plan(args.plan,args.plan_sha256)
    identity=identity_args(args)
    # #956 verifier requires root600 regular file on verified LUKS2 ext4.
    # No plaintext copies or chmod of existing archive.
    with open_protected(args.zip) as stream:
        before=os.fstat(stream.fileno()); seal=inspect_mount(args.zip,before)
        if args.zip_sha256:
            if not HEX.fullmatch(args.zip_sha256) or hashlib.file_digest(stream,"sha256").hexdigest()!=args.zip_sha256:
                raise ValueError()
            stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            mapping=catalog(z,args.expected_files,args.source_manifest_sha256)
            env={"PATH":"/usr/bin:/usr/sbin:/bin","LC_ALL":"C","PGPASSFILE":"/dev/null","PGCONNECT_TIMEOUT":"3",
                 "PGOPTIONS":"-c default_transaction_read_only=on"}
            a=["/usr/sbin/runuser","-u","postgres","--","/usr/bin/psql","-XqAtw","-v","ON_ERROR_STOP=1",
               "-h",str(args.socket),"-p",str(args.port),"-U",args.role,"-d",args.db]
            def execute(sql):
                r=sp.run(a,input=sql,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=20,env=env)
                if r.returncode!=0:
                    raise ValueError()
                return r.stdout
            result=review(z,mapping,plan,identity,execute)
        after=os.fstat(stream.fileno())
        if ((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=
                (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)
                or inspect_mount(args.zip,after)!=seal):
            raise ValueError()
        if args.zip_sha256:
            stream.seek(0)
            if hashlib.file_digest(stream,"sha256").hexdigest()!=args.zip_sha256:
                raise ValueError()
        return result


def main():
    if len(sys.argv)==1:
        print("OFF");return 0
    try:
        if sys.argv[1:]==["--internal-parser"]:
            result=parser_child()
        else:
            parser=argparse.ArgumentParser(exit_on_error=False,add_help=False)
            parser.add_argument("--review",action="store_true",required=True)
            parser.add_argument("--prior-independent-catalog-verified",action="store_true",required=True)
            for key in ("plan","zip","socket","data-dir"):
                parser.add_argument("--"+key,type=Path,required=True)
            for key in ("plan-sha256","db","role","version","system-id"):
                parser.add_argument("--"+key,required=True)
            parser.add_argument("--port",type=int,required=True)
            parser.add_argument("--expected-files",type=int,required=True)
            parser.add_argument("--source-manifest-sha256")
            parser.add_argument("--zip-sha256")
            # argparse normally echoes bad private arguments on error. Suppress
            # that by overriding the parser error mechanism to raise only.
            parser.error=lambda msg: (_ for _ in ()).throw(ValueError())
            result=operator(parser.parse_args())
        if result!="HISTORICAL_FILE_GROUP_MATCH_ONLY":
            raise ValueError()
    except (Exception,KeyboardInterrupt,SystemExit):
        print("HOLD");return 78
    print(result);return 0


if __name__=="__main__":
    sys.exit(main())
