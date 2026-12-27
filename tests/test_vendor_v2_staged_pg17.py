"""Actual isolated PG17 staged Vendor V2 proof; no production/V1/source access."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
from uuid import uuid4

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
import pytest

from labs import vendor_v2_protocol as v2
from labs import vendor_v2_exception_projection as projection

DSN=os.getenv("VENDOR_V2_STAGE_TEST_DSN")
ROOT=Path(__file__).resolve().parents[1]
SQL=(ROOT/"docs/sql/wokker-vendor-v2-staged-lab.sql").read_text()


@pytest.mark.skipif(not DSN,reason="dedicated isolated PG17 stage only")
def test_pg17_separate_receipts_and_immutable_claims(monkeypatch):
    cfg=parse_dsn(DSN)
    assert cfg["host"]=="127.0.0.1" and cfg["dbname"]=="postgres" and cfg["user"]=="v2_stage_bootstrap"
    admin=psycopg2.connect(DSN);admin.autocommit=True
    assert 170000<=admin.server_version<180000
    op_password=secrets.token_urlsafe(24);rt_password=secrets.token_urlsafe(24)
    def connect(user,password):
        return psycopg2.connect(host="127.0.0.1",port=5432,dbname="postgres",user=user,password=password,connect_timeout=3)
    operator=runtime=None
    def h(s):return v2.digest(["synthetic",s])
    tz=timezone.utc;boundary=datetime(2026,12,27,12,tzinfo=tz)
    generation=str(uuid4());route_a=str(uuid4());route_b=str(uuid4());route_c=str(uuid4())
    routes=[{"route_key":"a","revision":route_a,"chat_id":-10001,"topic_id":7},{"route_key":"b","revision":route_b,"chat_id":-10002,"topic_id":8},{"route_key":"c","revision":route_c,"chat_id":-10003,"topic_id":9}]
    by_route={r["route_key"]:r for r in routes};scope_sha=h("scope");route_sha=v2.digest(routes)
    legacy_unknown=h("legacy-unknown");legacy_sent=h("legacy-sent")
    seal_key=b"s"*32;source_key=b"p"*32
    legacy_rows=[(legacy_unknown,"a","unconfirmed","v1-receipt-original"),(legacy_sent,"b","sent","v1-sent-original")]
    seal={"owner_id":11,"generation":generation,"scope_sha":scope_sha,"route_sha":route_sha,"boundary":boundary.isoformat(),
          "old_receipt_commitment":h("original-v1-receipt"),"occupied":sorted([
              [legacy_unknown,v2.digest([legacy_unknown,"a",route_a,5,"2026-12-27"])],
              [legacy_sent,v2.digest([legacy_sent,"b",route_b,5,"2026-12-27"])]
          ]),"blocked_routes":["a"]}
    seal_sig=v2.signed(seal_key,"vendor-v2-legacy-seal",seal)
    def t(s):return boundary+timedelta(seconds=s)
    def row(ident,route,first=1,rating=5,proof="absent",checked=10):
        return {"review_hash":ident,"route_key":route,"revision":by_route[route]["revision"],"rating":rating,
                "display_day":"2026-12-27","first_seen":t(first).isoformat(),"proof_sha":h("proof-"+ident),
                "proof_state":proof,"checked_at":t(checked).isoformat()}
    def packet(rows,at=10,**override):
        return {"version":2,"owner_id":11,"generation":generation,"scope_sha":scope_sha,"route_sha":route_sha,
                "observed_at":t(at).isoformat(),"expires_at":t(at+300).isoformat(),"complete":True,"rows":rows,**override}
    def ingest(db,p,now=None,legacy=seal,signature=seal_sig):
        return v2.ingest(db,p,v2.signed(source_key,"vendor-v2-source-packet",p),source_key,legacy,signature,seal_key,now or t(10))
    def claim(db,sha,ident,route,now=None,**override):
        args={"policy_approved":True,"independently_verified":True,"provider_healthy":True,**override}
        return v2.claim(db,sha,ident,route,by_route[route],now or t(11),seal,seal_sig,seal_key,**args)
    def state(db,ident):
        with db,db.cursor() as cur:
            cur.execute("SELECT a.review_hash,d.state,d.message_id FROM wokker_vendor_v2.observation o LEFT JOIN wokker_vendor_v2.claim a USING(review_hash) LEFT JOIN wokker_vendor_v2.delivery_result d USING(review_hash) WHERE o.review_hash=%s",(ident,))
            return cur.fetchone()
    def counts(db):
        with db,db.cursor() as cur:
            cur.execute("SELECT (SELECT count(*) FROM wokker_vendor_v2.storage_receipt),(SELECT count(*) FROM wokker_vendor_v2.observation),(SELECT count(*) FROM wokker_vendor_v2.claim),(SELECT count(*) FROM wokker_vendor_v2.delivery_result)")
            return cur.fetchone()
    try:
        # Non-super PG17 operator and synthetic legacy witness, never actual V1.
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE postgres LOGIN CREATEROLE BYPASSRLS PASSWORD {}").format(sql.Literal(op_password)))
            cur.execute("ALTER DATABASE postgres OWNER TO postgres")
            cur.execute("CREATE SCHEMA legacy_fixture")
            cur.execute("REVOKE ALL ON SCHEMA legacy_fixture FROM PUBLIC")
            cur.execute("CREATE TABLE legacy_fixture.history(id text PRIMARY KEY,route text,state text,receipt text)")
            cur.executemany("INSERT INTO legacy_fixture.history VALUES(%s,%s,%s,%s)",legacy_rows)
        operator=connect("postgres",op_password);operator.autocommit=True
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):cur.execute(SQL)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(SQL.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        with admin.cursor() as cur:
            cur.execute("SELECT to_regnamespace('wokker_vendor_v2'),count(*) FROM pg_roles WHERE rolname IN ('wokker_vendor_v2_storage','wokker_vendor_v2_runtime','wokker_vendor_v2_reader')")
            assert cur.fetchone()==(None,0)
        with operator.cursor() as cur:
            cur.execute(SQL)
            with pytest.raises(psycopg2.Error,match="unexpected existing"):cur.execute(SQL)
            cur.execute("ROLLBACK")
        with admin.cursor() as cur:
            cur.execute(sql.SQL("ALTER ROLE wokker_vendor_v2_runtime PASSWORD {}").format(sql.Literal(rt_password)))
            cur.execute("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='wokker_vendor_v2' AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
                AND NOT has_any_column_privilege('wokker_vendor_v2_runtime',c.oid,'UPDATE')
                AND NOT has_table_privilege('wokker_vendor_v2_runtime',c.oid,'DELETE,TRUNCATE,TRIGGER,REFERENCES')""")
            assert cur.fetchone()==(12,)
            cur.execute("""SELECT count(*) FROM pg_roles WHERE rolname='wokker_vendor_v2_runtime' AND NOT rolsuper
                AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolbypassrls AND NOT rolinherit""")
            assert cur.fetchone()==(1,)
            cur.execute("SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='wokker_vendor_v2_runtime'")
            assert cur.fetchone()==(0,)
        runtime=connect("wokker_vendor_v2_runtime",rt_password)
        p=packet([row(h("one"),"b")])
        with pytest.raises(v2.Reject):ingest(runtime,p)  # schema present is not active
        with pytest.raises(psycopg2.Error):
            with runtime,runtime.cursor() as cur:cur.execute("SELECT * FROM legacy_fixture.history")
        # Explicit isolated operator seed; runtime has no scope write permission.
        with operator.cursor() as cur:
            cur.execute("BEGIN; GRANT wokker_vendor_v2_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres; SET LOCAL ROLE wokker_vendor_v2_storage")
            cur.execute("INSERT INTO wokker_vendor_v2.control VALUES(true,%s,%s,%s,%s,%s,%s,%s)",
                        (11,generation,scope_sha,route_sha,v2.digest(seal),boundary,t(1000)))
            cur.executemany("INSERT INTO wokker_vendor_v2.route VALUES(%(route_key)s,%(revision)s,%(chat_id)s,%(topic_id)s)",routes)
            cur.execute("RESET ROLE; REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres; COMMIT;")
        one,two,three,four,five=map(h,("one","two","three","four","five"))
        full=[row(legacy_unknown,"a",first=-5),row(legacy_sent,"b",first=-5),row(one,"a"),row(two,"b")]
        p=packet(full)
        # Exact sealed lineage, source proof, monotonic generation, completeness.
        for bad in (packet(full,complete=False),packet(full,generation=str(uuid4())),packet(full,owner_id=12),
                    packet([row(legacy_unknown,"a",rating=4)]),packet([row(h("pre-boundary"),"b",first=-1)])):
            with pytest.raises(v2.Reject):ingest(runtime,bad)
        with pytest.raises(v2.Reject):
            ingest(runtime,p,legacy=dict(seal,blocked_routes=[]),signature=seal_sig)
        with pytest.raises(v2.Reject):
            v2.ingest(runtime,p,"f"*64,source_key,seal,seal_sig,seal_key,t(10))
        assert counts(runtime)==(0,0,0,0)
        ack=ingest(runtime,p)
        assert ack[0]=="ACK_STORAGE_V2" and ingest(runtime,p)==ack and counts(runtime)==(1,2,0,0)
        with runtime,runtime.cursor() as cur:
            cur.execute("SELECT legacy_matches,visible_total FROM wokker_vendor_v2.storage_receipt")
            assert cur.fetchone()==(2,4)
        selector_key=b"r"*32
        def owner_verify(session):return 11 if session=="synthetic-owner" else 12
        def view(now=t(11),session="synthetic-owner",verify=owner_verify,**opts):
            return projection.read_owner_exceptions(runtime,session,verify,selector_key,seal,seal_sig,seal_key,now,**opts)
        before_projection=counts(runtime)
        initial_view=view()
        assert initial_view["staged_read_only"] and not initial_view["manual_claim_allowed"] and not initial_view["restaurant_order_data_available"]
        assert initial_view["total"]==2 and all(x["state"]=="pending_unclaimed" for x in initial_view["rows"])
        assert {x["reason"] for x in initial_view["rows"]}=={"legacy_lane_unresolved_or_untransferred","restaurant_order_evidence_missing"}
        assert all(not x["manual_claim_allowed"] and not x["never_retry"] for x in initial_view["rows"])
        assert all("review_hash" not in x and "snapshot_sha" not in x and "receipt" not in x and "restaurant" not in x and "order_number" not in x for x in initial_view["rows"])
        assert view(route="b")["total"]==1 and view(limit=1)["truncated"] is True
        with pytest.raises(v2.Reject):view(session="other")
        with pytest.raises(v2.Reject):view(route="outside")
        with pytest.raises(v2.Reject):view(state="confirmed")
        changed_actor=iter([11,12])
        with pytest.raises(v2.Reject):view(verify=lambda _:next(changed_actor))
        assert counts(runtime)==before_projection
        with pytest.raises(v2.Reject):claim(runtime,ack[1],one,"a")
        for override in ({"provider_healthy":False},{"policy_approved":False},{"independently_verified":False}):
            with pytest.raises(v2.Reject):claim(runtime,ack[1],two,"b",**override)
        with pytest.raises(v2.Reject):claim(runtime,ack[1],two,"b",now=t(236))
        # Two real independent runtime connections, concurrent claim race.
        def race():
            db=connect("wokker_vendor_v2_runtime",rt_password)
            try:
                try:return claim(db,ack[1],two,"b")
                except v2.Reject:return None
            finally:db.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            tickets=list(pool.map(lambda _:race(),range(2)))
        assert sum(x is not None for x in tickets)==1 and counts(runtime)==(1,2,1,0)
        ticket=next(x for x in tickets if x)
        # Exact synthetic provider response stored separately. No fake delivery.
        assert v2.record_outcome(runtime,two,ticket,{"chat_id":-10002,"topic_id":8,"message_id":51},t(12),seal,seal_sig,seal_key,provider_response_verified=True)=="confirmed"
        assert state(runtime,two)==(two,"confirmed",51)
        with pytest.raises(v2.Reject):v2.record_outcome(runtime,two,ticket,{"chat_id":-10002,"topic_id":8,"message_id":51},t(13),seal,seal_sig,seal_key,provider_response_verified=True)
        with pytest.raises(v2.Reject):claim(runtime,ack[1],two,"b")
        # A fresh packet contains previous and new exact identities.
        with pytest.raises(v2.Reject):ingest(runtime,packet([row(two,"b",rating=4,checked=20)],at=20),t(20))
        next_p=packet([row(two,"b",checked=20),row(three,"b",first=15,checked=20)],at=20)
        next_ack=ingest(runtime,next_p,t(20))
        # Claim then crash after a hypothetical provider response but before
        # recording it: no receipt persisted. New worker cannot get ticket.
        lost=claim(runtime,next_ack[1],three,"b",now=t(21));assert lost
        runtime.close();runtime=connect("wokker_vendor_v2_runtime",rt_password)
        assert state(runtime,three)==(three,None,None)
        with pytest.raises(v2.Reject):
            v2.record_outcome(runtime,three,"not-the-ticket",{"chat_id":-10002,"topic_id":8,"message_id":52},t(22),seal,seal_sig,seal_key,provider_response_verified=True)
        with pytest.raises(v2.Reject):
            v2.record_outcome(runtime,three,lost,{"chat_id":-10002,"topic_id":8,"message_id":52},t(97),seal,seal_sig,seal_key,provider_response_verified=True)
        assert state(runtime,three)==(three,None,None)
        del lost
        new_p=packet([row(three,"b",first=15,checked=30),row(four,"b",first=25,checked=30),row(five,"c",first=25,checked=30)],at=30)
        new_ack=ingest(runtime,new_p,t(30));assert new_ack[0]=="ACK_STORAGE_V2"
        for ident in (three,four):
            with pytest.raises(v2.Reject):claim(runtime,new_ack[1],ident,"b",now=t(31))
        # Third synthetic lane independently progresses; wrong provider route
        # is durable unconfirmed, not a positive delivery receipt.
        third_ticket=claim(runtime,new_ack[1],five,"c",now=t(31))
        assert v2.record_outcome(runtime,five,third_ticket,{"chat_id":-10002,"topic_id":8,"message_id":53},t(32),seal,seal_sig,seal_key,provider_response_verified=True)=="unconfirmed"
        assert state(runtime,five)==(five,"unconfirmed",None)
        with pytest.raises(v2.Reject):claim(runtime,new_ack[1],five,"c",now=t(33))
        assert counts(runtime)==(3,5,3,2)
        aggregate=v2.exception_counts(runtime,seal,seal_sig,seal_key,t(33))
        assert aggregate==[{"route_key":"a","pending":1,"attempted":0,"unconfirmed":0,"confirmed":0,"legacy_lane_block":True},
                           {"route_key":"b","pending":1,"attempted":1,"unconfirmed":0,"confirmed":1,"legacy_lane_block":False},
                           {"route_key":"c","pending":0,"attempted":0,"unconfirmed":1,"confirmed":0,"legacy_lane_block":False}]
        all_rows=view(now=t(33),include_confirmed=True)
        assert all_rows["total"]==5 and {x["state"] for x in all_rows["rows"]}=={"pending_unclaimed","attempted","unconfirmed","confirmed"}
        assert view(now=t(33))["total"]==4 and view(now=t(33),state="unconfirmed")["total"]==1
        assert view(now=t(33),state="confirmed",include_confirmed=True)["total"]==1
        assert len({x["review_ref"] for x in all_rows["rows"]})==5
        for x in all_rows["rows"]:
            assert not x["manual_claim_allowed"]
            if x["state"] in ("attempted","unconfirmed","confirmed"):assert x["never_retry"]
        # Expired source authority does not hide unresolved history; no action.
        expired=view(now=t(1001),include_confirmed=True)
        assert expired["source_permission_active"] is False and expired["total"]==5
        assert all(not x["manual_claim_allowed"] for x in expired["rows"])
        assert counts(runtime)==(3,5,3,2)
        # Missing current presence, stale/capacity conflict and revocation
        # never create claims or partial receipts.
        with pytest.raises(v2.Reject):ingest(runtime,packet([row(two,"b",checked=30)],at=30),t(30))
        monkeypatch.setattr(v2,"MAX_RECEIPTS",3)
        with pytest.raises(v2.Reject):ingest(runtime,packet([row(four,"b",first=25,checked=40)],at=40),t(40))
        assert counts(runtime)==(3,5,3,2)
        with pytest.raises(psycopg2.Error):
            with runtime,runtime.cursor() as cur:cur.execute("UPDATE wokker_vendor_v2.claim SET claimed_at=clock_timestamp()")
        with pytest.raises(psycopg2.Error):
            with runtime,runtime.cursor() as cur:cur.execute("DELETE FROM wokker_vendor_v2.delivery_result")
        with admin.cursor() as cur:
            cur.execute("SELECT * FROM legacy_fixture.history ORDER BY id")
            assert cur.fetchall()==sorted(legacy_rows)
    finally:
        if runtime is not None:runtime.close()
        if operator is not None:operator.close()
        admin.close()
