"""Synthetic Vendor transport challenge only. Disabled unless explicitly armed.
No observation data, provider calls, DB, Telegram, general-purpose tunnel,
or changes to existing observation authorization.
"""
import asyncio
import base64
import binascii
import hashlib
import hmac
import logging
import os
import re
import secrets
import ssl
import stat
import struct
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import UUID
from aiohttp import ClientConnectionError, WSMsgType, web

HOST = "wokkeruser.ru"
PATH = "/api/internal/vendor-transport-probe"
SUBPROTOCOL = "wokker-vendor-probe-v1"
PREFIX = "WOKKER_VENDOR_INNER_TLS_PROBE_"
MARKERS = Path("/data/wokker-vendor-inner-tls-probe")
FRAME = 16384
TOTAL = 65536
MAX_FRAMES = 64
MESSAGE = 128
TIMEOUT = 4.0
HANDSHAKE_LIMIT = 8
MIN_GAP = 1.0
MAX_WINDOW = timedelta(minutes=10)
PIN = re.compile(r"[0-9a-f]{64}")
TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
CHALLENGE_RE = re.compile(rb"[A-Za-z0-9_-]{32}")
LOG = logging.getLogger(__name__)

class Reject(Exception):
    pass


class InnerTLS:
    """Bounded, single-request fixture; OpenSSL owns all TLS cryptography."""
    def __init__(self, ws, context, *, server, hostname=None, timeout=TIMEOUT):
        self.ws = ws
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = context.wrap_bio(self.incoming, self.outgoing,
            server_side=server, server_hostname=None if server else hostname)
        self.server = server
        self.deadline = asyncio.get_running_loop().time() + timeout
        self.transferred = 0
        self.frames = 0
        self.authenticated = False

    def remaining(self):
        time_left = self.deadline - asyncio.get_running_loop().time()
        if time_left <= 0:
            raise Reject("timeout")
        return time_left

    def account(self, packet):
        if not isinstance(packet, bytes) or not 1 <= len(packet) <= FRAME:
            raise Reject("frame")
        self.transferred += len(packet)
        self.frames += 1
        if self.transferred > TOTAL or self.frames > MAX_FRAMES:
            raise Reject("budget")

    async def flush(self):
        while self.outgoing.pending:
            packet = self.outgoing.read(FRAME)
            self.account(packet)
            remaining = self.remaining()
            await asyncio.wait_for(self.ws.send_bytes(packet), remaining)

    async def receive(self):
        remaining = self.remaining()
        packet = await asyncio.wait_for(self.ws.receive(), remaining)
        if packet.type is not WSMsgType.BINARY:
            raise Reject("protocol")
        self.account(packet.data)
        self.incoming.write(packet.data)

    async def invoke(self, action):
        try:
            while True:
                self.remaining()
                try:
                    value = action()
                except ssl.SSLWantReadError:
                    await self.flush()
                    await self.receive()
                except ssl.SSLWantWriteError:
                    if not self.outgoing.pending:
                        raise Reject("protocol")
                    await self.flush()
                else:
                    await self.flush()
                    return value
        except (ssl.SSLError, OSError, ClientConnectionError, asyncio.TimeoutError):
            raise Reject("tls_or_timeout") from None

    async def handshake(self, pinned_peer):
        await self.invoke(self.tls.do_handshake)
        der = self.tls.getpeercert(binary_form=True)
        if (self.tls.version() != "TLSv1.3"
                or self.tls.context.verify_mode != ssl.CERT_REQUIRED
                or not der
                or not hmac.compare_digest(hashlib.sha256(der).hexdigest(), pinned_peer)):
            raise Reject("identity")
        self.authenticated = True

    async def read_exact(self, n):
        out = bytearray()
        while len(out) < n:
            portion = await self.invoke(lambda: self.tls.read(n-len(out)))
            if not portion:
                raise Reject("eof")
            out.extend(portion)
        return bytes(out)

    async def read_message(self):
        if not self.authenticated:
            raise Reject("identity")
        n = struct.unpack("!I", await self.read_exact(4))[0]
        if not 1 <= n <= MESSAGE:
            raise Reject("message")
        return await self.read_exact(n)

    async def send_message(self, body):
        if not self.authenticated:
            raise Reject("identity")
        if not isinstance(body, bytes) or not 1 <= len(body) <= MESSAGE:
            raise Reject("message")
        await self.raw_write(struct.pack("!I", len(body)) + body)

    async def raw_write(self, body):
        offset = 0
        while offset < len(body):
            consumed = await self.invoke(lambda: self.tls.write(body[offset:]))
            if consumed <= 0:
                raise Reject("eof")
            offset += consumed



