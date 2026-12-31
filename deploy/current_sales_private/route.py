"""Registered private current Sales route on the existing central portal.
No cookie minting, separate login, provider, or ordinary app registration.
"""
import asyncio
from datetime import datetime,timedelta,timezone
from utils.modular_iiko_kernel import CLOCK
from aiohttp import web
from routes import portal_session as central,portal_sales,sales
from utils.sales_directory import is_sales_office
from deploy.central_entry_off import gate
from deploy.current_sales_private.contract import (PortalBinding,need,decode,canonical,request_for,utc,
    READER_UID,SOCK,SOURCE_SYNTHETIC,signed,verify_signed)

PATH="/api/portal/closed/sales-current"


async def ipc(b):
    async with asyncio.timeout(6):
        r,w=await asyncio.open_unix_connection(SOCK,limit=65536)
        try:
            need(gate.peer(w.get_extra_info("socket"))==READER_UID)
            sent=signed(request_for(b,b.reader_sha),b)
            w.write(canonical(sent)+b"\n");await w.drain()
            raw=await r.readline()
            need(0<len(raw)<=65536 and raw.endswith(b"\n"))
            result,_,_=verify_signed(decode(raw),b,sent['nonce'])
            need(type(result) is dict and set(result)=={
                "binding_sha256","company_binding_sha256","source_proof_sha256","source_kind","restaurant","computed_at","days"}
                 and result["binding_sha256"]==b.reader_sha and result["company_binding_sha256"]==b.company
                 and result["source_proof_sha256"]==b.source_proof and result["source_kind"]==b.kind
                 and result["restaurant"]==b.key and type(result["days"]) is list and len(result["days"])==2)
            computed=utc(result["computed_at"])
            now=datetime.now(timezone.utc)
            need(timedelta(0)<=now-computed<=timedelta(seconds=10)
                 and computed.astimezone(CLOCK).hour==now.astimezone(CLOCK).hour)
            for day,d in zip(result["days"],b.days,strict=True):
                need(type(day) is dict and set(day)=={"day","generation","observed_at","freshness","live",
                    "completed_hours","last_good","rehearsal","rehearsal_completed_hours"}
                     and day["day"]==d.isoformat() and day["freshness"] in ("fresh","refreshing","stale"))
                observed=utc(day["observed_at"])
                need(observed<=computed and type(day["generation"]) is int and 1<=day["generation"]<=2048)
                if now-observed>timedelta(minutes=10) and day["freshness"]=="fresh":
                    day.update(freshness="stale",live=None,completed_hours=None,rehearsal_completed_hours=None)
                if b.kind==SOURCE_SYNTHETIC:
                    need(all(day[k] is None for k in ("live","completed_hours","last_good")))
                else:
                    need(day["rehearsal"] is None and day["rehearsal_completed_hours"] is None
                         and (day["freshness"]=="fresh" or (day["live"] is None and day["completed_hours"] is None)))
            return {k:result[k] for k in ("source_kind","restaurant","days")}
        finally:
            w.close();await w.wait_closed()


def mount(app,binding=None):
    if binding is None:return
    need(type(binding) is PortalBinding and not is_sales_office("",binding.key))
    binding.current()
    async def authorized(request):
        binding.current()
        user=await central.get_portal_session_user(request)
        if user is None:return 401
        if (not central._staff_account(user) or not portal_sales.sales_allowed(user)
                or user.get("is_super_admin") is not True or user["user_id"]!=binding.principal):return 403
        scope=await sales._sales_restaurant_scope(request,user=user,active_only=True,portal_read=True)
        return 0 if binding.key in scope else 403
    async def current(request):
        denial=gate.boundary(request)
        if denial:return web.Response(status=denial,headers=gate.HEADERS)
        if request.content_type!="application/json" or request.content_length!=2 or await request.read()!=b"{}":
            return web.Response(status=400,headers=gate.HEADERS)
        try:
            status=await authorized(request)
            if status:return web.Response(status=status,headers=gate.HEADERS)
            result=await ipc(binding)
            status=await authorized(request)
            if status:return web.Response(status=status,headers=gate.HEADERS)
            return web.json_response(result,headers=gate.HEADERS)
        except Exception:return web.Response(status=503,headers=gate.HEADERS)
    app.router.add_post(PATH,current)
