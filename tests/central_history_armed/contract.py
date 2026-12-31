"""Externally pinned, expiring one-owner/file-only operator contract.

No actual identifiers, connection values, archive paths or secrets are in
source. Only the single private SHA-pinned manifest may supply them. Actual
source queries are fixed and strictly read-only; no generic SQL/DSN parameter.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
from types import SimpleNamespace
import zipfile

HEX=re.compile(r"[a-f0-9]{64}")
PROOF="HISTORICAL_FILE_GROUP_MATCH_ONLY"


def need(condition):
    if not condition:
        raise ValueError("HOLD")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def pairs(items):
    out={}
    for k,v in items:
        need(k not in out)
        out[k]=v
    return out


def exact_keys(obj,keys):
    need(type(obj) is dict and set(obj)==set(keys.split()))
    return obj


def sha_value(value):
    need(type(value) is str and HEX.fullmatch(value) and value!="0"*64)
    return value


def private(path,expected):
    sha_value(expected)
    path=Path(path)
    need(path.is_absolute() and path.resolve(strict=True)==path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_uid==0
             and stat.S_IMODE(info.st_mode)==0o600 and 0<info.st_size<=16384)
        raw=f.read(16385)
    need(len(raw)==info.st_size and digest(raw)==expected)
    return json.loads(raw,object_pairs_hook=pairs)


def absolute_path(value):
    need(type(value) is str and 0<len(value)<=4096 and "\x00" not in value)
    path=Path(value)
    need(path.is_absolute() and path.resolve(strict=True)==path)
    return path


def timepoint(value):
    need(type(value) is str)
    t=datetime.fromisoformat(value)
    need(t.tzinfo is not None and t.utcoffset() is not None)
    return t.astimezone(timezone.utc)


@dataclass(frozen=True)
class Arm:
    manifest:dict
    manifest_sha:str
    principal:int
    deadline:datetime


def arm_manifest(path,expected,now=None):
    """External pin is the operator/owner consent boundary, not a self-hash.

    The authority receipt and consent receipt must come from the already
    reviewed, current registry/owner consent process; a restored snapshot
    alone cannot be represented as current authority.
    """
    now=now or datetime.now(timezone.utc)
    m=exact_keys(private(path,expected),"version authority source proof")
    need(m["version"]=="closed-archive-owner-v1")
    a=exact_keys(m["authority"],"principal current_owner_verified owner_authority_receipt_sha256 consent_receipt_sha256 checked_at expires_at")
    need(type(a["principal"]) is int and 0<a["principal"]<2**63 and a["current_owner_verified"] is True)
    sha_value(a["owner_authority_receipt_sha256"]);sha_value(a["consent_receipt_sha256"])
    checked,expires=timepoint(a["checked_at"]),timepoint(a["expires_at"])
    need(checked<=now<expires<=checked+timedelta(minutes=30) and now-checked<=timedelta(minutes=15))
    s=exact_keys(m["source"],"socket data_dir port db role version system_id source_identity_receipt_sha256")
    absolute_path(s["socket"]);absolute_path(s["data_dir"]);sha_value(s["source_identity_receipt_sha256"])
    need(type(s["port"]) is int and 1<=s["port"]<=65535 and s["role"]=="postgres"
         and type(s["db"]) is str and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,62}",s["db"])
         and type(s["version"]) is str and re.fullmatch(r"17[0-9]{4}",s["version"])
         and type(s["system_id"]) is str and re.fullmatch(r"[0-9]{1,20}",s["system_id"]) and s["system_id"]!="0")
    p=exact_keys(m["proof"],"plan plan_sha256 zip zip_sha256 source_manifest_sha256 expected_files prior_independent_catalog_verified")
    for k in ("plan_sha256","zip_sha256","source_manifest_sha256"):
        sha_value(p[k])
    absolute_path(p["plan"]);absolute_path(p["zip"])
    need(type(p["expected_files"]) is int and 1<=p["expected_files"]<=50000
         and p["prior_independent_catalog_verified"] is True)
    return Arm(m,expected,a["principal"],expires)


@dataclass(frozen=True)
class Row:
    principal:int
    key:str
    day:date
    amount:Decimal
    revision:str
    deadline:datetime


def assert_fresh(a):
    need(type(a) is Arm and datetime.now(timezone.utc)<a.deadline)


def owner_guard(query,principal):
    """Only after exact source identity guard; same RR read-only transaction.

    No password/hash/login/identity attributes are returned, only a psql
    variable. The approved owner role in this restored registry is necessary,
    but independent current-authority receipt remains necessary as well.
    """
    need(type(principal) is int and 0<principal<2**63)
    marker=b"\\if :identity_ok\n"
    end=b"\n\\else\nROLLBACK;\n\\endif\n"
    need(type(query) is bytes and query.count(marker)==1 and query.endswith(end)
         and b"BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;" in query)
    guard=(f"""
