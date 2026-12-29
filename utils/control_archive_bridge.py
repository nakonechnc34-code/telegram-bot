"""Private, OFF-by-default Control archive list bridge protocol (no public auth)."""
import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import struct
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat

PREFIX="WOKKER_CONTROL_ARCHIVE_"
CORE=PREFIX+"CORE_ENABLED"
READER=PREFIX+"READER_ENABLED"
PATH="/api/control/checks/archive/list"
TICKET="X-Wokker-Archive-Ticket"
DOMAIN=b"wokker-control-archive-list-v1\x00"
TTL=5
ERROR="Control archive reader unavailable"


def enabled(which):
    value=os.getenv(which)
    if value not in (None,"","0","1"):
        raise RuntimeError(ERROR)
    if value=="1" and os.getenv(READER if which==CORE else CORE) not in (None,"","0"):
        raise RuntimeError(ERROR)
    return value=="1"


def encode(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_-]+",value):
        raise ValueError()
    raw=base64.b64decode(value+"="*((-len(value))%4),altchars=b"-_",validate=True)
    if encode(raw)!=value:
        raise ValueError()
    return raw


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")


def _number(name):
    value=os.getenv(PREFIX+name,"")
    if not re.fullmatch(r"[1-9][0-9]{0,8}",value):
        raise ValueError()
    return int(value)


def _path(name):
    path=Path(os.getenv(PREFIX+name,""))
    if not path.is_absolute() or path.resolve()!=path:
        raise ValueError()
    return path


def _key_file(name,*,private,uid):
    path=_path(name)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as file:
        a=os.fstat(file.fileno())
        if (not stat.S_ISREG(a.st_mode) or a.st_size!=32
            or a.st_uid not in ((uid,) if private else (0,uid))
            or a.st_mode & (0o077 if private else 0o022)):
            raise ValueError()
        data=file.read(33)
    if len(data)!=32:
        raise ValueError()
    return data


@dataclass(frozen=True,repr=False)
class Config:
    path: Path
    core_uid: int
    reader_uid: int
    gid: int
    key: object

    def directory(self):
        p=self.path.parent
        a=p.lstat()
        if p.resolve()!=p or not stat.S_ISDIR(a.st_mode) or a.st_uid!=self.reader_uid or a.st_gid!=self.gid or stat.S_IMODE(a.st_mode)!=0o2750:
            raise ValueError()

    def socket_stat(self):
        self.directory()
        a=self.path.lstat()
        if not stat.S_ISSOCK(a.st_mode) or a.st_uid!=self.reader_uid or a.st_gid!=self.gid or stat.S_IMODE(a.st_mode)!=0o660:
            raise ValueError()
        return a

    def peer(self,request):
        try:
            sock=request.transport.get_extra_info("socket")
            _,uid,_=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
            return uid==self.core_uid
        except Exception:
            return False


def config(which):
    try:
        if not enabled(which):
            raise ValueError()
        core,reader,gid=(_number(n) for n in ("CORE_UID","READER_UID","SOCKET_GID"))
        if core==reader or os.geteuid()!=(core if which==CORE else reader):
            raise ValueError()
        path=_path("SOCKET")
        if path.name!="control-archive.sock" or len(os.fsencode(path))>100:
            raise ValueError()
        pin=os.getenv(PREFIX+"PUBLIC_KEY_SHA256","")
        if not re.fullmatch(r"[a-f0-9]{64}",pin):
            raise ValueError()
        if which==CORE:
            key=Ed25519PrivateKey.from_private_bytes(_key_file("PRIVATE_KEY_FILE",private=True,uid=core))
            raw=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        else:
            if os.getenv(PREFIX+"PRIVATE_KEY_FILE"):
                raise ValueError()
            raw=_key_file("PUBLIC_KEY_FILE",private=False,uid=core)
            key=Ed25519PublicKey.from_public_bytes(raw)
        if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),pin):
            raise ValueError()
        cfg=Config(path,core,reader,gid,key)
        cfg.directory()
        return cfg
    except Exception:
        raise RuntimeError(ERROR) from None


def scope_for(user,access):
    if not user or user.get("control_portal_bound") is not True or access[0] not in ("network","own"):
        raise ValueError()
    value=user.get("restaurant_key") if access[0]=="own" else None
    scope=[access[0],value]
    checked_scope(scope)
    return scope


def checked_scope(scope):
    if (type(scope) is not list or len(scope)!=2 or scope[0] not in ("network","own")
        or (scope[0]=="network" and scope[1] is not None)
        or (scope[0]=="own" and scope[1] is not None and
            (type(scope[1]) is not str or len(scope[1])>200 or "\x00" in scope[1]))):
        raise ValueError()
    return scope


def make_ticket(key,challenge,scope,raw):
    if not isinstance(challenge,dict) or set(challenge)!={"epoch","nonce"} or any(
        not isinstance(x,str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}",x) for x in challenge.values()):
        raise ValueError()
    checked_scope(scope)
    now=int(time.time())
    obj={**challenge,"scope":scope,"body_sha256":hashlib.sha256(raw).hexdigest(),"method":"POST","path":PATH,
         "issued":now,"expires":now+TTL}
    data=canonical(obj)
    return encode(data)+"."+encode(key.sign(DOMAIN+data))


class Challenges:
    def __init__(self,key):
        self.key=key
        self.epoch=secrets.token_urlsafe(24)
        self.pending={}

    def issue(self):
        now=time.monotonic()
        self.pending={k:v for k,v in self.pending.items() if v>now}
        if len(self.pending)>=64:
            raise ValueError()
        nonce=secrets.token_urlsafe(24)
        self.pending[nonce]=now+TTL
        return {"epoch":self.epoch,"nonce":nonce}

    def consume(self,ticket,raw,path,method):
        if not isinstance(ticket,str) or len(ticket)>4096 or ticket.count(".")!=1:
            raise ValueError()
        a,b=ticket.split(".")
        data,sig=decode(a),decode(b)
        self.key.verify(sig,DOMAIN+data)
        obj=json.loads(data)
        if not isinstance(obj,dict) or canonical(obj)!=data or set(obj)!={"epoch","nonce","scope","body_sha256","method","path","issued","expires"}:
            raise ValueError()
        now=int(time.time())
        if (obj["epoch"]!=self.epoch or obj["method"]!=method or method!="POST" or obj["path"]!=path or path!=PATH
            or obj["body_sha256"]!=hashlib.sha256(raw).hexdigest() or type(obj["issued"]) is not int
            or type(obj["expires"]) is not int or obj["expires"]-obj["issued"]!=TTL or not obj["issued"]<=now<obj["expires"]
            or type(obj["nonce"]) is not str or self.pending.get(obj["nonce"],0)<=time.monotonic()):
            raise ValueError()
        scope=checked_scope(obj["scope"])
        del self.pending[obj["nonce"]]
        return scope
