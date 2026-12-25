"""Root-installed, one-shot VPS listener for an explicitly staged snapshot.

No source browser, profile, WOKKER DB/token, provider or Telegram access.
Use only supervised observations and a separate temporary PKI.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler
import ipaddress
import json
import os
import pwd
import struct
from contextlib import ExitStack
from pathlib import Path
import re
import stat
import tempfile
import time

from scripts import vendor_reverse_tls_listener as tls
from utils import vendor_reverse_snapshot as wire
from utils.yandex_ui_poll import vendor_all_order_window
from utils.yandex_collector_contract import MOSCOW


def private_read(path,limit):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as file:
        attr=os.fstat(file.fileno())
        if (not stat.S_ISREG(attr.st_mode) or attr.st_uid not in (0,os.geteuid())
                or stat.S_IMODE(attr.st_mode)&0o077 or not 1<=attr.st_size<=limit):
            raise wire.PullError("fixture_unavailable")
        data=file.read(limit+1)
        if len(data)!=attr.st_size:raise wire.PullError("fixture_unavailable")
        return data


# systemd LoadCredential may use POSIX ACLs instead of chown for a
# non-root service. On the observed VPS, owner/group are root and the
# group-class bits are the ACL mask (0550 directory, 0440 files). Never
# relax private_read for arbitrary files or the durable ACK receipt.
CREDENTIAL_DIRECTORY=Path("/run/credentials/wokker-reverse-snapshot.service")
CREDENTIAL_NAMES=("snapshot","manifest","ca","cert","key","fingerprint")


def _exact_acl(fd,uid,permission):
    """Linux POSIX ACL access xattr, fixed root+one service UID only.

    owner rwx bits are already validated via stat; the group class must
    be the ACL mask, not permission for an owning/named group.
    """
    raw=os.getxattr(fd,"system.posix_acl_access")
    if len(raw)!=4+5*8 or struct.unpack_from("<I",raw)[0]!=2:
        raise wire.PullError("credential_acl_unverified")
    entries=list(struct.iter_unpack("<HHI",raw[4:]))
    undefined=0xffffffff
    expected=[(1,permission,undefined),(2,permission,uid),
              (4,0,undefined),(16,permission,undefined),(32,0,undefined)]
    if entries!=expected:
        raise wire.PullError("credential_acl_unverified")


def _credential_acl(fd,uid,directory):
    attr=os.fstat(fd)
    kind=stat.S_ISDIR if directory else stat.S_ISREG
    permission=5 if directory else 4
    if not kind(attr.st_mode):raise wire.PullError("credential_type_unverified")
    mode=stat.S_IMODE(attr.st_mode)
    if attr.st_uid==0 and attr.st_gid==0 and mode==(permission<<6|permission<<3):
        _exact_acl(fd,uid,permission)
    elif (attr.st_uid==uid and mode==permission<<6
          and os.fstatvfs(fd).f_flag&os.ST_RDONLY):
        # Some systemd releases chown a private credential to the service.
        # No group/other ACL effective permission; read-only mount prevents
        # the service owner from chmod/replacing the credentials.
        pass
    else:raise wire.PullError("credential_mode_unverified")
    return attr


class SystemdCredentials:
    """Open exact systemd credential directory + names, never user paths."""

    def __init__(self,paths):
        uid=os.geteuid()
        account=pwd.getpwnam("wokker-transport")
        if (uid==0 or uid!=account.pw_uid or os.getegid()!=account.pw_gid
            or os.environ.get("CREDENTIALS_DIRECTORY")!=str(CREDENTIAL_DIRECTORY)
            or set(paths)!=set(CREDENTIAL_NAMES)
            or any(paths[n]!=CREDENTIAL_DIRECTORY/n for n in CREDENTIAL_NAMES)):
            raise wire.PullError("credential_context_unverified")
        self.uid=uid;self.paths=paths;self.stack=ExitStack();self.files={}

    def __enter__(self):
        try:
            flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
            ancestry=os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
            parent=os.open("/",ancestry)
            self.stack.callback(os.close,parent)
            for name in CREDENTIAL_DIRECTORY.parts[1:-1]:
                parent=os.open(name,ancestry,dir_fd=parent)
                self.stack.callback(os.close,parent)
                attr=os.fstat(parent)
                if attr.st_uid!=0 or stat.S_IMODE(attr.st_mode)&0o022:
                    raise wire.PullError("credential_parent_unverified")
            self.directory=os.open(CREDENTIAL_DIRECTORY.name,flags,dir_fd=parent)
            self.stack.callback(os.close,self.directory)
            _credential_acl(self.directory,self.uid,True)
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self,*args):
        return self.stack.__exit__(*args)

    def open(self,name,limit,read=True):
        if name not in CREDENTIAL_NAMES or name in self.files:
            raise wire.PullError("credential_name_unverified")
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,dir_fd=self.directory)
        self.stack.callback(os.close,fd)
        attr=_credential_acl(fd,self.uid,False)
        if not 1<=attr.st_size<=limit or attr.st_nlink!=1:
            raise wire.PullError("credential_size_unverified")
        self.files[name]=fd
        if read:
            with os.fdopen(os.dup(fd),"rb") as file:
                data=file.read(limit+1)
            if len(data)!=attr.st_size:
                raise wire.PullError("credential_size_unverified")
            return data

    def fd_path(self,name):
        # TLS opens this already-verified descriptor, not a mutable filename.
        if name not in self.files:raise wire.PullError("credential_unavailable")
        return Path("/proc/self/fd")/str(self.files[name])


class Slot:
    """Single opaque transfer receipt only; never persists snapshot contents."""
    def __init__(self,body,pins,manifest,state,until,now):
        self.body=body
        self.digest=hashlib.sha256(body).hexdigest()
        snapshot=wire.parse(body,pins)
        proof=vendor_all_order_window(manifest,snapshot.observation,now,b"\x00"*32)
        if any(row[2] is None for row in proof["order_observations"].values()):
            raise wire.PullError("incomplete")
        self.at=proof["observed_at"]
        self.until=min(until, self.at+timedelta(minutes=10), now+timedelta(minutes=5))
        self.state=Path(state)
        attr=self.state.lstat()
        if (not stat.S_ISDIR(attr.st_mode) or attr.st_uid!=os.geteuid()
                or stat.S_IMODE(attr.st_mode)!=0o700):
            raise wire.PullError("receipt_directory_unverified")
        self.marker=self.state/"receipt"
        self.acknowledged()

    def fresh(self,now):
        return (now<self.until and now-timedelta(minutes=10)<=self.at
                <=now+timedelta(seconds=30) and self.at.astimezone(MOSCOW).date()==now.astimezone(MOSCOW).date())

    def acknowledged(self):
        try:
            raw=private_read(self.marker,64)
        except FileNotFoundError:
            return False
        if not hmac.compare_digest(raw,self.digest.encode("ascii")):
            raise wire.PullError("receipt_mismatch")
        return True

    def acknowledge(self,digest):
        if not hmac.compare_digest(digest,self.digest):
            raise wire.PullError("receipt_mismatch")
        if not self.acknowledged():
            fd,name=tempfile.mkstemp(prefix=".receipt-",dir=self.state)
            try:
                with os.fdopen(fd,"wb") as file:
                    file.write(digest.encode("ascii"));file.flush();os.fsync(file.fileno())
                try:os.link(name,self.marker,follow_symlinks=False)
                except FileExistsError:
                    if not self.acknowledged():raise wire.PullError("receipt_mismatch")
                parent=os.open(self.state,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try:os.fsync(parent)
                finally:os.close(parent)
            finally:os.unlink(name)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def response(self,status,raw):
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(raw)

    def permitted(self):
        return (self.headers.get_all("Host")==[self.server.public_ip+":"+str(self.server.server_port)]
                and self.headers.get("Transfer-Encoding") is None
                and self.server.slot.fresh(datetime.now(timezone.utc)))

    def do_GET(self):
        if (not self.permitted() or self.path!=wire.GET_PATH
                or self.headers.get_all("Content-Length") not in (None,["0"])):
            self.response(403,b'{}');return
        if self.server.slot.acknowledged():
            self.response(200,wire.EMPTY_BODY);self.server.completed=True
        else:self.response(200,self.server.slot.body)

    def do_POST(self):
        lengths=self.headers.get_all("Content-Length")
        if (not self.permitted() or self.path!=wire.ACK_PATH
                or self.headers.get_all("Content-Type")!=["application/json"]
                or lengths is None or len(lengths)!=1
                or not re.fullmatch(r"[1-9][0-9]{0,2}",lengths[0]) or int(lengths[0])>128):
            self.response(403,b'{}');return
        try:
            value=wire.decode(self.rfile.read(int(lengths[0])),limit=128)
            if (not self.server.slot.fresh(datetime.now(timezone.utc))
                    or type(value) is not dict or set(value)!={"sha256"}
                    or type(value["sha256"]) is not str or not wire.HASH.fullmatch(value["sha256"])):
                raise wire.PullError("invalid_ack")
            self.server.slot.acknowledge(value["sha256"])
            self.response(200,wire.ACK_BODY)
            self.server.completed=True
        except wire.PullError:
            self.response(409,b'{}')


def serve(bind_ip,public_ip,slot,context,fingerprint,port=8443):
    with tls.Server((bind_ip,port),context,public_ip,fingerprint) as server:
        server.RequestHandlerClass=Handler
        server.slot=slot
        print("SUPERVISED_SNAPSHOT_LISTENER_READY",flush=True)
        deadline=time.monotonic()+300
        while (not server.completed and time.monotonic()<deadline
               and slot.fresh(datetime.now(timezone.utc))):
            server.handle_request()
        return slot.acknowledged()


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--permit-supervised-transfer",action="store_true")
    p.add_argument("--verify-credentials-only",action="store_true")
    for arg in ("bind-ip","public-ip","generation","binding","mapping","until"):
        p.add_argument("--"+arg,required=True)
    for arg in ("snapshot","manifest","state-dir","client-ca","server-cert","server-key","client-fingerprint"):
        p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args(argv)
    phase="permission"
    try:
        # A dedicated non-root account, no existing browser profile.
        if os.geteuid()==0 or not a.permit_supervised_transfer:raise wire.PullError("permission_required")
        phase="arguments"
        bind=ipaddress.IPv4Address(a.bind_ip);public=ipaddress.IPv4Address(a.public_ip)
        if (bind.is_unspecified or bind.is_multicast or bind.is_loopback or
                not public.is_global or public.is_multicast or public.is_reserved):
            raise ValueError
        now=datetime.now(timezone.utc);until=datetime.fromisoformat(a.until)
        if until.tzinfo is None or not now<until<=now+timedelta(minutes=15):raise ValueError
        phase="credential_directory"
        paths={"snapshot":a.snapshot,"manifest":a.manifest,"ca":a.client_ca,
               "cert":a.server_cert,"key":a.server_key,"fingerprint":a.client_fingerprint}
        with SystemdCredentials(paths) as secret:
            phase="fingerprint"
            pin=secret.open("fingerprint",128).decode("ascii").strip()
            if not wire.HASH.fullmatch(pin):raise ValueError
            phase="snapshot"
            body=secret.open("snapshot",wire.MAX_BODY)
            phase="manifest"
            manifest=wire.decode(secret.open("manifest",100000),limit=100000)
            phase="snapshot_validation"
            slot=Slot(body,(a.generation,a.binding,a.mapping),manifest,a.state_dir,until,now)
            phase="tls_credentials"
            for name in ("ca","cert","key"):
                secret.open(name,16384,read=False)
            context=tls.context(True,secret.fd_path("ca"),secret.fd_path("cert"),secret.fd_path("key"))
            if a.verify_credentials_only:
                print('{"snapshot_credentials":"verified","vendor_read":false,"telegram_sent":false}',flush=True)
                return 0
            phase="bind_or_serve"
            ok=serve(str(bind),str(public),slot,context,pin)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,wire.PullError):
        print(json.dumps({"snapshot_transfer":"unconfirmed","failure_phase":phase,
                          "vendor_read":False,"telegram_sent":False}),flush=True)
        return 2
    print(json.dumps({"snapshot_transfer":"acknowledged" if ok else "unconfirmed",
                      "vendor_read":False,"telegram_sent":False}),flush=True)
    return 0 if ok else 2


if __name__=="__main__":
    raise SystemExit(main())
