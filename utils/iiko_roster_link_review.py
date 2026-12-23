"""Unwired, opt-in storage for verified same-point additive reconciliations.

Call only with a server-issued, authenticated evidence object. The verification
endpoint, HMAC verification of the session-bound token, and runtime map loading
are deliberately separate. Never construct Evidence from browser JSON.
"""
from dataclasses import dataclass, field
from datetime import datetime, date, timedelta, timezone
from hashlib import sha256
import hmac
import json
import os
from uuid import UUID
from zoneinfo import ZoneInfo
from routes import schedule_roster as roster
from routes.mobile_week import _norm

MSK = ZoneInfo("Europe/Moscow")
FLAG = "WOKKER_IIKO_ROSTER_LINK_REVIEW_ENABLED"
TABLE = "wokker_review_private.roster_link_review"


class ReviewRejected(ValueError):
    """Deliberately generic; no identities in errors."""


def need(ok):
    if not ok:
        raise ReviewRejected("reconciliation rejected")


def canonical_uuid(v):
    need(type(v) is str and len(v) == 36)
    try:
        x = UUID(v)
    except ValueError:
        raise ReviewRejected("reconciliation rejected") from None
    need(x.int != 0 and str(x) == v)
    return v


def digest(secret, label, value):
    need(type(secret) is bytes and len(secret) >= 32)
    return hmac.new(secret, b"wokker/link-review/v1/" + label.encode("ascii") + b"\0" +
                    json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii"),
                    sha256).hexdigest()


@dataclass(frozen=True, repr=False)
class Base:
    """Full validated authoritative map, never from browser JSON; tuples immutable."""
    valid_from: date
    valid_until: date
    points: tuple  # [(key, org UUID, attendance types tuple, ((local ID, UUID), ...))]
    generation: str  # immutable server-config revision; rotation invalidates additions

    def fingerprint(self, secret):
        need(type(self.generation) is str and 1 <= len(self.generation) <= 256)
        need(type(self.points) is tuple and 1 <= len(self.points) <= 50)
        need(type(self.valid_from) is date and type(self.valid_until) is date and
             0 <= (self.valid_until-self.valid_from).days <90)
        seen_local, seen_remote, seen_keys, seen_orgs = set(), set(), set(), set()
        normalized=[]
        for key, org, types, people in self.points:
            canonical_uuid(org)
            need(type(key) is str and 1 <= len(key) <= 200 and key.strip() == key and
                 all(32 <= ord(c) != 127 and not 0xd800 <= ord(c) <= 0xdfff for c in key))
            need(key not in seen_keys and org not in seen_orgs)
            need(type(types) is tuple and 1 <= len(types) <=8 and len(set(types))==len(types))
            for t in types: canonical_uuid(t)
            need(type(people) is tuple and 1 <= len(people) <=100)
            seen_keys.add(key); seen_orgs.add(org)
            for uid, remote in people:
                canonical_uuid(remote)
                need(type(uid) is int and 0 < uid < 2**63 and uid not in seen_local and remote not in seen_remote)
                seen_local.add(uid);seen_remote.add(remote)
            normalized.append((key,org,sorted(types),sorted(people)))
        return digest(secret,"base",[self.generation,self.valid_from.isoformat(),self.valid_until.isoformat(),sorted(normalized)])


@dataclass(frozen=True, repr=False)
class Evidence:
    approval_id: str
    actor_uid: int
    session_digest: str
    base_digest: str
    key: str
    organization: str
    staff_id: int
    remote_id: str
    code_digest: str
    source_checked_at: datetime
    effective_from: date
    expires_on: date


def code_fingerprint(secret, code):
    need(type(code) is str and 1<=len(code)<=50 and code==code.strip())
    return digest(secret,"code",code)


def session_fingerprint(secret, session_key):
    need(type(session_key) is str and 0<len(session_key)<=256)
    return digest(secret,"session",session_key)


