"""One real #977 synthetic qualification, then actual #914 PG17 publication, never a second provider call."""
import base64
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
import socket
import sys
import time
from unittest.mock import patch
from uuid import uuid4

import psycopg2
from contract import DB,PATHS,load
from qualifier import qualify
from test_qualification import Qualification,VALUES,local_provider,query,Q,SOCKET,PORT
from publisher import Publisher,Pins,QUALIFIER,canonical,digest,pairdays
from utils.modular_iiko_kernel import _normalize

DEST="wokker_iiko_kernel_fixture"
K="wokker_iiko_kernel_lab."
P="wokker_iiko_publish_lab."
WRITER="wokker_iiko_qualification_publisher"
READER="wokker_iiko_kernel_sales"
WITNESS="wokker_qualification_witness"

def connect(database,user):
    return psycopg2.connect(host=SOCKET,port=PORT,dbname=database,user=user,connect_timeout=3,
                           passfile="/dev/null",gssencmode="disable")
def sql(database,statement,args=(),user="postgres",readonly=False):
    conn=connect(database,user)
    try:
        if readonly:conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
        with conn,conn.cursor() as cur:
            cur.execute(statement,args) if args else cur.execute(statement)
            return cur.fetchall() if cur.description else None
    finally:conn.close()

def witness(arm,raw):
    # Synthetic operator separately creates a minimal read-only witness after
    # successful qualification. Do NOT modify #977 live gate ACL automatically.
    query(f"""CREATE ROLE {WITNESS} LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION;
        REVOKE ALL ON DATABASE {DB} FROM PUBLIC;
        GRANT CONNECT ON DATABASE {DB} TO {WITNESS},wokker_iiko_gate_runtime;
        SET ROLE wokker_iiko_gate_owner;
        CREATE VIEW {Q}qualification_account_proof WITH (security_barrier=true) AS
           SELECT account,revision,active,owner IS NULL AND request IS NULL AND lease_until IS NULL AS released,held,observed_at
           FROM {Q}account;
        CREATE VIEW {Q}qualification_attempt_proof WITH (security_barrier=true) AS
           SELECT account,request,owner,lane,method,state,limited_recorded FROM {Q}attempt;
        GRANT USAGE ON SCHEMA wokker_iiko_admission TO {WITNESS};
        GRANT SELECT ON {Q}qualification_account_proof,{Q}qualification_attempt_proof TO {WITNESS};
        RESET ROLE;""")
    conn=connect(DB,WITNESS)
    try:
        conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
        with conn,conn.cursor() as cur:
            cur.execute("SELECT current_database(),session_user,current_user,current_setting('transaction_read_only')")
            assert cur.fetchone()==(DB,WITNESS,WITNESS,"on")
            cur.execute(f"SELECT account::text,revision::text,active,released,held,observed_at FROM {Q}qualification_account_proof")
            account,revision,active,released,held,finished=cur.fetchone()
            assert (account,revision,active,released,held)==(str(arm.scope.account),str(arm.scope.revision),True,True,False)
            assert cur.fetchone() is None
            cur.execute(f"SELECT request::text,owner::text,lane,method,state,limited_recorded FROM {Q}qualification_attempt_proof WHERE account=%s ORDER BY request::text",(account,))
            attempts=[dict(zip(("request","owner","lane","method","state","limited_recorded"),v)) for v in cur.fetchall()]
            assert len(attempts)==6
    finally:conn.close()
    arm_doc=json.loads(arm.path.read_bytes());capture=digest(raw)
    ledger=dict(format="SYNTHETIC_INDEPENDENT_QUALIFICATION_LEDGER_V1",qualifier_sha=QUALIFIER,
                arm_sha256=arm.pin,candidate_sha256=capture,gate_sha256=arm_doc["gate"]["sha256"],
                gate_database_oid=arm.db_oid,account=account,revision=revision,
                finished_at=finished.astimezone(timezone.utc).isoformat(),active=active,owner_released=released,held=held,
                attempts=attempts,custody_evidence_sha256=digest(canonical({"test_witness":"same successful staged fixture", "candidate":capture,"arm":arm.pin})))
    return canonical(ledger)

def approve(candidate,ledger):
    c=json.loads(candidate);now=datetime.now(timezone.utc)
    return canonical(dict(format="SYNTHETIC_PUBLICATION_APPROVAL_V1",qualifier_sha=QUALIFIER,candidate_sha256=digest(candidate),
         ledger_sha256=digest(ledger),**{k:c[k] for k in ("arm_sha256","account","revision","restaurant","mapping","department","observed_at")},
         day_digests={day:rows["sha256"] for day,rows in c["days"].items()},
         approved_at=now.isoformat(),expires_at=(now+timedelta(minutes=3)).isoformat(),
         approved=True,one_shot=True,evidence_sha256=digest(b"independent synthetic publication authorization only")))

