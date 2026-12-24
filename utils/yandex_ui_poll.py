"""Source-independent bounded poll orchestration; fixture ports, not a browser scraper.

The driver must be separately authorized by provider and owner, and supplied
only sanitized values from rendered UI. No automatic login, network, cookies,
hidden endpoints, account settings changes or source upload are implemented.
Maps uses #577 review contract. Vendor observations are ORDER feedback proof
only; they cannot enter the review queue without a real feedback identifier.
"""
from datetime import datetime,timedelta
from dataclasses import dataclass
from enum import Enum
from collections import Counter
import hashlib
import json
import re
from . import yandex_collector_contract as c


class State(str,Enum):
    STOPPED="stopped"
    REAUTH="re_auth_required"
    BLOCKED="source_unverified"
    ACTIVITY_BLOCKED="source_activity_blocked"
    TIMEOUT="source_timeout"
    INCOMPLETE="incomplete"
    BASELINE="baseline_required"
    READY="ready"


@dataclass(frozen=True)
class Proof:
    source:str
    generation:str
    owner:bool
    provider:bool
    signed_in_or_public:bool
    exact_manifest:bool
    stable_review_identity:bool=False

    def valid(self,source):
        return (self.source==source and type(self.generation) is str
                and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",self.generation) is not None
                and self.owner is True and self.provider is True
                and self.signed_in_or_public is True and self.exact_manifest is True)


def vendor_order_evidence(mapping, observation, now, key):
    """Report only hashes of visible restaurant-comment order associations.

    These are *not* review IDs; no queue/alert payload, no counts of all guest
    ratings, no order number returned. A second comment on the same order is
    ambiguous and rejects the observation rather than merges records.
    """
    if type(key) is not bytes or len(key)!=32:raise ValueError("stable_key_required")
    c.exact(observation,"source","service","filter","interface","complete","from_date","through_date","observed_at","rows","visible_total","point_scope","all_ratings","all_comments","all_statuses")
    if (observation["source"]!="vendor" or observation["service"]!="yandex_eats"
        or observation["filter"]!="eda" or observation["interface"]!="authorized_visible_ui"
        or observation["complete"] is not True or observation["all_ratings"] is not True
        or observation["all_comments"] is not True or observation["all_statuses"] is not True):raise ValueError("source_unverified")
    at=c.visible_observation_time(observation["observed_at"],now)
    hi=now.astimezone(c.MOSCOW).date();lo=hi-timedelta(days=2)
    if observation["from_date"]!=lo.isoformat() or observation["through_date"]!=hi.isoformat():
        raise ValueError("coverage_unverified")
    rows=observation["rows"];total=observation["visible_total"]
    # Documented list is the latest 200 comments, not all ratings. Exactly
    # at cap cannot establish complete rolling coverage even if UI says end.
    if type(rows) is not list or type(total) is not int or len(rows)!=total or not 0<=total<200:
        raise ValueError("coverage_unverified")
    keys=c.manifest_keys(mapping)
    if type(observation["point_scope"]) is not dict or observation["point_scope"]!=mapping:
        raise ValueError("coverage_unverified")
    result={};counts=Counter()
    for row in rows:
        c.exact(row,"restaurant_key","source_key","visible_order_number","source_date","rating","kind")
        restaurant=row["restaurant_key"];point=row["source_key"];order=row["visible_order_number"]
        if (type(restaurant) is not str or restaurant not in mapping or mapping[restaurant]!=point
            or row["kind"]!="restaurant_comment" or type(row["rating"]) is not int
            or not 1<=row["rating"]<=5 or type(order) is not str
            or not re.fullmatch(r"[0-9]{6}-[0-9]{7}",order)):
            raise ValueError("order_evidence_unverified")
        try:datetime(2000+int(order[:2]),int(order[2:4]),int(order[4:6]))
        except ValueError:raise ValueError("order_evidence_unverified") from None
        day=c.source_date(row["source_date"],lo,hi)
        digest=c.stable_hash(key,"vendor",point,"order-observation:"+order)
        if digest in result:raise ValueError("ambiguous_order_comment")
        result[digest]=(restaurant,day.isoformat(),row["rating"])
        counts[restaurant]+=1
    return {"observed_at":at.isoformat(),"visible_comments":len(result),"order_observations":result,
            "points_with_visible_comments":len(counts)}


