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
    for arg in ("bind-ip","public-ip","generation","binding","mapping","until"):
        p.add_argument("--"+arg,required=True)
    for arg in ("snapshot","manifest","state-dir","client-ca","server-cert","server-key","client-fingerprint"):
        p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args(argv)
    try:
        # A dedicated dynamic or non-root account, no existing browser profile.
        if os.geteuid()==0 or not a.permit_supervised_transfer:raise wire.PullError("permission_required")
        bind=ipaddress.IPv4Address(a.bind_ip);public=ipaddress.IPv4Address(a.public_ip)
        if (bind.is_unspecified or bind.is_multicast or bind.is_loopback or
                not public.is_global or public.is_multicast or public.is_reserved):
            raise ValueError
        now=datetime.now(timezone.utc);until=datetime.fromisoformat(a.until)
        if until.tzinfo is None or not now<until<=now+timedelta(minutes=15):raise ValueError
        pin=private_read(a.client_fingerprint,128).decode("ascii").strip()
        if not wire.HASH.fullmatch(pin):raise ValueError
        body=private_read(a.snapshot,wire.MAX_BODY)
        manifest=wire.decode(private_read(a.manifest,100000),limit=100000)
        slot=Slot(body,(a.generation,a.binding,a.mapping),manifest,a.state_dir,until,now)
        # Systemd supplies the dedicated credential files. No system trust
        # defaults are added; the client leaf is pinned by tls.Server.
        context=tls.context(True,a.client_ca,a.server_cert,a.server_key)
        ok=serve(str(bind),str(public),slot,context,pin)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,wire.PullError):
        ok=False
    print(json.dumps({"snapshot_transfer":"acknowledged" if ok else "unconfirmed",
                      "vendor_read":False,"telegram_sent":False}),flush=True)
    return 0 if ok else 2


if __name__=="__main__":
    raise SystemExit(main())
