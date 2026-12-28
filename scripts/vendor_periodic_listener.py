"""Separate authenticated mTLS staged snapshot and heartbeat listener.

No browser profile, DB/Telegram access, unattended send, or arbitrary route.
The exact snapshot is frozen on GET until ACK or a bounded freshness lease.
"""
import argparse
from datetime import timedelta
from hashlib import sha256
import hmac
from http.server import BaseHTTPRequestHandler
import ipaddress
import os
from pathlib import Path
import pwd
import grp
import re
from contextlib import ExitStack
from time import monotonic
from utils import vendor_periodic_stage as stage
from utils import vendor_order_alert_proof as alert_proof
from utils import vendor_order_standing_grant as standing
from utils import vendor_partial_order_proof as partial
from utils import vendor_cutover_recovery_wire as recovery
from utils import vendor_recovery_mailbox as mailbox
from utils import vendor_prior_day_source as prior_source
from utils import vendor_reverse_snapshot as wire
from scripts import vendor_reverse_tls_listener as tls
from scripts.vendor_reverse_snapshot_listener import _credential_acl
from scripts.vendor_periodic_reader import GROUP

PORT=8443
CRED=Path("/run/credentials/wokker-vendor-periodic-transport.service")
NAMES=("ca","cert","key","fingerprint")


class Credentials:
    """Same exact systemd credential ACL verifier as #642, new fixed unit."""
    def __init__(self):
        account=pwd.getpwnam("wokker-transport")
        self.uid=os.geteuid()
        if (self.uid==0 or self.uid!=account.pw_uid or os.getegid()!=account.pw_gid
                or os.getenv("CREDENTIALS_DIRECTORY")!=str(CRED)):
            raise stage.Stop("permission_required")
        self.stack=ExitStack()
    def __enter__(self):
        try:
            flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
            parent=os.open("/",os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            self.stack.callback(os.close,parent)
            for name in CRED.parts[1:-1]:
                parent=os.open(name,os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent)
                self.stack.callback(os.close,parent)
                a=os.fstat(parent)
                if a.st_uid!=0 or a.st_mode&0o022:raise stage.Stop("permission_required")
            fd=os.open(CRED.name,flags,dir_fd=parent)
            self.stack.callback(os.close,fd);_credential_acl(fd,self.uid,True)
            self.fds={}
            for name in NAMES:
                f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,dir_fd=fd)
                self.stack.callback(os.close,f)
                a=_credential_acl(f,self.uid,False)
                if a.st_nlink!=1 or not 1<=a.st_size<=(128 if name=="fingerprint" else 16384):
                    raise stage.Stop("permission_required")
                self.fds[name]=f
            return self
        except BaseException:self.stack.close();raise
    def __exit__(self,*args):return self.stack.__exit__(*args)
    def path(self,name):return Path("/proc/self/fd")/str(self.fds[name])
    def pin(self):
        pin=os.read(self.fds["fingerprint"],129).decode("ascii").strip()
        if not wire.HASH.fullmatch(pin):raise stage.Stop("permission_required")
        return pin

def ordinary_proof(raw,snapshot,raw_snapshot,grant,stamp):
    codec=partial if partial.enabled() else alert_proof
    items=codec.parse(raw,snapshot,raw_snapshot,grant[0],stamp,grant[1],allow_expired=True)
    age_field="checked_at" if partial.enabled() else "first_seen"
    return codec.build(raw_snapshot,grant[0],[x for x in items.values() if stamp-stage.timestamp(x[age_field])<=alert_proof.TTL])


