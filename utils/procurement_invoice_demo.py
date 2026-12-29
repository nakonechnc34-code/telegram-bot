"""Synthetic-only procurement invoice concept. Not registered in app.py.

No database, real upload, endpoint, user directory, network or iiko operation.
Identifiers are fixed demo fixtures; role claims cannot be supplied by a caller.
"""
from __future__ import annotations

from dataclasses import dataclass, replace, asdict
from hashlib import sha256
from threading import RLock
import hmac
import re
import secrets
import time
from typing import Literal

OrderStatus = Literal["submitted", "approved", "shared", "sent", "not_needed", "adjusted_empty", "cancelled"]
ScanOutcome = Literal["fields_read", "needs_review", "failed"]
JobState = Literal["queued", "leased", "read_for_review", "manual_review", "failed", "expired", "scope_changed", "order_changed"]
MAX_DOCUMENTS = 32
LEASE_SECONDS = 120
JOB_SECONDS = 300
SENT = frozenset({"shared", "sent"})
FIXTURE_PHOTOS = {name: sha256(("SYNTHETIC_PHOTO_"+name).encode()).hexdigest() for name in ("img-a","img-b","img-c","img-d","img-e")}
MANAGER = "управляющий сменой"


class DemoDenied(ValueError):
    """Fixed category: never reveal the existence of another restaurant/order."""


class DemoConflict(ValueError):
    pass


@dataclass(frozen=True)
class Restaurant:
    key: str
    territory: int
    active: bool
    supplier_ids: frozenset[int]


@dataclass(frozen=True)
class Account:
    role: str
    primary: str
    extras: tuple[str, ...] = ()
    allowed: bool = True
    active: bool = True


@dataclass(frozen=True)
class OrderRef:
    """Actual procurement_orders PK: (batch_id, restaurant_key)."""
    batch: str
    restaurant: str

    def __post_init__(self):
        if (type(self.batch) is not str or not re.fullmatch(r"[1-9][0-9]{0,18}", self.batch)
                or int(self.batch) > 2**63-1 or type(self.restaurant) is not str
                or not re.fullmatch(r"demo-[a-z]+", self.restaurant)):
            raise ValueError("invalid_reference")


@dataclass(frozen=True)
class Order:
    ref: OrderRef
    supplier: int
    date: str
    revision: int
    positions: int
    status: OrderStatus

    @property
    def eligible(self):
        # Shared/sent indicates WOKKER dispatch only, not a received delivery.
        return self.status in SENT and self.positions > 0


@dataclass(frozen=True)
class Delivery:
    id: str
    ref: OrderRef
    partial_declared: bool
    # Grouping intention, never a proof of physical receipt.


@dataclass(frozen=True)
class Attachment:
    """Fixture request only; never accepts bytes, URL, path, source name, or OCR data."""
    request_id: str
    restaurant: str
    supplier: int
    fixture: str
    order: OrderRef | None = None
    revision: int | None = None
    delivery: str | None = None
    correction_of: str | None = None
    partial_declared: bool = False


@dataclass(frozen=True)
class Document:
    id: str
    order: OrderRef | None
    revision: int | None
    restaurant: str
    supplier: int
    delivery: str | None
    correction_of: str | None
    hash: str
    fixture: str
    actor: str
    deadline: float
    state: JobState = "queued"
    lease: str | None = None
    lease_until: float = 0
    attempts: int = 0


