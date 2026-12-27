"""Actual PG17 isolated source contract -> full witness storage -> owner view/claim."""
import copy
import hashlib
import json
import os
import secrets
from datetime import timedelta
from pathlib import Path

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
import pytest

from labs import vendor_v2_protocol as v2, vendor_v2_source_contract as source
from labs import vendor_v2_full_storage as storage, vendor_v2_exception_projection as projection
from labs import vendor_v2_mtls_lab as mtls
from scripts import vendor_reverse_tls_listener as tls_server
from tests.vendor_reverse_snapshot_fixture import certificates,client_context,fingerprint
from utils import vendor_reverse_snapshot as wire,vendor_partial_order_proof as partial
from utils.vendor_visible_robot import pack_observation
from utils.yandex_ui_poll import vendor_all_order_window
from tests.test_vendor_v2_source_contract import AT,NOW,MAP,ROUTES,PINS,EPOCH,GEN,KEY,PRIV,SIGN,BOUNDARY,GRANT,UNTIL,REV_A,REV_B,ident,witness

DSN=os.getenv("VENDOR_V2_STAGE_TEST_DSN")
SQL=(Path(__file__).resolve().parents[1]/"docs/sql/wokker-vendor-v2-staged-lab.sql").read_text()


@pytest.mark.skipif(not DSN,reason="dedicated separate loopback PG17 full-witness fixture")
def test_full_source_witness_storage_qualification_and_owner_projection(monkeypatch,tmp_path):
    cfg=parse_dsn(DSN)
    assert cfg["host"]=="127.0.0.1" and cfg["dbname"]=="postgres" and cfg["user"]=="v2_stage_bootstrap"
    admin=psycopg2.connect(DSN);admin.autocommit=True
    assert 170000<=admin.server_version<180000
    op_password=secrets.token_urlsafe(24);rt_password=secrets.token_urlsafe(24)
    def connect(user,password):
        return psycopg2.connect(host="127.0.0.1",port=5432,dbname="postgres",user=user,password=password,connect_timeout=3)
    def h(s):return v2.digest(["synthetic-full",s])
    def t(s):return AT+timedelta(seconds=s)
    def observe(at,extra=False):
        points=[0,1,8,9,10,11]+([12] if extra else [])
        cards=[{"order":f"Заказ № 261227-{i+1:07d}","address":MAP[f"point{p}"],"day":"Вчера" if i==0 else "Сегодня",
                "rating":3 if i==2 else 5} for i,p in enumerate(points)]
        return pack_observation(MAP,cards,len(cards),at,AT.date()-timedelta(days=1),AT.date())
    obs=observe(AT);r=obs["rows"];legacy_id=ident(r[0]);source_scope=vendor_all_order_window(MAP,obs,NOW,KEY)["scope"]
    routes=[{"route_key":"a","revision":REV_A,"chat_id":-10001,"topic_id":7},{"route_key":"b","revision":REV_B,"chat_id":-10002,"topic_id":8}]
    routes_sha=v2.digest(routes);source_route_sha=source.route_manifest(MAP,ROUTES);seal_key=b"z"*32
    seal={"owner_id":11,"generation":GEN,"scope_sha":source_scope,"route_sha":routes_sha,"boundary":BOUNDARY.isoformat(),
          "old_receipt_commitment":h("original-v1-old-receipt"),
          "occupied":[[legacy_id,witness(r[0])]],"blocked_routes":["a"]}
    seal_sig=v2.signed(seal_key,"vendor-v2-legacy-seal",seal)
    source_key=b"l"*32;ack_key=b"a"*32
    def contract(observation,items,known,now):
        raw=wire.envelope(PINS,observation);p=partial.build(raw,EPOCH,items)
        return source.build_contract(raw,p,expected_pins=PINS,mapping=MAP,stable_key=KEY,privacy_key=PRIV,sign_key=SIGN,
            owner=11,generation=GEN,expected_scope=source_scope,route_map=ROUTES,expected_route_map_sha=source_route_sha,
            proof_epoch=EPOCH,grant_from=GRANT,grant_until=UNTIL,boundary=BOUNDARY,
            lease_until=v2.stamp(observation["observed_at"])+timedelta(minutes=5),now=now,
            legacy_witnesses={legacy_id:witness(r[0])},known_v2_witnesses=known,source_authorized=True)
    def store(db,contract,now):
        return storage.ingest_full(db,contract["packet"],contract["signature"],SIGN,seal,seal_sig,seal_key,now)
    def lease(observation,items):
        raw=wire.envelope(PINS,observation);p=partial.build(raw,EPOCH,items)
        return mtls.make_lease(raw,p,source_key=source_key,owner=11,generation=GEN,scope_sha=source_scope,
            route_map_sha=source_route_sha,pins=PINS,proof_epoch=EPOCH,expires_at=v2.stamp(observation["observed_at"])+timedelta(minutes=5))
    pki=certificates(tmp_path/"pki")
    def server_context():return tls_server.context(True,pki/"client-ca.crt",pki/"server.crt",pki/"server.key")
    client_ctx=client_context(pki);server_pin=fingerprint(pki,"server");client_pin=fingerprint(pki)
    ack_file=tmp_path/"v2-storage-ack.sqlite"
    def pull(db,server,now,*,ctx=client_ctx,pin=server_pin,authorized=True):
        return mtls.pull_store(db,server.server_port,ctx,pin,source_key=source_key,ack_key=ack_key,
            seal=seal,seal_sig=seal_sig,seal_key=seal_key,expected_pins=PINS,mapping=MAP,stable_key=KEY,
            privacy_key=PRIV,sign_key=SIGN,owner=11,generation=GEN,expected_scope=source_scope,
            route_map=ROUTES,expected_route_map_sha=source_route_sha,proof_epoch=EPOCH,grant_from=GRANT,
            grant_until=UNTIL,boundary=BOUNDARY,now=now,source_authorized=authorized)
    def counts(db):
        with db,db.cursor() as cur:
            cur.execute("SELECT "+",".join("(SELECT count(*) FROM wokker_vendor_v2."+k+")" for k in ("storage_receipt","full_source_receipt","source_witness","source_presence","observation","presence","claim","delivery_result")))
            return cur.fetchone()
    def view(db,now,**kw):
        return projection.read_owner_exceptions(db,"synthetic-owner",lambda s:11 if s=="synthetic-owner" else 12,
            b"r"*32,seal,seal_sig,seal_key,now,**kw)
    def claim(db,sha,review,now):
        return v2.claim(db,sha,review,"b",routes[1],now,seal,seal_sig,seal_key,
                        policy_approved=True,independently_verified=True,provider_healthy=True)
    operator=runtime=None
    try:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE postgres LOGIN CREATEROLE BYPASSRLS PASSWORD {}").format(sql.Literal(op_password)))
            cur.execute("ALTER DATABASE postgres OWNER TO postgres")
            cur.execute("CREATE SCHEMA legacy_fixture")
            cur.execute("REVOKE ALL ON SCHEMA legacy_fixture FROM PUBLIC")
            cur.execute("CREATE TABLE legacy_fixture.history(id text PRIMARY KEY,state text,receipt text)")
            cur.execute("INSERT INTO legacy_fixture.history VALUES(%s,'unconfirmed','exact-v1-original')",(legacy_id,))
        operator=connect("postgres",op_password);operator.autocommit=True
        with operator.cursor() as cur:cur.execute(SQL)
        with admin.cursor() as cur:
            cur.execute(sql.SQL("ALTER ROLE wokker_vendor_v2_runtime PASSWORD {}").format(sql.Literal(rt_password)))
            cur.execute("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='wokker_vendor_v2' AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
                AND NOT has_any_column_privilege('wokker_vendor_v2_runtime',c.oid,'UPDATE')
                AND NOT has_table_privilege('wokker_vendor_v2_runtime',c.oid,'DELETE,TRUNCATE,TRIGGER,REFERENCES')""")
            assert cur.fetchone()==(12,)
        runtime=connect("wokker_vendor_v2_runtime",rt_password)
        items1=[partial.evidence(r[2],t(-30),AT,"Синтетический комментарий"),
                partial.evidence(r[3],t(-25),AT,reason="scan_budget"),partial.evidence(r[5],t(-90),AT,None)]
        p=contract(obs,items1,{},NOW)
        assert not p["storage_ack"] and not p["delivery_ready"] and p["unqualified_count"]==3
        with pytest.raises(v2.Reject):store(runtime,p,NOW) # schema installed, no scope/authority seeded
        with operator.cursor() as cur:
            cur.execute("BEGIN; GRANT wokker_vendor_v2_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres; SET LOCAL ROLE wokker_vendor_v2_storage")
            cur.execute("INSERT INTO wokker_vendor_v2.control VALUES(true,%s,%s,%s,%s,%s,%s,%s)",(11,GEN,source_scope,routes_sha,v2.digest(seal),BOUNDARY,UNTIL))
            cur.executemany("INSERT INTO wokker_vendor_v2.route VALUES(%(route_key)s,%(revision)s,%(chat_id)s,%(topic_id)s)",routes)
            cur.execute("INSERT INTO wokker_vendor_v2.source_authority VALUES(true,%s,%s,%s,%s,%s,%s)",(*PINS,EPOCH,source_route_sha,hashlib.sha256(SIGN).hexdigest()))
            cur.executemany("INSERT INTO wokker_vendor_v2.source_route VALUES(%s,%s,%s)",[(k,x["route_key"],x["revision"]) for k,x in sorted(ROUTES.items())])
            cur.execute("RESET ROLE; REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres; COMMIT;")
        # No legacy access and no direct synthetic ingest in full source mode.
        with pytest.raises(psycopg2.Error):
            with runtime,runtime.cursor() as cur:cur.execute("SELECT * FROM legacy_fixture.history")
        direct={"version":2,"owner_id":11,"generation":GEN,"scope_sha":source_scope,"route_sha":routes_sha,
                "observed_at":AT.isoformat(),"expires_at":t(300).isoformat(),"complete":True,"rows":[{}]}
        with pytest.raises(v2.Reject):
            v2.ingest(runtime,direct,v2.signed(SIGN,"vendor-v2-source-packet",direct),SIGN,seal,seal_sig,seal_key,NOW)
        with pytest.raises(v2.Reject):
            storage.ingest_full(runtime,p["packet"],"0"*64,SIGN,seal,seal_sig,seal_key,NOW)
        assert counts(runtime)==(0,0,0,0,0,0,0,0)
        lease1=lease(obs,items1);slot=mtls.SourceSlot(ack_file,lease1,source_key,ack_key,lambda:NOW)
        with mtls.serve(slot,server_context(),client_pin) as server:
            for opts in ({"ctx":client_context(pki,client="other")},{"pin":"0"*64},{"authorized":False}):
                with pytest.raises(mtls.TransportRejected):pull(runtime,server,NOW,**opts)
            assert counts(runtime)==(0,0,0,0,0,0,0,0) and slot.receipts()==[]
            # Committed DB and source receipt; response lost before client
            # sees it. A new connection must reuse exactly the old storage SHA.
            server.drop_after_ack=True
            with pytest.raises(mtls.TransportRejected):pull(runtime,server,NOW)
            assert counts(runtime)==(1,1,5,5,2,2,0,0) and len(slot.receipts())==1
        slot=mtls.SourceSlot(ack_file,lease1,source_key,ack_key,lambda:NOW)
        with mtls.serve(slot,server_context(),client_pin) as server:
            ack=pull(runtime,server,NOW)
            assert ack==("ACK_STORAGE_V2",v2.digest(p["packet"]))
            assert pull(runtime,server,NOW)==ack and len(slot.receipts())==1
            # The legacy ACK URL is not accepted by this listener.
            import http.client
            conn=http.client.HTTPSConnection("127.0.0.1",server.server_port,context=client_ctx,timeout=4)
            try:
                conn.request("POST",wire.ACK_PATH,body=b"{}",headers={"Content-Type":"application/json"})
                assert conn.getresponse().status==404
            finally:conn.close()
        assert counts(runtime)==(1,1,5,5,2,2,0,0)
        with runtime,runtime.cursor() as cur:
            cur.execute("SELECT legacy_matches,qualified_count,unqualified_count FROM wokker_vendor_v2.full_source_receipt")
            assert cur.fetchone()==(1,2,3)
            cur.execute("SELECT count(*) FROM wokker_vendor_v2.source_witness WHERE review_hash=%s",(legacy_id,))
            assert cur.fetchone()==(0,)
            cur.execute("SELECT marker_first_seen,marker_state FROM wokker_vendor_v2.source_presence WHERE review_hash=%s",(ident(r[4]),))
            assert cur.fetchone()==(None,None)
            cur.execute("SELECT row_to_json(w)::text FROM wokker_vendor_v2.source_witness w")
            dumped=json.dumps(cur.fetchall(),ensure_ascii=False)
            assert all(x["visible_order_number"] not in dumped and x["source_key"] not in dumped for x in r)
            assert "Синтетический комментарий" not in dumped
        owner=view(runtime,NOW)
        assert owner["total"]==5 and not owner["short_order_available"] and not owner["manual_claim_allowed"]
        assert sum(x["state"]=="unqualified_witness" for x in owner["rows"])==3
        assert all(x["first_seen"] is None and x["stored_observed_at"]==AT.isoformat() for x in owner["rows"] if x["state"]=="unqualified_witness")
        assert all(x["restaurant_key"] in MAP and not x["manual_claim_allowed"] for x in owner["rows"])
        assert all("short_order_ref" not in x and "review_hash" not in x for x in owner["rows"])
        for x in (r[4],r[3],r[5],r[0]):
            with pytest.raises(v2.Reject):claim(runtime,ack[1],ident(x),t(6))
        ticket=claim(runtime,ack[1],ident(r[2]),t(6))
        assert v2.record_outcome(runtime,ident(r[2]),ticket,{"chat_id":-10002,"topic_id":8,"message_id":88},t(7),seal,seal_sig,seal_key,provider_response_verified=True)=="confirmed"
        # Later exact marker qualifies the original same witness, no duplicate,
        # no guessed first_seen, no change to the original source receipt.
        obs2=observe(t(30));r2=obs2["rows"]
        known={x["review_hash"]:x["witness_sha"] for x in p["packet"]["witnesses"] if x["classification"]!="legacy_match"}
        items2=[partial.evidence(r2[2],t(-30),t(30),"Синтетический комментарий"),
                partial.evidence(r2[3],t(-25),t(30),reason="scan_budget"),
                partial.evidence(r2[4],AT,t(30),None),partial.evidence(r2[5],t(-90),t(30),None)]
        p2=contract(obs2,items2,known,t(35))
        slot2=mtls.SourceSlot(ack_file,lease(obs2,items2),source_key,ack_key,lambda:t(35))
        with mtls.serve(slot2,server_context(),client_pin) as server:
            ack2=pull(runtime,server,t(35))
        assert ack2!=ack and ack2==("ACK_STORAGE_V2",v2.digest(p2["packet"])) and len(slot2.receipts())==2
        assert counts(runtime)==(2,2,5,10,3,5,1,1)
        with runtime,runtime.cursor() as cur:
            cur.execute("SELECT first_seen FROM wokker_vendor_v2.observation WHERE review_hash=%s",(ident(r[4]),))
            assert cur.fetchone()==(AT,)
            cur.execute("SELECT stored_observed_at FROM wokker_vendor_v2.source_witness WHERE review_hash=%s",(ident(r[4]),))
            assert cur.fetchone()==(AT,)
            cur.execute("SELECT legacy_matches,qualified_count,unqualified_count FROM wokker_vendor_v2.full_source_receipt WHERE snapshot_sha=%s",(ack[1],))
            assert cur.fetchone()==(1,2,3)
            cur.execute("SELECT legacy_matches,qualified_count,unqualified_count FROM wokker_vendor_v2.full_source_receipt WHERE snapshot_sha=%s",(ack2[1],))
            assert cur.fetchone()==(1,3,2)
        owner2=view(runtime,t(35),include_confirmed=True)
        assert owner2["total"]==5 and sum(x["state"]=="unqualified_witness" for x in owner2["rows"])==2 and sum(x["state"]=="confirmed" for x in owner2["rows"])==1
        with pytest.raises(v2.Reject):claim(runtime,ack2[1],ident(r[2]),t(36))
        ticket2=claim(runtime,ack2[1],ident(r[4]),t(36));assert ticket2
        # The second independently claimed observation may become unknown;
        # never infer delivery or retry from a storage ACK.
        assert counts(runtime)==(2,2,5,10,3,5,2,1)
        with pytest.raises(v2.Reject):claim(runtime,ack2[1],ident(r[4]),t(37))
        before=counts(runtime)
        tamper=copy.deepcopy(p2["packet"]);tamper["observed_at"]=t(50).isoformat();tamper["expires_at"]=t(350).isoformat()
        tamper["source_snapshot_sha"]=h("changed")
        next(x for x in tamper["witnesses"] if x["review_hash"]==ident(r[4]))["short_order_ref"]=h("different-ref")
        with pytest.raises(v2.Reject):
            storage.ingest_full(runtime,tamper,v2.signed(SIGN,"vendor-v2-source-contract-lab",tamper),SIGN,seal,seal_sig,seal_key,t(55))
        with pytest.raises(v2.Reject):
            storage.ingest_full(runtime,p2["packet"],v2.signed(b"x"*32,"vendor-v2-source-contract-lab",p2["packet"]),b"x"*32,seal,seal_sig,seal_key,t(35))
        monkeypatch.setattr(v2,"MAX_RECEIPTS",2)
        obs3=observe(t(60),extra=True);r3=obs3["rows"]
        new=contract(obs3,[partial.evidence(r3[-1],t(55),t(60),None)],known,t(65))
        with pytest.raises(v2.Reject):store(runtime,new,t(65))
        assert counts(runtime)==before
        monkeypatch.setattr(v2,"MAX_RECEIPTS",200000)
        # Storage remains independent with an unresolved claim. The B lane
        # keeps its unknown/attempted state and never retries. The new witness
        # is durable and visible, not sent merely because source storage ACKs.
        final_items=[partial.evidence(r3[-1],t(55),t(60),None)]
        slot3=mtls.SourceSlot(ack_file,lease(obs3,final_items),source_key,ack_key,lambda:t(65))
        with mtls.serve(slot3,server_context(),client_pin) as server:
            ack3=pull(runtime,server,t(65))
        assert ack3[0]=="ACK_STORAGE_V2" and len(slot3.receipts())==3
        assert counts(runtime)==(3,3,6,16,4,6,2,1)
        with pytest.raises(v2.Reject):claim(runtime,ack3[1],ident(r3[-1]),t(66))
        owner3=view(runtime,t(65))
        assert owner3["total"]==5 and sum(x["state"]=="attempted" for x in owner3["rows"])==1
        assert sum(x["state"]=="unqualified_witness" for x in owner3["rows"])==2 and all(not x["manual_claim_allowed"] for x in owner3["rows"])
        # Optional CI-only synthetic owner-view fixture, never real data.
        out=os.getenv("VENDOR_V2_STAGE_PREVIEW_OUT")
        if out:
            target=Path(out)
            assert target.name=="projection-data.js"
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text("window.V2ProjectionFixture="+json.dumps(owner3,ensure_ascii=True,separators=(",",":"))+";\n")
        with admin.cursor() as cur:
            cur.execute("SELECT * FROM legacy_fixture.history")
            assert cur.fetchall()==[(legacy_id,"unconfirmed","exact-v1-original")]
    finally:
        if runtime is not None:runtime.close()
        if operator is not None:operator.close()
        admin.close()