def provision(arm):
    conn=connect(DB,"postgres")
    try:
        conn.autocommit=True
        with conn.cursor() as cur:
            cur.execute("CREATE DATABASE wokker_iiko_kernel_fixture")
            cur.execute("REVOKE ALL ON DATABASE postgres,template1 FROM PUBLIC")
    finally:conn.close()
    sql(DEST,Path("kernel.sql").read_text())
    sql(DEST,Path("publish.sql").read_text())
    identity=(str(arm.scope.account),str(arm.scope.revision),arm.scope.restaurant,arm.scope.mapping)
    sql(DEST,"INSERT INTO "+K+"account(account,revision,active) VALUES(%s,%s,true)",identity[:2])
    sql(DEST,"INSERT INTO "+K+"plan(account,revision,restaurant,mapping,active) VALUES(%s,%s,%s,%s,true)",identity)
    sql(DEST,"INSERT INTO "+P+"approved_scope(account,revision,restaurant,mapping,department,active) VALUES(%s,%s,%s,%s,%s,true)",(*identity,arm.department))
    for role,db in ((WRITER,DB),(READER,DB),(WITNESS,DEST),("wokker_iiko_gate_runtime",DEST)):
        assert sql(DEST,"SELECT has_database_privilege(%s,%s,'CONNECT')",(role,db))==[(False,)]
    assert sql(DEST,"SELECT rolcanlogin FROM pg_roles WHERE rolname='wokker_iiko_kernel_writer'")==[(False,)]

def denied(database,user,statements):
    conn=connect(database,user)
    try:
        conn.autocommit=True
        with conn.cursor() as cur:
            cur.execute("SET default_transaction_read_only=off")
            for statement in statements:
                try:cur.execute(statement)
                except psycopg2.errors.InsufficientPrivilege:pass
                else:raise AssertionError("unexpected ACL permission")
    finally:conn.close()

def acl():
    denied(DEST,WRITER,["UPDATE "+K+"account SET held=false","UPDATE "+K+"account SET owner=NULL",
          "UPDATE "+K+"account SET not_before=clock_timestamp()","UPDATE "+K+"plan SET next_due=clock_timestamp()",
          "UPDATE "+P+"approved_scope SET active=true","DELETE FROM "+K+"snapshot","DELETE FROM "+P+"receipt",
          "UPDATE "+P+"observation SET generation=1","SET ROLE wokker_iiko_kernel_owner","CREATE TEMP TABLE illegal(i int)"])
    denied(DEST,READER,["SELECT * FROM "+K+"snapshot","SELECT * FROM "+P+"receipt","SELECT * FROM "+P+"observation",
          "UPDATE "+K+"publication SET generation=1","SET ROLE "+WRITER,"CREATE TEMP TABLE illegal(i int)"])
    denied(DB,WITNESS,["SELECT credential_fingerprint FROM "+Q+"account","SELECT * FROM "+Q+"attempt",
          "UPDATE "+Q+"account SET held=false","SET ROLE wokker_iiko_gate_owner","CREATE TEMP TABLE illegal(i int)"])

def inventory():
    def table(name):
        return sql(DEST,f"SELECT count(*),coalesce(md5(string_agg(xmin::text||to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text)),'') FROM {name} t")[0]
    return [table(name) for name in (K+"snapshot",K+"publication",P+"receipt",P+"observation",P+"content_provenance",P+"current_provenance")]

def reader_rows():
    return sql(DEST,"SELECT business_day::text,generation,observed_at,digest,freshness,observation_candidate_sha,content_candidate_sha,arm_sha,ledger_sha FROM "+P+"qualified_current ORDER BY business_day",user=READER,readonly=True)

def postcheck():
    data=json.loads(Path("publish-witness.json").read_bytes())
    # New process and restarted PG volume; verify actual persisted identities.
    rows=reader_rows()
    assert len(rows)==2 and all(r[1]==1 and r[4]=="stale" and r[5]==r[6]==data["candidate"] and r[7]==data["arm"] and r[8]==data["ledger"] for r in rows)
    assert [r[3] for r in rows]==data["days"]
    assert sql(DB,"SELECT count(*) FROM "+Q+"attempt")==[(6,)]
    assert [list(x) for x in inventory()]==data["inventory"]
    assert sql(DEST,"SELECT held FROM "+K+"account")==[(True,)]
    # These bytes are deliberately retained only by this synthetic CI witness.
    raw=tuple(base64.b64decode(value,validate=True) for value in data["synthetic_bytes"])
    pins=Pins(data["candidate"],data["ledger"],data["approval"])
    pub=Publisher(lambda:connect(DEST,WRITER),fixture_only=True,enabled=True)
    with patch.object(socket,"create_connection",side_effect=AssertionError("publisher must not connect HTTP")):
        assert pub.publish(*raw,pins)=="DUPLICATE_NOOP_NOT_REFRESHED"
    assert reader_rows()==rows and [list(x) for x in inventory()]==data["inventory"]
    assert sql(DB,"SELECT count(*) FROM "+Q+"attempt")==[(6,)]
    print("PERSISTENT_RESTART_DUPLICATE_LAST_GOOD_OK",flush=True)

