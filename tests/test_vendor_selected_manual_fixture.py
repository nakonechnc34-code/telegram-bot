from copy import deepcopy
from datetime import datetime,timedelta
from uuid import UUID
import pytest
from labs import vendor_selected_manual_contract as m

NOW=datetime(2026,12,28,12,0,tzinfo=m.MOSCOW)
KEY=b"k"*32
def example():
    return dict(owner=11,selector="a"*64,generation=str(UUID(int=1)),mapping_revision=str(UUID(int=2)),
        route_revision=str(UUID(int=3)),route_sha256="b"*64,receipt_sha256="c"*64,proof_sha256="d"*64,
        proof_epoch=str(UUID(int=4)),first_seen=(NOW-timedelta(seconds=60)).isoformat(),
        checked_at=(NOW-timedelta(seconds=30)).isoformat(),observed_at=(NOW-timedelta(seconds=15)).isoformat(),
        display_day=NOW.date().isoformat(),source_until=(NOW+timedelta(seconds=150)).isoformat(),
        receipt_until=(NOW+timedelta(seconds=180)).isoformat(),grant_until=(NOW+timedelta(seconds=200)).isoformat(),
        proof_state="absent",state="pending",visible=True,ever_claimed=False,has_receipt=False,hold=False,
        quarantined=False,scope_exact=True,current_day_exact=True,receipt_prepared=True,
        source_authorized=True,comment_exact=True,route_exact=True)


def test_one_exact_confirmation_not_a_claim():
    e=example();p=m.seal(e,KEY,NOW)
    assert m.validate_confirmation(e,p,KEY,11,True,NOW+timedelta(seconds=1))=="eligible_for_separate_atomic_claim_only"
    assert p["approved_until"]==(NOW+timedelta(seconds=30)).isoformat()
    for owner,confirm,clock in [(12,True,NOW),(11,False,NOW),(11,1,NOW),(11,True,NOW+timedelta(seconds=30))]:
        with pytest.raises(m.Reject):m.validate_confirmation(e,p,KEY,owner,confirm,clock)


@pytest.mark.parametrize(("field","value"),[
    ("state","attempted"),("state","unconfirmed"),("state","sent"),("ever_claimed",True),("has_receipt",True),
    ("hold",True),("quarantined",True),("visible",False),("scope_exact",False),("current_day_exact",False),
    ("receipt_prepared",False),("source_authorized",False),("comment_exact",False),("route_exact",False),
    ("proof_state","unverified"),("display_day","2026-12-27"),("first_seen",(NOW-timedelta(days=1)).isoformat()),
    ("checked_at",(NOW-timedelta(seconds=226)).isoformat()),("observed_at",(NOW+timedelta(seconds=1)).isoformat()),
    ("source_until",(NOW+timedelta(seconds=75)).isoformat()),("receipt_until",(NOW+timedelta(seconds=74)).isoformat()),
    ("grant_until",(NOW+timedelta(seconds=75)).isoformat())])
def test_unqualified_evidence_never_approved(field,value):
    e=example();p=m.seal(e,KEY,NOW);e[field]=value
    with pytest.raises(m.Reject):m.seal(e,KEY,NOW)
    with pytest.raises(m.Reject):m.validate_confirmation(e,p,KEY,11,True,NOW)


@pytest.mark.parametrize(("field","value"),[
    ("selector","e"*64),("generation",str(UUID(int=11))),("mapping_revision",str(UUID(int=12))),
    ("route_revision",str(UUID(int=13))),("route_sha256","f"*64),("receipt_sha256","e"*64),
    ("proof_sha256","f"*64),("proof_epoch",str(UUID(int=14))),("proof_state","visible"),
    ("checked_at",(NOW-timedelta(seconds=25)).isoformat())])
def test_new_independent_valid_evidence_requires_new_owner_decision(field,value):
    e=example();p=m.seal(e,KEY,NOW);modified=deepcopy(e);modified[field]=value
    # Fresh evidence itself may be valid, but not under old consent.
    m.seal(modified,KEY,NOW)
    with pytest.raises(m.Reject):m.validate_confirmation(modified,p,KEY,11,True,NOW)