def vendor_all_order_window(mapping, observation, now, key):
    """Manual all-service visible-list evidence, never a feedback-ID proof.

    The displayed calendar group is an observation, not the order creation
    date or a guaranteed publication timestamp. A known missing graphic
    rating may be None; it must not be interpreted as a zero or complaint.
    """
    if type(key) is not bytes or len(key)!=32:
        raise ValueError("stable_key_required")
    c.exact(observation,"source","service","filter","interface","complete",
            "pagination_complete","from_date","through_date","observed_at",
            "rows","visible_total","point_scope","all_ratings","all_comments",
            "all_statuses","window_mode")
    if (observation["source"]!="vendor" or observation["service"]!="vendor_all"
        or observation["filter"]!="all" or observation["interface"]!="authorized_visible_ui"
        or observation["window_mode"]!="rolling_day_ui"
        or any(observation[name] is not True for name in
               ("complete","pagination_complete","all_ratings","all_comments","all_statuses"))):
        raise ValueError("source_unverified")
    at=c.visible_observation_time(observation["observed_at"],now)
    hi=at.astimezone(c.MOSCOW).date();lo=hi-timedelta(days=1)
    if (observation["from_date"],observation["through_date"])!=(lo.isoformat(),hi.isoformat()):
        raise ValueError("coverage_unverified")
    c.manifest_keys(mapping)
    if type(observation["point_scope"]) is not dict or observation["point_scope"]!=mapping:
        raise ValueError("coverage_unverified")
    rows=observation["rows"];total=observation["visible_total"]
    if type(rows) is not list or type(total) is not int or len(rows)!=total or not 0<=total<200:
        raise ValueError("coverage_unverified")
    # Include the exact manifest and key epoch in the comparison identity.
    scope=c.stable_hash(key,"vendor","visible-order-all-scope",
                        hashlib.sha256(json.dumps(
                            mapping,sort_keys=True,ensure_ascii=True).encode()).hexdigest())
    result={}
    for row in rows:
        c.exact(row,"restaurant_key","source_key","visible_order_number",
                "display_group_day","rating","kind")
        restaurant=row["restaurant_key"];point=row["source_key"];order=row["visible_order_number"]
        rating=row["rating"]
        if (type(restaurant) is not str or restaurant not in mapping or mapping[restaurant]!=point
            or row["kind"]!="restaurant_feedback" or
            (rating is not None and (type(rating) is not int or not 1<=rating<=5))
            or type(order) is not str or not re.fullmatch(r"[0-9]{6}-[0-9]{7}",order)):
            raise ValueError("order_evidence_unverified")
        try:datetime(2000+int(order[:2]),int(order[2:4]),int(order[4:6]))
        except ValueError:raise ValueError("order_evidence_unverified") from None
        day=c.source_date(row["display_group_day"],lo,hi)
        digest=c.stable_hash(key,"vendor",point,"all-order-observation:"+order)
        if digest in result:raise ValueError("ambiguous_order_comment")
        result[digest]=(restaurant,day.isoformat(),rating)
    return {"scope":scope,"window":(lo.isoformat(),hi.isoformat()),"observed_at":at,
            "visible_rows":len(result),"order_observations":result}


class VendorOrderComparison:
    """Bounded in-memory read-only comparison. Never sends or asserts new reviews.

    First full observation or a changed date window is a silent baseline.
    Absent orders stay in the seen set for this window; reappearance is not
    a newly observed order. Restart loses this diagnostic state, so it
    cannot be used to arm the durable production review dispatch.
    """
    def __init__(self,mapping,key):
        c.manifest_keys(mapping)
        if type(key) is not bytes or len(key)!=32:raise ValueError("stable_key_required")
        self.mapping=dict(mapping);self.key=key;self.previous=None;self.seen=set()

    def compare(self,observation,now):
        curr=vendor_all_order_window(self.mapping,observation,now,self.key)
        last=self.previous
        if last and curr["observed_at"]<=last["observed_at"]:raise ValueError("stale_observation")
        current=curr["order_observations"]
        baseline=last is None or curr["window"]!=last["window"] or curr["scope"]!=last["scope"]
        if baseline:
            self.seen=set(current)
            out={"baseline":True,"visible_rows":len(current),"new_order_observations":0,
                 "not_visible_now":0,"reappeared":0,"changed_observations":0}
        else:
            before=last["order_observations"]
            overlap=set(current)&set(before)
            added=set(current)-set(before);new=added-self.seen
            # Bound retained evidence. If exhausted, fail closed and rebaseline
            # explicitly with a new comparison instance; never drop old hashes.
            if len(self.seen|set(current))>2000:raise ValueError("comparison_capacity")
            out={"baseline":False,"visible_rows":len(current),"new_order_observations":len(new),
                 "not_visible_now":len(set(before)-set(current)),"reappeared":len(added&self.seen),
                 "changed_observations":sum(current[k]!=before[k] for k in overlap)}
            self.seen.update(current)
        self.previous=curr
        return out

