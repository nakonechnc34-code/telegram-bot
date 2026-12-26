"""Synthetic partner-callback fixtures only. No provider, OAuth or Telegram.

The SQLite store is a disposable contract fixture. It is not a production
queue and is never imported by the application. The future PG store must
implement identical atomic semantics under the existing owner/ACL locks.
"""
import copy
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import json
import sqlite3

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from utils import vendor_partner_feedback as p

NOW=datetime(2026,12,26,6,0,tzinfo=timezone.utc)
CUT=NOW-timedelta(days=1)
KEY=b"K"*32
assert len(KEY)==32
POINTS=["fixture-1","fixture-2"]


def fixture():
    private=Ed25519PrivateKey.generate()
    manifest={
        "approved":True,"grant_id":"11111111-1111-4111-8111-111111111111",
        "account_id":"22222222-2222-4222-8222-222222222222","owner_id":1,
        "binding_revision":"33333333-3333-4333-8333-333333333333",
        "mapping_revision":"44444444-4444-4444-8444-444444444444",
        "cutoff":CUT.isoformat(),"until":(NOW+timedelta(days=1)).isoformat(),
        "bridge_public_key":private.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex(),
        "active_points":POINTS,
        "platform_restaurants":{"YE":{"e1":"fixture-1","e2":"fixture-2"},"DC":{"d1":"fixture-1","d2":"fixture-2"}},
    }
    grant=p.Grant.from_approved_manifest(manifest,NOW)
    ctx=p.LiveContext(grant,grant.active_points,("fixture-1",),(1,2,3,4,5),grant.binding_revision,
                      CUT,True,True,True,True,True)
    return private,manifest,ctx


def callback(feedback_id="review-1",platform="YE",restaurant="e1",**changes):
    f={"id":feedback_id,"createdAt":(NOW-timedelta(minutes=2)).isoformat(),
       "restaurantId":restaurant,"rating":2,"comment":"Synthetic <guest> guest@example.invalid",
       "predefinedComment":"Cold","orderId":"same-order-for-separate-reviews",
       "eatsId":"synthetic-provider-order"}
    f.update(changes)
    return {"feedback":f,"orderInfo":{"platform":platform,
           "deliveryInfo":{"clientName":"PRIVATE SYNTHETIC NAME"},"paymentInfo":{"total":999},
           "items":[{"name":"Private item"}],"comment":"ORDER NOTE MUST NOT BE FORWARDED"}}


def seal(private,ctx,callback_body=None,state="visible",received=NOW,**changes):
    body=callback() if callback_body is None else callback_body
    value={"version":"partner-callback-v1","grant_digest":ctx.grant.digest,"received_at":received.isoformat(),
           "comment_state":state,"event":p.project_callback(body)}
    value.update(changes)
    return {"payload":value,"signature":private.sign(p.DOMAIN+p.canonical(value)).hex()}


def test_project_official_shape_no_customer_order_details_and_independent_identity():
    private,_,ctx=fixture()
    projected=p.project_callback(callback())
    assert set(projected)=={"id","createdAt","restaurantId","rating","comment","predefinedComment","platform"}
    assert "PRIVATE SYNTHETIC NAME" not in repr(projected) and "ORDER NOTE" not in repr(projected)
    one=p.verify_signed_event(seal(private,ctx),ctx,KEY,NOW)
    two=p.verify_signed_event(seal(private,ctx,callback("review-2")),ctx,KEY,NOW)
    assert one.source_hash!=two.source_hash  # same order is not the same review
    assert one.comment=="Synthetic <guest> [контакт скрыт]" and one.predefined=="Cold"
    rendered=p.render_feedback(one,"Fixture <name>")
    assert "Synthetic &lt;guest&gt; [контакт скрыт]" in rendered and "Fixture &lt;name&gt;" in rendered
    assert "Причина:" in rendered and "Комментарий гостя:" in rendered and "Заказ №" not in rendered
    assert "guest" not in repr(one) and "review-1" not in repr(one)
    delayed=callback("review-delayed",createdAt=(CUT+timedelta(minutes=1)).isoformat())
    assert p.verify_signed_event(seal(private,ctx,delayed),ctx,KEY,NOW).disposition=="eligible"
    before=callback("old",createdAt=(CUT-timedelta(seconds=1)).isoformat())
    assert p.verify_signed_event(seal(private,ctx,before),ctx,KEY,NOW).disposition=="history"
    for platform,restaurant in (("YE","e2"),("DC","d2")):
        envelope=seal(private,ctx,callback("foreign-"+platform,platform,restaurant))
        assert p.verify_signed_event(envelope,ctx,KEY,NOW).disposition=="outside_scope"
    dc=p.verify_signed_event(seal(private,ctx,callback("review-dc","DC","d1")),ctx,KEY,NOW)
    assert dc.platform=="DC" and dc.disposition=="eligible"


