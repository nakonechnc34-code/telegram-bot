from datetime import datetime,timezone,timedelta
from urllib.parse import urlencode
import pytest
from utils.yandex_ui_poll import PollCoordinator,Proof,State,vendor_order_evidence,vendor_all_order_window,VendorOrderComparison

NOW=datetime(2026,12,24,7,0,tzinfo=timezone.utc)
MAPS={f"p{i}":str(100+i) for i in range(15)}
VENDOR={k:"synthetic "+k for k in MAPS}
KEY=b"x"*32
def proof(source="maps",generation="fixture-1",**kw):
    d=dict(owner=True,provider=True,signed_in_or_public=True,exact_manifest=True,stable_review_identity=True)
    d.update(kw);return Proof(source,generation,**d)
def maps(at=NOW,ids=("a"*26,)):
    pts=[]
    for i,(k,card) in enumerate(MAPS.items()):
        rows=[{"visible_share_href":"https://yandex.com/maps/org/"+card+"/reviews?"+urlencode({"reviews[publicId]":ident}),
               "source_date":at.date().isoformat(),"rating":4,"issue":"details"} for ident in ids] if i==0 else []
        pts.append(dict(restaurant_key=k,source_key=card,complete=True,pagination_complete=True,expected_count=len(rows),rows=rows,days=[],observed_at=at.isoformat()))
    return dict(source="maps",interface="authorized_visible_ui",complete=True,observed_at=at.isoformat(),
                from_date="2026-12-22",through_date="2026-12-24",all_ratings=True,service="maps",service_filter_confirmed=True,points=pts)
def vendor(at=NOW,rows=None):
    if rows is None:rows=[dict(restaurant_key="p0",source_key=VENDOR["p0"],visible_order_number="261224-0123456",source_date="2026-12-24",rating=3,kind="restaurant_comment")]
    return dict(source="vendor",service="yandex_eats",filter="eda",interface="authorized_visible_ui",
                complete=True,from_date="2026-12-22",through_date="2026-12-24",observed_at=at.isoformat(),
                rows=rows,visible_total=len(rows),point_scope=VENDOR,all_ratings=True,all_comments=True,all_statuses=True)
def observed(raw):return dict(ui_state="visible",observation=raw)
def test_maps_common_contract_baseline_replay_change_delete_no_local_send():
    at=NOW;raw=maps(at);calls=[];seen=set()
    # Fixture of durable receiver, NOT a replacement for tested #577 DB.
    def sink(payload,generation):
        h={r["source_hash"] for r in payload["snapshot"]["reviews"]}
        assert "https://" not in repr(payload) and "a"*26 not in repr(payload)
        calls.append(h-seen if seen else set());first=not seen;seen.update(h)
        return "baseline_silent" if first else "accepted"
    p=PollCoordinator("maps",MAPS,KEY,lambda *_:observed(raw),sink)
    assert p.poll(proof(),at,lambda:at,True)==State.BASELINE
    assert calls==[set()]
    assert p.poll(proof(),at+timedelta(minutes=1),lambda:at,True)==State.BASELINE
    at+=timedelta(minutes=5);raw=maps(at,("a"*26,"b"*26))
    assert p.poll(proof(),at,lambda:at,True)==State.READY
    assert len(calls[-1])==1
    # Delete one, edit the other: same source identity, no duplicate.
    at+=timedelta(minutes=5);raw=maps(at,("b"*26,));raw["points"][0]["rows"][0]["rating"]=5
    assert p.poll(proof(),at,lambda:at,True)==State.READY and calls[-1]==set()
    # Ordinary restart same generation uses durable fixture sink history.
    at+=timedelta(minutes=5);raw=maps(at,("b"*26,))
    p=PollCoordinator("maps",MAPS,KEY,lambda *_:observed(raw),sink)
    assert p.poll(proof(),at,lambda:at,True)==State.READY and calls[-1]==set()
