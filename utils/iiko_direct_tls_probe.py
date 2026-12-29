"""Owner-approved OFF direct Supabase endpoint TLS feasibility probe.
Only PostgreSQL SSLRequest and TLS handshake: no StartupMessage, username,
password, queries, DDL, provider request or legacy DB configuration change.
"""
import asyncio
import errno
import ipaddress
import os
import re
import socket
import ssl
import struct
from utils import iiko_supabase_ca as ca

FLAG="WOKKER_STOPLIST_DIRECT_TLS_DIAGNOSTIC"
HOST_ENV="WOKKER_IIKO_SHARED_ADMISSION_DIRECT_HOST"
PROJECT_ENV="WOKKER_IIKO_SHARED_ADMISSION_POOLER_PROJECT_REF"
PORT=5432
_SSL_REQUEST=struct.pack("!II",8,80877103)
_OFF_FLAGS=("WOKKER_IIKO_SHARED_ADMISSION_ENABLED","WOKKER_IIKO_SHARED_ADMISSION_COMPANY_KEY_MODE",
            "WOKKER_IIKO_SHARED_ADMISSION_CREATOR_ADMIN_ONLY","WOKKER_IIKO_STOPLIST_CLOUD_READ",
            "WOKKER_IIKO_GATE_PROVISION_DERIVED_OWNER")
_NETWORK_ERRNOS={errno.ENETUNREACH,errno.EHOSTUNREACH,errno.EAFNOSUPPORT,errno.EADDRNOTAVAIL}
REASONS=frozenset({"disabled","flags_not_off","pins_unqualified","ca_unqualified","dns_timeout","dns_unavailable",
    "address_unqualified","network_unavailable","tcp_timeout","tcp_unavailable","ssl_request_timeout",
    "ssl_request_unavailable","server_tls_refused","ssl_negotiation_unqualified","certificate_unverified",
    "tls_timeout","tls_unavailable","tls_verified","inspection_unavailable"})


def _blank():
    return {"reason":"inspection_unavailable","dns_resolved":False,"address_family":"none",
            "tcp_connected":False,"ssl_negotiation_accepted":False,"tls_verified":False,
            "credentials_sent":False,"database_queries":0,"provider_calls":0,"publication_allowed":False}


def _qualified():
    return (os.getenv(FLAG)=="1" and all(os.getenv(n,"0") in ("0","") for n in _OFF_FLAGS)
            and not os.getenv("WOKKER_IIKO_GATE_PROVISION_ONCE"))


def _finish(result,reason):
    result["reason"]=reason if reason in REASONS else "inspection_unavailable"
    return result


def _pinned_host():
    project=os.getenv(PROJECT_ENV,"")
    host=os.getenv(HOST_ENV,"")
    if not re.fullmatch(r"[a-z0-9]{20}",project) or host!="db."+project+".supabase.co":
        raise ValueError()
    return host


async def _resolve(host):
    loop=asyncio.get_running_loop()
    return await asyncio.wait_for(loop.getaddrinfo(host,PORT,family=socket.AF_UNSPEC,
        type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP),timeout=2)


def _choose_public(records):
    # One direct address, prefer IPv6, no fallback after failure. Never use
    # loopback/private/link-local/multicast/mapped IPv4 or caller-supplied IP.
    valid=[]
    for family,kind,proto,_,addr in records:
        if family not in (socket.AF_INET,socket.AF_INET6) or kind!=socket.SOCK_STREAM or proto!=socket.IPPROTO_TCP:
            continue
        if not isinstance(addr,tuple) or len(addr)!=(4 if family==socket.AF_INET6 else 2) or addr[1]!=PORT:
            continue
        try:
            ip=ipaddress.ip_address(addr[0])
        except (ValueError,TypeError):
            continue
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback or ip.is_link_local
                or getattr(ip,"ipv4_mapped",None) is not None
                or ip.version!=(6 if family==socket.AF_INET6 else 4)
                or (family==socket.AF_INET6 and (addr[2]!=0 or addr[3]!=0))):
            continue
        valid.append((family,addr))
    return next((x for x in valid if x[0]==socket.AF_INET6),valid[0] if valid else None)


