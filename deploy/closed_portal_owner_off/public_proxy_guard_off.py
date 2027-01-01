"""OFF candidate public Unix proxy identity gate, never starts a listener.

Installed only by a separately approved public runtime after native owner
smoke, actual employee and Sales authority (if enabled), proxy UID binding,
and an exact public route review. Current private app remains unchanged.
"""
from collections import deque
from ipaddress import ip_address
import socket
import struct
import time

HEADER="X-Wokker-Verified-Client-IP"
HOST="wokkeruser.ru"

def native_peer(request,uid):
    if request.transport is None or type(uid) is not int or uid<=0:return False
    try:
        sock=request.transport.get_extra_info("socket")
        if sock is None or sock.family!=socket.AF_UNIX:return False
        pid,real_uid,_gid=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
        # Peer PID is zero when its process is outside our PID namespace (e.g.
        # host Caddy -> isolated Docker listener). Kernel UID remains authoritative;
        # never require host PID sharing or accept any header as peer authority.
        return pid>=0 and real_uid==uid
    except (AttributeError,OSError,struct.error):
        return False

def client_ip(request):
    values=request.headers.getall(HEADER,[])
    if len(values)!=1 or values[0]!=values[0].strip() or "%" in values[0]:return None
    try:
        ip=ip_address(values[0])
        if ip.is_unspecified or ip.is_multicast:return None
        return str(getattr(ip,"ipv4_mapped",None) or ip)
    except ValueError:return None

def middleware(expected_proxy_uid,global_max=120,window_seconds=60):
    from aiohttp import web
    from multidict import CIMultiDict
    if type(expected_proxy_uid) is not int or expected_proxy_uid<=0:
        raise ValueError("HOLD public proxy UID")
    if type(global_max) is not int or not 1<=global_max<=120 or window_seconds!=60:
        raise ValueError("HOLD rate policy")
    attempts=deque()
    @web.middleware
    async def guard(request,handler):
        # SO_PEERCRED, not a header, establishes the trusted ingress peer.
        if not native_peer(request,expected_proxy_uid):
            return web.Response(status=403,headers={"Cache-Control":"no-store"})
        if request.headers.getall("Host",[])!=[HOST] or any(
            key.lower() in {"forwarded","authorization","x-real-ip"} or
            key.lower().startswith("x-forwarded-") or
            (key.lower().startswith("x-wokker-") and key.lower()!=HEADER.lower())
            for key in request.headers):
            return web.Response(status=400,headers={"Cache-Control":"no-store"})
        ip=client_ip(request)
        if ip is None:return web.Response(status=400,headers={"Cache-Control":"no-store"})
        # The old native per-IP login limiter still runs against the clone;
        # this independent cap also limits rotating-address attempts.
        if request.path in ("/api/portal/login","/api/portal/mobile/login") and request.method=="POST":
            now=time.monotonic()
            while attempts and now-attempts[0]>=window_seconds:attempts.popleft()
            if len(attempts)>=global_max:
                return web.Response(status=429,headers={"Cache-Control":"no-store","Retry-After":"60"})
            attempts.append(now)
        headers=CIMultiDict(request.headers)
        headers.popall(HEADER)
        # Native exact middleware sees no forwarded/authority header. remote
        # is exclusively rate-limit identity after transport peer verification.
        return await handler(request.clone(headers=headers,remote=ip))
    return guard