@pytest.mark.parametrize("field",["id","createdAt","restaurantId","rating","comment","predefinedComment"])
def test_missing_documented_fields_fail_closed(field):
    body=callback()
    del body["feedback"][field]
    if field=="id":body["feedback"]["uuid"]="not-documented-as-stable-id"
    with pytest.raises(p.Reject):p.project_callback(body)


@pytest.mark.parametrize("body",[
    callback(comment=None),callback(predefinedComment=None),callback(platform="??"),
    callback(restaurant="unknown"),callback(rating=True),callback(rating=0),
    callback(createdAt="2026-12-26T06:00:00"),callback(createdAt=(NOW+timedelta(minutes=2)).isoformat()),
    callback(comment="",predefinedComment=""),callback(feedback_id=""),
])
def test_bad_event_or_unknown_comment(body):
    private,_,ctx=fixture()
    with pytest.raises(p.Reject):p.verify_signed_event(seal(private,ctx,body),ctx,KEY,NOW)


def test_absence_only_explicit_verified_empty_fields():
    private,_,ctx=fixture()
    empty=callback(comment="",predefinedComment="")
    e=p.verify_signed_event(seal(private,ctx,empty,state="absent"),ctx,KEY,NOW)
    assert e.comment is None and e.predefined is None
    with pytest.raises(p.Reject):p.verify_signed_event(seal(private,ctx,state="absent"),ctx,KEY,NOW)
    with pytest.raises(p.Reject):p.verify_signed_event(seal(private,ctx,empty,state="unknown"),ctx,KEY,NOW)


@pytest.mark.parametrize("field",["source_authorized","old_senders_stopped","old_pending_clear","old_uncertain_clear","new_sender_enabled"])
def test_live_permissions_and_legacy_cutover_required(field):
    private,_,ctx=fixture()
    with pytest.raises(p.Reject):p.verify_signed_event(seal(private,ctx),replace(ctx,**{field:False}),KEY,NOW)


def test_scope_and_expiry_and_signature():
    private,manifest,ctx=fixture()
    for changes in (
        {"approved":False},{"until":NOW.isoformat()},{"platform_restaurants":{"YE":{"e1":"fixture-1","e2":"fixture-2"}}},
        {"platform_restaurants":{"YE":{"e1":"fixture-1","e2":"fixture-2"},"DC":{"d1":"fixture-1"}}},
    ):
        with pytest.raises(p.Reject):p.Grant.from_approved_manifest(dict(manifest,**changes),NOW)
    envelope=seal(private,ctx)
    for changed in (
        replace(ctx,active_points=("fixture-1",)),replace(ctx,durable_cutoff=NOW),
        replace(ctx,delivery_binding="wrong"),replace(ctx,territory=("foreign",)),
        replace(ctx,ratings=(True,)),
    ):
        with pytest.raises(p.Reject):p.verify_signed_event(envelope,changed,KEY,NOW)
    with pytest.raises(p.Reject):p.verify_signed_event(seal(private,ctx,received=NOW-timedelta(seconds=121)),ctx,KEY,NOW)
    with pytest.raises(p.Reject):p.verify_signed_event(envelope,ctx,KEY,NOW+timedelta(days=2))
    broken=copy.deepcopy(envelope);broken["payload"]["event"]["rating"]=5
    with pytest.raises(p.Reject):p.verify_signed_event(broken,ctx,KEY,NOW)
    wrong=seal(private,ctx,grant_digest="0"*64)
    with pytest.raises(p.Reject):p.verify_signed_event(wrong,ctx,KEY,NOW)
    other=Ed25519PrivateKey.generate()
    with pytest.raises(p.Reject):p.verify_signed_event(seal(other,ctx),ctx,KEY,NOW)


