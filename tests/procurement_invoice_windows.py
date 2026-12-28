"""One fixed loopback worker. No registrations in the application or wildcard credentials."""
from base64 import b64encode
from datetime import timedelta
import hashlib
import json
from functools import lru_cache
from uuid import uuid4

from tests.invoice_examples import SAMPLES, transcript, DIR
from utils.invoice_bridge.contract import BOUND, MODE, MIME, SETS, encode, manifest, validate, order_checks, sandbox_checks, strict_json, BLANK
from utils.procurement_invoice_snapshot import Conflict, Denied
from routes.procurement_invoice_http import _uuid


@lru_cache(maxsize=1)
def sandbox():
    try:
        return strict_json((DIR/"sandbox.json").read_bytes())
    except (OSError,ValueError):
        return None


async def scoped(conn, did, mime):
    if not await conn.fetchval("""SELECT EXISTS(
        SELECT 1 FROM procurement_invoice_documents d JOIN procurement_invoice_media m
        ON d.id=m.document_id WHERE d.id=$1 AND d.restaurant_key=$2 AND m.mime=$3)""",did,BOUND,mime):
        raise Conflict("outside worker grant")


async def claim(conn, lab, mime):
    # The original v0.12 replay file is hash-pinned. Filter BEFORE lease, not after
    # serializing another restaurant's snapshot. Same policy lock, TTL and single lease.
    repo=lab.repo
    policy=await repo._policy(conn)
    await repo._sweep(conn)
    if await conn.fetchval("SELECT EXISTS(SELECT 1 FROM procurement_invoice_jobs WHERE state='leased')"):
        return None
    rows=await conn.fetch("""SELECT j.*,m.expires_at,m.photo_sha,m.byte_count FROM procurement_invoice_jobs j
        JOIN procurement_invoice_media m USING(document_id)
        JOIN procurement_invoice_documents d ON d.id=j.document_id
        WHERE j.state='queued' AND d.restaurant_key=$1 AND m.mime=$2
        ORDER BY j.deadline,j.document_id LIMIT 10 FOR UPDATE OF j,m""",BOUND,mime)
    for row in rows:
        did=row["document_id"]
        reason,d=await repo._current(conn,did)
        now=repo.clock()
        ttl=min(policy["lease_seconds"],int((min(row["deadline"],row["expires_at"])-now).total_seconds()))
        if reason or ttl<=0 or row["attempts"]>=2:
            await repo._terminal(conn,did,reason or "expired")
            continue
        lease=uuid4()
        await conn.execute("""UPDATE procurement_invoice_jobs SET state='leased',lease=$2,
            lease_until=$3,attempts=attempts+1 WHERE document_id=$1""",did,lease,now+timedelta(seconds=ttl))
        await conn.execute("UPDATE procurement_invoice_media SET state='processing' WHERE document_id=$1",did)
        await repo._event(conn,did,"leased")
        return {"job_id":str(did),"lease":str(lease),"mime":mime,"sha256":str(row["photo_sha"]).strip(),
                "expires_in":ttl,"byte_count":row["byte_count"],
                "link_status":"linked" if d["batch_id"] is not None else "manual_required",
                "order_witness":await witness(conn,d)}
    return None


async def witness(conn,d):
    if not d["snapshot_id"]:
        return None
    return json.loads(await conn.fetchval("""SELECT item_witness::text FROM procurement_invoice_order_snapshots
            WHERE id=$1 AND restaurant_key=$2""",d["snapshot_id"],BOUND))