def test_vendor_order_evidence_never_submits_and_keeps_only_hashes():
    calls=[];p=PollCoordinator("vendor",VENDOR,KEY,lambda *_:observed(vendor()),lambda *a:calls.append(a))
    assert p.poll(proof("vendor"),NOW,lambda:NOW,True)==State.BLOCKED
    assert p.vendor_evidence["visible_comments"]==1 and not calls
    assert "261224-0123456" not in repr(p.vendor_evidence)
    assert "reviews" not in p.vendor_evidence
    original=vendor()["rows"][0]
    for raw in [vendor(rows=[original,dict(original,rating=4)]),vendor(rows=[dict(original,kind="courier_comment")]),
                vendor(rows=[dict(original,visible_order_number="261332-0123456")]),vendor(rows=[original]*200),
                dict(vendor(),point_scope={"p0":"synthetic p0"}),dict(vendor(),all_comments=False)]:
        with pytest.raises(ValueError):vendor_order_evidence(VENDOR,raw,NOW,KEY)
def test_blocked_partial_timeout_and_uncertain_submission_stop():
    calls=[]
    p=PollCoordinator("maps",MAPS,KEY,lambda *_:calls.append("read"),lambda *a:calls.append("sink"))
    assert p.poll(proof(provider=False),NOW,lambda:NOW,True)==State.BLOCKED and not calls
    p=PollCoordinator("maps",MAPS,KEY,lambda *_:dict(ui_state="captcha"),lambda *a:calls.append("sink"))
    assert p.poll(proof(),NOW,lambda:NOW,True)==State.REAUTH and not calls
    assert p.poll(proof(),NOW+timedelta(minutes=5),lambda:NOW,True)==State.REAUTH and not calls
    raw=maps();raw["points"].pop()
    p=PollCoordinator("maps",MAPS,KEY,lambda *_:observed(raw),lambda *a:calls.append("sink"))
    assert p.poll(proof(),NOW,lambda:NOW,True)==State.INCOMPLETE and not calls
    p=PollCoordinator("maps",MAPS,KEY,lambda *_:observed(maps()),lambda *a:calls.append("sink"))
    assert p.poll(proof(),NOW,lambda:NOW+timedelta(minutes=5),True)==State.TIMEOUT and not calls
    p=PollCoordinator("maps",MAPS,KEY,lambda *_:observed(maps()),lambda *a:calls.append("sink"))
    assert p.poll(proof(),NOW,lambda:NOW,True)==State.STOPPED and calls==["sink"]
    assert p.poll(proof(),NOW+timedelta(minutes=5),lambda:NOW,True)==State.STOPPED and calls==["sink"]

def test_health_transition_contains_no_sensitive_details_and_no_repeated_alert():
    events=[];p=PollCoordinator("maps",MAPS,KEY,lambda *_:dict(ui_state="permission_lost"),lambda *_:None,lambda *a:events.append(a))
    assert p.poll(proof(),NOW,lambda:NOW,True)==State.REAUTH
    assert p.poll(proof(),NOW+timedelta(minutes=5),lambda:NOW,True)==State.REAUTH
    assert events==[("maps","re_auth_required")]

def test_all_failed_source_states_hold_same_generation():
    for value,expected in [(dict(ui_state="rate_limited"),State.ACTIVITY_BLOCKED),
                           (dict(ui_state="hidden"),State.INCOMPLETE)]:
        calls=[]
        def read(*a):calls.append("read");return value
        p=PollCoordinator("maps",MAPS,KEY,read,lambda *a:None)
        assert p.poll(proof(),NOW,lambda:NOW,True)==expected
        assert p.poll(proof(),NOW+timedelta(minutes=5),lambda:NOW,True)==expected
        assert calls==["read"]

