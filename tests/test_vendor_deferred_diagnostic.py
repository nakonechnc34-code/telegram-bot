"""Actual claim entry point with synthetic cursor; no provider, DB or Telegram."""
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import Mock
import logging

import pytest

from utils import vendor_order_alert_sender as sender
from utils import vendor_cutover_quarantine as quarantine

SNAP=datetime(2026,12,27,8,11,44,tzinfo=timezone.utc)
FIRST=SNAP-timedelta(minutes=15)
EPOCH="synthetic-private-epoch"
ROUTE="synthetic-private-route"
REV="synthetic-private-revision"
ORDER="261227-0000011"
IDENT="synthetic-private-observation"
POINT="synthetic-private-point"

@pytest.mark.parametrize(("case","age","expected","claim_expected"),[
    ("margin",275,(1,1,0,0,0,1,1,0),False),
    ("missing",180,(1,1,0,1,0,0,0,0),False),
    ("epoch",180,(1,1,1,0,0,0,0,0),False),
    ("unverified",180,(1,1,0,0,1,0,0,0),False),
    ("expired_window",180,(1,1,0,0,0,1,0,1),False),
    ("fresh",180,(1,1,0,0,0,1,0,0),True),
])
def test_deferred_assessment_exact_control_flow(monkeypatch,caplog,case,age,expected,claim_expected):
    stamp=SNAP+timedelta(seconds=age)
    day=SNAP.date()
    row={"observation_hash":IDENT,"restaurant_key":POINT,"order_number":ORDER,
         "rating":3,"display_day":day,"visible":True,"first_seen":FIRST}
    waiting={"route_sha256":ROUTE,"proof_epoch":EPOCH,"binding_revision":REV,
             "source_first_seen":FIRST,"proof_state":"absent","reason":"lease_margin"}
    if case=="epoch":waiting["proof_epoch"]="old-private-epoch"
    original=dict(waiting)
    target={"binding_revision":REV}
    item={"restaurant_key":POINT,"visible_order_number":ORDER,"rating":3,
          "display_group_day":day.isoformat(),"first_seen":FIRST.isoformat(),
          "checked_at":SNAP.isoformat(),"state":"absent","comment":None,"reason":None}
    if case=="unverified":item.update(state="unverified",reason="scan_budget")
    if case=="fresh":item.update(state="visible",comment="synthetic-private-comment")
    proofs={} if case=="missing" else {(POINT,ORDER):item}
    until=stamp+timedelta(seconds=70) if case=="expired_window" else stamp+timedelta(hours=1)
    permit=(EPOCH,FIRST-timedelta(minutes=1),until)
    initial=(SimpleNamespace(until=until),1)
    snapshot=SimpleNamespace(observation={"observed_at":SNAP.isoformat()},digest="private-digest")
    cfg=(None,None,None,None,b"x"*32)
    cur=Mock()
    cur.__enter__=Mock(return_value=cur);cur.__exit__=Mock(return_value=False)
    cur.fetchone.return_value=None;cur.fetchall.return_value=[row];cur.rowcount=1
    db=Mock()
    db.__enter__=Mock(return_value=db);db.__exit__=Mock(return_value=False)
    db.cursor.return_value=cur
    monkeypatch.setattr(sender.obs,"get_conn",lambda:db)
    monkeypatch.setattr(sender,"_locked",lambda *a:(cfg,1,None,None,None,{"display_day":day},ROUTE,{"queued":0},None))
    monkeypatch.setattr(sender,"authorized",lambda *a:True)
    monkeypatch.setattr(sender.partial,"enabled",lambda:True)
    monkeypatch.setattr(sender.deferred,"records",lambda *a:{IDENT:waiting})
    monkeypatch.setattr(quarantine,"hashes",lambda *a:[])
    monkeypatch.setattr(sender.territorial,"pinned",lambda *a:"route")
    monkeypatch.setattr(sender.territorial,"destination",lambda *a:target)
    deliver=Mock()
    monkeypatch.setattr(sender,"deliver",deliver)
    with caplog.at_level(logging.INFO,logger=sender.LOG.name):
        claimed=sender.claim_one(initial,snapshot,proofs,permit,stamp)
    assert bool(claimed)==claim_expected
    assert waiting==original  # original absent/lease_margin never rewritten
    queries=[c.args[0] for c in cur.execute.call_args_list]
    assert sum(q.startswith("INSERT INTO "+sender.TABLE) for q in queries)==int(claim_expected)
    assert sum("SET state='attempted'" in q for q in queries)==int(claim_expected)
    assert not any(q.startswith("INSERT INTO "+sender.deferred.TABLE) for q in queries)
    deliver.assert_not_called()
    messages=[x.getMessage() for x in caplog.records if x.name==sender.LOG.name]
    fields=("total","current","epoch_mismatch","missing_proof","unverified",
            "eligible","snapshot_margin_low","grant_margin_low")
    assert messages==["Vendor deferred assessment: "+" ".join(f"{k}={v}" for k,v in zip(fields,expected))]
    assert not any(secret in messages[0] for secret in (IDENT,POINT,ORDER,EPOCH,ROUTE,REV,"private-digest","synthetic-private-comment"))
