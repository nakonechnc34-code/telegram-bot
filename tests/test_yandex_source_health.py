"""Synthetic isolated PostgreSQL fixture; no real source or Telegram."""
import os
from pathlib import Path
from uuid import uuid4
import pytest
psycopg2=pytest.importorskip("psycopg2")
from psycopg2.extras import RealDictCursor
from utils import yandex_source_health as h

ROOT=Path(__file__).resolve().parents[1]
def uid():return str(uuid4())
OWNER=7
REV=uid();GEN=uid();CRED=uid();MAPGEN=uid();MAPCRED=uid()
def owner(cur,u):return u==OWNER
def private(chat,topic):return (chat,topic)==(-100111,5)

@pytest.fixture
def db():
    # Deliberately no DATABASE_URL or external host support.
    if os.getenv("WOKKER_YANDEX_HEALTH_TEST")!="1":pytest.skip("isolated fixture only")
    conn=psycopg2.connect(host="127.0.0.1",port=5432,dbname="wokker_health_fixture",user="postgres",password="fixture")
    with conn,conn.cursor() as c:
        for schema in ("wokker_yandex_health","wokker_yandex_collector","wokker_vendor_reviews"):
            c.execute("DROP SCHEMA IF EXISTS "+schema+" CASCADE")
        for f in ("wokker-vendor-reviews.sql","wokker-yandex-collector.sql","wokker-yandex-source-health.sql"):
            c.execute((ROOT/"docs/sql"/f).read_text())
        c.execute("""INSERT INTO wokker_vendor_reviews.binding
            (revision,owner_id,chat_id,topic_id,topic_link,interval_minutes,test_state,test_receipt,tested_at)
            VALUES(%s,%s,-100111,5,'fixture',15,'sent',1,clock_timestamp())""",(REV,OWNER))
        for source,gen,cred in (("vendor",GEN,CRED),("maps",MAPGEN,MAPCRED)):
            c.execute("""INSERT INTO wokker_vendor_reviews.source_status
                (source,binding_revision,epoch,proof_generation,enabled_at,baseline_at,last_checked,last_count)
                VALUES(%s,%s,%s,%s,clock_timestamp(),clock_timestamp(),clock_timestamp(),3)""",(source,REV,uid(),gen))
            c.execute("""INSERT INTO wokker_yandex_collector.credential
                (credential_id,owner_id,scope,token_digest,coverage,mapping_revision,binding_revision,source_proof_generation,issued_at,expires_at)
                VALUES(%s,%s,%s,%s,'["p0"]'::jsonb,%s,%s,%s,clock_timestamp(),clock_timestamp()+interval '1 day')""",
                (cred,OWNER,source+"_reviews","a"*64,uid(),REV,gen))
            c.execute("""INSERT INTO wokker_vendor_reviews.seen(source,source_hash,revision,source_date,restaurant_key,rating,issue,state)
                VALUES(%s,%s,%s,current_date,'p0',3,'details','pending')""",(source,("a" if source=="vendor" else "b")*64,REV))
    yield conn
    conn.close()

def configure(db,enable=True):
    with db,db.cursor(cursor_factory=RealDictCursor) as c:
        h.configure(c,OWNER,REV,enable,owner,private)
def record(db,state="re_auth_required",source="vendor",enabled=True,generation=GEN,credential=CRED):
    with db,db.cursor(cursor_factory=RealDictCursor) as c:
        return h.record(c,source,state,OWNER,REV,generation,credential,owner,enabled)
def recheck(db,claim,verify=private):
    with db,db.cursor(cursor_factory=RealDictCursor) as c:
        return h.recheck(c,claim,owner,verify,True)

def test_state_only_off_and_atomic_stop_preserves_last_good(db):
    assert record(db,enabled=False) is None
    configure(db)
    claim=record(db)
    assert claim.message().startswith("⚠ Яндекс Еда") and "cookie" not in claim.message()
    assert record(db) is None
    with db,db.cursor(cursor_factory=RealDictCursor) as c:
        c.execute("SELECT source,enabled_at,proof_generation,last_count,last_checked FROM wokker_vendor_reviews.source_status ORDER BY source")
        maps,vendor=c.fetchall()
        assert maps["enabled_at"] and vendor["enabled_at"] is None and vendor["proof_generation"] is None
        assert vendor["last_count"]==3 and vendor["last_checked"]
        c.execute("SELECT source,state FROM wokker_vendor_reviews.seen ORDER BY source")
        assert [(r["source"],r["state"]) for r in c.fetchall()]==[("maps","pending"),("vendor","suppressed")]
        c.execute("SELECT count(*) AS n FROM wokker_yandex_health.attempt");assert c.fetchone()["n"]==1
    with pytest.raises(PermissionError):record(db,"ready")
    assert recheck(db,claim)
    assert not recheck(db,claim)
    with db,db.cursor(cursor_factory=RealDictCursor) as c:
        assert h.delivery_guard(c,claim,owner,private,True)
        assert h.finish(c,claim,"unconfirmed")
    assert not recheck(db,claim)
    with db,db.cursor(cursor_factory=RealDictCursor) as c:
        assert not h.delivery_guard(c,claim,owner,private,True)
    assert record(db,"source_timeout") is None # cooldown, no spam

def test_opt_in_and_current_target_no_old_replay(db):
    assert record(db) is None # health opt-in absent, source still halted
    configure(db)
    assert record(db) is None # no old alert after opt-in
    claim=record(db,"source_activity_blocked")
    assert claim
    configure(db,False)
    assert not recheck(db,claim)
    configure(db)
    # Claim from before disable must not revive even before terminal finish.
    assert not recheck(db,claim)
    # No durable job or retry. Explicit terminal record.
    with db,db.cursor(cursor_factory=RealDictCursor) as c:assert h.finish(c,claim,"suppressed")
    assert not recheck(db,claim)
    assert record(db,"source_timeout") is None

def test_scope_and_current_owner_revocation(db):
    configure(db)
    with pytest.raises(PermissionError):record(db,source="maps")
    claim=record(db,source="maps",generation=MAPGEN,credential=MAPCRED)
    assert claim
    with db,db.cursor(cursor_factory=RealDictCursor) as c:
        c.execute("UPDATE wokker_yandex_collector.credential SET revoked_at=clock_timestamp() WHERE credential_id=%s",(MAPCRED,))
    assert not recheck(db,claim)
    with db,db.cursor(cursor_factory=RealDictCursor) as c:
        assert not h.recheck(c,claim,lambda *_:False,private,True)
    with pytest.raises(PermissionError):record(db,source="maps",generation=MAPGEN,credential=MAPCRED)

def test_target_epoch_and_state_persist_across_independent_connection(db):
    configure(db)
    claim=record(db)
    other=psycopg2.connect(host="127.0.0.1",port=5432,dbname="wokker_health_fixture",user="postgres",password="fixture")
    try:
        assert record(other) is None
        assert recheck(other,claim)
        # Rotation of opt-in epoch prevents old live claim from sending.
        configure(db,False);configure(db,True)
        with other,other.cursor(cursor_factory=RealDictCursor) as c:
            assert not h.delivery_guard(c,claim,owner,private,True)
            assert h.finish(c,claim,"suppressed")
    finally:other.close()
