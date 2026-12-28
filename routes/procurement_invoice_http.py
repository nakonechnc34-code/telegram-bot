"""Fixture-only HTTP bridge. No production initializer, real photo storage or posting."""
import base64,binascii,hashlib,json,re
from pathlib import Path
from types import MappingProxyType
from uuid import UUID
from aiohttp import web
from utils.invoice_bridge.contract import SETS,MIME,manifest,identify,strict_json
import asyncpg
import db
from routes import procurement
from routes.portal_session import get_portal_session_user,is_portal_host
from utils.procurement_invoice_snapshot import Rehearsal,Denied,Conflict
from utils.wokker_favicon import with_favicon_source

PAGE="/portal-pilot/orders/invoices"
API="/api/portal/order-invoices/"
LAB_KEY=web.AppKey("procurement_invoice_http_rehearsal",object)
HEADERS={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff",
 "Content-Security-Policy":with_favicon_source("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")}
PNG_HASHES=frozenset({"670aee3375201f67758b38bf7dfa03e3f7fac169ab0436b53d2a20df2235f3d3",
 "540e603bd21bc9be2f64fac1178b13baf1b6e83bc545ad8e1a33716b97554a56",
 "ba3feb27324ba2f900e54ae729651e303ca3772fd2c68a2492b2fe7291c5552d"})

class Lab:
    """Only explicit in-process fixture construction, never an environment flag."""
    def __init__(self,repo,objects):
        if type(repo) is not Rehearsal or type(objects) is not dict or not objects:
            raise Denied("fixture required")
        for (restaurant,sha),ref in objects.items():
            obj=repo.storage.get(ref)
            known = ((sha in PNG_HASHES and obj.mime=="image/png" and obj.size==1024) or
                     (sha in SETS and obj.mime==MIME and obj.size==len(manifest(SETS[sha]))))
            if type(restaurant) is not str or not isinstance(ref,UUID) or obj.sha!=sha or not known:
                raise Denied("fixture required")
        self.repo=repo
        self.objects=MappingProxyType(dict(objects))

def _response(value,status=200):
    return web.json_response(value,status=status,headers=HEADERS)

def _error(status):
    return _response({"error":{400:"Проверьте форму.",401:"Войдите через рабочий портал.",
        403:"Доступ запрещён.",404:"Раздел недоступен.",409:"Заказ или документ изменился. Обновите список.",
        413:"Слишком большой запрос.",503:"Учебная очередь недоступна."}[status]},status)

def _lab(request):
    lab=request.app.get(LAB_KEY)
    return lab if type(lab) is Lab else None

async def _connection(conn):
    row=await conn.fetchrow("SELECT current_database() AS database,current_schema() AS schema,current_user AS actor,session_user AS session_actor")
    if (row["database"]!="procurement_browser_test" or
        not re.fullmatch(r"procurement_invoice_test_[a-f0-9]{32}",row["schema"] or "") or
        row["actor"]!="procurement_ci" or row["session_actor"]!="procurement_ci"):
        raise Denied("fixture only")

async def _restaurants(conn,repo,actor):
    await repo._policy(conn,write=False)
    configure,_,own=await procurement.access(conn,actor,lock=True,from_portal=True)
    if configure or not own:raise Denied("denied")
    grants=await conn.fetch("""SELECT restaurant_key FROM procurement_invoice_grants WHERE user_id=$1
        AND enabled AND restaurant_key=ANY($2::text[]) FOR SHARE""",actor,[r["key"] for r in own])
    allowed={r["restaurant_key"] for r in grants}
    rows=[{"key":r["key"],"name":r["name"]} for r in own if r["key"] in allowed]
    if not rows:raise Denied("denied")
    return rows

async def link_allowed(request,user):
    lab=_lab(request)
    if not lab:return False
    try:
        async with db.get_pool(request.app).acquire() as conn,conn.transaction():
            await _connection(conn)
            return bool(await _restaurants(conn,lab.repo,user["user_id"]))
    except (Denied,Conflict,procurement.OrderError,asyncpg.PostgresError,AttributeError,ValueError):
        return False