def exact_time(value):
    if not isinstance(value, str) or not TIME_RE.fullmatch(value):
        raise Reject("gate")
    try:
        return datetime.strptime(value,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise Reject("gate") from None


@dataclass(frozen=True)
class Gate:
    run_id: str
    start: datetime
    until: datetime


def armed_gate(env=None, now=None):
    if env is None:
        env = os.environ
    if now is None:
        now = datetime.now(timezone.utc)
    if env.get(PREFIX+"ENABLED") != "1":
        return None
    try:
        ident = env[PREFIX+"RUN_ID"]
        if str(UUID(ident)) != ident:
            return None
        start = exact_time(env[PREFIX+"NOT_BEFORE"])
        until = exact_time(env[PREFIX+"UNTIL"])
        if not (timedelta(0) < until-start <= MAX_WINDOW and start <= now < until):
            return None
        return Gate(ident,start,until)
    except (Reject, KeyError, ValueError, TypeError, AttributeError):
        return None


def pem(env,key,marker):
    value=env.get(PREFIX+key+"_B64")
    # Amvera environment settings are single-line canonical base64; decoded
    # PEM has a separate strict cap and exactly one expected block. No value
    # is included in exceptions, response, or log output.
    if not isinstance(value,str) or not 1<=len(value)<=21848:
        raise Reject("config")
    try:
        raw=base64.b64decode(value,validate=True)
        if not 1<=len(raw)<=16384 or base64.b64encode(raw).decode("ascii")!=value:
            raise Reject("config")
        text=raw.decode("ascii")
        lines=text.splitlines()
        if (len(lines)<3 or lines[0]!="-----BEGIN "+marker+"-----"
                or lines[-1]!="-----END "+marker+"-----"
                or any(not re.fullmatch(r"[A-Za-z0-9+/=]+",line) for line in lines[1:-1])):
            raise Reject("config")
        der=base64.b64decode("".join(lines[1:-1]),validate=True)
        if not der or base64.b64encode(der).decode("ascii")!="".join(lines[1:-1]):
            raise Reject("config")
        return text
    except (ValueError,TypeError,UnicodeError,binascii.Error):
        raise Reject("config") from None


def fingerprint_value(env,key):
    value=env.get(PREFIX+key)
    if not isinstance(value,str) or not PIN.fullmatch(value):
        raise Reject("config")
    return value


def cert_chain(context, cert, key):
    # No persisted keys in /data, repository or logs; temporary private files
    # are removed immediately after OpenSSL has loaded the chain.
    with tempfile.TemporaryDirectory(prefix="wokker-probe-tls-") as directory:
        for name,value in (("cert.pem",cert),("key.pem",key)):
            fd=os.open(str(Path(directory)/name),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"w",encoding="ascii") as f:
                f.write(value)
        context.load_cert_chain(str(Path(directory)/"cert.pem"),str(Path(directory)/"key.pem"))


def context_server(env=None):
    if env is None:
        env=os.environ
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ctx.maximum_version=ssl.TLSVersion.TLSv1_3
    ctx.options |= ssl.OP_NO_TICKET
    ctx.num_tickets=0
    # Refuse unknown or absent SNI inside the authenticated TLS channel.
    ctx.set_servername_callback(lambda _ssl, name, _ctx: None if name==HOST else ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME)
    ctx.verify_mode=ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=pem(env,"CLIENT_CA_PEM","CERTIFICATE"))
    cert_chain(ctx,pem(env,"SERVER_CERT_PEM","CERTIFICATE"),pem(env,"SERVER_KEY_PEM","PRIVATE KEY"))
    return ctx,fingerprint_value(env,"CLIENT_PIN")


def context_client(env):
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ctx.maximum_version=ssl.TLSVersion.TLSv1_3
    ctx.options |= ssl.OP_NO_TICKET
    ctx.verify_mode=ssl.CERT_REQUIRED
    ctx.check_hostname=True
    ctx.load_verify_locations(cadata=pem(env,"SERVER_CA_PEM","CERTIFICATE"))
    cert_chain(ctx,pem(env,"CLIENT_CERT_PEM","CERTIFICATE"),pem(env,"CLIENT_KEY_PEM","PRIVATE KEY"))
    return ctx,fingerprint_value(env,"SERVER_PIN")