def all_service_window(at=NOW,rows=None):
    if rows is None:
        rows=[dict(restaurant_key="p0",source_key=VENDOR["p0"],visible_order_number=f"261223-{i:07d}",
                   display_group_day="2026-12-23",rating=None,kind="restaurant_feedback") for i in range(60)]
        rows += [dict(restaurant_key="p1",source_key=VENDOR["p1"],visible_order_number=f"261224-{i:07d}",
                      display_group_day="2026-12-24",rating=5,kind="restaurant_feedback") for i in range(14)]
    return dict(source="vendor",service="vendor_all",filter="all",interface="authorized_visible_ui",
                complete=True,pagination_complete=True,from_date="2026-12-23",through_date="2026-12-24",
                observed_at=at.isoformat(),rows=rows,visible_total=len(rows),point_scope=VENDOR,
                all_ratings=True,all_comments=True,all_statuses=True,window_mode="rolling_day_ui")

def test_vendor_all_services_74_to_73_reappearance_is_not_new_feedback():
    comparison=VendorOrderComparison(VENDOR,KEY)
    first=all_service_window()
    assert comparison.compare(first,NOW)==dict(baseline=True,visible_rows=74,
        new_order_observations=0,not_visible_now=0,reappeared=0,changed_observations=0)
    at=NOW+timedelta(minutes=5)
    second=all_service_window(at,first["rows"][1:])
    assert comparison.compare(second,at)==dict(baseline=False,visible_rows=73,
        new_order_observations=0,not_visible_now=1,reappeared=0,changed_observations=0)
    at+=timedelta(minutes=5)
    restored=all_service_window(at,first["rows"])
    assert comparison.compare(restored,at)["reappeared"]==1
    at+=timedelta(minutes=5)
    edited=[dict(r,rating=4) if i==0 else r for i,r in enumerate(first["rows"])]
    edit_result=comparison.compare(all_service_window(at,edited),at)
    assert edit_result["changed_observations"]==1 and edit_result["new_order_observations"]==0
    at+=timedelta(minutes=5)
    new=edited+[dict(edited[-1],visible_order_number="261224-9999999",rating=2)]
    result=comparison.compare(all_service_window(at,new),at)
    assert result["new_order_observations"]==1 and result["visible_rows"]==75
    assert "261224-" not in repr(comparison.previous)
    assert "261223-" not in repr(comparison.seen)

@pytest.mark.parametrize("changes",[
    dict(filter="eda"),dict(service="yandex_eats"),dict(pagination_complete=False),
    dict(visible_total=75),dict(visible_total=200),dict(point_scope={"p0":VENDOR["p0"]}),
    dict(from_date="2026-12-22"),dict(all_statuses=False),dict(window_mode="unknown"),
])
def test_vendor_all_services_rejects_uncertain_observation(changes):
    raw=all_service_window();raw.update(changes)
    with pytest.raises(ValueError):vendor_all_order_window(VENDOR,raw,NOW,KEY)

def test_vendor_all_services_ambiguous_orders_and_stale_observation_fail_closed():
    raw=all_service_window();comparison=VendorOrderComparison(VENDOR,KEY)
    comparison.compare(raw,NOW)
    with pytest.raises(ValueError):comparison.compare(raw,NOW)
    at=NOW+timedelta(minutes=5)
    rows=raw["rows"]+[dict(raw["rows"][0],rating=3)]
    with pytest.raises(ValueError):comparison.compare(all_service_window(at,rows),at)
    assert comparison.previous["visible_rows"]==74
    assert comparison.compare(all_service_window(at,raw["rows"]),at)["new_order_observations"]==0

def test_vendor_all_services_next_day_silent_baseline():
    comparison=VendorOrderComparison(VENDOR,KEY);comparison.compare(all_service_window(),NOW)
    at=NOW+timedelta(days=1)
    raw=all_service_window(at,[]);raw["from_date"]="2026-12-24";raw["through_date"]="2026-12-25"
    assert comparison.compare(raw,at)["baseline"] is True