async def _catalog(conn,repo,actor,restaurant):
    await repo._policy(conn,write=False)
    await repo._scope(conn,actor,restaurant)
    suppliers=await conn.fetch("""SELECT DISTINCT s.id,s.name FROM procurement_restaurant_suppliers a
        JOIN procurement_suppliers s ON s.id=a.supplier_id WHERE a.restaurant_key=$1
        AND a.template_id=s.template_id AND s.archived_at IS NULL ORDER BY s.name,s.id LIMIT 26""",restaurant)
    candidates=await conn.fetch("""SELECT b.id::text AS batch,b.revision,b.supplier_id,b.delivery_date,s.name
        FROM procurement_orders o JOIN procurement_batches b ON b.id=o.batch_id JOIN procurement_suppliers s ON s.id=b.supplier_id
        WHERE o.restaurant_key=$1 AND o.cancelled_at IS NULL AND b.finalized_at IS NOT NULL
        AND (b.sent_at IS NOT NULL OR b.shared_at IS NOT NULL) ORDER BY b.delivery_date DESC,b.id DESC LIMIT 26""",restaurant)
    docs,next_page=await repo.list_documents(conn,actor,restaurant)
    if len(candidates)>25 or len(suppliers)>25 or next_page:raise Conflict("bounded rehearsal page")
    orders=[]
    for row in candidates:
        try:witness,_=await repo.capture(conn,actor,row["batch"],restaurant,row["revision"])
        except Conflict:continue  # no guessed link; malformed frozen orders are not selectable
        orders.append({"batch":row["batch"],"revision":row["revision"],"supplier":row["supplier_id"],
            "supplier_name":row["name"],"date":row["delivery_date"].isoformat(),"positions":len(witness["items"]),
            "photos":sum(d["batch_id"]==row["batch"] for d in docs)})
    # Read declared partial only from the same authoritative delivery of a
    # document already selected by the restaurant-scoped catalog. Preserve the
    # cross-product pinned snapshot source and never infer receipt/closure.
    deliveries=await conn.fetch("""SELECT d.id, v.declared_partial
        FROM procurement_invoice_documents d JOIN procurement_invoice_deliveries v
        ON v.id=d.delivery_id AND v.batch_id=d.batch_id
        AND v.restaurant_key=d.restaurant_key AND v.supplier_id=d.supplier_id
        WHERE d.restaurant_key=$1 AND d.id=ANY($2::uuid[])""",
        restaurant,[d["id"] for d in docs])
    partial_by_id={row["id"]:row["declared_partial"] for row in deliveries}
    reviews=await conn.fetch("""SELECT j.document_id,j.review::text AS review FROM procurement_invoice_jobs j
        JOIN procurement_invoice_media m USING(document_id) JOIN procurement_invoice_documents d ON d.id=j.document_id
        WHERE d.restaurant_key=$1 AND j.document_id=ANY($2::uuid[]) AND j.review IS NOT NULL
        AND m.state='held_for_review' AND m.expires_at>$3""",restaurant,[d["id"] for d in docs],repo.clock())
    results={}
    for entry in reviews:
        reason,_=await repo._current(conn,entry["document_id"])
        if not reason:
            value=json.loads(entry["review"])
            value.pop("receipt",None)
            results[entry["document_id"]]=value
    names={r["id"]:r["name"] for r in suppliers}
    names.update({r["supplier"]:r["supplier_name"] for r in orders})
    return {"orders":orders,"suppliers":[dict(r) for r in suppliers],
        "documents":[{"id":str(d["id"]),"batch":d["batch_id"],"supplier_name":names.get(d["supplier_id"],"Поставщик"),
            "state":d["state"],"review":results.get(d["id"]),"created_at":d["created_at"].isoformat(),"media_state":d["media_state"],
            "declared_partial":partial_by_id.get(d["id"])} for d in docs],
        "fixture":True,"posted":False}

def _uuid(value):
    if type(value) is not str or str(UUID(value))!=value:raise ValueError()
    return UUID(value)

async def _body(request,limit=8192):
    if request.content_type!="application/json":raise ValueError()
    raw=bytearray()
    async for part in request.content.iter_chunked(2048):
        raw.extend(part)
        if len(raw)>limit:raise web.HTTPRequestEntityTooLarge(max_size=limit,actual_size=len(raw))
    result=strict_json(raw)
    if type(result) is not dict:raise ValueError()
    return result