class DemoQueue:
    """In-memory behavior model only, deliberately unusable as a live upload API."""

    def __init__(self, clock=time.monotonic):
        self._clock=clock
        self._lock=RLock()
        self._worker_token=secrets.token_urlsafe(32)
        # Entirely fixed fictitious directory: exercises active/same-territory scope.
        self._restaurants={
            "demo-a":Restaurant("demo-a",1,True,frozenset({81,82,83,84})),
            "demo-b":Restaurant("demo-b",2,True,frozenset({81})),
            "demo-c":Restaurant("demo-c",1,True,frozenset({81})),
            "demo-closed":Restaurant("demo-closed",1,False,frozenset({81})),
        }
        self._accounts={
            "manager-a":Account(MANAGER,"demo-a",("demo-c","demo-b","demo-closed")),
            "manager-b":Account(MANAGER,"demo-b"),
            "employee":Account("сотрудник","demo-a"),
            "supplier":Account("поставщик","demo-a"),
            "guest":Account("тайный гость","demo-a"),
            "owner":Account("суперадмин","demo-a"),
            "territory":Account("территориальный управляющий","demo-a"),
            "denied":Account(MANAGER,"demo-a",allowed=False),
            "fired":Account(MANAGER,"demo-a",active=False),
        }
        self._orders={}
        for batch,rest,supplier,day,revision,positions,status in [
            ("90000000000000101","demo-a",81,"2026-12-27",4,3,"sent"),
            ("90000000000000102","demo-a",82,"2026-12-28",2,2,"shared"),
            ("90000000000000103","demo-a",83,"2026-12-27",5,2,"sent"),
            ("90000000000000104","demo-a",81,"2026-12-26",1,0,"not_needed"),
            ("90000000000000105","demo-a",81,"2026-12-25",2,1,"cancelled"),
            ("90000000000000106","demo-a",81,"2026-12-29",1,2,"approved"),
            ("90000000000000107","demo-b",81,"2026-12-27",1,2,"sent"),
            ("90000000000000108","demo-c",81,"2026-12-27",1,2,"sent"),
            ("90000000000000109","demo-closed",81,"2026-12-27",1,2,"sent"),
            # Same supplier/date/restaurant as cancelled 105: new batch, not same identity.
            ("90000000000000110","demo-a",81,"2026-12-25",1,2,"sent"),
        ]:
            ref=OrderRef(batch,rest)
            self._orders[ref]=Order(ref,supplier,day,revision,positions,status)
        self._deliveries={}
        self._docs={}
        self._requests={}
        self._hashes={}
        self._acks={}

    @property
    def fixture_worker_token(self):
        """For offline tests only; never export an installation credential."""
        return self._worker_token

    def _scope(self, actor, restaurant):
        if type(actor) is not str or type(restaurant) is not str: raise DemoDenied("denied")
        a=self._accounts.get(actor)
        if not a or not a.active or not a.allowed or a.role!=MANAGER:
            raise DemoDenied("denied")
        primary=self._restaurants.get(a.primary)
        target=self._restaurants.get(restaurant)
        if (not primary or not primary.active or not target or not target.active
                or target.territory!=primary.territory
                or restaurant not in (a.primary,*a.extras)):
            raise DemoDenied("denied")
        return target

    def _order(self, actor, ref):
        if not isinstance(ref,OrderRef): raise DemoDenied("denied")
        self._scope(actor,ref.restaurant)
        order=self._orders.get(ref)
        if not order: raise DemoDenied("denied")
        return order

    def _public(self, doc):
        delivery=self._deliveries.get(doc.delivery)
        return {
            "id":doc.id,"order":asdict(doc.order) if doc.order else None,
            "delivery":doc.delivery,"supplier":doc.supplier,
            "state":doc.state,"link_status":"linked" if doc.order else "manual_required",
            "partial_declared":bool(delivery and delivery.partial_declared),
            "correction_of":doc.correction_of,
            "physical_receipt_confirmed":False,"posted":False,
        }

    def list_view(self, actor, restaurant):
        with self._lock:
            self._scope(actor,restaurant)
            self._clean()
            uploaded=[self._public(d) for d in self._docs.values() if d.restaurant==restaurant]
            attached={d.order for d in self._docs.values() if d.restaurant==restaurant}
            waiting=[{"ref":asdict(o.ref),"supplier":o.supplier,"date":o.date,"revision":o.revision,
                      "positions":o.positions,"order_status":o.status,
                      "invoice_status":"awaiting_photo","physical_receipt_confirmed":False}
                     for o in self._orders.values() if o.ref.restaurant==restaurant and o.eligible and o.ref not in attached]
            return {"waiting":waiting,"uploaded":uploaded,"demo_only":True}

    def attach(self, actor, request):
        if type(request) is not Attachment: raise ValueError("fixture request required")
        with self._lock:
            target=self._scope(actor,request.restaurant)
            if (type(request.request_id) is not str or not re.fullmatch("[a-f0-9]{32}",request.request_id)
                   or type(request.fixture) is not str or request.fixture not in FIXTURE_PHOTOS
                   or type(request.supplier) is not int or type(request.partial_declared) is not bool
                   or any(v is not None and (type(v) is not str or not re.fullmatch("[a-f0-9]{32}",v))
                          for v in (request.delivery,request.correction_of))):
                raise ValueError("invalid fixture")
            order=None
            if request.order is not None:
                if not isinstance(request.order,OrderRef) or request.order.restaurant!=target.key:
                    raise DemoDenied("denied")
                order=self._order(actor,request.order)
                if request.supplier!=order.supplier: raise DemoDenied("denied")
                if type(request.revision) is not int or request.revision!=order.revision or not order.eligible:
                    raise DemoConflict("order_changed")
            elif (request.supplier not in target.supplier_ids or request.revision is not None
                  or request.delivery is not None or request.correction_of is not None or request.partial_declared):
                raise DemoDenied("denied")
            request_key=(actor,request.restaurant,request.request_id)
            if request_key in self._requests:
                old,docid=self._requests[request_key]
                if old!=request: raise DemoConflict("idempotency_conflict")
                return self._public(self._docs[docid])
            if len(self._requests)>=MAX_DOCUMENTS*4: raise DemoConflict("demo_full")
            old_id=self._hashes.get((request.restaurant,FIXTURE_PHOTOS[request.fixture]))
            if old_id:
                prev=self._docs[old_id]
                if (prev.order!=request.order or prev.supplier!=request.supplier or prev.correction_of!=request.correction_of
                        or request.delivery not in (None,prev.delivery)
                        or request.partial_declared!=bool(self._deliveries.get(prev.delivery) and self._deliveries[prev.delivery].partial_declared)):
                    raise DemoConflict("image_already_linked")
                self._requests[request_key]=(request,prev.id)
                return self._public(prev)
            if len(self._docs)>=MAX_DOCUMENTS:
                raise DemoConflict("demo_full")
            group=None
            if request.delivery is not None:
                group=self._deliveries.get(request.delivery)
                if not group or group.ref!=request.order: raise DemoDenied("denied")
                if group.partial_declared!=request.partial_declared: raise DemoConflict("delivery_changed")
            if request.correction_of is not None:
                prev=self._docs.get(request.correction_of)
                if not prev or prev.restaurant!=target.key or prev.order!=request.order or prev.delivery!=request.delivery or group is None:
                    raise DemoDenied("denied")
                if any(d.correction_of==prev.id for d in self._docs.values()):
                    raise DemoConflict("correction_review")
            if order is not None and group is None:
                group=Delivery(secrets.token_hex(16),order.ref,request.partial_declared)
                self._deliveries[group.id]=group
            doc=Document(secrets.token_hex(16),request.order,request.revision,target.key,request.supplier,
                         group.id if group else None,request.correction_of,FIXTURE_PHOTOS[request.fixture],
                         request.fixture,actor,self._clock()+JOB_SECONDS)
            self._docs[doc.id]=doc
            self._hashes[(target.key,doc.hash)]=doc.id
            self._requests[request_key]=(request,doc.id)
            return self._public(doc)

    def _clean(self):
        now=self._clock()
        for did,d in tuple(self._docs.items()):
            if d.state not in ("queued","leased"): continue
            try:
                self._scope(d.actor,d.restaurant)
            except DemoDenied:
                self._docs[did]=replace(d,state="scope_changed",lease=None)
                continue
            if d.order:
                current=self._orders.get(d.order)
                if not current or current.revision!=d.revision or not current.eligible or current.supplier!=d.supplier:
                    self._docs[did]=replace(d,state="order_changed",lease=None)
                    continue
            if d.deadline<=now or (d.state=="leased" and d.lease_until<=now and d.attempts>=2):
                self._docs[did]=replace(d,state="expired",lease=None)
            elif d.state=="leased" and d.lease_until<=now:
                self._docs[did]=replace(d,state="queued",lease=None)

    def _check_worker(self, token):
        if type(token) is not str or not token.isascii() or not hmac.compare_digest(token,self._worker_token):
            raise DemoDenied("denied")

    def poll(self, token):
        self._check_worker(token)
        with self._lock:
            self._clean()
            if any(d.state=="leased" for d in self._docs.values()):return None
            for did,d in self._docs.items():
                ttl=min(LEASE_SECONDS,int(d.deadline-self._clock()))
                if d.state=="queued" and ttl>0 and d.attempts<2:
                    lease=secrets.token_hex(16)
                    self._docs[did]=replace(d,state="leased",lease=lease,lease_until=self._clock()+ttl,attempts=d.attempts+1)
                    # No login, user id, restaurant contacts, external URL, image bytes, or real OCR.
                    return {"job_id":did,"lease":lease,"expires_in":ttl,"fixture":d.fixture,"sha256":d.hash,
                            "link_status":"linked" if d.order else "manual_required"}
            return None

    def ack(self, token, job_id, lease, result: ScanOutcome):
        self._check_worker(token)
        with self._lock:
            self._clean()
            if type(job_id) is not str or type(lease) is not str or result not in ("fields_read","needs_review","failed"):
                raise ValueError("invalid result")
            prior=self._acks.get((job_id,lease))
            if prior is not None:
                return prior==result
            d=self._docs.get(job_id)
            if not d or d.state!="leased" or d.lease!=lease:return False
            # Reading fields can NEVER prove a linked delivery, acceptance or posting.
            state="failed" if result=="failed" else "manual_review" if result=="needs_review" or d.order is None or d.correction_of is not None else "read_for_review"
            self._docs[job_id]=replace(d,state=state,lease=None)
            self._acks[(job_id,lease)]=result
            return True

    def post(self,*args,**kwargs):
        raise DemoDenied("demo_no_external_effects")