async def windows(conn,lab,op,body):
    repo=lab.repo
    await repo._policy(conn)
    await repo._sweep(conn)
    if op=="take" and body=={"mode":MODE}:
        # A dropped take response can be replayed by the same, single lab identity.
        held=await conn.fetchrow("""SELECT j.document_id,j.lease FROM procurement_invoice_jobs j
            JOIN procurement_invoice_media m USING(document_id)
            JOIN procurement_invoice_documents d ON d.id=j.document_id
            WHERE j.state='leased' AND d.restaurant_key=$1 AND m.mime=$2""",BOUND,MIME)
        if held:
            did,lease=held["document_id"],held["lease"]
        else:
            task=await claim(conn,lab,MIME)
            if task is None:
                return {"job":None}
            did,lease=_uuid(task["job_id"]),_uuid(task["lease"])
    elif op in ("received","review","status"):
        fields={"job_id","lease","sha256"}
        if op=="review":
            fields.update({"issue"} if "issue" in body else {"pages","approved"})
        if set(body)!=fields:
            raise ValueError
        did,lease=_uuid(body["job_id"]),_uuid(body["lease"])
    else:
        raise ValueError
    await scoped(conn,did,MIME)
    row=await conn.fetchrow("""SELECT j.*,m.object_ref,m.photo_sha,m.byte_count,m.expires_at,m.state AS media
          FROM procurement_invoice_jobs j JOIN procurement_invoice_media m USING(document_id)
          WHERE j.document_id=$1 FOR UPDATE OF j,m""",did)
    reason,d=await repo._current(conn,did)
    if reason:
        if row["state"] in ("queued","leased"):
            await repo._terminal(conn,did,reason)
        return None
    sha=str(row["photo_sha"]).strip()
    if (sha not in SETS or lab.objects.get((BOUND,sha))!=row["object_ref"]
            or row["expires_at"]<=repo.clock() or (op!="take" and body["sha256"]!=sha)):
        return None
    info=repo.storage.get(row["object_ref"])
    if info.sha!=sha or info.mime!=MIME or info.size!=row["byte_count"] or info.size!=len(manifest(SETS[sha])):
        return None
    if op=="take":
        if row["state"]!="leased" or row["media"]!="processing" or row["lease_until"]<=repo.clock():
            return None
        return {"job":{"job_id":str(did),"lease":str(lease),"sha256":sha,"restaurant":BOUND,
                       "linked":d["batch_id"] is not None},
                "images":[b64encode(raw).decode("ascii") for raw in SAMPLES[sha]]}
    if op=="received":
        # ACK is only transport receipt after durable local storage, never human approval.
        if (row["media"] in ("processing","held_for_review") and
                await repo.ack(conn,repo.worker_token,did,lease,"needs_review")):
            return {"received":True}
        return None
    if row["state"]!="manual_review" or row["ack_lease"]!=lease or row["media"]!="held_for_review":
        return None
    old=json.loads(row["review"]) if row["review"] else None
    if op=="status":
        return {"receipt":old["receipt"] if old else None}
    if "issue" in body:
        if body["issue"]!="unreadable":
            raise ValueError
        result={"source":"rescan","issue":"unreadable"}
    else:
        if body["approved"] is not True:
            raise Denied("approval required")
        if SETS[sha]==BLANK:
            raise ValueError
        pages=body["pages"]
        result=validate(pages,SETS[sha])
        expected=transcript(SETS[sha])
        # Arithmetic alone cannot catch a swapped unit, missing transfer or balanced error.
        if (validate(expected,SETS[sha])!=result or any(
                len(a["rows"])!=len(b["rows"]) or any(bool(a[k])!=bool(b[k]) for k in
                ("carry","running","subtotal","warehouse")) for a,b in zip(pages,expected,strict=True))):
            raise ValueError
        supplier=await conn.fetchval("SELECT name FROM procurement_suppliers WHERE id=$1",d["supplier_id"])
        order=order_checks(result,await witness(conn,d),supplier)
        checks=sandbox_checks(result,sandbox(),sha)
        result.update(source="human",checks=checks,**order)
    result.update(accounting="off",receipt=hashlib.sha256(encode(body)).hexdigest())
    if old is not None and old!=result:
        return None
    if old is None:
        await conn.execute("UPDATE procurement_invoice_jobs SET review=$2::jsonb WHERE document_id=$1",
                           did,encode(result).decode())
    return {"receipt":result["receipt"]}