def approve_addition(cur, *, actor_uid, session_key, evidence, current_base, secret, now=None):
    """Caller owns SERIALIZABLE tx, RealDictCursor and commit/rollback handling.

    current_base is a callback that reloads the full currently active validated
    config Base. Evidence must already be verified by server token decoder.
    On serialization/deadlock failure rollback and re-enter full approval
    including signature/session verification. No writes on rejection.
    """
    need(os.getenv(FLAG)=="1" and isinstance(evidence,Evidence))
    now=now or datetime.now(timezone.utc)
    need(isinstance(now,datetime) and now.utcoffset() is not None)
    today=now.astimezone(MSK).date()
    e=evidence
    canonical_uuid(e.approval_id);canonical_uuid(e.remote_id);canonical_uuid(e.organization)
    need(type(actor_uid) is int and e.actor_uid==actor_uid and type(e.staff_id) is int and 0<e.staff_id<2**63)
    need(hmac.compare_digest(e.session_digest,session_fingerprint(secret,session_key)))
    need(isinstance(e.source_checked_at,datetime) and e.source_checked_at.utcoffset() is not None and
         timedelta(0)<=now-e.source_checked_at<=timedelta(minutes=10) and
         e.source_checked_at.astimezone(MSK).date()==today)
    need(type(e.effective_from) is date and type(e.expires_on) is date and
         e.effective_from==today and today<=e.expires_on)
    cur.execute("SHOW transaction_isolation")
    need(cur.fetchone()["transaction_isolation"]=="serializable")
    # Standard active genuine superadmin and scope locks; no alternate auth.
    actor=roster._actor(cur,actor_uid,session_key)
    need(roster._private_actor(cur,actor,require_superadmin=True))
    need(roster._read_restaurant(cur,e.key,True,actor_uid) is not None)
    base=current_base()
    need(isinstance(base,Base))
    base_digest=base.fingerprint(secret)
    need(hmac.compare_digest(base_digest,e.base_digest) and
         base.valid_from<=today<=e.expires_on<=base.valid_until)
    matched=[p for p in base.points if p[0]==e.key and p[1]==e.organization]
    need(len(matched)==1)
    need(all(uid!=e.staff_id and remote!=e.remote_id for _,_,_,people in base.points for uid,remote in people))
    cur.execute("""SELECT user_id, btrim(personnel_number) AS code, position,
                   restaurant_key, (full_name IS NOT NULL AND full_name<>\'\') AS has_name, is_fired, office_employee
                   FROM users WHERE user_id=%s AND NOT EXISTS
                   (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=users.user_id)
                   FOR SHARE""",(e.staff_id,))
    row=cur.fetchone()
    need(row is not None and row["restaurant_key"]==e.key and not row["is_fired"] and
         not row["office_employee"] and row["has_name"] is True and
         _norm(row["position"]) not in ("","тайный гость","специалист по стандартам"))
    need(hmac.compare_digest(code_fingerprint(secret,row["code"]),e.code_digest))
    # Exact active code must still uniquely identify this employee. Serializable
    # isolation protects concurrent predicate reads/inserts; no staff PII leaves DB.
    cur.execute("""SELECT user_id FROM users WHERE btrim(personnel_number)=%s
                   AND NOT COALESCE(is_fired,FALSE) LIMIT 2 FOR SHARE""",(row["code"],))
    need([r["user_id"] for r in cur.fetchall()]==[e.staff_id])
    cur.execute(f"""SELECT approval_id::text, actor_uid, base_digest, point_key,
                   organization_id::text, staff_id, remote_id::text, code_digest,
                   source_checked_at, effective_from, expires_on FROM {TABLE}
                   WHERE approval_id=%s OR (base_digest=%s AND (staff_id=%s OR remote_id=%s))""",
                (e.approval_id,base_digest,e.staff_id,e.remote_id))
    existing=cur.fetchall()
    if existing:
        need(len(existing)==1)
        r=existing[0]
        need(tuple(r[k] for k in ("approval_id","actor_uid","base_digest","point_key","organization_id","staff_id","remote_id","code_digest","source_checked_at","effective_from","expires_on"))==(e.approval_id,actor_uid,base_digest,e.key,e.organization,e.staff_id,
                                  e.remote_id,e.code_digest,e.source_checked_at,e.effective_from,e.expires_on))
        return "already_approved"
    cur.execute(f"SELECT count(*) AS n FROM {TABLE} WHERE base_digest=%s AND point_key=%s",
                (base_digest,e.key))
    need(cur.fetchone()["n"]+len(matched[0][3])<100)
    need(os.getenv(FLAG)=="1" and current_base().fingerprint(secret)==base_digest)
    cur.execute(f"""INSERT INTO {TABLE}
                   (approval_id,actor_uid,base_digest,point_key,organization_id,staff_id,remote_id,
                    code_digest,source_checked_at,effective_from,expires_on)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING approval_id""",
                 (e.approval_id,actor_uid,base_digest,e.key,e.organization,e.staff_id,e.remote_id,
                  e.code_digest,e.source_checked_at,e.effective_from,e.expires_on))
    need(cur.fetchone() is not None)
    return "approved"
