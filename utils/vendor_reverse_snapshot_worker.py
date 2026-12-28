"""Explicit, one-shot supervised baseline transfer. Default OFF.

No provider access, Telegram, background polling, or new public handler.
The existing source permission and current owner/ACL checks remain mandatory.
"""
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import logging
import os
from pathlib import Path
import re
from uuid import UUID

from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_tls_probe as tls
from utils.vendor_local_preflight import mark_once

LOG=logging.getLogger(__name__)
PREFIX="WOKKER_VENDOR_REVERSE_SNAPSHOT_"
MARKERS=Path("/data/wokker-vendor-reverse-snapshot")
PORT=8443
TOKEN=re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True)
class Config:
    ident: str
    address: str
    until: datetime
    pins: tuple
    # Compare configuration drift without retaining a secret in a printable repr.
    secret_digest: bytes=field(repr=False)


def config(env=None, now=None, *, review=False):
    e=os.environ if env is None else env
    now=datetime.now(timezone.utc) if now is None else now
    enabled=e.get(PREFIX+"ENABLED")=="1"
    reviewing=e.get(PREFIX+"REVIEW_ENABLED")=="1"
    if (e.get(tls.PREFIX+"ENABLED")=="1" or (review and (enabled or not reviewing))
            or (not review and (not enabled or reviewing or e.get("WOKKER_VENDOR_OBSERVATION_SEND")!="0"))):
        return None
    from utils import vendor_observation_transport as obs
    try:
        ident=e[PREFIX+"RUN_ID"]
        if str(UUID(ident))!=ident: return None
        address=ipaddress.IPv4Address(e[PREFIX+"IP"])
        if not address.is_global or address.is_multicast or address.is_reserved: return None
        until=datetime.fromisoformat(e[PREFIX+"UNTIL"])
        if until.tzinfo is None or not now<until<=now+timedelta(minutes=15):return None
        cfg=obs.config(e)
        token=e[PREFIX+"TOKEN"]
        if not TOKEN.fullmatch(token):return None
        obs.authenticate("WokkerVendorObservation "+token,cfg)
        creds=[e[PREFIX+x] for x in ("SERVER_CA_PEM","CLIENT_CERT_PEM","CLIENT_KEY_PEM")]
        if any(type(x) is not str or not 1<=len(x)<=16384 for x in creds):return None
        digest=hashlib.sha256()
        for value in (token,*creds,cfg[3],cfg[4].hex()):
            raw=value.encode("utf-8")
            digest.update(len(raw).to_bytes(4,"big"))
            digest.update(raw)
        return Config(ident,str(address),until,cfg[:3],digest.digest())
    except (ValueError,TypeError,KeyError,AttributeError,obs.Reject):
        return None


def run_id():
    cfg=config()
    if cfg is None and os.getenv(PREFIX+"ENABLED")=="1":
        LOG.warning("Vendor reverse snapshot: invalid_or_disabled_context")
    return cfg.ident if cfg else None


_RESPONSE_DETAILS=frozenset(("http_403","http_404","http_409","http_other_status","status_line",
    "header_syntax","duplicate_header","content_type","transfer_encoding","length_syntax",
    "length_cap","trailing_body"))

def _invalid_response(detail):
    # Preserve the existing exception string and fail-closed behavior.
    error=wire.PullError("invalid_response")
    error.response_detail=detail if detail in _RESPONSE_DETAILS else "unknown"
    return error

def response_detail(error):
    detail=getattr(error,"response_detail",None)
    return detail if type(detail) is str and detail in _RESPONSE_DETAILS else "unknown"

def _status_detail(line):
    m=re.fullmatch(rb"HTTP/1\.[01] ([0-9]{3}) [\x20-\x7e]*",line)
    if not m:return "status_line"
    return {b"403":"http_403",b"404":"http_404",b"409":"http_409"}.get(m[1],"http_other_status")