class Slot:
    def __init__(self,source_fd,receipt_fd,uid,group,config,clock=stage.now,read_alert_config=None,read_recovery_config=None,
                 serve_alerts=True,read_mailbox_config=None,install_mailbox=None):
        self.source_fd=source_fd;self.receipt_fd=receipt_fd;self.uid=uid;self.group=group
        self.config=config;self.clock=clock;self.active=None
        self.read_alert_config=read_alert_config;self.active_alert=None
        self.read_recovery_config=read_recovery_config;self.active_recovery=None;self.serve_alerts=serve_alerts
        self.read_mailbox_config=read_mailbox_config;self.install_mailbox=install_mailbox
        try:
            self.standing=standing.enabled()
        except ValueError:raise stage.Stop("permission_required") from None
        if self.standing and (not read_alert_config or not serve_alerts or read_recovery_config or read_mailbox_config):
            raise stage.Stop("permission_required")
        if read_mailbox_config and (read_recovery_config or not read_alert_config or not serve_alerts):
            raise stage.Stop("permission_required")
    def health(self):
        now=self.clock()
        try:
            mapping,cfg=self.config(now)
            h=stage.valid_health(stage.read_file(self.source_fd,"health.json",4096,self.uid,self.group),now)
            if h["state"]=="healthy":
                raw=stage.read_file(self.source_fd,"latest.json",wire.MAX_BODY,self.uid,self.group)
                snap=wire.parse(raw,cfg[0]);stamp=stage.timestamp(snap.observation["observed_at"])
                if snap.digest!=h["snapshot_sha256"] or stamp.isoformat()!=h["last_success"] or stage.proof(mapping,snap.observation,now)["visible_rows"]!=h["visible_count"]:
                    raise stage.Stop("stage_unavailable")
            if self.serve_alerts and self.read_alert_config and h["state"]=="healthy":
                grant=self.read_alert_config(cfg,now)
                proof_raw=stage.read_file(self.source_fd,alert_proof.FILE,wire.MAX_BODY,self.uid,self.group)
                ordinary_proof(proof_raw,snap.observation,raw,grant,now)
            if self.read_recovery_config and h["state"]=="healthy":
                if not self.read_alert_config:raise stage.Stop("permission_required")
                grant=self.read_alert_config(cfg,now)
                r_cfg=self.read_recovery_config(cfg,grant,now)
                r_raw=stage.read_file(self.source_fd,recovery.FILE,wire.MAX_BODY,self.uid,self.group)
                recovery.parse(r_raw,snap.observation,raw,r_cfg,now)
            return h
        except stage.Stop as exc:
            code=str(exc) if str(exc) in stage.REASONS else "heartbeat_invalid"
            return stage.health("stopped",code,now)
        except Exception:return stage.health("stopped","heartbeat_invalid",now)
    def acknowledged(self):
        try:
            raw=stage.read_file(self.receipt_fd,"receipt",64,os.geteuid(),os.getegid(),0o600)
            digest=raw.decode("ascii")
            if not wire.HASH.fullmatch(digest):raise stage.Stop("stage_unavailable")
            return digest
        except FileNotFoundError:return None
    def _fresh(self,stamp,expiry,now):
        return now<expiry and stamp<=now+timedelta(seconds=30) and now-stamp<=stage.MAX_AGE and stamp.astimezone(stage.MOSCOW).date()==now.astimezone(stage.MOSCOW).date()
    def get(self):
        now=self.clock();mapping,cfg=self.config(now);h=self.health()
        if h["state"]!="healthy":raise stage.Stop("source_unavailable")
        if self.active:
            raw,digest,stamp,expires,proof=self.active
            if proof==cfg and self._fresh(stamp,expires,now) and self.acknowledged()!=digest:
                if self.standing and (not self.active_alert or self.read_alert_config(cfg,now)!=self.active_alert[1]):
                    raise stage.Stop("permission_changed")
                return raw
            self.active=None;self.active_alert=None;self.active_recovery=None
        raw=stage.read_file(self.source_fd,"latest.json",wire.MAX_BODY,self.uid,self.group)
        snap=wire.parse(raw,cfg[0]);stamp=stage.timestamp(snap.observation["observed_at"])
        if (snap.digest!=h["snapshot_sha256"] or stamp.isoformat()!=h["last_success"]
                or stage.proof(mapping,snap.observation,now)["visible_rows"]!=h["visible_count"]):
            raise stage.Stop("stage_unavailable")
        if self.acknowledged()==snap.digest:return wire.EMPTY_BODY
        expires=min(cfg[1],stamp+stage.MAX_AGE,now+timedelta(minutes=5))
        if not self._fresh(stamp,expires,now):raise stage.Stop("heartbeat_stale")
        if self.serve_alerts and self.read_alert_config:
            grant=self.read_alert_config(cfg,now)
            if self.standing:
                # The existing five-minute technical lease is also bounded
                # by the immutable standing authority end, not just base TTL.
                expires=min(expires,grant[2])
                if not self._fresh(stamp,expires,now):raise stage.Stop("permission_expired")
            proof_raw=stage.read_file(self.source_fd,alert_proof.FILE,wire.MAX_BODY,self.uid,self.group)
            proof_raw=ordinary_proof(proof_raw,snap.observation,raw,grant,now)
            self.active_alert=(proof_raw,grant)
        if self.read_recovery_config:
            if not self.read_alert_config:raise stage.Stop("permission_required")
            grant=self.read_alert_config(cfg,now)
            r_cfg=self.read_recovery_config(cfg,grant,now)
            r_raw=stage.read_file(self.source_fd,recovery.FILE,wire.MAX_BODY,self.uid,self.group)
            recovery.parse(r_raw,snap.observation,raw,r_cfg,now)
            self.active_recovery=(r_raw,r_cfg,grant)
        if self.read_mailbox_config:
            self.active_recovery=None
            grant=self.read_alert_config(cfg,now)
            m_cfg=self.read_mailbox_config(mapping,cfg,grant,now)
            if m_cfg:
                try:
                    r_raw=stage.read_file(self.source_fd,recovery.FILE,wire.MAX_BODY,self.uid,self.group)
                    recovery.parse(r_raw,snap.observation,raw,m_cfg,now)
                except FileNotFoundError:pass # ordinary snapshot still valid
                except stage.Stop as exc:
                    if str(exc)!="comment_unverified":raise
                else:self.active_recovery=(r_raw,m_cfg,grant)
        self.active=(raw,snap.digest,stamp,expires,cfg)
        return raw

    def get_alerts(self):
        """Only exact previously leased snapshot; no independent guest text query."""
        if not self.serve_alerts or not self.read_alert_config or not self.active or not self.active_alert:
            raise stage.Stop("permission_required")
        now=self.clock();_,cfg=self.config(now)
        raw,digest,stamp,expires,proof=self.active
        proof_raw,grant=self.active_alert
        if (proof!=cfg or self.read_alert_config(cfg,now)!=grant or not self._fresh(stamp,expires,now)
                or self.health()["state"]!="healthy" or self.acknowledged()==digest):
            raise stage.Stop("permission_changed")
        snap=wire.parse(raw,cfg[0])
        proof_raw=ordinary_proof(proof_raw,snap.observation,raw,grant,now)
        # A lease never adds or changes evidence; expired rows only disappear.
        self.active_alert=(proof_raw,grant)
        return proof_raw
    def get_recovery(self):
        if not (self.read_recovery_config or self.read_mailbox_config) or not self.read_alert_config or not self.active_recovery or not self.active:
            raise stage.Stop("permission_required")
        now=self.clock();mapping,cfg=self.config(now)
        raw,digest,stamp,expires,proof=self.active
        r_raw,r_cfg,grant=self.active_recovery
        if (proof!=cfg or self.read_alert_config(cfg,now)!=grant
                or (self.read_recovery_config(cfg,grant,now) if self.read_recovery_config else
                    self.read_mailbox_config(mapping,cfg,grant,now))!=r_cfg or not self._fresh(stamp,expires,now)
                or self.health()["state"]!="healthy" or self.acknowledged()==digest):
            raise stage.Stop("permission_changed")
        snap=wire.parse(raw,cfg[0])
        recovery.parse(r_raw,snap.observation,raw,r_cfg,now)
        return r_raw

    def install_prior(self,raw,peer_pin):
        if not prior_source.enabled() or not self.read_alert_config:
            raise stage.Stop("permission_required")
        now=self.clock();mapping,cfg=self.config(now);grant=self.read_alert_config(cfg,now)
        return prior_source.install(self.group,mapping,cfg,grant,now,raw,peer_pin)

    def get_prior(self,digest,peer_pin):
        if not prior_source.enabled() or not self.read_alert_config or self.health()["state"]!="healthy":
            raise stage.Stop("permission_required")
        now=self.clock();mapping,cfg=self.config(now);grant=self.read_alert_config(cfg,now)
        scope=prior_source.load(self.group,mapping,cfg,grant,now)
        result=prior_source.get(self.source_fd,self.uid,self.group,digest,scope,mapping,cfg,grant,now,peer_pin)
        if (self.config(self.clock())!=(mapping,cfg)
                or self.read_alert_config(cfg,self.clock())!=grant
                or prior_source.load(self.group,mapping,cfg,grant,self.clock())!=scope):
            raise stage.Stop("permission_changed")
        return result

    def ack(self,digest):
        now=self.clock();_,cfg=self.config(now)
        if self.health()["state"]!="healthy":raise stage.Stop("source_unavailable")
        if self.acknowledged()==digest:return
        if not self.active:raise stage.Stop("stage_unavailable")
        _,expected,stamp,expires,proof=self.active
        if self.standing and (not self.active_alert or self.read_alert_config(cfg,now)!=self.active_alert[1]):
            raise stage.Stop("permission_changed")
        if cfg!=proof or not self._fresh(stamp,expires,now) or not hmac.compare_digest(expected,digest):
            raise stage.Stop("stage_unavailable")
        stage.publish(self.receipt_fd,"receipt",digest.encode("ascii"),0o600)
        self.active=None;self.active_alert=None

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def respond(self,status,raw):
        self.send_response(status);self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(raw)));self.send_header("Cache-Control","no-store")
        self.end_headers();self.wfile.write(raw)
    def permitted(self):
        return (self.headers.get_all("Host")==[self.server.public_ip+":"+str(self.server.server_port)]
                and self.headers.get("Transfer-Encoding") is None)
    def do_GET(self):
        if not self.permitted() or self.headers.get_all("Content-Length") not in (None,["0"]):
            self.respond(403,b'{}');return
        try:
            if self.path==stage.HEALTH_PATH:self.respond(200,wire.encode(self.server.slot.health()))
            elif self.path==wire.GET_PATH:self.respond(200,self.server.slot.get())
            elif self.path==alert_proof.PATH:self.respond(200,self.server.slot.get_alerts())
            elif self.path==recovery.PATH:self.respond(200,self.server.slot.get_recovery())
            elif re.fullmatch(re.escape(prior_source.PATH)+r"[0-9a-f]{64}",self.path):
                self.respond(200,self.server.slot.get_prior(self.path[len(prior_source.PATH):],self.server.fingerprint))
            else:self.respond(404,b'{}')
        except Exception:self.respond(409,b'{}')
    def do_POST(self):
        lengths=self.headers.get_all("Content-Length")
        if self.path==prior_source.POST_PATH:
            if (not self.permitted() or not prior_source.enabled()
                    or self.headers.get_all("Content-Type")!=["application/json"]
                    or lengths is None or len(lengths)!=1 or not re.fullmatch(r"[1-9][0-9]{0,5}",lengths[0])
                    or int(lengths[0])>wire.MAX_BODY):
                self.respond(403,b'{}');return
            try:
                raw=self.rfile.read(int(lengths[0]))
                if len(raw)!=int(lengths[0]):raise stage.Stop("permission_required")
                self.respond(200,self.server.slot.install_prior(raw,self.server.fingerprint))
            except Exception:self.respond(409,b'{}')
            return
        if self.path==mailbox.PATH:
            if (not self.permitted() or not self.server.slot.install_mailbox
                    or self.headers.get_all("Content-Type")!=["application/json"]
                    or lengths is None or len(lengths)!=1 or not re.fullmatch(r"[1-9][0-9]{0,5}",lengths[0])
                    or int(lengths[0])>wire.MAX_BODY):
                self.respond(403,b'{}');return
            try:
                raw=self.rfile.read(int(lengths[0]))
                if len(raw)!=int(lengths[0]):raise stage.Stop("permission_required")
                self.respond(200,self.server.slot.install_mailbox(raw,self.server.fingerprint))
            except Exception:self.respond(409,b'{}')
            return
        if (not self.permitted() or self.path!=wire.ACK_PATH or self.headers.get_all("Content-Type")!=["application/json"]
                or lengths is None or len(lengths)!=1 or not re.fullmatch(r"[1-9][0-9]{0,2}",lengths[0]) or int(lengths[0])>128):
            self.respond(403,b'{}');return
        try:
            value=wire.decode(self.rfile.read(int(lengths[0])),limit=128)
            if type(value) is not dict or set(value)!={"sha256"} or type(value["sha256"]) is not str or not wire.HASH.fullmatch(value["sha256"]):
                raise stage.Stop("stage_unavailable")
            self.server.slot.ack(value["sha256"]);self.respond(200,wire.ACK_BODY)
        except Exception:self.respond(409,b'{}')

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bind-ip",required=True);p.add_argument("--public-ip",required=True)
    p.add_argument("--permit-periodic-transfer",action="store_true")
    a=p.parse_args(argv);old=os.umask(0o077)
    try:
        if not a.permit_periodic_transfer:raise stage.Stop("permission_required")
        bind=ipaddress.IPv4Address(a.bind_ip);public=ipaddress.IPv4Address(a.public_ip)
        if bind.is_unspecified or bind.is_multicast or bind.is_loopback or not public.is_global:raise ValueError
        group=grp.getgrnam(GROUP).gr_gid;uid=pwd.getpwnam("wokker-browser").pw_uid
        source=stage.open_directory(stage.SPOOL,uid,group,0o2750)
        receipt=stage.open_directory(Path("/var/lib/wokker-vendor-periodic-transport"),os.geteuid(),os.getegid(),0o700)
        mailfd=None
        try:
            initial=stage.config(group,stage.now())
            try:standing_mode=standing.enabled()
            except ValueError:raise stage.Stop("permission_required") from None
            if standing_mode:
                if not alert_proof.enabled():raise stage.Stop("permission_required")
                alert_proof.config(group,initial[1],stage.now())
            def config(stamp):
                value=stage.config(group,stamp)
                if value!=initial:raise stage.Stop("permission_changed")
                return value
            with Credentials() as creds:
                pin=creds.pin();ctx=tls.context(True,creds.path("ca"),creds.path("cert"),creds.path("key"))
                box=None
                def mail_context():
                    now=stage.now();m,b=config(now);g=alert_proof.config(group,b,now)
                    return m,b,g,now
                if mailbox.enabled():
                    if recovery.enabled() or not alert_proof.enabled() or not partial.enabled():raise stage.Stop("permission_required")
                    mailfd=stage.open_directory(mailbox.SPOOL,os.geteuid(),group,0o2750)
                    box=mailbox.Mailbox(mailfd,os.geteuid(),group,lambda m,b,g,t:mailbox.root_policy(group,m,b,g,t))
                    box.current(*mail_context())
                    # The policy and TLS certificate pin must be the same.
                    if mailbox.root_policy(group,*mail_context())[0]["client_fingerprint"]!=pin:
                        raise stage.Stop("permission_required")
                slot=Slot(source,receipt,uid,group,config,
                          read_alert_config=(lambda base,stamp:alert_proof.config(group,base,stamp)) if (alert_proof.enabled() or recovery.enabled()) else None,
                          read_recovery_config=(lambda base,grant,stamp:recovery.config(group,base,grant,stamp)) if recovery.enabled() else None,
                          serve_alerts=alert_proof.enabled(),read_mailbox_config=box.current if box else None,
                          install_mailbox=(lambda raw,peer_pin:box.install(raw,*mail_context(),peer_pin)) if box else None)
                with tls.Server((str(bind),PORT),ctx,str(public),pin) as server:
                    server.RequestHandlerClass=Handler;server.slot=slot
                    print("VENDOR_PERIODIC_MTLS_READY",flush=True)
                    cleanup_at=0;prior_cleanup_at=0
                    while True:
                        config(stage.now())
                        server.handle_request()
                        if box and monotonic()>=cleanup_at:
                            box.purge_expired(*mail_context());cleanup_at=monotonic()+15
                        if prior_source.enabled() and monotonic()>=prior_cleanup_at:
                            try:prior_source.purge_request(group,*mail_context())
                            except (OSError,stage.Stop):pass
                            prior_cleanup_at=monotonic()+15
        finally:
            if mailfd is not None:os.close(mailfd)
            os.close(receipt);os.close(source)
    except (Exception,KeyboardInterrupt):
        print("VENDOR_PERIODIC_TRANSPORT_STOP",flush=True);return 2
    finally:os.umask(old)

if __name__=="__main__":raise SystemExit(main())
