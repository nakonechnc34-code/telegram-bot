"""Optional closed owner Sales mount. No public activation, provider, or DB write."""
from datetime import datetime,date,timedelta,timezone
from decimal import Decimal
from hashlib import sha256
import html
import json
import os
from pathlib import Path
import re
import stat
from zoneinfo import ZoneInfo
from urllib.parse import parse_qsl
from aiohttp import web

MSK=ZoneInfo("Europe/Moscow")
PAGE="/sales/mobile"
ALIAS="/sales"
LAUNCH="/api/portal/launch"
CURRENT="/api/portal/closed/sales/revenue-preview"
HISTORY="/api/portal/closed/sales/history"
READS=frozenset({PAGE,ALIAS,CURRENT})
POSTS=frozenset({HISTORY,LAUNCH})
FORMAT="WOKKER_SALES_PRIVATE_REVENUE_VIEW_V1"
HEADERS={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff",
"Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}
def need(ok):
    if not ok:raise ValueError("HOLD")
def pin(s):need(type(s)is str and re.fullmatch("[a-f0-9]{64}",s) and s!="0"*64);return s
def decode(raw):
    def pairs(xs):v=dict(xs);need(len(v)==len(xs));return v
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:need(False))
def check(raw,digest):
    need(type(raw)is bytes and 0<len(raw)<=1000000 and sha256(raw).hexdigest()==pin(digest))
    v=decode(raw)
    need(set(v)==set("format source_index_sha256 source_candidate_sha256 source_scope_sha256 transfer_receipt_sha256 projection_sha256 observed_at names days metrics_qualified publication_allowed last_good_write_allowed scope".split())
        and v["format"]==FORMAT and v["scope"]=="PRIVATE_REVENUE_PREVIEW_ONLY" and v["metrics_qualified"] is v["publication_allowed"] is v["last_good_write_allowed"] is False)
    for k in ("source_index_sha256","source_candidate_sha256","source_scope_sha256","transfer_receipt_sha256","projection_sha256"):pin(v[k])
    observed=datetime.fromisoformat(v["observed_at"]);need(observed.utcoffset()==timedelta(0) and observed.year>=2026)
    names=v["names"];need(type(names)is dict and 1<=len(names)<=50)
    for k,n in names.items():
        need(re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}",k) and type(n)is str and 0<len(n)<=150 and n==n.strip() and n.isprintable())
    today=observed.astimezone(MSK).date()
    need(type(v["days"])is list and [d["day"] for d in v["days"]]==[(today-timedelta(days=1)).isoformat(),today.isoformat()])
    for d in v["days"]:
        need(set(d)=={"day","points"} and type(d["points"])is list and {x["key"] for x in d["points"]}==set(names) and len(d["points"])==len(names))
        for point in d["points"]:
            need(set(point)=={"key","coverage","turnover"})
            amount=point["turnover"]
            if point["coverage"]=="UNKNOWN_NO_ROWS":need(amount is None)
            else:need(point["coverage"]=="PRESENT" and type(amount)is str and re.fullmatch(r"-?[0-9]{1,20}\.[0-9]{2}",amount))
    return v
class BoundPreview:
    def __init__(self,path,digest,gid):
        self.path=Path(path);self.digest=pin(digest);self.gid=gid
        need(self.path.is_absolute() and self.path.resolve()==self.path and type(gid)is int and gid>0)
        self.read()
    def read(self):
        d=self.path.parent.stat(follow_symlinks=False)
        need(stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==self.gid and stat.S_IMODE(d.st_mode)==0o750 and self.path.resolve()==self.path)
        fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno());need(s.st_uid==0 and s.st_gid==self.gid and stat.S_ISREG(s.st_mode) and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o440 and 0<s.st_size<=1000000)
            raw=f.read(1000001);after=os.fstat(f.fileno())
            need(len(raw)==s.st_size and (s.st_mtime_ns,s.st_ctime_ns,s.st_size)==(after.st_mtime_ns,after.st_ctime_ns,after.st_size))
        return check(raw,self.digest)
def scoped(doc,keys,now):
    need(type(keys)is tuple and 0<len(keys)<=len(doc["names"]) and len(set(keys))==len(keys) and set(keys)<=set(doc["names"]))
    observed=datetime.fromisoformat(doc["observed_at"]);need(observed<=now)
    result=[]
    for d in doc["days"]:
        points=[dict(x,name=doc["names"][x["key"]]) for x in d["points"] if x["key"] in keys]
        present=[Decimal(x["turnover"]) for x in points if x["coverage"]=="PRESENT"]
        result.append(dict(day=d["day"],points=points,present=len(present),unknown=len(points)-len(present),
            turnover=format(sum(present,Decimal(0)),".2f") if len(present)==len(points) else None))
    return dict(source="Приватный снимок выручки iiko; не полный отчёт Sales",observed_at=observed.astimezone(MSK).isoformat(),
        stale=(now-observed>timedelta(minutes=10) or now.astimezone(MSK).date()!=observed.astimezone(MSK).date()),
        metrics_qualified=False,checks=None,discounts=None,channels=None,publication_allowed=False,days=result)