class FixtureStore:
    """Temporary SQLite only, implements and exercises the future PG port."""
    def __init__(self,path,resolve,sent,result="sent"):
        self.path=path;self.resolve=resolve;self.sent=sent;self.result=result
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS claims (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, state TEXT NOT NULL)")
    def claim(self,event,context):
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if self.resolve()!=context or not context.valid(NOW):return "blocked"
            row=db.execute("SELECT fingerprint,state FROM claims WHERE id=?",(event.source_hash,)).fetchone()
            if row:
                if row[0]!=event.fingerprint:raise p.Reject("changed_event")
                return "duplicate"
            if db.execute("SELECT 1 FROM claims WHERE state IN ('attempted','unconfirmed') LIMIT 1").fetchone():return "blocked"
            state="attempted" if event.disposition=="eligible" else event.disposition
            db.execute("INSERT INTO claims VALUES(?,?,?)",(event.source_hash,event.fingerprint,state))
            return state
    def finish_if_current(self,event,context):
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if self.resolve()!=context or not context.valid(NOW):return "blocked"
            row=db.execute("SELECT fingerprint,state FROM claims WHERE id=?",(event.source_hash,)).fetchone()
            if row!=(event.fingerprint,"attempted"):raise p.Reject("claim_unverified")
            self.sent.append((event.source_hash,event.point,event.comment,event.predefined))
            db.execute("UPDATE claims SET state=? WHERE id=?",(self.result,event.source_hash))
            return self.result
    def states(self):
        with sqlite3.connect(self.path) as db:return dict(db.execute("SELECT id,state FROM claims"))


def execute(envelope,ctx,store,resolve=None):
    return p.process(envelope,resolve_context=resolve or (lambda:ctx),store=store,identity_key=KEY,clock=lambda:NOW)


@pytest.mark.parametrize("provider_result",["sent","unconfirmed"])
def test_durable_port_restart_replay_changed_event_and_history(tmp_path,provider_result):
    private,_,ctx=fixture();sent=[]
    db=tmp_path/"fixture.sqlite"
    store=FixtureStore(db,lambda:ctx,sent,provider_result)
    envelope=seal(private,ctx)
    event=p.verify_signed_event(envelope,ctx,KEY,NOW)
    assert execute(envelope,ctx,store)==provider_result
    assert sent==[(event.source_hash,"fixture-1","Synthetic <guest> [контакт скрыт]","Cold")]
    assert store.states()[event.source_hash]==provider_result
    # Fresh process and re-attested retry do not change provider identity.
    restarted=FixtureStore(db,lambda:ctx,sent)
    assert execute(seal(private,ctx),ctx,restarted)=="duplicate"
    # Same raw feedback id across a changed platform is a conflict, not a second ID.
    changed=seal(private,ctx,callback("review-1","DC","d1"))
    with pytest.raises(p.Reject):execute(changed,ctx,restarted)
    different=seal(private,ctx,callback("review-2","DC","d1",comment="",predefinedComment=""),state="absent")
    if provider_result=="unconfirmed":
        assert execute(different,ctx,restarted)=="blocked" and len(sent)==1
        return
    assert execute(different,ctx,restarted)=="sent"
    history=seal(private,ctx,callback("old",createdAt=(CUT-timedelta(seconds=1)).isoformat()))
    outside=seal(private,ctx,callback("foreign","DC","d2"))
    assert execute(history,ctx,restarted)=="history" and execute(outside,ctx,restarted)=="outside_scope"
    assert len(sent)==2
    # Guest text and raw provider IDs are not in the durable marker.
    assert b"guest" not in db.read_bytes() and b"review-1" not in db.read_bytes()


