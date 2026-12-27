"""Offline real existing Vendor source parser contract, synthetic 14-point UI only."""
from datetime import datetime,timedelta,timezone
from uuid import uuid4
import json

import pytest

from labs import vendor_v2_protocol as v2
from labs import vendor_v2_source_contract as adapter
from utils import vendor_reverse_snapshot as wire,vendor_partial_order_proof as partial
from utils.vendor_visible_robot import pack_observation,RobotError
from utils.yandex_ui_poll import vendor_all_order_window
from utils.yandex_collector_contract import stable_hash

AT=datetime(2026,12,27,12,tzinfo=timezone.utc)
NOW=AT+timedelta(seconds=5)
MAP={f"point{i}":f"Synthetic point address {i}" for i in range(14)}
REV_A,REV_B=map(str,(uuid4(),uuid4()))
ROUTES={k:{"route_key":"a" if i<7 else "b","revision":REV_A if i<7 else REV_B} for i,k in enumerate(MAP)}
PINS=tuple(str(uuid4()) for _ in range(3))
EPOCH=str(uuid4());GEN=str(uuid4());KEY=b"k"*32;PRIV=b"p"*32;SIGN=b"s"*32
BOUNDARY=AT-timedelta(seconds=60);GRANT=AT-timedelta(minutes=10);UNTIL=AT+timedelta(hours=1)

def observation():
    raw=[{"order":f"Заказ № 261227-{i+1:07d}","address":MAP[f"point{i}"],"day":"Вчера" if i==0 else "Сегодня",
          "rating":5 if i!=2 else 3} for i in range(6)]
    return pack_observation(MAP,raw,len(raw),AT,AT.date()-timedelta(days=1),AT.date())

def ident(row):
    return stable_hash(KEY,"vendor",row["source_key"],"all-order-observation:"+row["visible_order_number"])

def witness(row):
    return adapter.witness_sha(ident(row),row["restaurant_key"],ROUTES[row["restaurant_key"]],row["rating"],row["display_group_day"])

def fixtures():
    obs=observation();raw=wire.envelope(PINS,obs)
    r=obs["rows"]
    proof=partial.build(raw,EPOCH,[
        partial.evidence(r[2],AT-timedelta(seconds=30),AT,"Синтетический комментарий для проверки"),
        partial.evidence(r[3],AT-timedelta(seconds=25),AT,reason="scan_budget"),
        partial.evidence(r[5],AT-timedelta(seconds=90),AT,None),
    ])
    kw={"expected_pins":PINS,"mapping":MAP,"stable_key":KEY,"privacy_key":PRIV,"sign_key":SIGN,
        "owner":11,"generation":GEN,"expected_scope":vendor_all_order_window(MAP,obs,NOW,KEY)["scope"],
        "route_map":ROUTES,"expected_route_map_sha":adapter.route_manifest(MAP,ROUTES),
        "proof_epoch":EPOCH,"grant_from":GRANT,"grant_until":UNTIL,"boundary":BOUNDARY,
        "lease_until":AT+timedelta(minutes=5),"now":NOW,"legacy_witnesses":{ident(r[0]):witness(r[0])},
        "known_v2_witnesses":{ident(r[1]):witness(r[1])},"source_authorized":True}
    return obs,raw,proof,kw


def test_exact_source_parser_and_privacy_minimisation():
    obs,raw,proof,kw=fixtures()
    result=adapter.build_contract(raw,proof,**kw)
    packet=result["packet"]
    assert packet["visible_total"]==6 and len(packet["witnesses"])==6
    assert packet["source_snapshot_sha"]==wire.parse(raw,PINS).digest
    v2.verify(SIGN,"vendor-v2-source-contract-lab",packet,result["signature"])
    by_id={x["review_hash"]:x for x in packet["witnesses"]}
    rows=obs["rows"]
    assert set(by_id)=={ident(x) for x in rows}
    assert [by_id[ident(x)]["classification"] for x in rows]==[
        "legacy_match","known_v2","new_marker","new_marker","unqualified_witness","unqualified_witness"]
    assert by_id[ident(rows[0])]["marker"] is None and by_id[ident(rows[1])]["marker"] is None
    assert by_id[ident(rows[2])]["marker"]["proof_state"]=="visible"
    assert by_id[ident(rows[3])]["marker"]["proof_state"]=="unverified"
    assert by_id[ident(rows[3])]["marker"]["reason"]=="scan_budget"
    assert by_id[ident(rows[4])]["marker"] is None
    # An actual absent comment proof with a pre-boundary first_seen is not new.
    assert by_id[ident(rows[5])]["marker"]["proof_state"]=="absent"
    assert result["unqualified_count"]==2
    assert not result["storage_ack"] and not result["delivery_ready"] and not result["v2_ingest_ready"]
    raw_output=json.dumps(result,ensure_ascii=False)
    assert "Синтетический комментарий" not in raw_output
    for row in rows:
        assert row["visible_order_number"] not in raw_output and row["source_key"] not in raw_output
        x=by_id[ident(row)]
        assert x["restaurant_key"]==row["restaurant_key"] and v2.valid_hash(x["short_order_ref"])


def test_source_scope_proof_permissions_and_conflicts_fail_closed():
    obs,raw,proof,kw=fixtures()
    row=obs["rows"][0]
    for overrides in ({"source_authorized":False},{"expected_pins":tuple(str(uuid4()) for _ in range(3))},
                      {"proof_epoch":str(uuid4())},{"expected_scope":"0"*64},{"expected_route_map_sha":"0"*64},
                      {"legacy_witnesses":{ident(row):"0"*64}},{"lease_until":NOW},{"boundary":AT},
                      {"known_v2_witnesses":{ident(row):witness(row)}}):
        with pytest.raises(v2.Reject):adapter.build_contract(raw,proof,**(kw|overrides))
    for bad in (dict(obs,complete=False),dict(obs,visible_total=7),dict(obs,service="vendor_food"),
                dict(obs,point_scope={k:v for k,v in MAP.items() if k!="point13"}),
                dict(obs,rows=[dict(obs["rows"][0],rating=None)]+obs["rows"][1:])):
        with pytest.raises(v2.Reject):adapter.build_contract(wire.envelope(PINS,bad),proof,**kw)
    # A proof from another snapshot is not the current proof.
    different=dict(obs,observed_at=(AT+timedelta(seconds=1)).isoformat())
    with pytest.raises(v2.Reject):adapter.build_contract(wire.envelope(PINS,different),proof,**kw)