SELECT coalesce(count(*)=1 AND bool_and(is_super_admin IS TRUE AND is_fired IS FALSE
  AND coalesce(btrim(position),'')<>'' AND lower(btrim(position))<>'тайный гость'),false) AS owner_ok
FROM public.users WHERE user_id={principal}
\\gset
\\if :owner_ok
""").encode()
    q=query[:-len(end)].replace(marker,marker+guard,1)
    return q+b"\n\\else\nROLLBACK;\n\\endif"+end


def prove(a,legacy,z,plan,identity,execute):
    """Exactly one #958 query and parser invocation; only private digest+row escape."""
    assert_fresh(a)
    p=a.manifest["proof"]
    src=a.manifest["source"]
    need(identity=={"expected_db":src["db"],"expected_role":src["role"],"expected_version":src["version"],
                    "expected_data_dir":src["data_dir"],"expected_port":src["port"],
                    "expected_socket":src["socket"],"expected_system_id":src["system_id"]}
         or identity=={"expected_db":src["db"],"expected_role":src["role"],"expected_version":src["version"],
                    "expected_data_dir":src["data_dir"],"expected_port":str(src["port"]),
                    "expected_socket":src["socket"],"expected_system_id":src["system_id"]})
    key=plan.get("approved_key")
    need(type(key) is str and 0<len(key)<=150 and key.isprintable() and key==key.strip()
         and key.casefold()!="office")
    day=date.fromisoformat(plan["approved_day"])
    amount=Decimal(plan["expected_total"])
    need(amount.is_finite() and amount>0)
    mapping=legacy.catalog(z,p["expected_files"],p["source_manifest_sha256"])
    captured=[]
    def run(query):
        need(not captured)
        raw=execute(owner_guard(query,a.principal))
        need(type(raw) is bytes and len(raw)<=8192)
        captured.append(raw)
        return raw
    need(legacy.review(z,mapping,plan,identity,run)==PROOF and len(captured)==1)
    selected,group=captured[0].decode().splitlines()
    kind,group_sha=group.split("|",1)
    need(kind=="HISTORICAL_MATCH_FILE_METADATA_ONLY" and selected in mapping)
    sha_value(group_sha)
    _,_,member_sha=mapping[selected]
    revision=digest(json.dumps({"contract":"archive-owner-file-v1","arm":a.manifest_sha,
      "plan":p["plan_sha256"],"zip":p["zip_sha256"],"manifest":p["source_manifest_sha256"],
      "workbook":member_sha,"groups":group_sha,"source_system":identity["expected_system_id"],
      "source_version":identity["expected_version"],"principal":a.principal,"key":key,
      "day":day.isoformat(),"amount":str(amount),"proof":PROOF},sort_keys=True,separators=(",",":"),ensure_ascii=False).encode())
    assert_fresh(a)
    return Row(a.principal,key,day,amount,revision,a.deadline)


def operator_source(a,legacy):
    """Exact externally pinned existing local PG identity, no arbitrary SQL.

    The operator cannot override socket/port/role/db/paths on command line.
    All proof details stay in private memory; no rows printed, no writes to
    source or mount, no external provider and no app connection.
    """
    assert_fresh(a)
    need(os.getuid()==os.geteuid()==0)
    s,p=a.manifest["source"],a.manifest["proof"]
    args=SimpleNamespace(socket=Path(s["socket"]),data_dir=Path(s["data_dir"]),port=s["port"],
                         db=s["db"],role=s["role"],version=s["version"],system_id=s["system_id"])
    identity=legacy.identity_args(args)
    plan=legacy.safe_read_plan(Path(p["plan"]),p["plan_sha256"])
    # The protected ZIP and exact independent prior receipt are mandatory.
    with legacy.open_protected(Path(p["zip"])) as stream:
        before=os.fstat(stream.fileno());seal=legacy.inspect_mount(Path(p["zip"]),before)
        need(hashlib.file_digest(stream,"sha256").hexdigest()==p["zip_sha256"])
        stream.seek(0)
        env={"PATH":"/usr/bin:/usr/sbin:/bin","LC_ALL":"C","PGPASSFILE":"/dev/null","PGCONNECT_TIMEOUT":"3",
             "PGOPTIONS":"-c default_transaction_read_only=on"}
        cmd=["/usr/sbin/runuser","-u","postgres","--","/usr/bin/psql","-XqAtw","-v","ON_ERROR_STOP=1",
             "-h",s["socket"],"-p",str(s["port"]),"-U","postgres","-d",s["db"]]
        def execute(q):
            result=sp.run(cmd,input=q,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=25,env=env)
            need(result.returncode==0)
            return result.stdout
        with zipfile.ZipFile(stream) as z:
            row=prove(a,legacy,z,plan,identity,execute)
        after=os.fstat(stream.fileno())
        need((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==
             (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)
             and legacy.inspect_mount(Path(p["zip"]),after)==seal)
        stream.seek(0)
        need(hashlib.file_digest(stream,"sha256").hexdigest()==p["zip_sha256"])
    assert_fresh(a)
    return row