def claim_once(ident,root=MARKERS):
    """Atomic persistent one-shot, only after full synthetic mutual auth."""
    try:
        if str(UUID(ident))!=ident:
            return False
        root.mkdir(mode=0o700,parents=False,exist_ok=True)
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            status=os.fstat(fd)
            if status.st_uid!=os.getuid() or stat.S_IMODE(status.st_mode)!=0o700:
                return False
            marker=os.open(ident+".used",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
            with os.fdopen(marker,"wb") as stream:
                stream.write(b"synthetic one-shot\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(fd)
            return True
        finally:
            os.close(fd)
    except (OSError,ValueError,TypeError):
        return False


def header_ok(request):
    return (request.raw_path==PATH and request.path==PATH and request.method=="GET" and not request.query_string
            and request.headers.getall("Host",[])==[HOST]
            and request.headers.getall("Sec-WebSocket-Protocol",[])==[SUBPROTOCOL]
            and not any(request.headers.getall(name,[]) for name in
                        ("Cookie","Origin","Authorization","X-Token")))


class Handler:
    def __init__(self, *, marker_root=MARKERS, env=None, now=None):
        self.marker_root=marker_root
        self.env=os.environ if env is None else env
        self.now=now or (lambda:datetime.now(timezone.utc))
        self.run_id=None
        self.attempts=0
        self.last_attempt=-1e30
        self.active=False
        self.used=False
        self.context=None

    async def __call__(self,request):
        gate=armed_gate(self.env,self.now())
        if gate is None:
            self.context=None
            raise web.HTTPNotFound()
        if not header_ok(request):
            raise web.HTTPForbidden()
        # One connection worldwide per process. Existing singleton deployment
        # and durable marker prevent successful reuse across restarts.
        if self.active:
            raise web.HTTPTooManyRequests()
        if self.run_id!=gate.run_id:
            self.run_id=gate.run_id
            self.attempts=0
            self.last_attempt=-1e30
            self.used=False
            self.context=None
        if self.used:
            raise web.HTTPNotFound()
        now=asyncio.get_running_loop().time()
        if self.attempts>=HANDSHAKE_LIMIT or now-self.last_attempt<MIN_GAP:
            raise web.HTTPTooManyRequests()
        ws=web.WebSocketResponse(protocols=(SUBPROTOCOL,),max_msg_size=FRAME,
                                 compress=False,timeout=1.0)
        ready=ws.can_prepare(request)
        if not ready.ok or ready.protocol!=SUBPROTOCOL:
            raise web.HTTPForbidden()
        self.active=True
        self.attempts+=1
        self.last_attempt=now
        try:
            if self.context is None:
                # Any invalid configuration stays closed; no key or error
                # details appear in HTTP response or logs.
                try:
                    self.context=context_server(self.env)
                except (Reject,OSError,ValueError,TypeError,UnicodeError,ssl.SSLError):
                    LOG.warning("Vendor inner TLS probe: unavailable")
                    raise web.HTTPNotFound() from None
            ctx,pin=self.context
            try:
                await asyncio.wait_for(ws.prepare(request),1.0)
            except asyncio.TimeoutError:
                if request.transport is not None:
                    request.transport.close()
                raise web.HTTPServiceUnavailable() from None
            try:
                channel=InnerTLS(ws,ctx,server=True)
                await channel.handshake(pin)
                # Revalidate window immediately before the durable one-shot.
                if armed_gate(self.env,self.now())!=gate or not claim_once(gate.run_id,self.marker_root):
                    raise Reject("gate")
                self.used=True
                challenge=secrets.token_urlsafe(24).encode("ascii")
                if not CHALLENGE_RE.fullmatch(challenge):
                    raise Reject("challenge")
                await channel.send_message(challenge)
                expected=b"WOKKER_PROBE_V1:"+challenge
                if not hmac.compare_digest(await channel.read_message(),expected):
                    raise Reject("heartbeat")
                if armed_gate(self.env,self.now())!=gate:
                    raise Reject("gate")
                await channel.send_message(b"WOKKER_PROBE_OK:"+challenge)
                LOG.info("Vendor inner TLS probe: passed")
            except (Reject, OSError, ClientConnectionError, asyncio.TimeoutError):
                LOG.info("Vendor inner TLS probe: refused_or_unconfirmed")
            return ws
        finally:
            try:
                if ws.prepared:
                    try:
                        await asyncio.wait_for(ws.close(),1.0)
                    except (OSError,ClientConnectionError,asyncio.TimeoutError):
                        if request.transport is not None:
                            request.transport.close()
            finally:
                self.active=False
