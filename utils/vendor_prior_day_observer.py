"""Read-only, explicit prior-display-day candidate observer; no runtime hook.

Caller owns the already authorized source browser and its exclusive lease.
Never launch a second persistent profile or interrupt the current dispatcher.
All authority and route expectations must be supplied independently.
"""
from hashlib import sha256
import os

from utils import vendor_order_alert_proof as order
from utils import vendor_periodic_stage as stage
from utils import vendor_prior_day_proof as prior
from utils import vendor_reverse_snapshot as wire
from utils import vendor_visible_robot as ui

FLAG = "WOKKER_VENDOR_PERIODIC_PRIOR_DAY_OBSERVER"
MAX_ITEMS = 35


def _card(browser, mapping, observation, row, clock, guard):
    """Read only the exact rendered Yesterday card, with absolute anchors."""
    page = browser.page
    expected = [{"order": "Заказ № " + row["visible_order_number"],
                 "address": mapping[row["restaurant_key"]], "day": "Вчера",
                 "rating": row["rating"]}]
    def exact():
        guard()
        ui._origin(page, clock())
        ui._check_blockers(page)
        ui._check_filters(page)
        ui._require_same_total(page, observation["visible_total"])
        card = ui._one(page.get_by_role("link", name=expected[0]["order"], exact=True),
                       "pending_card_unavailable")
        if card.evaluate_all(ui.CARD_SCAN) != expected:
            raise stage.Stop("observation_changed")
        return card
    card = exact()
    result = card.evaluate(ui.COMMENT_SCAN)
    exact()
    if (type(result) is not dict or set(result) != {"ok", "comment"}
            or result["ok"] is not True):
        return None
    raw = result["comment"]
    if raw is not None and (type(raw) is not str or not raw.strip() or len(raw)>8000):
        return None
    return dict(restaurant_key=row["restaurant_key"], source_key=row["source_key"],
                visible_order_number=row["visible_order_number"], rating=row["rating"],
                display_label="Вчера", verified_at=clock().isoformat(),
                state="absent" if raw is None else "visible", comment=raw)


def observe(browser, entries, *, expected_count, authority, mapping, pins, grant,
            owner, base_sha, clock, still_authorized):
    """Return redacted, unclaimed per-item candidates and aggregate coverage.

    entries is a tuple of (canonical immutable manifest bytes, independently
    checked route digest). authority() must reread the same immutable entries
    under the separate exact pending/route approval, not trust source manifests.
    Caller must provide an exclusive source lease and the #748 Chrome runtime
    with verify_calendar_recovery (absolute anchors even outside UTC ambiguity).
    No files, ACKs, transport, DB mutation, or sender. A changed global source
    or grant discards the entire in-memory result. Item-level bad comments are
    withheld independently. Three full scans bound two independent DOM reads.
    """
    if os.getenv(FLAG) != "1" or not prior.enabled():
        raise stage.Stop("permission_required")
    if (type(entries) is not tuple or type(expected_count) is not int
            or not 1 <= expected_count <= MAX_ITEMS or len(entries) != expected_count):
        raise stage.Stop("permission_required")

    def guard():
        if not still_authorized() or authority() != entries:
            raise stage.Stop("permission_changed")
        return True

    guard()
    items = {}
    seen_receipts = set()
    seen_hashes = set()
    for raw, route in entries:
        args = dict(pins=pins, grant=grant, owner=owner, route=route,
                    base_sha=base_sha, mapping=mapping)
        manifest, _, _ = prior._manifest(raw, **args, stamp=clock())
        row = manifest["item"]
        key = order.key(row)
        if (key in items or manifest["receipt"] in seen_receipts
                or row["observation_hash"] in seen_hashes):
            raise stage.Stop("permission_required")
        items[key] = (raw, args, row)
        seen_receipts.add(manifest["receipt"])
        seen_hashes.add(row["observation_hash"])

    def scan():
        guard()
        observation = browser.read(mapping, clock, guard)
        browser.verify_calendar_recovery(mapping, observation, clock, guard)
        stage.proof(mapping, observation, clock())
        guard()
        return observation

    def cards(observation):
        index = {order.key(row): row for row in observation["rows"]}
        found = {}
        for key, (raw, args, item) in items.items():
            guard()
            prior._manifest(raw, **args, stamp=clock())
            expected = {k:v for k,v in item.items() if k not in
                        ("binding_revision","observation_hash","origin_receipt_sha256")}
            if index.get(key) != expected:
                continue
            card = _card(browser, mapping, observation, expected, clock, guard)
            if card is not None:
                found[key] = card
        browser.verify_calendar_recovery(mapping, observation, clock, guard)
        guard()
        return found

    before = scan()
    c1 = cards(before)
    middle = scan()
    c2 = cards(middle)
    after = scan()
    guard()
    first, last = wire.envelope(pins, before), wire.envelope(pins, after)
    # A changing source must not produce a partial proof from stale snapshots.
    bp = stage.proof(mapping, before, clock())
    mp = stage.proof(mapping, middle, clock())
    ap = stage.proof(mapping, after, clock())
    for p in (mp, ap):
        if any(p[k] != bp[k] for k in ("window","scope","order_observations")):
            raise stage.Stop("observation_changed")
    if not bp["observed_at"] < mp["observed_at"] < ap["observed_at"]:
        raise stage.Stop("observation_changed")
    candidates = {}
    for key, (raw, args, item) in items.items():
        guard()
        prior._manifest(raw, **args, stamp=clock())
        if key not in c1 or key not in c2:
            continue
        try:
            proof = prior.build(raw, first, last, c1[key], c2[key], **args, stamp=clock())
        except stage.Stop as exc:
            if str(exc) != "comment_unverified":
                raise
            continue
        candidates[sha256(raw).hexdigest()] = proof
    guard()
    return {"requested":expected_count, "verified":len(candidates),
            "withheld":expected_count-len(candidates), "candidates":candidates,
            "before":first, "after":last}