def test():
    Qualification.setUpClass();case=Qualification("test_complete_real_gate_and_tls");case.setUp()
    try:
        arm=load(*case.arm())
        with local_provider(case.cert,case.key) as provider:
            candidate_sha=qualify(arm,dict(VALUES))
            assert provider.calls==list(PATHS) and not provider.bad_request
            candidate=(case.state/"candidate.json").read_bytes()
            assert candidate_sha==digest(candidate)
        # Provider context is now closed. No more physical/mock acquisition.
        ledger=witness(arm,candidate);approval=approve(candidate,ledger)
        pins=Pins(digest(candidate),digest(ledger),digest(approval))
        provision(arm);acl()
        pub=Publisher(lambda:connect(DEST,WRITER),fixture_only=True,enabled=True)
        assert Publisher(lambda: (_ for _ in ()).throw(AssertionError("connection"))).publish(candidate,ledger,approval,pins)=="OFF"
        def apply(c=candidate,l=ledger,a=approval,p=pins,expected="QUALIFIED_FIXTURE_PUBLISHED"):
            start=time.perf_counter()
            result=pub.publish(c,l,a,p)
            elapsed=round((time.perf_counter()-start)*1000,3)
            assert result==expected,(result,expected)
            return elapsed
        def malformed(mut_c=None,mut_l=None,mut_a=None,expected="HOLD_FIELDS"):
            c=json.loads(candidate)
            if mut_c:mut_c(c)
            raw=canonical(c);l=json.loads(ledger);l["candidate_sha256"]=digest(raw)
            if mut_l:mut_l(l)
            lr=canonical(l);a=json.loads(approve(raw,lr))
            if mut_a:mut_a(a)
            ar=canonical(a)
            apply(raw,lr,ar,Pins(digest(raw),digest(lr),digest(ar)),expected)
        empty=inventory()
        with patch.object(socket,"create_connection",side_effect=AssertionError("publisher must not connect HTTP")):
            apply(p=Pins("0"*64,pins.ledger,pins.approval),expected="HOLD_PIN_OR_SIZE")
            malformed(mut_l=lambda x:x["attempts"].pop(),expected="HOLD_LEDGER_COUNT")
            malformed(mut_l=lambda x:x["attempts"][0].update(state="uncertain"),expected="HOLD_LEDGER_COMPLETE")
            malformed(mut_l=lambda x:x["attempts"][0].update(method="/not-approved"),expected="HOLD_LEDGER_EXACT_METHODS")
            malformed(mut_l=lambda x:x.update(candidate_sha256="0"*64),expected="HOLD_LEDGER_BINDING")
            malformed(mut_a=lambda x:x.update(approved=False),expected="HOLD_PUBLISH_APPROVAL_BINDING")
            malformed(mut_a=lambda x:x.update(approved_at="2001-01-01T00:00:00+00:00",expires_at="2001-01-01T00:01:00+00:00"),expected="HOLD_PUBLISH_APPROVAL_TIME")
            stale_time=datetime.now(timezone.utc)-timedelta(minutes=20)
            def aged(x):
                values=[x["days"][d] for d in sorted(x["days"])]
                x["observed_at"]=stale_time.isoformat()
                x["days"]={d.isoformat():v for d,v in zip(pairdays(stale_time),values,strict=True)}
            malformed(mut_c=aged,mut_l=lambda x:x.update(finished_at=(stale_time-timedelta(seconds=1)).isoformat()),expected="HOLD_STALE_OR_MOSCOW_DAY")
            malformed(mut_c=lambda x:x["days"].pop(next(iter(x["days"]))),expected="HOLD_MOSCOW_DAYS")
            malformed(mut_c=lambda x:next(iter(x["days"].values()))["rows"][0].update(amount="777.00"),expected="HOLD_UNQUALIFIED_METRICS_OR_DIGEST")
            def unknown(x):
                day=next(iter(x["days"].values()));hour=day["rows"][0]["hour"]
                for r in day["rows"]:
                    if r["hour"]==hour:r.update(hour_checks=None,hour_discount=None,payment_checks=None)
                payload,h=_normalize(day["rows"]);day["rows"]=json.loads(payload);day["sha256"]=h
            malformed(mut_c=unknown,expected="HOLD_UNQUALIFIED_METRICS_OR_DIGEST")
            malformed(mut_c=lambda x:x.update(department=str(uuid4())),expected="HOLD_APPROVED_SCOPE")
            sql(DEST,"UPDATE "+K+"account SET owner=%s,claimed_at=clock_timestamp()",(str(uuid4()),))
            apply(expected="HOLD_ACCOUNT_BUSY_OR_HELD")
            sql(DEST,"UPDATE "+K+"account SET owner=NULL,claimed_at=NULL,version_count=8191")
            apply(expected="HOLD_ACCOUNT_BUDGET")
            sql(DEST,"UPDATE "+K+"account SET version_count=0")
            sql(DEST,"UPDATE "+K+"plan SET state='hold'")
            apply(expected="HOLD_PLAN_HOLD_OR_MAPPING")
            sql(DEST,"UPDATE "+K+"plan SET state='pending'")
            with patch("publisher.MAX_RECEIPTS",0):
                apply(expected="HOLD_RECEIPT_BUDGET")
            assert inventory()==empty
            print("QUALIFICATION_PROVENANCE_SCOPE_ATOMIC_NEGATIVES_OK",flush=True)
            cold=apply()
            rows=reader_rows();c=json.loads(candidate);expected_days=[c["days"][d]["sha256"] for d in sorted(c["days"])]
            assert len(rows)==2 and [r[3] for r in rows]==expected_days
            assert all(r[1]==1 and r[2].astimezone(timezone.utc).isoformat()==c["observed_at"] and r[4]=="fresh" and r[5]==r[6]==pins.candidate and
                       r[7]==c["arm_sha256"] and r[8]==pins.ledger for r in rows)
            # Actual source normalized content, not totals invented in publisher.
            projected=sql(DEST,"SELECT business_day::text,payload FROM "+P+"qualified_current ORDER BY business_day",user=READER,readonly=True)
            assert all(payload==c["days"][d]["rows"] for d,payload in projected)
            before=inventory()
            assert [v[0] for v in before]==[2,2,1,2,2,2]
            duplicate=apply(expected="DUPLICATE_NOOP_NOT_REFRESHED")
            assert inventory()==before and reader_rows()==rows
            # Same source acquisition/ledger cannot be repackaged as a new candidate.
            def changed(x):
                day=next(iter(x["days"].values()));day["rows"][0]["amount"]="777.00"
                payload,h=_normalize(day["rows"]);day["rows"]=json.loads(payload);day["sha256"]=h
            malformed(mut_c=changed,expected="HOLD_SOURCE_BATCH_REPLAY")
            assert inventory()==before
            print("COLD_DUPLICATE_PUBLICATION_OK cold_ms="+str(cold)+" duplicate_ms="+str(duplicate),flush=True)
            # Actual #914 last-good view marks same immutable version stale when
            # acquisition held. Publisher must never reset ownership/HOLD.
            sql(DEST,"UPDATE "+K+"account SET held=true")
            stale=reader_rows()
            assert len(stale)==2 and all(r[4]=="stale" for r in stale)
            assert [r[:4]+r[5:] for r in stale]==[r[:4]+r[5:] for r in rows]
            apply(expected="DUPLICATE_NOOP_NOT_REFRESHED")
            assert inventory()==before and reader_rows()==stale
            assert sql(DEST,"SELECT held FROM "+K+"account")==[(True,)]
        assert provider.calls==list(PATHS) and sql(DB,"SELECT count(*) FROM "+Q+"attempt")==[(6,)]
        witness_file=Path("publish-witness.json")
        witness_file.write_bytes(canonical(dict(candidate=pins.candidate,arm=c["arm_sha256"],ledger=pins.ledger,approval=pins.approval,
            days=expected_days,inventory=[list(x) for x in before],
            synthetic_bytes=[base64.b64encode(raw).decode() for raw in (candidate,ledger,approval)])))
        witness_file.chmod(0o600)
        print("EXACT_TWO_DAY_PUBLISH_LAST_GOOD_OK provider_calls_before=6 after=6; no second collector",flush=True)
    finally:case.doCleanups()

if __name__=="__main__":
    if sys.argv[1:]==["--postcheck"]:postcheck()
    elif sys.argv[1:]==["--synthetic"]:test()
    else:raise SystemExit("OFF")
