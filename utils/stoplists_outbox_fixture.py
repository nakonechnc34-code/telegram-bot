"""Durable *isolated-fixture* stop-list outbox. No provider/HTTP/startup wiring.

The store refuses non-local DSNs, wrong fixture DB/user and disabled flag.
The only dispatcher accepts the concrete scripted mock sender. Production
claim storage, source qualifications, sender and ACLs remain unimplemented.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

import psycopg2
from psycopg2.extensions import parse_dsn
from utils.stoplists_preview import event_preview,summary_preview
from utils.iiko_stoplists_source import Transition
from utils.stoplists_schedule_preview import immediate_preview_allowed,planned_summary_slot

FLAG="WOKKER_STOPLIST_OUTBOX_FIXTURE"
MAX_ATTEMPTS=3
FIXTURE_DB="stoplists_outbox_test"
FIXTURE_USER="stoplists_fixture"


class OutboxError(ValueError):
    """Fixed diagnostic codes only."""


@dataclass(frozen=True)
class RecipientGrant:
    chat: str
    topic: str
    confirmed: bool
    fixture_only: bool


def _recipient(grant,plan=None):
    if (type(grant) is not RecipientGrant or grant.confirmed is not True or grant.fixture_only is not True
        or type(grant.chat) is not str or not re.fullmatch(r"-[1-9][0-9]{0,15}",grant.chat)
        or type(grant.topic) is not str or not re.fullmatch(r"(?:[1-9][0-9]{0,9})?",grant.topic)):
        raise OutboxError("recipient_unconfirmed")
    if plan is not None and (type(plan) is not dict or plan.get("chat")!=grant.chat or plan.get("topic")!=grant.topic):
        raise OutboxError("recipient_mismatch")
    return grant.chat,grant.topic


def _utc(value):
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise OutboxError("invalid_time")
    return value.astimezone(timezone.utc)


def _identity(value):
    return sha256(json.dumps(value,ensure_ascii=True,separators=(",",":"),sort_keys=True).encode()).hexdigest()


def _names(plan,points):
    allowed=set(plan["restaurants"])
    result={}
    for point in points:
        if point["key"] in allowed:
            if point["key"] in result or type(point.get("name")) is not str:
                raise OutboxError("unverified_names")
            result[point["key"]]=point["name"]
    if set(result)!=allowed:
        raise OutboxError("unverified_names")
    # Preserve configured route order; report never silently omits a point.
    return {key:result[key] for key in plan["restaurants"]}


@dataclass(frozen=True)
class Claim:
    id: str
    token: str
    chat: str
    topic: str
    body: str
    attempt: int


@dataclass(frozen=True)
class MockOutcome:
    disposition: str  # accepted | definitely_not_sent | unknown
    receipt: str | None = None


class ScriptedMockSender:
    """Concrete deterministic fake. No arbitrary callback, network or credentials."""
    def __init__(self,outcomes):
        self.outcomes=list(outcomes)
        self.calls=[]

    def send(self,claim):
        self.calls.append(claim)
        if not self.outcomes:
            return MockOutcome("unknown")
        outcome=self.outcomes.pop(0)
        if outcome=="raise":
            raise RuntimeError("mock_sender_interrupted")
        return outcome


class FixtureStore:
    def __init__(self,dsn):
        if os.getenv(FLAG)!="1":
            raise OutboxError("fixture_off")
        try: cfg=parse_dsn(dsn)
        except Exception: raise OutboxError("invalid_fixture_dsn") from None
        if (cfg.get("host") not in ("127.0.0.1","localhost") or cfg.get("dbname")!=FIXTURE_DB
            or cfg.get("user")!=FIXTURE_USER or cfg.get("hostaddr") not in (None,"127.0.0.1")
            or cfg.get("service") or cfg.get("port")!="5432" or cfg.get("options")):
            raise OutboxError("invalid_fixture_dsn")
        self._dsn=dsn

    @contextmanager
    def transaction(self):
        if os.getenv(FLAG)!="1":
            raise OutboxError("fixture_off")
        conn=psycopg2.connect(self._dsn)
        try:
            with conn,conn.cursor() as cur:
                cur.execute("SELECT current_database(),current_user")
                if cur.fetchone()!=(FIXTURE_DB,FIXTURE_USER):
                    raise OutboxError("wrong_fixture_database")
                yield cur
        finally:
            conn.close()

    def enqueue_events(self,grant,plan,points,transitions):
        chat,topic=_recipient(grant,plan)
        if type(transitions) is not tuple or not transitions or any(type(t) is not Transition for t in transitions):
            raise OutboxError("empty_transition_batch")
        first=transitions[0]
        if not immediate_preview_allowed(plan,points,first.restaurant_key):
            return None
        name=_names(plan,points)[first.restaurant_key]
        event_preview(transitions,name)  # strict full-batch proof before reservation
        keys={_identity(t.identity):t for t in transitions}
        if len(keys)!=len(transitions):
            raise OutboxError("duplicate_transition")
        with self.transaction() as cur:
            return self._reserve_events(cur,chat,topic,name,keys)

    def _reserve_events(self,cur,chat,topic,name,keys):
        # Serialize overlapping batches for this recipient. Collisions only
        # serialize extra recipients; exact unique keys remain authoritative.
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s),hashtext(%s))",(chat,topic))
        cur.execute("""SELECT event_key FROM public.stoplists_outbox_event_keys
            WHERE chat=%s AND topic=%s AND event_key=ANY(%s)""",(chat,topic,list(keys)))
        prior={row[0] for row in cur.fetchall()}
        pending={key:t for key,t in keys.items() if key not in prior}
        if not pending:
            return None
        body=event_preview(tuple(pending.values()),name)
        uid=str(uuid4())
        dedupe=_identity(sorted(pending))
        cur.execute("""INSERT INTO public.stoplists_outbox_draft
            (id,chat,topic,kind,dedupe_key,body) VALUES(%s,%s,%s,'event',%s,%s)""",
            (uid,chat,topic,dedupe,body))
        for key in pending:
            cur.execute("""INSERT INTO public.stoplists_outbox_event_keys
                (chat,topic,event_key,outbox_id) VALUES(%s,%s,%s,%s)""",(chat,topic,key,uid))
        return uid

    def enqueue_summary(self,grant,route_id,plan,points,now,snapshots):
        chat,topic=_recipient(grant,plan)
        slot=planned_summary_slot(route_id,plan,points,now)
        if slot is None:
            return None
        body=summary_preview(_names(plan,points),snapshots,now)
        key=_identity(slot.key)
        uid=str(uuid4())
        with self.transaction() as cur:
            return self._reserve_summary(cur,chat,topic,key,body,uid)

    def _reserve_summary(self,cur,chat,topic,key,body,uid):
        cur.execute("""INSERT INTO public.stoplists_outbox_draft
            (id,chat,topic,kind,dedupe_key,body) VALUES(%s,%s,%s,'summary',%s,%s)
            ON CONFLICT(chat,topic,kind,dedupe_key) DO NOTHING RETURNING id::text""",
            (uid,chat,topic,key,body))
        row=cur.fetchone()
        return row[0] if row else None

    def claim(self,grant,now,lease_seconds=60):
        chat,topic=_recipient(grant);now=_utc(now)
        if type(lease_seconds) is not int or not 1<=lease_seconds<=300:
            raise OutboxError("invalid_lease")
        with self.transaction() as cur:
            return self._claim(cur,chat,topic,now,lease_seconds)

    def _claim(self,cur,chat,topic,now,lease_seconds):
        token=str(uuid4())
        cur.execute("""SELECT id::text,body,attempts FROM public.stoplists_outbox_draft
            WHERE chat=%s AND topic=%s AND state='ready' AND attempts<%s
            ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED""",(chat,topic,MAX_ATTEMPTS))
        row=cur.fetchone()
        if row is None:return None
        uid,body,attempts=row
        cur.execute("""UPDATE public.stoplists_outbox_draft SET state='claimed',attempts=attempts+1,
            claim_token=%s,lease_until=%s,diagnostic_code=NULL
            WHERE id=%s AND state='ready' RETURNING attempts""",(token,now+timedelta(seconds=lease_seconds),uid))
        updated=cur.fetchone()
        if updated is None:raise OutboxError("claim_conflict")
        return Claim(uid,token,chat,topic,body,updated[0])

    def complete(self,grant,claim,outcome):
        chat,topic=_recipient(grant)
        if type(claim) is not Claim or (claim.chat,claim.topic)!=(chat,topic):
            raise OutboxError("claim_scope_mismatch")
        # No fabricated provider receipt. Only the lab receipt namespace is accepted.
        if (type(outcome) is MockOutcome and outcome.disposition=="accepted" and type(outcome.receipt) is str
            and re.fullmatch(r"mock:[0-9a-f]{32}",outcome.receipt)):
            state,receipt,diag="sent",outcome.receipt,None
        elif type(outcome) is MockOutcome and outcome.disposition=="definitely_not_sent" and outcome.receipt is None:
            state,receipt,diag=("ready" if claim.attempt<MAX_ATTEMPTS else "failed"),None,"mock_not_sent"
        else:
            state,receipt,diag="uncertain",None,"mock_delivery_unverified"
        with self.transaction() as cur:
            cur.execute("""UPDATE public.stoplists_outbox_draft SET state=%s,receipt=%s,diagnostic_code=%s,
                claim_token=NULL,lease_until=NULL WHERE id=%s AND chat=%s AND topic=%s AND state='claimed'
                AND claim_token=%s AND attempts=%s RETURNING state""",
                (state,receipt,diag,claim.id,chat,topic,claim.token,claim.attempt))
            row=cur.fetchone()
            return row[0] if row else "conflict"

    def quarantine_expired(self,grant,now):
        chat,topic=_recipient(grant);now=_utc(now)
        with self.transaction() as cur:
            return self._quarantine(cur,chat,topic,now)

    def _quarantine(self,cur,chat,topic,now):
        cur.execute("""UPDATE public.stoplists_outbox_draft SET state='uncertain',
            diagnostic_code='mock_claim_expired',claim_token=NULL,lease_until=NULL
            WHERE chat=%s AND topic=%s AND state='claimed' AND lease_until<=%s""",(chat,topic,now))
        return cur.rowcount


def dispatch_one(store,grant,sender,now):
    if type(store) is not FixtureStore or type(sender) is not ScriptedMockSender:
        raise OutboxError("mock_only")
    claim=store.claim(grant,now)
    if claim is None:return "empty"
    try:outcome=sender.send(claim)
    except Exception:outcome=MockOutcome("unknown")
    # A commit failure leaves the claim durable. Recovery quarantines it; never
    # retry the side effect just because a receipt could not be persisted.
    return store.complete(grant,claim,outcome)
