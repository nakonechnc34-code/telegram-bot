"""Read-only synthetic contract for a future owner exception queue.

Not a route, not a worker, not a database adapter, and never a sender. No
application runtime imports this lab. A real authenticated owner proof and
atomic unique claim from the real V2 storage are prerequisites, not provided.
"""
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
import hashlib
import hmac
import json
import re


class Denied(Exception):
    pass


HASH=re.compile(r"[0-9a-f]{64}")
MOSCOW=timezone(timedelta(hours=3))


@dataclass(frozen=True)
class Context:
    owner:int
    generation:str
    scope_sha:str
    # Tuple of exact route key, immutable revision, display label.
    routes:tuple


@dataclass(frozen=True)
class Row:
    ident:str
    restaurant:str
    sample_order:str
    rating:int
    route:str
    revision:str
    state:str
    claims:int
    provider_receipt:object
    legacy_conflict:bool
    visible:bool
    proof_state:str
    proof_sha:str
    snapshot_sha:str
    observed:datetime
    checked:datetime
    lease_until:datetime
    display_day:object


def owner_route(actor,ctx,row):
    if type(actor) is not int or actor!=ctx.owner:raise Denied
    matches=[r for r in ctx.routes if r[0]==row.route and r[1]==row.revision]
    if len(matches)!=1:raise Denied
    return matches[0]


def classify(row):
    # Contradictory status/claim evidence must not become eligible.
    if row.state=="pending" and row.claims==0 and row.provider_receipt is None and not row.legacy_conflict:
        return "never_attempted"
    if row.state in ("attempted","unconfirmed") and row.claims==1 and row.provider_receipt is None:
        return "unknown_result"
    if row.state=="sent" and row.claims==1 and row.provider_receipt is not None:
        return "confirmed"
    return "inconsistent"


def listing(actor,ctx,rows):
    if type(actor) is not int or actor!=ctx.owner:raise Denied
    out=[]
    for row in rows:
        try:r=owner_route(actor,ctx,row)
        except Denied:continue # presentation only: no outside-owner routes
        status=classify(row)
        if status=="confirmed":continue
        out.append({"restaurant":row.restaurant,"sample_order":row.sample_order,"rating":row.rating,
                    "route_label":r[2],"status":status,"manual_claim_possible":False,
                    "reason":"fresh_preview_required" if status=="never_attempted" else "never_retry_unknown"})
    return out


def _evidence(actor,ctx,row,checked,now):
    route=owner_route(actor,ctx,row)
    if (classify(row)!="never_attempted" or row.visible is not True
            or row.proof_state not in ("visible","absent") or type(row.rating) is not int or not 1<=row.rating<=5
            or not all(type(x) is str and HASH.fullmatch(x) for x in (ctx.scope_sha,row.ident,row.proof_sha,row.snapshot_sha))
            or checked>now or now-checked>timedelta(minutes=5)
            or not row.checked<=row.observed<=now or now-row.checked>timedelta(seconds=225)
            or row.lease_until<=now+timedelta(seconds=75)
            or row.display_day!=now.astimezone(MOSCOW).date()):
        raise Denied
    return [actor,ctx.generation,ctx.scope_sha,list(route),row.ident,row.rating,row.state,row.claims,
            row.proof_state,row.proof_sha,row.snapshot_sha,row.observed.isoformat(),row.checked.isoformat(),
            row.lease_until.isoformat(),row.display_day.isoformat(),checked.isoformat()]


def _digest(key,evidence):
    if type(key) is not bytes or len(key)<32:raise Denied
    raw=json.dumps(evidence,separators=(",",":"),ensure_ascii=True).encode()
    return hmac.new(key,b"vendor-exception-manual-preview-v1\x00"+raw,hashlib.sha256).hexdigest()


def preview(actor,ctx,row,now,key):
    evidence=_evidence(actor,ctx,row,now,now)
    return {"state":"manual_preview_only","restaurant":row.restaurant,"rating":row.rating,
            "route_label":owner_route(actor,ctx,row)[2],"decision_digest":_digest(key,evidence),
            "checked_at":now.isoformat(),"manual_claim_possible":False,
            "requires":"real_owner_session_and_atomic_unclaimed_storage_proof"}


def validate_confirmation_contract(actor,ctx,row,checked_at,expected,confirm,now,key):
    """No mutation/sending; verify exact approval shape only."""
    if confirm is not True or type(expected) is not str or not HASH.fullmatch(expected):raise Denied
    try:checked=datetime.fromisoformat(checked_at)
    except (TypeError,ValueError):raise Denied from None
    if checked.tzinfo is None:raise Denied
    evidence=_evidence(actor,ctx,row,checked,now)
    if not hmac.compare_digest(expected,_digest(key,evidence)):raise Denied
    return {"state":"contract_valid_requires_real_atomic_claim","sent":False,"claimed":False}
