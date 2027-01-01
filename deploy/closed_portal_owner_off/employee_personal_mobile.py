"""OFF own mobile identity and optional separately qualified directory only.
No legacy DB access, no staff-module grant, no medical/payroll/news writes.
"""
from pathlib import Path
from aiohttp import web
from utils.portal_staff_orders_policy import staff_module_allowed, native_staff_access
from utils.restaurant_directory import public_directory
PROFILE="/mobile/profile";DIRECTORY="/mobile/directory"
PROFILE_API="/api/portal/employee/mobile/profile";DIRECTORY_API="/api/portal/employee/mobile/directory"
CSS="/portal-staff-mobile.css";JS="/portal-staff-mobile.js"
READS=frozenset({PROFILE,DIRECTORY,CSS,JS});POSTS=frozenset({PROFILE_API,DIRECTORY_API})
QUERIES={CSS:{"v=directory-2"},JS:{"v=2-guest"},"/portal-mobile.css":{"v=iphone-entry-2-menu-1"}}
HEADERS={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"}
def permitted(user,native=False):
    return isinstance(user,dict) and bool(user.get("user_id")) and user.get("is_fired") is not True and user.get("is_blocked") is not True and (native_staff_access(user) if native else staff_module_allowed(user))
def nav(user,mobile,directory_ready=False):
    allowed=bool(mobile and permitted(user))
    return {"profile":allowed,"directory":allowed and directory_ready is True}
def identity(user,rows):
    # Only current self identity from existing resolver. No personal fields fabricated.
    p={k:user[k] for k in ("full_name","position") if isinstance(user.get(k),str)}
    own=user.get("restaurant_key")
    hits=[r["name"] for r in rows if r.get("key")==own and r.get("active") is True]
    if len(hits)==1:p["restaurant"]=hits[0]
    return {"profile":p,"identity_only":True}
def checked_contacts(rows,native=False):
    if type(rows)is not list or not 0<len(rows)<=100:raise ValueError("directory held")
    keys=set()
    for r in rows:
        if type(r)is not dict or set(r)!={"key","name","address","hours","phone","org","active"} or r["active"] is not True or type(r["key"])is not str or not r["key"] or type(r["name"])is not str or not r["name"] or r["key"] in keys or r["key"].strip().casefold()=="office" or r["name"].strip().casefold()=="офис":raise ValueError("directory held")
        if any(r[k] is not None and type(r[k])is not str for k in ("address","hours","phone","org")):raise ValueError("directory held")
        keys.add(r["key"])
    return public_directory(rows,native=native)
class PersonalMobile:
    def __init__(self,frontend,identity_directory,contact_directory=None):
        self.frontend=Path(frontend);self.identity_directory=identity_directory;self.contact_directory=contact_directory
        if not callable(identity_directory) or (contact_directory is not None and not callable(contact_directory)):raise TypeError("HOLD")
    def navigation(self,user,mobile):
        return nav(user,mobile,self.contact_directory is not None)
    async def current(self,request):
        from routes.portal_session import get_portal_session_user,is_mobile_portal_session,is_portal_host
        if not is_portal_host(request) or not is_mobile_portal_session(request):return None
        user=await get_portal_session_user(request)
        return user if permitted(user) else None
    async def contacts(self,user,native=False):
        if not permitted(user,native) or self.contact_directory is None:raise PermissionError("held")
        return {"items":checked_contacts(await self.contact_directory(),native)}
    @web.middleware
    async def middleware(self,request,handler):
        path=request.path
        if path not in READS|POSTS:return await handler(request)
        if path in (CSS,JS) and request.method=="GET":
            raw=(self.frontend/("portal-staff-mobile.css" if path==CSS else "portal-staff-mobile.js")).read_bytes()
            return web.Response(body=raw,content_type="text/css" if path==CSS else "application/javascript",charset="utf-8",headers=HEADERS)
        user=await self.current(request)
        if not user:
            return web.Response(status=303,headers={**HEADERS,"Location":"/mobile"}) if request.method=="GET" else web.json_response({"error":"unauthorized"},status=401,headers=HEADERS)
        if path in (DIRECTORY,DIRECTORY_API) and self.contact_directory is None:
            return web.Response(status=404,headers=HEADERS)
        if path in (PROFILE,DIRECTORY) and request.method=="GET":
            raw=(self.frontend/"portal-staff-mobile.html").read_bytes()
            if self.contact_directory is None:
                rows=raw.splitlines(keepends=True)
                raw=b"".join(row for row in rows if not row.startswith(b'<a href="/mobile/directory"'))
            return web.Response(body=raw,content_type="text/html",charset="utf-8",headers=HEADERS)
        if path not in POSTS or request.method!="POST" or request.content_type!="application/json" or not 0<(request.content_length or 0)<=128 or request.headers.getall("Content-Encoding",[]) not in ([],["identity"]):
            return web.Response(status=400,headers=HEADERS)
        try:
            if await request.json()!={}:return web.Response(status=400,headers=HEADERS)
        except (ValueError,TypeError):return web.Response(status=400,headers=HEADERS)
        try:
            if path==PROFILE_API:
                # The identity directory is optional, profile survives source outage.
                try:rows=await self.identity_directory()
                except Exception:rows=[]
                data=identity(user,rows)
            else:data=await self.contacts(user)
        except Exception:return web.Response(status=503,headers=HEADERS)
        after=await self.current(request)
        if not after or after!=user:return web.Response(status=401,headers=HEADERS)
        return web.json_response(data,headers=HEADERS)
