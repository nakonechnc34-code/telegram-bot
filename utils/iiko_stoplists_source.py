"""Pure, OFF-by-construction iikoCloud stop-list response reconciliation.

No token, network, DB, route, worker or Telegram code here. The future caller
owns source qualification, tenant ACL, persistence/CAS, and delivery outbox.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID


class SourceError(ValueError):
    """Fixed diagnostic codes only; never includes external payload."""


def _uuid(value):
    if type(value) is not str or len(value) != 36:
        raise SourceError("invalid_id")
    try:
        uid = UUID(value)
    except ValueError:
        raise SourceError("invalid_id") from None
    if not uid.int or str(uid) != value.lower():
        raise SourceError("invalid_id")
    return str(uid)


def _array(value, limit):
    if type(value) is not list or len(value) > limit:
        raise SourceError("invalid_array")
    return value


def _field(obj, name):
    if type(obj) is not dict or name not in obj:
        raise SourceError("missing_field")
    return obj[name]


def _utc(value):
    if type(value) is not str or len(value) != 23:
        raise SourceError("invalid_time")
    try:
        dt = datetime.strptime(value, "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
    except ValueError:
        raise SourceError("invalid_time") from None
    if dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] != value:
        raise SourceError("invalid_time")
    return dt


def _aware(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise SourceError("invalid_observation_time")
    return value.astimezone(timezone.utc)


def _balance(value):
    # JSON numeric values only; never treat missing, null, strings or booleans as zero.
    if type(value) not in (int, float, Decimal) or (type(value) is int and abs(value) > 10**12):
        raise SourceError("invalid_balance")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise SourceError("invalid_balance") from None
    if not number.is_finite() or abs(number) > 10**12:
        raise SourceError("invalid_balance")
    return number


@dataclass(frozen=True)
class Scope:
    organization_id: str
    terminal_group_id: str

    def __post_init__(self):
        object.__setattr__(self, "organization_id", _uuid(self.organization_id))
        object.__setattr__(self, "terminal_group_id", _uuid(self.terminal_group_id))


@dataclass(frozen=True)
class ItemKey:
    product_id: str
    size_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "product_id", _uuid(self.product_id))
        if self.size_id is not None:
            object.__setattr__(self, "size_id", _uuid(self.size_id))


@dataclass(frozen=True)
class ProductLabel:
    # Must be resolved from the exact product/size ID in an approved catalogue.
    name: str
    size: str | None = None
    kind: str = "item"  # item | modifier (no guessing from the menu text)

    def valid(self):
        def clean(s):
            return type(s) is str and 0 < len(s.strip()) <= 200 and len(s) <= 200 and all(c.isprintable() for c in s)
        return clean(self.name) and (self.size is None or clean(self.size)) and self.kind in ("item", "modifier")


@dataclass(frozen=True)
class Entry:
    key: ItemKey
    balance: Decimal
    date_add: datetime | None

    @property
    def status(self):
        return "STOP" if self.balance <= 0 else "LIMITED"


@dataclass(frozen=True)
class Signal:
    scope: Scope
    event_time: datetime
    correlation_id: str
    is_full_update: bool


@dataclass(frozen=True)
class GroupState:
    scope: Scope
    restaurant_key: str
    observed_at: datetime
    generation: int
    entries: tuple[Entry, ...]


@dataclass(frozen=True)
class Transition:
    scope: Scope
    restaurant_key: str
    key: ItemKey
    label: ProductLabel
    before: str
    after: str
    balance: Decimal | None
    date_add: datetime | None
    observed_at: datetime
    generation: int

    @property
    def identity(self):
        # Use the tuple as a composite unique key in the future outbox.
        return (self.scope.organization_id, self.scope.terminal_group_id, self.key.product_id,
                self.key.size_id, self.generation)


@dataclass(frozen=True)
class Observation:
    scope: Scope
    reason: str  # first_baseline | accepted | absent_group | unqualified | stale | unknown_item | invalid_group
    state: GroupState | None
    transitions: tuple[Transition, ...] = ()


def parse_signals(payload, allowed_scopes):
    """Extract wakeups only; isFull is NOT proof of a complete current snapshot."""
    allowed = frozenset(allowed_scopes)
    result = []
    for event in _array(payload, 1000):
        if type(event) is not dict:
            raise SourceError("invalid_event")
        if event.get("eventType") != "StopListUpdate":
            continue  # preserve the existing dispatch path for other event types
        org = _uuid(_field(event, "organizationId"))
        stamp = _utc(_field(event, "eventTime"))
        corr = _uuid(_field(event, "correlationId"))
        info = _field(event, "eventInfo")
        groups = _array(_field(info, "terminalGroupsStopListsUpdates"), 1000)
        seen = set()
        for group in groups:
            scope = Scope(org, _field(group, "id"))
            complete = _field(group, "isFull")
            if type(complete) is not bool or scope in seen or scope not in allowed:
                raise SourceError("invalid_signal_scope")
            seen.add(scope)
            result.append(Signal(scope, stamp, corr, complete))
    # Repeated notifications may have identical IDs; schedule at most one wakeup per scope
    # per batch. Do not treat this as proof of idempotent downstream delivery.
    newest = {}
    for entry in result:
        if entry.scope not in newest or entry.event_time > newest[entry.scope].event_time:
            newest[entry.scope] = entry
    return tuple(newest.values())


def _response_groups(payload, requested):
    _uuid(_field(payload, "correlationId"))
    organizations = _array(_field(payload, "terminalGroupStopLists"), 500)
    allowed_orgs = {scope.organization_id for scope in requested}
    groups, seen_orgs = {}, set()
    for org in organizations:
        org_id = _uuid(_field(org, "organizationId"))
        if org_id not in allowed_orgs or org_id in seen_orgs:
            raise SourceError("unexpected_organization")
        seen_orgs.add(org_id)
        for group in _array(_field(org, "items"), 1000):
            scope = Scope(org_id, _field(group, "terminalGroupId"))
            if scope in groups or scope not in requested:
                raise SourceError("unexpected_group")
            groups[scope] = group
    return groups


def _entries(group):
    result = {}
    for raw in _array(_field(group, "items"), 20000):
        key = ItemKey(_field(raw, "productId"), raw.get("sizeId"))
        value = _balance(_field(raw, "balance"))
        stamp = raw.get("dateAdd")
        if key in result:
            raise SourceError("duplicate_item")
        result[key] = Entry(key, value, None if stamp is None else _utc(stamp))
    # Without a verified interpretation of overlapping all-sizes and size-specific
    # entries, avoid false per-size removals.
    unsized = {k.product_id for k in result if k.size_id is None}
    if any(k.product_id in unsized and k.size_id is not None for k in result):
        raise SourceError("ambiguous_size")
    return result


def reconcile(payload, *, requested, proven_live_complete, previous, labels, observed_at,
              return_size):
    """Compare only complete, qualified groups. All inputs are caller-side evidence.

    requested: mapping Scope -> authorised WOKKER restaurant key.
    proven_live_complete: scopes with independent, current evidence (no error,
    stale/offline/partial or inferred coverage); not derived from a webhook.
    previous: immutable prior states per Scope, each from the same verified mapping.
    labels: exact (Scope, ItemKey) -> ProductLabel, including old entries.
    observed_at: caller's aware timestamp, assigned for the authoritative read.
    Changes of mapping/catalog authority require a silent baseline reset by caller.
    Store old/new state + generation/outbox atomically under a single group writer.
    """
    now = _aware(observed_at)
    if return_size is not True:
        raise SourceError("size_not_requested")
    if not requested or any(type(s) is not Scope or type(k) is not str or not k.strip() or len(k) > 128
                            for s, k in requested.items()):
        raise SourceError("invalid_scope")
    proven = frozenset(proven_live_complete)
    if not proven <= requested.keys():
        raise SourceError("invalid_scope")
    groups = _response_groups(payload, requested)
    result = []
    for scope, restaurant in requested.items():
        old = previous.get(scope)
        if old is not None and (old.scope != scope or old.restaurant_key != restaurant
                                or type(old.generation) is not int or old.generation < 1):
            raise SourceError("invalid_prior_state")
        reason = "unqualified" if scope not in proven else "absent_group" if scope not in groups else None
        if reason is None and old is not None and now <= _aware(old.observed_at):
            reason = "stale"
        if reason is not None:
            result.append(Observation(scope, reason, old))
            continue
        try:
            current = _entries(groups[scope])
        except SourceError:
            result.append(Observation(scope, "invalid_group", old))
            continue
        prior = {row.key: row for row in old.entries} if old else {}
        if old is not None and len(prior) != len(old.entries):
            raise SourceError("invalid_prior_state")
        keys = current.keys() | prior.keys()
        # A provider change from all sizes to sized rows (or vice versa) cannot
        # safely be called a removal / new stop without explicit size semantics.
        unsized = {k.product_id for k in keys if k.size_id is None}
        if any(k.product_id in unsized and k.size_id is not None for k in keys):
            result.append(Observation(scope, "ambiguous_size", old))
            continue
        if any(not isinstance(labels.get((scope, key)), ProductLabel)
               or not labels[(scope, key)].valid()
               or (key.size_id is not None and labels[(scope, key)].size is None)
               for key in keys):
            result.append(Observation(scope, "unknown_item", old))
            continue
        generation = 1 if old is None else old.generation + 1
        state = GroupState(scope, restaurant, now, generation, tuple(current.values()))
        if old is None:
            result.append(Observation(scope, "first_baseline", state))
            continue
        changes = []
        for key in sorted(keys, key=lambda x: (x.product_id, x.size_id or "")):
            before = prior[key].status if key in prior else "AVAILABLE"
            after = current[key].status if key in current else "AVAILABLE"
            # Remaining-amount changes without a status transition would spam every sale.
            if before != after:
                row = current.get(key)
                changes.append(Transition(scope, restaurant, key, labels[(scope, key)], before,
                                          after, row.balance if row else None, row.date_add if row else None,
                                          now, generation))
        result.append(Observation(scope, "accepted", state, tuple(changes)))
    return tuple(result)