async def _exchange(family,addr,host,context,result,*,loop=None,socket_factory=None,open_stream=None):
    """Fixed one-address probe. Optional injected operations are private tests."""
    loop=loop or asyncio.get_running_loop()
    socket_factory=socket_factory or socket.socket
    open_stream=open_stream or asyncio.open_connection
    sock=writer=None
    try:
        try:
            sock=socket_factory(family,socket.SOCK_STREAM,socket.IPPROTO_TCP)
            sock.setblocking(False)
            await asyncio.wait_for(loop.sock_connect(sock,addr),timeout=3)
        except TimeoutError:
            return _finish(result,"tcp_timeout")
        except OSError as exc:
            return _finish(result,"network_unavailable" if exc.errno in _NETWORK_ERRNOS else "tcp_unavailable")
        result["tcp_connected"]=True
        if not _qualified():
            return _finish(result,"flags_not_off")
        try:
            await asyncio.wait_for(loop.sock_sendall(sock,_SSL_REQUEST),timeout=1)
            reply=await asyncio.wait_for(loop.sock_recv(sock,1),timeout=1)
        except TimeoutError:
            return _finish(result,"ssl_request_timeout")
        except OSError:
            return _finish(result,"ssl_request_unavailable")
        if reply==b"N":
            return _finish(result,"server_tls_refused")
        if reply!=b"S":
            return _finish(result,"ssl_negotiation_unqualified")
        result["ssl_negotiation_accepted"]=True
        if not _qualified():
            return _finish(result,"flags_not_off")
        try:
            _,writer=await asyncio.wait_for(open_stream(sock=sock,ssl=context,server_hostname=host,
                ssl_handshake_timeout=3),timeout=3.5)
            sock=None # transport owns the socket
            ssl_object=writer.get_extra_info("ssl_object")
            if ssl_object is None or ssl_object.version() not in ("TLSv1.2","TLSv1.3"):
                return _finish(result,"tls_unavailable")
        except ssl.SSLCertVerificationError:
            return _finish(result,"certificate_unverified")
        except TimeoutError:
            return _finish(result,"tls_timeout")
        except (ssl.SSLError,OSError):
            return _finish(result,"tls_unavailable")
        if not _qualified():
            return _finish(result,"flags_not_off")
        result["tls_verified"]=True
        return _finish(result,"tls_verified")
    except Exception:
        return _finish(result,"inspection_unavailable")
    finally:
        if writer is not None:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(),timeout=1)
            except Exception:
                pass
        if sock is not None:
            try:sock.close()
            except Exception:pass


async def direct_tls_probe():
    result=_blank()
    if os.getenv(FLAG)!="1":
        return _finish(result,"disabled")
    if not _qualified():
        return _finish(result,"flags_not_off")
    try:
        host=_pinned_host()
    except Exception:
        return _finish(result,"pins_unqualified")
    try:
        cert=ca.validated_path()
        context=ssl.create_default_context(cafile=cert)
        context.check_hostname=True
        context.verify_mode=ssl.CERT_REQUIRED
        context.minimum_version=ssl.TLSVersion.TLSv1_2
    except Exception:
        return _finish(result,"ca_unqualified")
    try:
        records=await _resolve(host)
    except TimeoutError:
        return _finish(result,"dns_timeout")
    except OSError:
        return _finish(result,"dns_unavailable")
    except Exception:
        return _finish(result,"inspection_unavailable")
    chosen=_choose_public(records)
    if chosen is None:
        return _finish(result,"address_unqualified")
    family,addr=chosen
    result.update(dns_resolved=True,address_family="ipv6" if family==socket.AF_INET6 else "ipv4")
    if not _qualified():
        return _finish(result,"flags_not_off")
    return await _exchange(family,addr,host,context,result)
