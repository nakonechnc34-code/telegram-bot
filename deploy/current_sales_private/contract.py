"""Explicit private Sales current-projection binding. No provider or auth issuer."""
from dataclasses import dataclass
from datetime import datetime,date,timedelta,timezone
from hashlib import sha256
import hmac
from uuid import uuid4
import json
import os
from pathlib import Path
import re
import stat
from uuid import UUID

from utils.modular_iiko_kernel import CLOCK,valid_restaurant_key
from utils.modular_sales_kernel import CHANNELS

SOURCE_SYNTHETIC="SYNTHETIC_PROJECTION_V1"
SOURCE_ACTUAL="IIKO_CURRENT_QUALIFIED_V1"
DATABASES={SOURCE_SYNTHETIC:"wokker_iiko_kernel_fixture",SOURCE_ACTUAL:"wokker_iiko_kernel_private"}
READER_ROLE="wokker_sales_private_reader"
PORTAL_UID=10003
READER_UID=10002
SOCK="/reader/current.sock"
IPC_KEY="/keys/ipc"
SOURCE_RECEIPT="/bindings/source.json"
OWNER_RECEIPT="/bindings/authority.json"


def need(value):
    if not value:raise ValueError("private_current_sales_hold")


def digest(raw):return sha256(raw).hexdigest()


def exact(obj,keys):need(type(obj) is dict and set(obj)==set(keys.split()))


def pairs(items):
    result={}
    for k,v in items:
        need(k not in result);result[k]=v
    return result


def decode(raw):return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))


def canonical(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def pin(value):
    need(type(value) is str and re.fullmatch(r"[a-f0-9]{64}",value) is not None)
    return value


def uid(value):
    u=UUID(value);need(str(u)==value and u.int!=0);return value


def utc(value):
    d=datetime.fromisoformat(value);need(d.utcoffset()==timedelta(0) and d.isoformat()==value);return d


def path(value):
    p=Path(value);need(type(value) is str and p.is_absolute() and p.resolve()==p);return p


def private(pathname,expected,limit=16384):
    p=path(str(pathname))
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid in (0,os.getuid()) and m.st_nlink==1
             and stat.S_IMODE(m.st_mode) in (0o400,0o440,0o600) and 0<m.st_size<=limit)
        raw=f.read(limit+1)
    need(0<len(raw)<=limit and digest(raw)==pin(expected))
    return raw


def day_pair(now):
    today=now.astimezone(CLOCK).date()
    return (today-timedelta(days=1),today)


def window(dates,until):
    now=datetime.now(timezone.utc)
    need(type(dates) is list and dates==[d.isoformat() for d in day_pair(now)])
    expires=utc(until)
    need(now<expires<=now+timedelta(minutes=30))
    return tuple(date.fromisoformat(d) for d in dates),expires


@dataclass(frozen=True)
class ReaderBinding:
    file:Path
    sha:str
    kind:str
    company:str
    source_proof:str
    qualifier:str
    source_finished:datetime
    ipc_pin:str
    view_pin:str
    account:str
    revision:str
    key:str
    mapping:str
    department:str
    candidate:str
    arm:str
    ledger:str
    approval:str
    gate:str
    observed:datetime
    days:tuple
    expires:datetime
    day_pins:tuple
    channels:tuple
    database:str
    db_oid:int
    socket_dir:Path
    port:int
    socket_identity:tuple

    def current(self):
        need(load_reader(self.file,self.sha)==self)


def load_reader(filename,sha):
    m=decode(private(filename,sha))
    exact(m,"format source_kind company_binding_sha256 source_proof_sha256 ipc_key_sha256 projection_view_sha256 account revision restaurant mapping department candidate_sha256 arm_sha256 ledger_sha256 approval_sha256 gate_sha256 source_observed_at dates expires_at day_pins channels database database_oid socket_dir port device inode owner_uid")
    need(m["format"]=="PRIVATE_CURRENT_READER_V1" and m["source_kind"] in DATABASES
         and m["database"]==DATABASES[m["source_kind"]] and valid_restaurant_key(m["restaurant"]))
    ds,expiry=window(m["dates"],m["expires_at"])
    observed=utc(m["source_observed_at"])
    need(observed<=datetime.now(timezone.utc) and day_pair(observed)==ds)
    exact(m["day_pins"]," ".join(m["dates"]))
    dp=[]
    for d in ds:
        v=m["day_pins"][d.isoformat()];exact(v,"digest generation content_candidate_sha256")
        need(type(v["generation"]) is int and 1<=v["generation"]<=2048)
        dp.append((d,pin(v["digest"]),v["generation"],pin(v["content_candidate_sha256"])))
    proof=decode(private(SOURCE_RECEIPT,m["source_proof_sha256"]))
    exact(proof,"format source_kind company_binding_sha256 account revision restaurant mapping department candidate_sha256 arm_sha256 ledger_sha256 approval_sha256 gate_sha256 source_observed_at source_finished_at dates qualifier_sha source_evidence_sha256 actual_scope_verified actual_single_collector_verified actual_cutoff_verified actual_publication_approved")
    actual=m["source_kind"]==SOURCE_ACTUAL
    need(proof["format"]==("ACTUAL_CURRENT_SOURCE_RECEIPT_V1" if actual else "SYNTHETIC_CURRENT_SOURCE_RECEIPT_V1")
         and all(proof[k]==m[k] for k in ("source_kind","company_binding_sha256","account","revision","restaurant","mapping",
             "department","candidate_sha256","arm_sha256","ledger_sha256","approval_sha256","gate_sha256","source_observed_at","dates"))
         and all(proof[k] is actual for k in ("actual_scope_verified","actual_single_collector_verified",
             "actual_cutoff_verified","actual_publication_approved"))
         and type(proof["qualifier_sha"]) is str and re.fullmatch(r"[a-f0-9]{40}",proof["qualifier_sha"]))
    pin(proof["source_evidence_sha256"])
    source_finished=utc(proof["source_finished_at"])
    need(timedelta(0)<=observed-source_finished<=timedelta(seconds=90))
    channels=m["channels"]
    need(type(channels) is dict and len(channels)<=500
         and all(type(k) is str and 0<len(k)<=150 and k.isprintable()
                 and k==k.strip() and v in CHANNELS for k,v in channels.items()))
    sd=path(m["socket_dir"])
    need(sd==Path("/run/postgresql") and type(m["port"]) is int and 1024<=m["port"]<=65535
         and type(m["database_oid"]) is int and m["database_oid"]>0
         and all(type(m[k]) is int and m[k]>0 for k in ("device","inode","owner_uid")))
    meta=(sd/f".s.PGSQL.{m['port']}").lstat()
    identity=(m["device"],m["inode"],m["owner_uid"])
    need(stat.S_ISSOCK(meta.st_mode) and identity==(meta.st_dev,meta.st_ino,meta.st_uid))
    return ReaderBinding(path(str(filename)),pin(sha),m["source_kind"],pin(m["company_binding_sha256"]),
         pin(m["source_proof_sha256"]),proof["qualifier_sha"],source_finished,pin(m["ipc_key_sha256"]),pin(m["projection_view_sha256"]),uid(m["account"]),uid(m["revision"]),m["restaurant"],pin(m["mapping"]),
         uid(m["department"]),pin(m["candidate_sha256"]),pin(m["arm_sha256"]),pin(m["ledger_sha256"]),
         pin(m["approval_sha256"]),pin(m["gate_sha256"]),observed,ds,expiry,tuple(dp),tuple(sorted(channels.items())),
         m["database"],m["database_oid"],sd,m["port"],identity)


