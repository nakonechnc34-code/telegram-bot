"""Isolated design fixture for future selected-item Vendor manual approval.

Not imported by runtime, no DB/network/claim. A trusted future adapter must
establish each gate independently from exact current source and durable ledger.
An HMAC token is not itself a claim, owner session, or provider authorization.
"""
from datetime import datetime,timedelta
from hashlib import sha256
import hmac
import json
import re
from zoneinfo import ZoneInfo
from uuid import UUID

MOSCOW=ZoneInfo("Europe/Moscow")
HASH=re.compile(r"^[0-9a-f]{64}$")
KEYS={"owner","selector","generation","mapping_revision","route_revision","route_sha256",
      "receipt_sha256","proof_sha256","proof_epoch","first_seen","observed_at","checked_at",
      "display_day","source_until","receipt_until","grant_until","proof_state","state","visible",
      "ever_claimed","has_receipt","hold","quarantined","scope_exact","current_day_exact",
      "receipt_prepared","source_authorized","comment_exact","route_exact"}
class Reject(ValueError):pass


def stamp(value):
    if type(value) is not str or len(value)>40:raise Reject
    try:out=datetime.fromisoformat(value)
    except ValueError:raise Reject from None
    if out.tzinfo is None:raise Reject
    return out


def evaluate(e,now):
    if type(e) is not dict or set(e)!=KEYS or not isinstance(now,datetime) or now.tzinfo is None:raise Reject
    if type(e["owner"]) is not int or e["owner"]<=0:raise Reject
    for k in ("selector","route_sha256","receipt_sha256","proof_sha256"):
        if type(e[k]) is not str or not HASH.fullmatch(e[k]):raise Reject
    for k in ("generation","mapping_revision","route_revision","proof_epoch"):
        try:
            if type(e[k]) is not str or str(UUID(e[k]))!=e[k]:raise Reject
        except (ValueError,TypeError,AttributeError):raise Reject from None
    for k in ("visible","ever_claimed","has_receipt","hold","quarantined","scope_exact","current_day_exact",
              "receipt_prepared","source_authorized","comment_exact","route_exact"):
        if type(e[k]) is not bool:raise Reject
    if (e["state"]!="pending" or e["ever_claimed"] or e["has_receipt"] or e["hold"] or e["quarantined"]
            or not all(e[k] for k in ("visible","scope_exact","current_day_exact","receipt_prepared",
                                      "source_authorized","comment_exact","route_exact"))
            or e["proof_state"] not in ("visible","absent")):raise Reject
    day=now.astimezone(MOSCOW).date()
    first=stamp(e["first_seen"]);observed=stamp(e["observed_at"]);checked=stamp(e["checked_at"])
    if (e["display_day"]!=day.isoformat() or first.astimezone(MOSCOW).date()!=day
            or not first<=checked<=observed<=now or observed<now-timedelta(seconds=225)
            or checked<now-timedelta(seconds=225)):raise Reject
    end=min(stamp(e[k]) for k in ("source_until","receipt_until","grant_until"))
    if end<=now+timedelta(seconds=75):raise Reject
    # Short owner approval window never extends the existing source lease.
    return min(end-timedelta(seconds=75),now+timedelta(seconds=30))


def seal(e,key,now):
    if type(key) is not bytes or len(key)<32:raise Reject
    until=evaluate(e,now)
    payload=json.dumps({"evidence":e,"approved_until":until.isoformat()},sort_keys=True,
                       ensure_ascii=True,separators=(",",":")).encode()
    return {"decision_digest":hmac.new(key,b"vendor-selected-manual-approval-fixture-v1\x00"+payload,sha256).hexdigest(),
            "approved_until":until.isoformat()}


def validate_confirmation(e,preview,key,owner,confirm,now):
    """Pure fixture only: reauthorize exact immutable evidence, never send."""
    if type(confirm) is not bool or not confirm or type(owner) is not int or owner!=e.get("owner"):raise Reject
    if type(preview) is not dict or set(preview)!={"decision_digest","approved_until"}:raise Reject
    expiry=stamp(preview["approved_until"])
    if now>=expiry:raise Reject
    evaluate(e,now)
    if type(key) is not bytes or len(key)<32:raise Reject
    payload=json.dumps({"evidence":e,"approved_until":preview["approved_until"]},sort_keys=True,
                       ensure_ascii=True,separators=(",",":")).encode()
    actual=hmac.new(key,b"vendor-selected-manual-approval-fixture-v1\x00"+payload,sha256).hexdigest()
    if type(preview["decision_digest"]) is not str or not hmac.compare_digest(preview["decision_digest"],actual):raise Reject
    # This still requires a DB transaction with atomic immutable attempt
    # claim and owner grant consumption before any provider I/O.
    return "eligible_for_separate_atomic_claim_only"
