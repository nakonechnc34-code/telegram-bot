"""Exact Unix peer native/web boundary. Existing browser authorization remains cookie-only."""
from collections import deque
import time
from aiohttp import web
from multidict import CIMultiDict
import public_proxy_guard_off as old
from android_existing_native_mount import PATHS,LOGIN
HEADER=old.HEADER
HOST=old.HOST

def middleware(expected_proxy_uid,global_max=20,window_seconds=60):
    if type(expected_proxy_uid)is not int or expected_proxy_uid<=0 or type(global_max)is not int or not 1<=global_max<=120 or window_seconds!=60:raise ValueError("HOLD")
    attempts=deque()
    @web.middleware
    async def guard(request,handler):
        if not old.native_peer(request,expected_proxy_uid):return web.Response(status=403,headers={"Cache-Control":"no-store"})
        native=request.path in PATHS
        if request.headers.getall("Host",[])!=[HOST] or any(
            key.lower() in {"forwarded","x-real-ip"} or (key.lower()=="authorization" and not native)
            or key.lower().startswith("x-forwarded-") or (key.lower().startswith("x-wokker-") and key.lower()!=HEADER.lower())
            for key in request.headers):return web.Response(status=400,headers={"Cache-Control":"no-store"})
        ip=old.client_ip(request)
        if ip is None:return web.Response(status=400,headers={"Cache-Control":"no-store"})
        # Same global rotating-IP cap across browser and Android login.
        if request.path in ("/api/portal/login","/api/portal/mobile/login",LOGIN) and request.method=="POST":
            now=time.monotonic()
            while attempts and now-attempts[0]>=window_seconds:attempts.popleft()
            if len(attempts)>=global_max:return web.Response(status=429,headers={"Cache-Control":"no-store","Retry-After":"60"})
            attempts.append(now)
        headers=CIMultiDict(request.headers);headers.popall(HEADER)
        return await handler(request.clone(headers=headers,remote=ip))
    return guard