def test_permission_revoked_after_claim_no_provider_call_no_retry(tmp_path):
    private,_,ctx=fixture();sent=[]
    path=tmp_path/"revoked.sqlite"
    store=FixtureStore(path,lambda:ctx,sent)
    original=store.claim
    current=[ctx]
    def claim(event,context):
        result=original(event,context)
        current[0]=replace(ctx,source_authorized=False)
        return result
    store.claim=claim
    envelope=seal(private,ctx)
    with pytest.raises(p.Reject):execute(envelope,ctx,store,lambda:current[0])
    assert list(store.states().values())==["attempted"] and sent==[]
    restored=FixtureStore(path,lambda:ctx,sent)
    assert execute(envelope,ctx,restored)=="duplicate" and sent==[]


def test_grant_renewal_same_account_continues_identity(tmp_path):
    private,manifest,ctx=fixture();sent=[]
    path=tmp_path/"renewed.sqlite"
    original=FixtureStore(path,lambda:ctx,sent)
    assert execute(seal(private,ctx),ctx,original)=="sent"
    renewed=p.Grant.from_approved_manifest(dict(manifest,grant_id="55555555-5555-4555-8555-555555555555",
                                                until=(NOW+timedelta(days=2)).isoformat()),NOW)
    ctx2=replace(ctx,grant=renewed)
    new_store=FixtureStore(path,lambda:ctx2,sent)
    assert execute(seal(private,ctx2),ctx2,new_store)=="duplicate" and len(sent)==1

def test_lost_receipt_after_provider_attempt_is_not_replayed(tmp_path):
    private,_,ctx=fixture();sent=[]
    path=tmp_path/"lost.sqlite"
    store=FixtureStore(path,lambda:ctx,sent)
    def finish_lost(event,context):
        sent.append(event.source_hash)
        raise RuntimeError("synthetic transport result lost")
    store.finish_if_current=finish_lost
    envelope=seal(private,ctx)
    with pytest.raises(RuntimeError):execute(envelope,ctx,store)
    assert list(store.states().values())==["attempted"] and len(sent)==1
    restored=FixtureStore(path,lambda:ctx,sent)
    assert execute(envelope,ctx,restored)=="duplicate"
    other=seal(private,ctx,callback("another-review"))
    assert execute(other,ctx,restored)=="blocked" and len(sent)==1

@pytest.mark.parametrize("worker,last,expected",[
    ("blocked",NOW,("source_activity_blocked","provider_blocked")),
    ("re_auth_required",NOW,("re_auth_required","authorization_unverified")),
    ("stopped",NOW,("source_unverified","worker_stopped")),
    ("incomplete",NOW,("incomplete","source_incomplete")),
    ("timeout",NOW,("source_timeout","source_timeout")),
    ("unknown",NOW,("source_unverified","worker_state_unknown")),
    ("running",None,("source_unverified","heartbeat_missing")),
    ("running",NOW+timedelta(seconds=1),("source_unverified","heartbeat_invalid")),
    ("running",NOW-timedelta(minutes=10,seconds=1),("source_timeout","heartbeat_stale")),
    ("running",NOW-timedelta(minutes=10),("ready","access_verified")),
    ("running",NOW,("ready","access_verified")),
])
def test_health_uses_access_heartbeat_not_review_arrival(worker,last,expected):
    _,_,ctx=fixture()
    assert p.health_status(ctx,worker_state=worker,last_verified_access=last,now=NOW)==p.Health(*expected)
    assert p.health_status(replace(ctx,source_authorized=False),worker_state="running",last_verified_access=NOW,now=NOW).state=="re_auth_required"
