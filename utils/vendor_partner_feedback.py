"""Strict input boundary for a future *authorized* Yandex partner callback.

The provider contract is POST /v1/feedback, not a GET or visible-browser
feed. This module has no route, provider credentials, network or worker.
A separately audited receiver must first verify the real OAuth callback
and subscription, then attest the minimal event using its pinned key.
A signature from that bridge is not a provider signature.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Protocol
import hashlib
import hmac
import html
import json
import re
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from utils.vendor_observation_outbox import clean_comment

PLATFORMS=frozenset(("YE","DC"))
DOMAIN=b"wokker-vendor-partner-feedback-v1\x00"
TTL=timedelta(seconds=120)
IDENT=re.compile(r"[A-Za-z0-9._:-]{1,200}")
HEX64=re.compile(r"[a-f0-9]{64}")


class Reject(ValueError):
    """Fixed code only. Never include event text, raw ID or a token."""


def canonical(obj):
    try:
        raw=json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
    except (TypeError,ValueError,RecursionError):raise Reject("invalid_shape") from None
    if len(raw)>60000:raise Reject("invalid_shape")
    return raw


def exact(value,*fields):
    if type(value) is not dict or set(value)!=set(fields):raise Reject("invalid_shape")


def stamp(value):
    if type(value) is not str or len(value)>40:raise Reject("invalid_time")
    try:
        # Never interpret a naive timestamp or a local calendar date as creation time.
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})",value):
            raise Reject("invalid_time")
        t=datetime.fromisoformat(value.replace("Z","+00:00"))
        if t.tzinfo is None:raise Reject("invalid_time")
        return t.astimezone(timezone.utc)
    except (ValueError,OverflowError):raise Reject("invalid_time") from None


def uuid_text(value):
    try:
        if type(value) is not str or str(UUID(value))!=value:raise Reject("invalid_grant")
    except (TypeError,ValueError):raise Reject("invalid_grant") from None
    return value


def text_id(value):
    if type(value) is not str or not IDENT.fullmatch(value):raise Reject("invalid_identity")
    return value


@dataclass(frozen=True)
class Grant:
    """Immutable server-side approval manifest, not caller-supplied consent.

    The grant is only made by an authorized operator after subscription,
    exact platform/point identities, stable provider feedback identity and
    text semantics are verified. No enable setting is read by this module.
    """
    grant_id: str
    account_id: str
    owner_id: int
    binding_revision: str
    mapping_revision: str
    cutoff: datetime
    until: datetime
    public_key: bytes = field(repr=False)
    mapping: tuple = field(repr=False) # sorted (platform, partner restaurant id, WOKKER key)
    active_points: tuple

    @classmethod
    def from_approved_manifest(cls,manifest,now):
        exact(manifest,"approved","grant_id","account_id","owner_id","binding_revision","mapping_revision",
              "cutoff","until","bridge_public_key","active_points","platform_restaurants")
        if manifest["approved"] is not True:raise Reject("permission_unverified")
        if now.tzinfo is None:raise Reject("invalid_time")
        now=now.astimezone(timezone.utc)
        cutoff=stamp(manifest["cutoff"]);until=stamp(manifest["until"])
        if not cutoff<=now<until<=now+timedelta(days=31):raise Reject("invalid_grant")
        uid=manifest["owner_id"]
        if type(uid) is not int or uid<1:raise Reject("invalid_grant")
        key=manifest["bridge_public_key"]
        if type(key) is not str or not HEX64.fullmatch(key):raise Reject("invalid_grant")
        points=manifest["active_points"];mapping=manifest["platform_restaurants"]
        if (type(points) is not list or not 1<=len(points)<=200
            or any(type(p) is not str or not p or len(p)>100 or not p.isprintable() for p in points)
            or len(set(points))!=len(points) or type(mapping) is not dict or set(mapping)!=PLATFORMS):
            raise Reject("scope_unverified")
        pairs=[]
        for platform,by_id in mapping.items():
            if (type(by_id) is not dict or len(by_id)!=len(points)
                or any(type(v) is not str for v in by_id.values()) or set(by_id.values())!=set(points)):
                raise Reject("scope_unverified")
            pairs.extend((platform,text_id(raw),point) for raw,point in by_id.items())
        return cls(uuid_text(manifest["grant_id"]),uuid_text(manifest["account_id"]),uid,
                   uuid_text(manifest["binding_revision"]),uuid_text(manifest["mapping_revision"]),cutoff,until,
                   bytes.fromhex(key),tuple(sorted(pairs)),tuple(sorted(points)))

    @property
    def digest(self):
        # No secrets here; binding pins and public key are part of approval.
        return hashlib.sha256(canonical({
            "grant_id":self.grant_id,"account_id":self.account_id,"owner_id":self.owner_id,
            "binding_revision":self.binding_revision,"mapping_revision":self.mapping_revision,
            "cutoff":self.cutoff.isoformat(),"until":self.until.isoformat(),
            "public_key":self.public_key.hex(),"mapping":self.mapping,"active":self.active_points,
        })).hexdigest()


def project_callback(body):
    """After real provider authentication, keep only the documented fields.

    Missing id (including uuid alone), platform or either text field is not
    normalized into a guessed alias or empty comment. Unknown fields in the
    official callback are discarded; order items, contacts, payments and
    orderInfo.comment must never become guest feedback.
    """
    if type(body) is not dict or type(body.get("feedback")) is not dict or type(body.get("orderInfo")) is not dict:
        raise Reject("invalid_shape")
    f=body["feedback"];info=body["orderInfo"]
    required=("id","createdAt","restaurantId","rating","comment","predefinedComment")
    if any(k not in f for k in required) or "platform" not in info:raise Reject("evidence_missing")
    # Explicit, complete strings only. The authorized bridge must separately
    # establish the semantics of empty fields, not use omission/null.
    if any(type(f[k]) is not str or len(f[k])>8000 for k in ("comment","predefinedComment")):
        raise Reject("comment_unknown")
    return {k:f[k] for k in required}|{"platform":info["platform"]}


@dataclass(frozen=True)
class Event:
    source_hash: str
    fingerprint: str
    point: str
    platform: str
    created_at: datetime
    rating: int
    comment: str|None = field(repr=False)
    predefined: str|None = field(repr=False)
    disposition: str


@dataclass(frozen=True)
class LiveContext:
    """Trusted application context, resolved afresh before any claim or send.

    Store must enforce these pins and predicates transactionally as well.
    The cutover is durable and set only after old order/review senders stop;
    this is not the time the caller happened to start the receiver.
    """
    grant: Grant
    active_points: tuple
    territory: tuple
    ratings: tuple
    delivery_binding: str
    durable_cutoff: datetime
    source_authorized: bool
    old_senders_stopped: bool
    old_pending_clear: bool
    old_uncertain_clear: bool
    new_sender_enabled: bool

    def valid(self,now):
        g=self.grant
        return (now.tzinfo is not None and g.cutoff<=now<g.until and
                self.durable_cutoff==g.cutoff and self.delivery_binding==g.binding_revision and
                self.active_points==g.active_points and bool(self.territory)
                and len(set(self.territory))==len(self.territory) and set(self.territory)<=set(self.active_points)
                and len(set(self.ratings))==len(self.ratings)
                and all(type(r) is int and 1<=r<=5 for r in self.ratings)
                and self.source_authorized is True and self.old_senders_stopped is True
                and self.old_pending_clear is True and self.old_uncertain_clear is True
                and self.new_sender_enabled is True)


def verify_signed_event(envelope,ctx,identity_key,now):
    """Verify one short-lived signed minimal projection from the approved bridge.

    The envelope must be signed only after real source authentication.
    Unlike the existing order observations, this identity comes from
    feedback.id, never from orderId/eatsId. Creation time is not publication.
    """
    if type(identity_key) is not bytes or len(identity_key)!=32 or not ctx.valid(now):
        raise Reject("permission_unverified")
    exact(envelope,"payload","signature")
    payload=envelope["payload"];sig=envelope["signature"]
    exact(payload,"version","grant_digest","received_at","comment_state","event")
    if type(sig) is not str or not re.fullmatch(r"[a-f0-9]{128}",sig):raise Reject("signature")
    try:Ed25519PublicKey.from_public_bytes(ctx.grant.public_key).verify(bytes.fromhex(sig),DOMAIN+canonical(payload))
    except (ValueError,InvalidSignature):raise Reject("signature") from None
    if payload["version"]!="partner-callback-v1" or payload["grant_digest"]!=ctx.grant.digest:
        raise Reject("permission_unverified")
    observed=stamp(payload["received_at"])
    if not now-TTL<=observed<=now or not ctx.grant.cutoff<=observed<ctx.grant.until:
        raise Reject("stale_evidence")
    f=payload["event"]
    exact(f,"id","createdAt","restaurantId","rating","comment","predefinedComment","platform")
    stable=text_id(f["id"]);partner=text_id(f["restaurantId"])
    platform=f["platform"];rating=f["rating"]
    if type(platform) is not str or platform not in PLATFORMS or type(rating) is not int or not 1<=rating<=5:
        raise Reject("invalid_event")
    mapped={(p,r):k for p,r,k in ctx.grant.mapping}
    point=mapped.get((platform,partner))
    if point not in ctx.active_points:raise Reject("scope_unverified")
    creation=stamp(f["createdAt"])
    if creation>observed+timedelta(seconds=30):raise Reject("invalid_time")
    # A bridge must explicitly attest both source fields' text/absence
    # semantics. No guessed absence from missing or null fields.
    raw=f["comment"];pre=f["predefinedComment"]
    if any(type(x) is not str for x in (raw,pre)):raise Reject("comment_unknown")
    try:comment=clean_comment(raw);predefined=clean_comment(pre)
    except ValueError:raise Reject("comment_unknown") from None
    if payload["comment_state"]=="absent":
        if raw.strip() or pre.strip() or comment is not None or predefined is not None:raise Reject("comment_unknown")
    elif payload["comment_state"]!="visible" or not (comment or predefined):
        raise Reject("comment_unknown")
    # One feedback.id per partner account; differing platform or point does
    # not create a second claim. If the provider's id scope is narrower,
    # conflict blocks until confirmed, rather than inventing a new identity.
    scope=ctx.grant.account_id
    source_hash=hmac.new(identity_key,b"partner-feedback-id-v1\x00"+canonical([scope,stable]),hashlib.sha256).hexdigest()
    semantic={"platform":platform,"point":point,"created_at":creation.isoformat(),"rating":rating,
              "comment":raw,"predefined":pre,"comment_state":payload["comment_state"]}
    fingerprint=hmac.new(identity_key,b"partner-feedback-content-v1\x00"+canonical(semantic),hashlib.sha256).hexdigest()
    disposition=("history" if creation<ctx.durable_cutoff else
                 "outside_scope" if point not in ctx.territory or rating not in ctx.ratings else "eligible")
    return Event(source_hash,fingerprint,point,platform,creation,rating,comment,predefined,disposition)


class DurableStore(Protocol):
    """Production implementation must use same DB/ACL locks, no local retry queue.

    claim checks live authorization and immutable stored cutoff, compares
    source_hash/fingerprint across all historical claims, then commits the
    single state attempted (or terminal history/outside_scope) before return.
    Return 'attempted' only for a newly committed *eligible* claim. Duplicate
    or conflicting content, prior attempted/unconfirmed or ambiguity may not
    return 'attempted'. Any other unresolved attempted/unconfirmed claim
    blocks new eligible claims. Never persist text. finish_if_current rechecks all
    pins and the exact durable claim under locks, calls deliver at most once
    and records receipt/terminal state; a lost receipt never becomes retryable.
    """
    def claim(self, event: Event, context: LiveContext) -> str: ...
    def finish_if_current(self, event: Event, context: LiveContext) -> str: ...


def process(envelope, *, resolve_context, store: DurableStore, identity_key, clock):
    """Integration entry point, no provider or Telegram logic of its own.

    resolve_context is trusted server code; store enforces the same checks
    transactionally, including permission revocation and no legacy overlap.
    Without the separately implemented durable PostgreSQL store and audited
    bridge this function must remain unwired. A refusal after a committed
    attempted claim remains terminal, never automatically retried.
    """
    ctx=resolve_context()
    event=verify_signed_event(envelope,ctx,identity_key,clock())
    result=store.claim(event,ctx)
    if result in ("duplicate","history","outside_scope","blocked"):return result
    if result!="attempted" or event.disposition!="eligible":raise Reject("claim_unverified")
    latest=resolve_context()
    verified=verify_signed_event(envelope,latest,identity_key,clock())
    if latest!=ctx or verified!=event:raise Reject("context_changed")
    result=store.finish_if_current(event,latest)
    if result not in ("sent","unconfirmed","blocked"):raise Reject("send_unconfirmed")
    return result

def render_feedback(event,restaurant_name):
    """Render only an eligible authenticated event and trusted current name.

    The provider's eatsId/orderId are not the confirmed visible order number,
    so no order number is invented or shown by this contract.
    """
    if event.disposition!="eligible" or type(restaurant_name) is not str or not restaurant_name.strip() or len(restaurant_name)>100:
        raise Reject("scope_unverified")
    rating=event.rating
    heading="🔴 Жалоба" if rating<=3 else ("🟡 Отзыв" if rating==4 else "🟢 Хороший отзыв")
    message=(f"<b>{heading}</b> · оценка по заказу\n<b>{html.escape(restaurant_name)}</b>\n"
             +"⭐"*rating+f" {rating}/5\nИсточник: Яндекс Vendor ("+("Еда" if event.platform=="YE" else "Delivery")+")")
    if event.predefined:
        message+="\n\n<b>Причина:</b>\n"+html.escape(event.predefined)
    if event.comment:
        message+="\n\n<b>Комментарий гостя:</b>\n"+html.escape(event.comment)
    return message

@dataclass(frozen=True)
class Health:
    state: str
    reason: str


def health_status(ctx, *, worker_state, last_verified_access, now):
    """Classify a trusted access heartbeat, never the latest review time.

    A future independent monitor must persist last_verified_access only after
    a successful authorized provider access check (not merely process ping).
    Webhook silence is inconclusive; no documented heartbeat is assumed.
    Fixed states align with existing source-health error vocabulary; the
    old legacy credential/epoch contract must not be impersonated.
    """
    if now.tzinfo is None:raise Reject("invalid_time")
    if worker_state=="blocked":return Health("source_activity_blocked","provider_blocked")
    if worker_state=="re_auth_required" or ctx.source_authorized is not True:
        return Health("re_auth_required","authorization_unverified")
    if worker_state=="stopped":return Health("source_unverified","worker_stopped")
    if worker_state=="incomplete":return Health("incomplete","source_incomplete")
    if worker_state=="timeout":return Health("source_timeout","source_timeout")
    if not ctx.valid(now):return Health("source_unverified","grant_or_context_invalid")
    if worker_state!="running":return Health("source_unverified","worker_state_unknown")
    if last_verified_access is None:return Health("source_unverified","heartbeat_missing")
    if (not isinstance(last_verified_access,datetime) or last_verified_access.tzinfo is None
        or not ctx.grant.cutoff<=last_verified_access<=now):
        return Health("source_unverified","heartbeat_invalid")
    if last_verified_access<now-timedelta(minutes=10):
        return Health("source_timeout","heartbeat_stale")
    return Health("ready","access_verified")