@dataclass(frozen=True)
class PortalBinding:
    file:Path
    sha:str
    principal:int
    key:str
    reader_sha:str
    company:str
    authority:str
    source_proof:str
    ipc_pin:str
    kind:str
    days:tuple
    expires:datetime

    def current(self):
        need(load_portal(self.file,self.sha)==self)


def load_portal(filename,sha):
    m=decode(private(filename,sha))
    exact(m,"format principal restaurant reader_sha256 company_binding_sha256 owner_authority_sha256 source_proof_sha256 ipc_key_sha256 source_kind dates expires_at")
    need(m["format"]=="PRIVATE_CURRENT_PORTAL_V1" and type(m["principal"]) is int and 0<m["principal"]<2**63
         and valid_restaurant_key(m["restaurant"]) and m["source_kind"] in DATABASES)
    ds,expiry=window(m["dates"],m["expires_at"])
    authority=decode(private(OWNER_RECEIPT,m["owner_authority_sha256"]))
    exact(authority,"format principal company_binding_sha256 source_kind checked_at expires_at issuer_evidence_sha256 actual_current_owner_verified actual_sales_permission_verified native_session_required")
    actual=m["source_kind"]==SOURCE_ACTUAL
    now=datetime.now(timezone.utc)
    checked=utc(authority["checked_at"]);adue=utc(authority["expires_at"])
    need(authority["format"]==("ACTUAL_CURRENT_OWNER_RECEIPT_V1" if actual else "SYNTHETIC_CURRENT_OWNER_RECEIPT_V1")
         and authority["principal"]==m["principal"] and authority["company_binding_sha256"]==m["company_binding_sha256"]
         and authority["source_kind"]==m["source_kind"] and authority["native_session_required"] is True
         and authority["actual_current_owner_verified"] is actual and authority["actual_sales_permission_verified"] is actual
         and timedelta(0)<=now-checked<=timedelta(minutes=30)
         and now<expiry<=adue<=checked+timedelta(minutes=30))
    pin(authority["issuer_evidence_sha256"])
    return PortalBinding(path(str(filename)),pin(sha),m["principal"],m["restaurant"],pin(m["reader_sha256"]),
            pin(m["company_binding_sha256"]),pin(m["owner_authority_sha256"]),pin(m["source_proof_sha256"]),pin(m["ipc_key_sha256"]),
            m["source_kind"],ds,expiry)


def request_for(b,reader_sha):
    return {"binding_sha256":reader_sha,"company_binding_sha256":b.company,
            "source_proof_sha256":b.source_proof,"source_kind":b.kind,
            "restaurant":b.key,"dates":[d.isoformat() for d in b.days]}


def ipc_key(b):
    key=private(IPC_KEY,b.ipc_pin,64)
    need(re.fullmatch(rb"[a-f0-9]{64}",key) is not None)
    return bytes.fromhex(key.decode())


def signed(body,b,nonce=None):
    value={"body":body,"issued_at":datetime.now(timezone.utc).isoformat(),"nonce":nonce or str(uuid4())}
    value["mac"]=hmac.new(ipc_key(b),canonical(value),sha256).hexdigest()
    return value


def verify_signed(value,b,nonce=None):
    exact(value,"body issued_at nonce mac")
    at=utc(value["issued_at"]);n=uid(value["nonce"])
    need((nonce is None or n==nonce) and abs(datetime.now(timezone.utc)-at)<=timedelta(seconds=10))
    mac=pin(value["mac"])
    data={k:value[k] for k in ("body","issued_at","nonce")}
    need(hmac.compare_digest(mac,hmac.new(ipc_key(b),canonical(data),sha256).hexdigest()))
    return value["body"],n,at