def page(data):
    esc=lambda x:html.escape(str(x),quote=True)
    sections=[]
    for d in data["days"]:
        rows="".join("<tr><td>"+esc(x["name"])+"</td><td>"+(esc(x["turnover"])+" ₽" if x["coverage"]=="PRESENT" else "Нет подтверждённых данных")+"</td></tr>" for x in d["points"])
        total=(esc(d["turnover"])+" ₽" if d["turnover"] is not None else "Неполное покрытие; итога нет")
        sections.append("<section><h2>"+esc(d["day"])+"</h2><p>"+str(d["present"])+" получено · "+str(d["unknown"])+" неизвестно</p><p><strong>"+total+"</strong></p><table>"+rows+"</table></section>")
    return ("<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'><title>WOKKER Sales — проверка</title>"
      "<style>body{margin:0 auto;max-width:780px;padding:24px;font:16px system-ui;color:#222;background:#fafafa}h1{color:#d61c24}section{background:white;border:1px solid #eee;border-radius:12px;padding:16px;margin:12px 0}table{width:100%;border-collapse:collapse}td{padding:9px 0;border-top:1px solid #eee}td+td{text-align:right} small{color:#555}</style>"
      "<h1>WOKKER Sales</h1><p>Закрытая проверка. Только выручка; чеки, скидки и каналы не подтверждены. Исторический отчёт не заменён.</p><small>Снимок: "+esc(data["observed_at"])+(" · устаревшие данные" if data["stale"] else " · получен недавно")+"</small>"+"".join(sections)+"</html>")

class OwnerSalesMount:
    """The constructor binds the current owner only. Future employee mode
    must use a separate reviewed live scope authority; no implied role grant."""
    def __init__(self,preview,owner_uid,history=None):
        need(type(preview)is BoundPreview and type(owner_uid)is int and owner_uid>0)
        if history is not None:
            from sales_legacy_history import LegacyHistoryReader
            need(type(history)is LegacyHistoryReader)
        self.preview=preview;self.owner_uid=owner_uid;self.history=history
    def allowed(self,user,doc):
        from routes import portal_session as central,portal_sales
        if not user or not central._staff_account(user) or not portal_sales.sales_allowed(user) or user.get("user_id")!=self.owner_uid or user.get("is_super_admin") is not True or user.get("is_blocked") is not False or user.get("is_fired") is not False:return ()
        return tuple(sorted(doc["names"]))
    def mount(self,app):
        from routes import portal_session as central
        async def auth(request):
            user=await central.get_portal_session_user(request)
            if user is None:return 401,None,()
            doc=self.preview.read();keys=self.allowed(user,doc)
            return (0,doc,keys) if keys else (403,None,())
        async def current(request):
            status,doc,keys=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            result=scoped(doc,keys,datetime.now(timezone.utc))
            status,again,allowed=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            if doc!=again or keys!=allowed:return web.Response(status=503,headers=HEADERS)
            if request.path==ALIAS:return web.Response(status=303,headers={**HEADERS,"Location":PAGE})
            return web.Response(text=page(result),content_type="text/html",headers=HEADERS) if request.path==PAGE else web.json_response(result,headers=HEADERS)
        async def launch(request):
            status,doc,keys=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            try:
                need(request.content_type=="application/x-www-form-urlencoded" and 0<(request.content_length or 0)<=128)
                form=parse_qsl((await request.read()).decode("ascii"),strict_parsing=True,max_num_fields=1)
                need(len(form)==1 and form[0][0]=="destination")
            except Exception:return web.Response(status=400,headers=HEADERS)
            if form[0][1] not in (ALIAS,PAGE):return web.Response(status=404,headers=HEADERS)
            status,again,allowed=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            if doc!=again or keys!=allowed:return web.Response(status=503,headers=HEADERS)
            return web.Response(status=303,headers={**HEADERS,"Location":PAGE})
        async def historical(request):
            status,doc,keys=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            if self.history is None:return web.json_response({"error":"historical_reader_held"},status=503,headers=HEADERS)
            try:
                need(request.content_type=="application/json" and 0<(request.content_length or 0)<=8192)
                body=decode(await request.read());need(set(body)=={"date_from","date_to","restaurant_keys"})
                wanted=body["restaurant_keys"];need(type(wanted)is list and 0<len(wanted)<=len(keys) and len(set(wanted))==len(wanted) and set(wanted)<=set(keys))
                first,last=date.fromisoformat(body["date_from"]),date.fromisoformat(body["date_to"])
                need(first<=last<=datetime.now(MSK).date()-timedelta(days=2) and (last-first).days<=30)
            except Exception:return web.Response(status=400,headers=HEADERS)
            result=await self.history.read(first,last,tuple(wanted),keys)
            status,again,allowed=await auth(request)
            if status:return web.Response(status=status,headers=HEADERS)
            if doc!=again or keys!=allowed:return web.Response(status=503,headers=HEADERS)
            return web.json_response(dict(source="RESTORED_LEGACY_HISTORY_NOT_CURRENT",publication_allowed=False,legacy=result),headers=HEADERS)
        app.router.add_get(PAGE,current,allow_head=False);app.router.add_get(ALIAS,current,allow_head=False);app.router.add_get(CURRENT,current,allow_head=False);app.router.add_post(HISTORY,historical);app.router.add_post(LAUNCH,launch)
        return self
