from dataclasses import replace
from datetime import datetime,timedelta,timezone
import hashlib
import pytest
from labs import vendor_exception_contract as c

NOW=datetime(2026,12,27,19,tzinfo=timezone.utc)
def h(x):return hashlib.sha256(x.encode()).hexdigest()
CTX=c.Context(11,"synthetic-generation",h("scope"),(("a","rev-a","Территория 1"),("b","rev-b","Территория 2")))
KEY=b"x"*32
ROW=c.Row(h("record"),"Ресторан А","Пример 001",3,"a","rev-a","pending",0,None,False,True,"visible",
          h("proof"),h("snapshot"),NOW-timedelta(seconds=10),NOW-timedelta(seconds=15),
          NOW+timedelta(seconds=200),NOW.astimezone(c.MOSCOW).date())


def test_owner_scope_and_separate_exception_states():
    unknown=replace(ROW,ident=h("unknown"),route="b",revision="rev-b",state="unconfirmed",claims=1)
    sent=replace(ROW,ident=h("sent"),state="sent",claims=1,provider_receipt=123)
    outside=replace(ROW,ident=h("outside"),route="outside",revision="other")
    x=c.listing(11,CTX,[ROW,unknown,sent,outside])
    assert [r["status"] for r in x]==["never_attempted","unknown_result"]
    assert all(r["manual_claim_possible"] is False for r in x)
    with pytest.raises(c.Denied):c.listing(12,CTX,[ROW])
    with pytest.raises(c.Denied):c.preview(11,CTX,unknown,NOW,KEY)
    with pytest.raises(c.Denied):c.preview(11,CTX,outside,NOW,KEY)


def test_preview_exact_confirmation_does_not_claim_or_send():
    p=c.preview(11,CTX,ROW,NOW,KEY)
    assert p["manual_claim_possible"] is False
    def confirm(row=ROW,actor=11,ctx=CTX,digest=p["decision_digest"],checked=p["checked_at"],yes=True,now=NOW):
        return c.validate_confirmation_contract(actor,ctx,row,checked,digest,yes,now,KEY)
    assert confirm()=={"state":"contract_valid_requires_real_atomic_claim","sent":False,"claimed":False}
    for params in ({"actor":12},{"yes":False},{"digest":"0"*64},{"checked":(NOW+timedelta(seconds=1)).isoformat()},
                   {"row":replace(ROW,claims=1)},{"row":replace(ROW,legacy_conflict=True)},
                   {"row":replace(ROW,visible=False)},{"row":replace(ROW,proof_state="unverified")},
                   {"row":replace(ROW,snapshot_sha=h("new"))},{"row":replace(ROW,rating=5)},
                   {"row":replace(ROW,route="b",revision="rev-b")},{"now":NOW+timedelta(seconds=126)}):
        with pytest.raises(c.Denied):confirm(**params)


def test_unknown_attempted_and_contradiction_never_send():
    for row in (replace(ROW,state="attempted",claims=1),replace(ROW,state="unconfirmed",claims=1),
                replace(ROW,state="pending",claims=1),replace(ROW,state="pending",provider_receipt=11),
                replace(ROW,state="pending",legacy_conflict=True)):
        with pytest.raises(c.Denied):c.preview(11,CTX,row,NOW,KEY)
