"""Synthetic prior-day recovery contract lab, not a sender or source proof.

No runtime import, flag, endpoint, DB or provider interaction. The fixture
models candidate validation only; a real browser must establish the two full
captures and exact DOM before/after evidence under a current authorized lease.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from utils import vendor_periodic_stage as stage
from utils import vendor_order_alert_proof as order

NOW = datetime(2026, 1, 28, 8, tzinfo=timezone.utc)
MAPPING = {"one": "point-one", "two": "point-two"}
YESTERDAY = "2026-01-27"
TODAY = "2026-01-28"

def _row(number="260126-1234567", day=YESTERDAY):
    # Order number deliberately states an earlier order date: never infer
    # publication or display-group day from the identifier's prefix.
    return dict(restaurant_key="one", source_key="point-one",
                visible_order_number=number, display_group_day=day,
                rating=3, kind="restaurant_feedback")

def _snapshot(at, rows):
    return dict(source="vendor", service="vendor_all", filter="all",
                interface="authorized_visible_ui", complete=True,
                pagination_complete=True, from_date=YESTERDAY,
                through_date=TODAY, observed_at=at.isoformat(),
                rows=deepcopy(rows), visible_total=len(rows), point_scope=MAPPING,
                all_ratings=True, all_comments=True, all_statuses=True,
                window_mode="rolling_day_ui")

def _card(row, *, day="Вчера", comment=None, ok=True):
    return dict(order=row["visible_order_number"], address=row["source_key"],
                day=day, rating=row["rating"], ok=ok, comment=comment)

def candidate(target, before, after, card_before, card_after, *,
              now=NOW, start=NOW-timedelta(minutes=2),
              until=NOW+timedelta(minutes=5), claimed=False,
              pending=True, permitted=True, route_exact=True):
    """Pure synthetic policy oracle; NOT an authorization or persistence API."""
    if (not permitted or not pending or claimed or not route_exact
            or not start <= now < until or until-start > timedelta(minutes=30)
            or start.astimezone(stage.MOSCOW).date() != now.astimezone(stage.MOSCOW).date()
            or until.astimezone(stage.MOSCOW).date() != now.astimezone(stage.MOSCOW).date()):
        return "blocked"
    day=(now.astimezone(stage.MOSCOW).date()-timedelta(days=1)).isoformat()
    if target["display_group_day"] != day:
        return "blocked"
    try:
        # Reuse the unchanged actual complete two-day source contract.
        p=stage.proof(MAPPING,before,now)
        q=stage.proof(MAPPING,after,now)
    except stage.Stop:
        return "blocked"
    if (not start <= p["observed_at"] < q["observed_at"] <= now
            or p["window"] != q["window"]
            or p["order_observations"] != q["order_observations"]):
        return "blocked"
    matches=[r for r in before["rows"] if order.key(r)==order.key(target)]
    if not matches:
        return "not_visible"
    if len(matches)!=1 or matches[0]!=target:
        return "changed"
    for card in (card_before,card_after):
        if not isinstance(card,dict) or any(card.get(k)!=v for k,v in
            {"order":target["visible_order_number"],"address":target["source_key"],
             "day":"Вчера","rating":target["rating"]}.items()):
            return "unverified"
        if card.get("ok") is not True:
            return "unverified"
    if card_before.get("comment") != card_after.get("comment"):
        return "unverified"
    if "comment" not in card_before or "comment" not in card_after:
        return "unverified"
    try:
        evidence=order.evidence(target,card_before["comment"],q["observed_at"])
    except stage.Stop:
        return "unverified"
    # This status is a hypothetical eligible candidate; it is NOT a send.
    return "eligible_"+evidence["state"]

@pytest.fixture
def scenario():
    row=_row()
    rows=[row,_row("260128-1234568",TODAY)]
    return row,_snapshot(NOW-timedelta(seconds=60),rows),_snapshot(NOW-timedelta(seconds=20),rows),_card(row),_card(row)

def test_previous_day_explicit_absent_and_visible(scenario):
    assert candidate(*scenario)=="eligible_absent"
    row,before,after,_,_=scenario
    assert candidate(row,before,after,_card(row,comment="Плохо"),_card(row,comment="Плохо"))=="eligible_visible"

@pytest.mark.parametrize("factor",["partial","duplicate","changed_scope","different_snapshots","old_lease","reversed","future","wrong_target_day"])
def test_source_and_date_fences(scenario,factor):
    row,before,after,c1,c2=scenario
    if factor=="partial":after["pagination_complete"]=False
    if factor=="duplicate":after["rows"].append(deepcopy(row));after["visible_total"]+=1
    if factor=="changed_scope":after["point_scope"]={"one":"point-one"}
    if factor=="different_snapshots":after["rows"][0]["rating"]=4
    if factor=="old_lease":before["observed_at"]=(NOW-timedelta(minutes=11)).isoformat()
    if factor=="reversed":before,after=after,before
    if factor=="future":after["observed_at"]=(NOW+timedelta(seconds=5)).isoformat()
    if factor=="wrong_target_day":row["display_group_day"]="2026-01-26"
    assert candidate(row,before,after,c1,c2)=="blocked"

@pytest.mark.parametrize("factor",["wrong_day","wrong_rating","wrong_point","ambiguous_layout","changed_comment","blank_comment","missing_comment"])
def test_card_fences(scenario,factor):
    row,before,after,c1,c2=scenario
    if factor=="wrong_day":c2["day"]="Сегодня"
    if factor=="wrong_rating":c2["rating"]=4
    if factor=="wrong_point":c2["address"]="point-two"
    if factor=="ambiguous_layout":c2["ok"]=False
    if factor=="changed_comment":c2["comment"]="Иное"
    if factor=="blank_comment":c1["comment"]=c2["comment"]=" "
    if factor=="missing_comment":del c2["comment"]
    assert candidate(row,before,after,c1,c2)=="unverified"

@pytest.mark.parametrize("kw",[{"pending":False},{"claimed":True},{"permitted":False},
                        {"route_exact":False},{"until":NOW},{"start":NOW-timedelta(days=1)},
                        {"until":NOW+timedelta(minutes=31)}])
def test_receiver_policy_fences(scenario,kw):
    assert candidate(*scenario,**kw)=="blocked"

def test_missing_target_is_not_absent_comment(scenario):
    row,before,after,c1,c2=scenario
    for snapshot in (before,after):
        snapshot["rows"].pop(0);snapshot["visible_total"]-=1
    assert candidate(row,before,after,c1,c2)=="not_visible"

def test_changed_target_is_not_eligible(scenario):
    row,before,after,c1,c2=scenario
    for snapshot in (before,after):
        snapshot["rows"][0]["rating"]=4
    assert candidate(row,before,after,c1,c2)=="changed"