class PollCoordinator:
    """Five minute *target* cadence; entire pass under 5m, no overlap/retry.

    No persistence or delivery in this process. Production restart safety is
    in #577 DB proof generation + silent baseline, not a process-local seen set.
    The sink owns authenticated idempotence; uncertain submission = STOPPED;
    no local queue, no blind resubmission. Callers must use distinct instances
    and scopes for each source and provide a separately authorized driver.
    """
    def __init__(self,source,mapping,key,read_visible,submit_maps,health_transition=None):
        if source not in ("vendor","maps") or type(key) is not bytes or len(key)!=32:
            raise ValueError("bad_config")
        c.manifest_keys(mapping)
        self.source=source;self.mapping=dict(mapping);self.key=key
        self.read_visible=read_visible;self.submit_maps=submit_maps;self.health_transition=health_transition
        self.state=State.STOPPED;self.last_attempt=None;self.generation=None;self.busy=False
        self.vendor_evidence=None

    def poll(self,proof,now,clock,enabled):
        previous=self.state
        status=self._poll(proof,now,clock,enabled)
        if status!=previous and self.health_transition is not None:
            # This is a state-only event; external gateway must durably dedupe
            # transition, verify current owner/confirmed private admin target,
            # explicit health opt-in and suppress uncertain delivery retries.
            # No Telegram send or raw provider detail here. A failure only
            # affects health delivery, not the source queue or last snapshot.
            try:self.health_transition(self.source,status.value)
            except Exception:pass
        return status

    def _poll(self,proof,now,clock,enabled):
        if not isinstance(now,datetime) or now.tzinfo is None:raise ValueError("invalid_time")
        if enabled is not True:
            self.state=State.STOPPED;self.vendor_evidence=None
            if isinstance(proof,Proof):self.generation=proof.generation
            return self.state
        if not isinstance(proof,Proof) or not proof.valid(self.source):
            self.state=State.REAUTH if isinstance(proof,Proof) and proof.signed_in_or_public is not True else State.BLOCKED
            self.vendor_evidence=None
            if isinstance(proof,Proof):self.generation=proof.generation
            return self.state
        if self.state in (State.STOPPED,State.REAUTH,State.ACTIVITY_BLOCKED,State.TIMEOUT,
                          State.INCOMPLETE,State.BLOCKED) and self.generation==proof.generation:
            # Explicit new generation/manual re-arm required after user stop,
            # ambiguous response, or failed source proof/completeness. Ordinary restart constructs a new
            # coordinator; server validates unchanged durable proof generation.
            return self.state
        if self.busy or (self.last_attempt is not None and now<self.last_attempt+timedelta(minutes=5)):
            return self.state
        self.generation=proof.generation;self.last_attempt=now;self.busy=True
        self.vendor_evidence=None
        try:
            observation=self.read_visible(self.source,dict(self.mapping))
            finished=clock()
            if (not isinstance(finished,datetime) or finished.tzinfo is None
                or not now<=finished<now+timedelta(minutes=5)):
                self.state=State.TIMEOUT;return self.state
            if type(observation) is not dict:
                self.state=State.INCOMPLETE;return self.state
            if observation.get("ui_state") in ("login_required","captcha","permission_lost"):
                self.state=State.REAUTH;return self.state
            if observation.get("ui_state") in ("activity_blocked","rate_limited","paywall"):
                self.state=State.ACTIVITY_BLOCKED;return self.state
            if observation.get("ui_state")!="visible" or set(observation)!={"ui_state","observation"}:
                self.state=State.INCOMPLETE;return self.state
            raw=observation["observation"]
            if self.source=="vendor":
                self.vendor_evidence=vendor_order_evidence(self.mapping,raw,finished,self.key)
                # Unknown separate ID means even a complete visible comment
                # window cannot meet #577 review contract.
                self.state=State.BLOCKED;return self.state
            if proof.stable_review_identity is not True:
                self.state=State.BLOCKED;return self.state
            payload=c.visible_maps_payload(self.mapping,raw,finished,self.key)
            try:
                status=self.submit_maps(payload,proof.generation)
            except Exception:
                self.state=State.STOPPED;return self.state
            # Only exact authenticated receiver outcomes. No implicit success,
            # no local send or retry. A confirmed fresh baseline is silent.
            if status=="baseline_silent":self.state=State.BASELINE
            elif status=="accepted":self.state=State.READY
            else:self.state=State.STOPPED
            return self.state
        except (ValueError,TypeError,KeyError,AttributeError,OSError):
            self.vendor_evidence=None;self.state=State.INCOMPLETE;return self.state
        finally:
            self.busy=False