async def _attach(conn,lab,actor,body,*,bundle=False):
    required={"restaurant","supplier","request_id","pages" if bundle else "photo"}
    if not required<=set(body) or set(body)-required-{"batch","revision","partial"}:raise ValueError()
    restaurant,supplier=body["restaurant"],body["supplier"]
    await lab.repo._policy(conn)
    await lab.repo._scope(conn,actor,restaurant)
    if bundle:
        pages=body["pages"]
        if (type(pages) is not list or len(pages) not in (1,3)
                or any(type(v) is not str or len(v)>66668 for v in pages)):
            raise ValueError()
        sha=identify([base64.b64decode(v,validate=True) for v in pages])
    else:
        if type(body["photo"]) is not str or len(body["photo"])!=1368:raise ValueError()
        raw=base64.b64decode(body["photo"],validate=True)
        if len(raw)!=1024 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):raise ValueError()
        sha=hashlib.sha256(raw).hexdigest()
        if sha not in PNG_HASHES:raise ValueError()
    ref=lab.objects.get((restaurant,sha))
    if ref is None:raise ValueError()
    # Only exact built-in synthetic images pass. Their bytes never leave this handler.
    if ("batch" in body)!=("revision" in body) or ("partial" in body and "batch" not in body):raise ValueError()
    did,created=await lab.repo.attach(conn,actor,restaurant,supplier,_uuid(body["request_id"]),ref,
        batch=body.get("batch"),expected_revision=body.get("revision"),partial=body.get("partial",False))
    return {"document_id":str(did),"created":created,"fixture":True,"posted":False}

def register(app,frontend,can_open):
    async def page(request):
        if not _lab(request) or not is_portal_host(request):return _error(404)
        user=await get_portal_session_user(request)
        if not user:return _error(401)
        if not can_open(user,"orders") or not await link_allowed(request,user):return _error(403)
        name,mime={None:("procurement-invoice-http.html","text/html"),"js":("procurement-invoice-http.js","application/javascript"),
            "css":("procurement-invoice-http.css","text/css")}[request.match_info.get("asset")]
        return web.Response(text=(Path(frontend)/name).read_text(encoding="utf-8"),content_type=mime,headers=HEADERS)

    async def action(request):
        lab=_lab(request)
        if not lab or not is_portal_host(request):return _error(404)
        user=await get_portal_session_user(request)
        if not user:return _error(401)
        if not can_open(user,"orders"):return _error(403)
        try:
            body=await _body(request,165000 if request.match_info["action"]=="bundle" else 8192)
            async with db.get_pool(request.app).acquire() as conn,conn.transaction():
                await _connection(conn)
                actor=user["user_id"];op=request.match_info["action"]
                if ("X-Invoice-Scope" in request.headers and
                        request.headers["X-Invoice-Scope"]!=lab.repo._receipt("browser-draft",[actor])):
                    raise Denied("session changed")
                if op=="setup" and not body:data={"restaurants":await _restaurants(conn,lab.repo,actor),"fixture":True}
                elif op=="list" and set(body)=={"restaurant"}:data=await _catalog(conn,lab.repo,actor,body["restaurant"])
                elif op in ("attach","bundle"):
                    data=await _attach(conn,lab,actor,body,bundle=op=="bundle")
                else:return _error(400)
            response=_response({"data":data})
            if op=="setup":
                response.headers["X-Invoice-Scope"]=lab.repo._receipt("browser-draft",[actor])
            return response
        except web.HTTPRequestEntityTooLarge:return _error(413)
        except (Denied,procurement.OrderError):return _error(403)
        except Conflict:return _error(409)
        except (ValueError,TypeError,UnicodeError,KeyError,RecursionError):return _error(400)
        except asyncpg.PostgresError:return _error(503)

    app.router.add_get(PAGE,page)
    app.router.add_get(PAGE+r".{asset:js|css}",page)
    app.router.add_post(API+r"{action:setup|list|attach|bundle}",action)