async def _exchange(address, port, context, method, path, body=None, max_body=wire.MAX_BODY):
    """Fixed HTTPS framing with total wall-clock budget; used on loopback in CI."""
    writer=None
    try:
        async with asyncio.timeout(12):
            reader,writer=await asyncio.open_connection(address,port,ssl=context,
                                                        server_hostname=address,limit=4096)
            fields=[f"{method} {path} HTTP/1.1",f"Host: {address}:{port}",
                    "Accept: application/json","Connection: close"]
            if body is not None:
                fields+=["Content-Type: application/json",f"Content-Length: {len(body)}"]
            writer.write(("\r\n".join(fields)+"\r\n\r\n").encode("ascii")+(body or b""))
            await writer.drain()
            header=await reader.readuntil(b"\r\n\r\n")
            lines=header[:-4].split(b"\r\n")
            if lines[0] not in (b"HTTP/1.1 200 OK",b"HTTP/1.0 200 OK"):raise _invalid_response(_status_detail(lines[0]))
            seen={}
            for line in lines[1:]:
                name,sep,value=line.partition(b":")
                name=name.lower()
                if not sep:raise _invalid_response("header_syntax")
                if name in seen:raise _invalid_response("duplicate_header")
                seen[name]=value.strip()
            length=seen.get(b"content-length",b"")
            if seen.get(b"content-type")!=b"application/json":raise _invalid_response("content_type")
            if b"transfer-encoding" in seen:raise _invalid_response("transfer_encoding")
            if not re.fullmatch(rb"[1-9][0-9]{0,5}",length):raise _invalid_response("length_syntax")
            if int(length)>max_body:raise _invalid_response("length_cap")
            raw=await reader.readexactly(int(length))
            if await reader.read(1)!=b"":raise _invalid_response("trailing_body")
            return raw
    except wire.PullError:
        raise
    except (OSError,ValueError,asyncio.IncompleteReadError,asyncio.LimitOverrunError,TimeoutError):
        raise wire.PullError("transport_unconfirmed") from None
    finally:
        if writer is not None:writer.close()


async def _pull(initial,context,accept,still_authorized):
    if not still_authorized():raise wire.PullError("config_changed")
    raw=await _exchange(initial.address,PORT,context,"GET",wire.GET_PATH)
    if raw==wire.EMPTY_BODY:return "empty"
    snapshot=wire.parse(raw,initial.pins)
    if not still_authorized():raise wire.PullError("config_changed")
    # Real receiver runs synchronous DB transaction in a worker; no lock is
    # held across the network. Commit must complete before we send an ACK.
    result=await asyncio.to_thread(accept,snapshot.observation,snapshot.pins,still_authorized)
    if result!={"state":"accepted"} or not still_authorized():
        raise wire.PullError("ingest_unconfirmed")
    result=await _exchange(initial.address,PORT,context,"POST",wire.ACK_PATH,
                           wire.encode({"sha256":snapshot.digest}),max_body=128)
    if result!=wire.ACK_BODY:raise wire.PullError("ack_unconfirmed")
    return "baseline_acknowledged"


async def run():
    initial=config()
    if initial is None:return
    try:
        await asyncio.sleep(10)
        if config()!=initial:return
        if not mark_once(initial.ident,MARKERS):
            LOG.info("Vendor reverse snapshot: already_attempted_or_invalid_marker")
            return
        env={tls.PREFIX+k:os.environ[PREFIX+k] for k in ("SERVER_CA_PEM","CLIENT_CERT_PEM","CLIENT_KEY_PEM")}
        context=tls.client_context(env)
        from utils import vendor_observation_transport as obs
        header="WokkerVendorObservation "+os.environ[PREFIX+"TOKEN"]
        def accept(observation,pins,authorize):
            return obs.ingest_pull_baseline(header,observation,pins,authorize)
        result=await _pull(initial,context,accept,lambda:config()==initial)
        # A committed baseline receipt, not a notification delivery.
        LOG.info("Vendor reverse snapshot: %s",result)
    except asyncio.CancelledError:
        raise
    except Exception:
        LOG.warning("Vendor reverse snapshot: unavailable_or_unconfirmed")
