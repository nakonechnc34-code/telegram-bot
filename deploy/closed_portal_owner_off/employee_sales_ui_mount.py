"""Sales revenue-only view through native existing employee sessions (OFF mount).

Uses exact previously reviewed private projection/page. No provider, writes,
full metrics, historic fallback, or alternate credentials.
"""
from datetime import datetime,timezone
from urllib.parse import parse_qsl
from aiohttp import web
from sales_private_mount import BoundPreview,scoped,page,decode,need,MSK,HEADERS,PAGE,ALIAS,LAUNCH,CURRENT
from employee_sales_scope import EmployeeSalesScope
HOME="/api/portal/sales/home-preview"
READS=frozenset({PAGE,ALIAS,CURRENT})
POSTS=frozenset({LAUNCH,HOME})

class EmployeeSalesMount:
    def __init__(self,preview,scope):
        need(type(preview)is BoundPreview and type(scope)is EmployeeSalesScope)
        self.preview=preview;self.scope=scope
    async def workspace(self,user,prior,mobile):
        # Original portal JS expects the desktop canonical authorization
        # /sales in both workspace payloads, then chooses /sales/mobile.
        # The alias is our private redirect, never the legacy full route.
        if prior!="/sales":return None
        try:
            doc=self.preview.read()
            return ALIAS if await self.scope.current(user,tuple(sorted(doc["names"]))) else None
        except Exception:
            # Directory/source failure holds Sales, not the native workdesk.
            return None
    def mount(self,app):
        from routes import portal_session as central
        async def auth(request):
            user=await central.get_portal_session_user(request)
            if user is None:return 401,None,None,()
            doc=self.preview.read();keys=await self.scope.current(user,tuple(sorted(doc["names"])))
            return (0,user,doc,keys) if keys else (403,None,None,())
        async def recheck(request,user,doc,keys):
            current=await central.get_portal_session_user(request)
            if current is None:return 401
            after=self.preview.read()
            if after!=doc:return 503
            if not await self.scope.unchanged(user,current,tuple(sorted(doc["names"])),keys):return 403
            return 0
        async def current(request):
            status,user,doc,keys=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            result=scoped(doc,keys,datetime.now(timezone.utc))
            status=await recheck(request,user,doc,keys)
            if status:return web.Response(status=status,headers=HEADERS)
            if request.path==ALIAS:return web.Response(status=303,headers={**HEADERS,"Location":PAGE})
            if request.path==PAGE:
                from sales_visual_preview import render,HEADERS as VISUAL_HEADERS
                from routes.portal_pilot import _phone_entry
                mobile=_phone_entry(request)
                return web.Response(text=render(result,mobile=mobile),content_type="text/html",headers=VISUAL_HEADERS)
            return web.json_response(result,headers=HEADERS)
        async def launch(request):
            status,user,doc,keys=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            try:
                need(request.content_type=="application/x-www-form-urlencoded" and 0<(request.content_length or 0)<=128)
                form=parse_qsl((await request.read()).decode("ascii"),strict_parsing=True,max_num_fields=1)
                need(len(form)==1 and form[0][0]=="destination")
            except Exception:return web.Response(status=400,headers=HEADERS)
            if form[0][1] not in (ALIAS,PAGE):return web.Response(status=404,headers=HEADERS)
            status=await recheck(request,user,doc,keys)
            if status:return web.Response(status=status,headers=HEADERS)
            return web.Response(status=303,headers={**HEADERS,"Location":PAGE})
        async def home(request):
            # Preserve native widget UI contract without pretending the
            # old partial revenue snapshot is current fully-qualified data.
            if not central.is_mobile_portal_session(request):return web.Response(status=401,headers=HEADERS)
            status,user,doc,keys=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            try:need(request.content_type=="application/json" and 0<(request.content_length or 0)<=16 and decode(await request.read())=={})
            except Exception:return web.Response(status=400,headers=HEADERS)
            day=datetime.now(MSK).date().isoformat()
            result=dict(date_from=day,date_to=day,has_data=False,turnover=None,live_today=None,
                previous_turnover=None,checks=None,discounts=None,metrics_qualified=False,
                private_revenue_preview_available=True,source="UNQUALIFIED_CURRENT_DATA_HELD")
            status=await recheck(request,user,doc,keys)
            if status:return web.Response(status=status,headers=HEADERS)
            return web.json_response(result,headers=HEADERS)
        app.router.add_get(PAGE,current,allow_head=False);app.router.add_get(ALIAS,current,allow_head=False);app.router.add_get(CURRENT,current,allow_head=False)
        app.router.add_post(LAUNCH,launch);app.router.add_post(HOME,home)
