"""Isolated worker HTTP, registered by fixture test server ONLY."""
import base64,hashlib,hmac,ipaddress,re
from aiohttp import web
from routes.procurement_invoice_http import _body,_connection,_uuid,HEADERS,PNG_HASHES
from utils.procurement_invoice_snapshot import Denied,Conflict
import db
from tests.procurement_invoice_windows import windows, scoped, claim

API="/_fixture_worker/invoices/"

def register(app,lab,photos):
    # A caller cannot provide object URLs or arbitrary bytes.
    allowed={f["sha256"]:base64.b64decode(f["base64"],validate=True) for f in photos}
    assert set(allowed)==PNG_HASHES
    assert all(len(b)==1024 and hashlib.sha256(b).hexdigest()==sha for sha,b in allowed.items())
    async def action(request):
        def reply(data,status=200):return web.json_response(data,status=status,headers=HEADERS)
        if lab is None:return reply({"error":"fixture unavailable"},404)
        try:
            if not ipaddress.ip_address(request.remote).is_loopback:return reply({},403)
            if not re.fullmatch(r"(?:127\.0\.0\.1|localhost):[0-9]{1,5}",request.host):return reply({},403)
            if any(k in request.headers for k in ("Cookie","Origin","Forwarded","X-Forwarded-For","X-Forwarded-Host")):
                return reply({},403)
            secret="Bearer "+lab.repo.worker_token
            auth=request.headers.getall("Authorization",[])
            if len(auth)!=1 or not hmac.compare_digest(auth[0].encode(),secret.encode()):return reply({},401)
            op=request.match_info["op"]
            body=await _body(request,16384 if op=="review" else 8192)
            async with db.get_pool(request.app).acquire() as conn,conn.transaction():
                await _connection(conn)
                repo=lab.repo;token=repo.worker_token
                if op in ("take","received","review","status"):
                    result=await windows(conn,lab,op,body)
                    if result is None:
                        return reply({},409)
                    return reply(dict(result,posted=False,fixture=True))
                if op in ("ack","read") and "job_id" in body:
                    try:
                        await scoped(conn,_uuid(body["job_id"]),"image/png")
                    except Conflict:
                        return reply({},409)
                if op=="poll" and not body:
                    job=await claim(conn,lab,"image/png")
                    if job is not None:
                        # Only stable job and lease; the object identifier is never exposed.
                        job={k:v for k,v in job.items() if k!="fixture_object"}
                        for k in ("job_id","lease"):job[k]=str(job[k])
                    return reply({"job":job,"fixture":True,"posted":False})
                if op=="ack" and set(body)=={"job_id","lease","result"}:
                    ok=await repo.ack(conn,token,_uuid(body["job_id"]),_uuid(body["lease"]),body["result"])
                    return reply({"ack":ok,"posted":False},200 if ok else 409)
                if op=="read" and set(body)=={"job_id","lease"}:
                    did,lease=_uuid(body["job_id"]),_uuid(body["lease"])
                    await repo._policy(conn);await repo._sweep(conn)
                    row=await conn.fetchrow("""SELECT j.state,j.lease,j.lease_until,m.object_ref,
                      m.photo_sha,m.mime,m.byte_count,m.state AS media_state,m.expires_at
                      FROM procurement_invoice_jobs j JOIN procurement_invoice_media m ON m.document_id=j.document_id
                      WHERE j.document_id=$1 FOR UPDATE OF j,m""",did)
                    now=repo.clock()
                    if not row or row["state"]!="leased" or row["lease"]!=lease or row["lease_until"]<=now or row["expires_at"]<=now or row["media_state"]!="processing":
                        return reply({},409)
                    reason,d=await repo._current(conn,did)
                    if reason:
                        await repo._terminal(conn,did,reason);return reply({},409)
                    sha=str(row["photo_sha"]).strip();raw=allowed.get(sha)
                    if raw is None or lab.objects.get((d["restaurant_key"],sha))!=row["object_ref"]:
                        return reply({},409)
                    info=repo.storage.get(row["object_ref"])
                    if info.sha!=sha or row["mime"]!="image/png" or row["byte_count"]!=len(raw) or info.size!=len(raw):
                        return reply({},409)
                    return web.Response(body=raw,content_type="image/png",headers={**HEADERS,"X-Content-SHA256":sha})
                return reply({},400)
        except web.HTTPRequestEntityTooLarge:return reply({},413)
        except (Denied,Conflict):return reply({},403)
        except (TypeError,ValueError,KeyError,UnicodeError,RecursionError):return reply({},400)
    app.router.add_post(API+r"{op:poll|read|ack|take|received|review|status}",action)
