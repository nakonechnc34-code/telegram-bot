"""Isolated PostgreSQL procurement invoice rehearsal – no route, upload or real storage.

All mutations explicitly refuse any schema except procurement_invoice_test_*.
An authenticated future service and real retention/storage/privilege design are
separate changes. No method can accept business photos or post to an accounting system.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import hashlib, hmac, json, re, secrets
from uuid import UUID, uuid4

class Denied(ValueError): pass
class Conflict(ValueError): pass

SKU=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
QTY=re.compile(r"([0-9]{1,6}(?:[.,][0-9]{1,3})?)(?:\s*([а-яё.]{1,10}))?",re.IGNORECASE)
CLOSED={"read_for_review","manual_review","failed","expired","scope_changed","order_changed"}
FIXTURE_DIGESTS={i:hashlib.sha256(("INVOICE_REHEARSAL_"+i).encode()).hexdigest() for i in ("a","b","c","d","e")}


def canonical(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def batch_int(raw):
    if type(raw) is not str or not re.fullmatch(r"[1-9][0-9]{0,18}",raw) or int(raw)>2**63-1:
        raise Denied("invalid reference")
    return int(raw)


def checked_text(value,limit):
    if type(value) is not str or not 1<=len(value)<=limit or not value.isprintable():
        raise Conflict("invalid witness")
    return value


def compose_witness(row,expected_revision=None):
    """Select one restaurant from the frozen dispatch snapshot, never current catalog."""
    if row["cancelled_at"] or not row["finalized_at"] or not (row["shared_at"] or row["sent_at"]):
        raise Conflict("order not dispatched")
    rev=row["revision"]
    if type(rev) is not int or rev<0 or (expected_revision is not None and (type(expected_revision) is not int or expected_revision!=rev)):
        raise Conflict("stale revision")
    raw=row["final_snapshot"]
    if type(raw) is not str or len(raw)>8*1024*1024:
        raise Conflict("missing or oversized snapshot")
    try:
        frozen=json.loads(raw)
        only=[o for o in frozen["orders"] if o["key"]==row["restaurant_key"]]
        catalog=frozen["catalog"]
        if len(only)!=1 or not 1<=len(catalog)<=500 or type(only[0]["quantities"]) is not dict:
            raise Conflict("ambiguous snapshot")
        requested=only[0]["quantities"]
        if not 1<=len(requested)<=500: raise Conflict("empty order")
        sku_map={}
        for item in catalog:
            sku=item["sku"]
            if type(sku) is not str or not SKU.fullmatch(sku) or sku in sku_map:
                raise Conflict("duplicate catalog SKU")
            sku_map[sku]=item
        positions=[]
        for sku,token in sorted(requested.items()):
            item=sku_map[sku]
            if type(token) is not str or not (matched:=QTY.fullmatch(token)) or Decimal(matched[1].replace(",","."))<=0:
                raise Conflict("invalid ordered quantity")
            unit=item.get("unit","")
            if type(unit) is not str or len(unit)>32 or (unit and not unit.isprintable()) or (not matched[2] and not unit):
                raise Conflict("unknown unit")
            # Freeze exact historical token, not physical receipt or conversion.
            positions.append({"sku":sku,"name":checked_text(item["name"],160),"unit":unit,"quantity_token":token})
        witness={"batch":str(row["batch_id"]),"restaurant":row["restaurant_key"],"supplier":row["supplier_id"],
                 "date":row["delivery_date"].isoformat(),"revision":rev,"items":positions,
                 "physical_receipt_confirmed":False,"posted":False}
        return witness,hashlib.sha256(canonical(witness)).hexdigest()
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
        if isinstance(exc,Conflict): raise
        raise Conflict("invalid dispatch snapshot") from None


@dataclass(frozen=True)
class FixtureObject:
    ref: UUID
    sha: str
    mime: str = "image/png"
    size: int = 1024


class FixtureStorage:
    """Fixed artificial IDs. Independent absence proof is simulated, never remote."""
    def __init__(self):
        self._objects={}
        self._deleted=set()
    def create(self,name:str):
        if name not in FIXTURE_DIGESTS: raise Denied("synthetic only")
        obj=FixtureObject(uuid4(),FIXTURE_DIGESTS[name]);self._objects[obj.ref]=obj
        return obj.ref
    def get(self,ref):
        obj=self._objects.get(ref)
        if not obj:raise Conflict("missing fixture object")
        return obj
    def delete(self,ref):
        if ref not in self._objects: raise Conflict("unknown object")
        del self._objects[ref]
        self._deleted.add(ref)
    def verified_absent(self,ref):
        return ref in self._deleted and ref not in self._objects


class Rehearsal:
    def __init__(self,storage:FixtureStorage,key:bytes,worker_token:str,clock=lambda:datetime.now(timezone.utc)):
        if type(storage) is not FixtureStorage or type(key) is not bytes or len(key)<32 or type(worker_token) is not str or not re.fullmatch("[A-Za-z0-9_-]{43,128}",worker_token):
            raise Denied("fixture only")
        self.storage,self.key,self.worker_token,self.clock=storage,key,worker_token,clock

    def _receipt(self,purpose,value):
        return hmac.new(self.key,purpose.encode()+b":"+canonical(value),hashlib.sha256).hexdigest()

    async def _policy(self,conn,write=True):
        # Rehearsal guard is intentionally non-configurable and not an auth solution.
        if not conn.is_in_transaction() or not re.fullmatch(r"procurement_invoice_test_[a-f0-9]{32}",await conn.fetchval("SELECT current_schema()") or ""):
            raise Denied("isolated rehearsal schema required")
        p=await conn.fetchrow("SELECT * FROM procurement_invoice_policy WHERE singleton"+(" FOR UPDATE" if write else " FOR SHARE"))
        if not p or not p["enabled"] or not p["retention_approved_at"]:
            raise Denied("policy OFF")
        return p

    async def _scope(self,conn,actor,restaurant):
        if type(actor) is not int or actor<=0 or type(restaurant) is not str or not 1<=len(restaurant)<=200:
            raise Denied("denied")
        from routes import procurement
        try:
            configure,_,own=await procurement.access(conn,actor,lock=True,from_portal=True)
        except procurement.OrderError:
            raise Denied("denied") from None
        if configure or not any(r["key"]==restaurant for r in own):
            raise Denied("denied")
        # A separate, explicit grant; possession of Orders or superadmin isn't this grant.
        allowed=await conn.fetchval("""SELECT enabled FROM procurement_invoice_grants
            WHERE user_id=$1 AND restaurant_key=$2 FOR SHARE""",actor,restaurant)
        if allowed is not True: raise Denied("denied")

    async def _witness(self,conn,actor,batch,restaurant,expected_revision=None):
        await self._scope(conn,actor,restaurant)
        row=await conn.fetchrow("""SELECT b.id AS batch_id,b.supplier_id,b.delivery_date,b.revision,
            b.final_snapshot::text AS final_snapshot,b.finalized_at,b.shared_at,b.sent_at,
            o.restaurant_key,o.cancelled_at
            FROM procurement_orders o JOIN procurement_batches b ON b.id=o.batch_id
            WHERE o.batch_id=$1 AND o.restaurant_key=$2 FOR SHARE OF b,o""",batch_int(batch),restaurant)
        if not row:raise Denied("denied")
        return compose_witness(row,expected_revision)

    async def capture(self,conn,actor,batch,restaurant,expected_revision=None):
        """Read-only scoped authoritative witness; no live routes call it."""
        await self._policy(conn,write=False)
        return await self._witness(conn,actor,batch,restaurant,expected_revision)

    async def attach(self,conn,actor,restaurant,supplier,request_id,object_ref,*,batch=None,expected_revision=None,
                     delivery=None,correction_of=None,partial=False):
        pol=await self._policy(conn)
        await self._scope(conn,actor,restaurant)
        if type(supplier) is not int or supplier<=0 or any(not isinstance(v,UUID) for v in (request_id,object_ref)) or type(partial) is not bool:
            raise Denied("invalid request")
        if any(v is not None and not isinstance(v,UUID) for v in (delivery,correction_of)):
            raise Denied("invalid request")
        witness=witness_sha=None
        if batch is not None:
            if type(expected_revision) is not int: raise Conflict("revision required")
            witness,witness_sha=await self._witness(conn,actor,batch,restaurant,expected_revision)
            if supplier!=witness["supplier"]:raise Denied("denied")
        else:
            if expected_revision is not None or delivery is not None or correction_of is not None or partial:
                raise Denied("unlinked cannot claim linkage")
            # This is deliberately stricter than supplier_choices fallback: an
            # explicit active restaurant/supplier assignment is needed for unlinked.
            assigned=await conn.fetchval("""SELECT EXISTS(
                SELECT 1 FROM procurement_restaurant_suppliers a JOIN procurement_suppliers s ON s.id=a.supplier_id
                WHERE a.restaurant_key=$1 AND s.id=$2 AND a.template_id=s.template_id AND s.archived_at IS NULL)""",restaurant,supplier)
            if not assigned:raise Denied("unverified supplier")
        context=[actor,restaurant,supplier,batch,expected_revision,str(delivery) if delivery else None,
                 str(correction_of) if correction_of else None,partial]
        req_receipt=self._receipt("request",context+[str(object_ref)])
        now=self.clock()
        until=now+timedelta(days=pol["receipt_days"])
        # Replay request identity is checked before dereferencing already-deleted media.
        old=await conn.fetchrow("""SELECT document_id,request_receipt FROM procurement_invoice_requests
            WHERE restaurant_key=$1 AND request_id=$2""",restaurant,request_id)
        if old:
            if not hmac.compare_digest(str(old["request_receipt"]).strip(),req_receipt):raise Conflict("request conflict")
            return old["document_id"],False
        obj=self.storage.get(object_ref)
        photo_receipt=self._receipt("photo",[restaurant,obj.sha])
        binding_receipt=self._receipt("photo_binding",context+[obj.sha])
        dupe=await conn.fetchrow("""SELECT id,photo_binding_receipt FROM procurement_invoice_documents
            WHERE restaurant_key=$1 AND photo_receipt=$2""",restaurant,photo_receipt)
        if dupe:
            if not hmac.compare_digest(str(dupe["photo_binding_receipt"]).strip(),binding_receipt):raise Conflict("photo linked elsewhere")
            await conn.execute("INSERT INTO procurement_invoice_requests VALUES ($1,$2,$3,$4,$5)",restaurant,request_id,dupe["id"],req_receipt,until)
            return dupe["id"],False
        bid=batch_int(batch) if batch is not None else None
        snap_id=None;rev=None
        if witness:
            rev=witness["revision"]
            snap_id=await conn.fetchval("""SELECT id FROM procurement_invoice_order_snapshots
                    WHERE batch_id=$1 AND restaurant_key=$2 AND revision=$3 AND witness_sha=$4""",bid,restaurant,rev,witness_sha)
            if snap_id is None:
                snap_id=uuid4()
                await conn.execute("""INSERT INTO procurement_invoice_order_snapshots
                    (id,batch_id,restaurant_key,supplier_id,revision,witness_sha,item_witness,created_at)
                    VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8)""",snap_id,bid,restaurant,supplier,rev,witness_sha,canonical(witness).decode(),now)
            if delivery is None:
                if correction_of is not None:raise Conflict("correction needs existing delivery")
                delivery=uuid4()
                await conn.execute("""INSERT INTO procurement_invoice_deliveries VALUES ($1,$2,$3,$4,$5,$6)""",
                    delivery,bid,restaurant,supplier,partial,now)
            else:
                d=await conn.fetchrow("""SELECT * FROM procurement_invoice_deliveries
                    WHERE id=$1 AND batch_id=$2 AND restaurant_key=$3 AND supplier_id=$4""",delivery,bid,restaurant,supplier)
                if not d:raise Denied("denied")
                if d["declared_partial"]!=partial:raise Conflict("delivery changed")
            if correction_of is not None:
                prev=await conn.fetchrow("""SELECT id FROM procurement_invoice_documents
                    WHERE id=$1 AND restaurant_key=$2 AND batch_id=$3 AND delivery_id=$4""",correction_of,restaurant,bid,delivery)
                if not prev:raise Denied("denied")
                if await conn.fetchval("SELECT EXISTS(SELECT 1 FROM procurement_invoice_documents WHERE correction_of=$1)",correction_of):
                    raise Conflict("correction already exists")
        did=uuid4()
        await conn.execute("""INSERT INTO procurement_invoice_documents
            (id,restaurant_key,supplier_id,actor_id,batch_id,order_revision,snapshot_id,delivery_id,correction_of,request_id,request_receipt,photo_receipt,photo_binding_receipt,created_at,receipt_until)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)""",
            did,restaurant,supplier,actor,bid,rev,snap_id,delivery,correction_of,request_id,req_receipt,photo_receipt,binding_receipt,now,until)
        await conn.execute("INSERT INTO procurement_invoice_requests VALUES ($1,$2,$3,$4,$5)",restaurant,request_id,did,req_receipt,until)
        await conn.execute("""INSERT INTO procurement_invoice_media(document_id,object_ref,photo_sha,mime,byte_count,expires_at)
                VALUES ($1,$2,$3,$4,$5,$6)""",did,obj.ref,obj.sha,obj.mime,obj.size,now+timedelta(seconds=pol["media_ttl_seconds"]))
        await conn.execute("INSERT INTO procurement_invoice_jobs(document_id,deadline) VALUES ($1,$2)",did,now+timedelta(seconds=pol["job_ttl_seconds"]))
        await self._event(conn,did,"received")
        return did,True

    async def list_documents(self,conn,actor,restaurant,*,before=None,limit=25):
        await self._policy(conn,write=False)
        await self._scope(conn,actor,restaurant)
        if type(limit) is not int or not 1<=limit<=25 or (before is not None and (type(before) is not tuple or len(before)!=2 or not isinstance(before[0],datetime) or not isinstance(before[1],UUID))):
            raise Denied("invalid page")
        rows=await conn.fetch("""SELECT d.id,d.batch_id::text,d.restaurant_key,d.supplier_id,d.order_revision,
            d.delivery_id,d.correction_of,d.created_at,j.state,m.state AS media_state,
            delivery.declared_partial AS declared_partial
            FROM procurement_invoice_documents d JOIN procurement_invoice_jobs j ON j.document_id=d.id
            JOIN procurement_invoice_media m ON m.document_id=d.id
            LEFT JOIN procurement_invoice_deliveries delivery ON delivery.id=d.delivery_id
              AND delivery.batch_id=d.batch_id AND delivery.restaurant_key=d.restaurant_key
              AND delivery.supplier_id=d.supplier_id
            WHERE d.restaurant_key=$1 AND ($2::timestamptz IS NULL OR (d.created_at,d.id)<($2,$3::uuid))
            ORDER BY d.created_at DESC,d.id DESC LIMIT $4""",restaurant,*(before or (None,None)),limit+1)
        return [dict(r) for r in rows[:limit]], (rows[limit-1]["created_at"],rows[limit-1]["id"]) if len(rows)>limit else None

    def _worker(self,token):
        if type(token) is not str or not token.isascii() or not hmac.compare_digest(token,self.worker_token):raise Denied("denied")

    async def _event(self,conn,did,code):
        await conn.execute("INSERT INTO procurement_invoice_events(document_id,code,at) VALUES ($1,$2,$3)",did,code,self.clock())

    async def _terminal(self,conn,did,state,*,lease=None,receipt=None):
        await conn.execute("""UPDATE procurement_invoice_jobs SET state=$2,lease=NULL,lease_until=NULL,ack_lease=$3,ack_receipt=$4
            WHERE document_id=$1""",did,state,lease,receipt)
        await self._event(conn,did,state)
        if state in ("read_for_review","manual_review","failed"):
            await conn.execute("UPDATE procurement_invoice_media SET state='held_for_review' WHERE document_id=$1 AND state IN ('staged','processing')",did)
        else:
            await self._delete_due(conn,did)

    async def _delete_due(self,conn,did):
        n=await conn.execute("UPDATE procurement_invoice_media SET state='delete_due' WHERE document_id=$1 AND state IN ('staged','processing','held_for_review')",did)
        if n=="UPDATE 1":await self._event(conn,did,"delete_due")

    async def finish_review(self,conn,actor,restaurant,did):
        """Close media review only; never marks order received or posted."""
        await self._policy(conn)
        await self._scope(conn,actor,restaurant)
        row=await conn.fetchrow("""SELECT m.document_id,j.state,m.state AS media_state
            FROM procurement_invoice_documents d JOIN procurement_invoice_jobs j ON j.document_id=d.id
            JOIN procurement_invoice_media m ON m.document_id=d.id
            WHERE d.id=$1 AND d.restaurant_key=$2""",did,restaurant)
        if not row:raise Denied("denied")
        if row["state"] not in ("read_for_review","manual_review","failed"):raise Conflict("review incomplete")
        if row["media_state"] in ("delete_due","deleted"): return False
        await self._delete_due(conn,did)
        return True

    async def _current(self,conn,did):
        d=await conn.fetchrow("SELECT * FROM procurement_invoice_documents WHERE id=$1",did)
        try:
            await self._scope(conn,d["actor_id"],d["restaurant_key"])
        except Denied:return "scope_changed",d
        if d["batch_id"] is not None:
            try:
                w,h=await self._witness(conn,d["actor_id"],str(d["batch_id"]),d["restaurant_key"],d["order_revision"])
                original=await conn.fetchval("SELECT witness_sha FROM procurement_invoice_order_snapshots WHERE id=$1",d["snapshot_id"])
                if h!=str(original).strip() or w["supplier"]!=d["supplier_id"]:raise Conflict("witness changed")
            except (Conflict,Denied):return "order_changed",d
        else:
            assigned=await conn.fetchval("""SELECT EXISTS(
                SELECT 1 FROM procurement_restaurant_suppliers a JOIN procurement_suppliers s ON s.id=a.supplier_id
                WHERE a.restaurant_key=$1 AND s.id=$2 AND a.template_id=s.template_id AND s.archived_at IS NULL)""",d["restaurant_key"],d["supplier_id"])
            if not assigned:return "order_changed",d
        return None,d

    async def _sweep(self,conn):
        now=self.clock()
        for row in await conn.fetch("""SELECT j.document_id,j.state,j.attempts,j.deadline,j.lease_until,m.expires_at
              FROM procurement_invoice_jobs j JOIN procurement_invoice_media m ON m.document_id=j.document_id
              WHERE j.state IN ('queued','leased') AND (j.deadline<=$1 OR m.expires_at<=$1 OR j.lease_until<=$1)
              ORDER BY j.deadline LIMIT 100 FOR UPDATE OF j""",now):
            if row["deadline"]<=now or row["expires_at"]<=now or row["attempts"]>=2:
                await self._terminal(conn,row["document_id"],"expired")
            else:
                await conn.execute("UPDATE procurement_invoice_jobs SET state='queued',lease=NULL,lease_until=NULL WHERE document_id=$1",row["document_id"])
                await self._event(conn,row["document_id"],"rescan")
        for media in await conn.fetch("""SELECT document_id FROM procurement_invoice_media
            WHERE state='held_for_review' AND expires_at<=$1 LIMIT 100 FOR UPDATE""",now):
            await self._delete_due(conn,media["document_id"])

    async def sweep(self,conn,token):
        self._worker(token)
        await self._policy(conn)
        await self._sweep(conn)

    async def poll(self,conn,token):
        self._worker(token)
        pol=await self._policy(conn)
        await self._sweep(conn)
        if await conn.fetchval("SELECT EXISTS(SELECT 1 FROM procurement_invoice_jobs WHERE state='leased')"):
            return None
        for row in await conn.fetch("""SELECT j.*,m.object_ref,m.photo_sha,m.mime,m.byte_count,m.expires_at FROM procurement_invoice_jobs j
            JOIN procurement_invoice_media m ON m.document_id=j.document_id
            WHERE j.state='queued' ORDER BY j.deadline,j.document_id LIMIT 10 FOR UPDATE OF j"""):
            did=row["document_id"]
            reason,d=await self._current(conn,did)
            if reason:
                await self._terminal(conn,did,reason);continue
            now=self.clock()
            ttl=min(pol["lease_seconds"],int((min(row["deadline"],row["expires_at"])-now).total_seconds()))
            if ttl<=0 or row["attempts"]>=2:
                await self._terminal(conn,did,"expired");continue
            lease=uuid4()
            await conn.execute("""UPDATE procurement_invoice_jobs SET state='leased',lease=$2,
                    lease_until=$3,attempts=attempts+1 WHERE document_id=$1""",did,lease,now+timedelta(seconds=ttl))
            await conn.execute("UPDATE procurement_invoice_media SET state='processing' WHERE document_id=$1",did)
            await self._event(conn,did,"leased")
            return {"job_id":did,"lease":lease,"expires_in":ttl,"fixture_object":row["object_ref"],
                    "sha256":str(row["photo_sha"]).strip(),"mime":row["mime"],"byte_count":row["byte_count"],
                    "link_status":"linked" if d["batch_id"] is not None else "manual_required",
                    "order_witness":json.loads(await conn.fetchval("SELECT item_witness::text FROM procurement_invoice_order_snapshots WHERE id=$1",d["snapshot_id"])) if d["snapshot_id"] else None}
        return None

    async def ack(self,conn,token,did,lease,result):
        self._worker(token)
        await self._policy(conn)
        if not isinstance(did,UUID) or not isinstance(lease,UUID) or result not in ("fields_read","needs_review","failed"):
            raise Denied("invalid ack")
        await self._sweep(conn)
        row=await conn.fetchrow("SELECT * FROM procurement_invoice_jobs WHERE document_id=$1 FOR UPDATE",did)
        digest=self._receipt("ack",[str(did),str(lease),result])
        if not row:return False
        if row["ack_lease"]==lease:
            return hmac.compare_digest(str(row["ack_receipt"]).strip(),digest)
        if row["state"]!="leased" or row["lease"]!=lease or row["lease_until"]<=self.clock():return False
        reason,d=await self._current(conn,did)
        if reason:
            await self._terminal(conn,did,reason);return False
        state="failed" if result=="failed" else "manual_review" if result!="fields_read" or d["batch_id"] is None or d["correction_of"] is not None else "read_for_review"
        await self._terminal(conn,did,state,lease=lease,receipt=digest)
        return True

    async def deletion_pending(self,conn,token,limit=25):
        self._worker(token)
        await self._policy(conn)
        if type(limit) is not int or not 1<=limit<=25:raise Denied("invalid page")
        await self._sweep(conn)
        rows=await conn.fetch("SELECT document_id,object_ref FROM procurement_invoice_media WHERE state='delete_due' ORDER BY expires_at LIMIT $1",limit)
        return [dict(r) for r in rows]

    async def confirm_deleted(self,conn,token,did,object_ref):
        self._worker(token)
        await self._policy(conn)
        if not isinstance(did,UUID) or not isinstance(object_ref,UUID) or not self.storage.verified_absent(object_ref):
            raise Conflict("deletion not independently verified")
        receipt=self._receipt("delete",[str(did),str(object_ref)])
        previous=await conn.fetchval("SELECT deletion_receipt FROM procurement_invoice_media WHERE document_id=$1 AND state='deleted'",did)
        if previous: return hmac.compare_digest(str(previous).strip(),receipt)
        n=await conn.execute("""UPDATE procurement_invoice_media SET state='deleted',deleted_at=$3,deletion_receipt=$4,
             object_ref=NULL,photo_sha=NULL,mime=NULL,byte_count=NULL
             WHERE document_id=$1 AND object_ref=$2 AND state='delete_due'""",did,object_ref,self.clock(),receipt)
        if n=="UPDATE 1":
            await self._event(conn,did,"deleted");return True
        return False

    def post(self,*args,**kwargs):
        raise Denied("no accounting mutations in rehearsal")
