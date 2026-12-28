
import os
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
import psycopg2
from psycopg2.extras import RealDictCursor
from utils import vendor_prior_day_receiver as receiver
from utils import vendor_prior_day_fence as fence
from utils import vendor_observation_transport as obs
from utils import vendor_deferred_comment as deferred
from utils import vendor_prior_day_authority as authority

DSN=os.getenv("YANDEX_COLLECTOR_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN,reason="isolated PG17 only")
ROOT=Path(__file__).resolve().parents[1]


def test_prior_claim_actual_transactions_and_parallel_no_replay(monkeypatch):
    admin=psycopg2.connect(DSN)
    assert admin.info.dbname=="yandex_collector_test" and admin.info.user=="collector_ci"
    assert 170000<=admin.server_version<180000
    admin.autocommit=True
    with admin.cursor() as cur:
        cur.execute("CREATE ROLE wokker_yandex_storage NOLOGIN")
        cur.execute("CREATE ROLE wokker_yandex_runtime NOLOGIN")
        cur.execute("CREATE SCHEMA wokker_vendor_reviews AUTHORIZATION wokker_yandex_storage")
        cur.execute("GRANT USAGE ON SCHEMA wokker_vendor_reviews TO wokker_yandex_runtime")
        lab=(ROOT/"labs/vendor_prior_day_claim_schema.sql").read_text()
        prod=(ROOT/"docs/sql/wokker-vendor-prior-day.sql").read_text()
        body=lambda text:text.split("CREATE TABLE wokker_vendor_reviews.order_observation_prior_day_approval",1)[1].split("RESET ROLE;",1)[0]
        assert body(lab)==body(prod)
        cur.execute(lab)
        cur.execute("CREATE TABLE "+deferred.SEEN+"""(observation_hash text PRIMARY KEY,state text NOT NULL,
                     receipt bigint,order_number text,first_seen timestamptz,display_day date,restaurant_key text,rating integer)""")
        cur.execute("GRANT SELECT,UPDATE ON "+deferred.SEEN+" TO wokker_yandex_runtime")
    now=datetime.now(timezone.utc)
    ids=["a"*64,"b"*64,"c"*64,"d"*64]
    with admin.cursor() as cur:
        for i,ident in enumerate(ids):
            cur.execute("INSERT INTO "+deferred.SEEN+" VALUES(%s,'pending',NULL,%s,%s,%s,'point',3)",
                  (ident,"261227-%07d"%(123456+i),now-timedelta(hours=17) if i!=2 else now,
                   (now-timedelta(days=1)).date() if i!=2 else now.date()))
    @contextmanager
    def connect():
        db=psycopg2.connect(DSN)
        try:
            with db:
                with db.cursor() as cur:cur.execute("SET LOCAL ROLE wokker_yandex_runtime")
                yield db
        finally:db.close()
    monkeypatch.setattr(obs,"get_conn",connect)
    ctx=object();approval=("fixture",)
    monkeypatch.setattr(receiver,"context",lambda stamp:ctx)
    def locked(cur,session,uid,approved,read,body,stamp,actual,claimed=None):
        for lock in (572440190,572440191,572440192,572440193):
            cur.execute("SELECT pg_advisory_xact_lock(%s)",(lock,))
        ident=body["manifest"]["item"]["observation_hash"]
        cur.execute("SELECT * FROM "+deferred.SEEN+" WHERE observation_hash=%s FOR UPDATE",(ident,))
        row=dict(cur.fetchone())
        assert row["state"]=="pending"
        if claimed is None:fence.guard(cur,ident)
        else:
            cur.execute("SELECT * FROM "+authority.CLAIMS+" WHERE observation_hash=%s FOR UPDATE",(ident,))
            assert dict(cur.fetchone())==claimed and claimed["state"]=="attempted"
        result=dict(origin_receipt_sha256="d"*64,manifest_sha256=ident,
                    proof_sha256="e"*64,verified_at=stamp,comment=None)
        target=dict(binding_revision=body["manifest"]["item"]["binding_revision"],chat_id=-1234,topic_id=1)
        return row,result,target,target,{"point":"Synthetic point"}
    monkeypatch.setattr(receiver,"_locked",locked)
    def body(ident):
        return {"manifest":{"item":{"observation_hash":ident,"binding_revision":str(uuid4())},
           "receipt":str(uuid4()),"route_sha256":"f"*64,"until":(now+timedelta(minutes=10)).isoformat()}}
    b1,b2,b3=body(ids[0]),body(ids[1]),body(ids[3])
    read=lambda cur:approval
    def claim(body):return receiver._claim("session",1,approval,read,body,now,ctx)
    # Parallel callers contend through shared advisory and unique identity.
    def contender(_):
        try:return claim(b1)
        except (obs.Reject,psycopg2.IntegrityError):return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        tokens=list(pool.map(contender,range(2)))
    assert sum(x is not None for x in tokens)==1
    token=next(x for x in tokens if x is not None)
    sent=[]
    monkeypatch.setattr(obs.v,"api",lambda:object())
    monkeypatch.setattr(obs.v,"verify_group",lambda *a:None)
    def provider(*args):sent.append(args);return 123
    monkeypatch.setattr(obs.v,"send",provider)
    assert receiver._deliver("session",1,approval,read,b1,now,ctx,token,lambda:now)=="sent"
    def unknown(*args):sent.append(args);raise OSError("synthetic response lost")
    monkeypatch.setattr(obs.v,"send",unknown)
    fetched=[]
    def fetch():fetched.append("fetch");return b2
    assert receiver.send_one("session",1,approval,read,fetch,lambda:now)=="unconfirmed"
    assert fetched==["fetch","fetch"]
    with pytest.raises(obs.Reject):receiver.send_one("session",1,approval,read,fetch,lambda:now)
    assert fetched==["fetch","fetch","fetch"] # rejected before second fetch/provider

    fetched.clear()
    def fetch_success():fetched.append("fetch");return b3
    monkeypatch.setattr(obs.v,"send",lambda *args:(sent.append(args) or 124))
    assert receiver.send_one("session",1,approval,read,fetch_success,lambda:now)=="sent"
    assert fetched==["fetch","fetch"]
    assert len(sent)==3
    with connect() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT observation_hash,state,receipt FROM "+deferred.SEEN+" ORDER BY observation_hash")
        assert [(r["state"],r["receipt"]) for r in cur.fetchall()]==[("sent",123),("pending",None),("pending",None),("sent",124)]
        cur.execute("SELECT state,provider_receipt FROM "+authority.CLAIMS+" ORDER BY observation_hash")
        assert [(r["state"],r["provider_receipt"]) for r in cur.fetchall()]==[("sent",123),("unconfirmed",None),("sent",124)]
        # Ordinary prior fence does not touch the new current identity.
        fence.guard(cur,ids[2])
    with pytest.raises(psycopg2.Error):
        with connect() as db,db.cursor() as cur:
            cur.execute("DELETE FROM "+authority.CLAIMS)
    admin.close()

def test_prior_operator_membership_exact_grantor_survives_and_rollback():
    db=psycopg2.connect(DSN)
    assert db.info.dbname=="yandex_collector_test" and db.info.user=="collector_ci"
    assert 170000<=db.server_version<180000
    db.autocommit=True
    with db.cursor() as cur:
        cur.execute("CREATE ROLE prior_lab_storage NOLOGIN")
        cur.execute("CREATE ROLE prior_lab_grantor NOLOGIN")
        cur.execute("CREATE ROLE prior_lab_operator NOLOGIN")
        cur.execute("GRANT prior_lab_storage TO prior_lab_grantor WITH ADMIN TRUE")
        cur.execute("SET ROLE prior_lab_grantor")
        cur.execute("GRANT prior_lab_storage TO prior_lab_operator WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
        cur.execute("RESET ROLE")
        query="""SELECT g.rolname,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m
                 JOIN pg_roles r ON r.oid=m.roleid JOIN pg_roles p ON p.oid=m.member
                 JOIN pg_roles g ON g.oid=m.grantor WHERE r.rolname='prior_lab_storage'
                 AND p.rolname='prior_lab_operator' ORDER BY g.rolname"""
        cur.execute(query);original=cur.fetchall()
        assert original==[("prior_lab_grantor",True,False,False)]
        cur.execute("SET ROLE prior_lab_operator")
        cur.execute("GRANT prior_lab_storage TO prior_lab_operator WITH SET TRUE, INHERIT FALSE GRANTED BY prior_lab_operator")
        cur.execute("SET ROLE prior_lab_storage")
        cur.execute("RESET ROLE")
        cur.execute("SET ROLE prior_lab_operator")
        cur.execute("REVOKE prior_lab_storage FROM prior_lab_operator GRANTED BY prior_lab_operator")
        cur.execute("RESET ROLE")
        cur.execute(query);assert cur.fetchall()==original
        cur.execute("BEGIN")
        cur.execute("SET LOCAL ROLE prior_lab_operator")
        cur.execute("GRANT prior_lab_storage TO prior_lab_operator WITH SET TRUE, INHERIT FALSE GRANTED BY prior_lab_operator")
        cur.execute("ROLLBACK")
        cur.execute(query);assert cur.fetchall()==original
    db.close()

def test_exact_operator_migration_role_shaped_pg17_and_rollback():
    """Execute the actual operator SQL, changing ONLY isolated identifiers."""
    import re
    db=psycopg2.connect(DSN)
    assert db.info.dbname=="yandex_collector_test" and db.info.user=="collector_ci"
    assert 170000<=db.server_version<180000
    db.autocommit=True
    with db.cursor() as cur:
        cur.execute("CREATE ROLE prior_exact_operator NOLOGIN CREATEROLE BYPASSRLS")
        cur.execute("CREATE ROLE prior_exact_grantor NOLOGIN")
        cur.execute("CREATE ROLE prior_exact_storage NOLOGIN")
        cur.execute("CREATE ROLE prior_exact_runtime NOLOGIN")
        cur.execute("GRANT prior_exact_storage TO prior_exact_grantor WITH ADMIN TRUE")
        cur.execute("SET ROLE prior_exact_grantor")
        cur.execute("GRANT prior_exact_storage TO prior_exact_operator WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
        cur.execute("RESET ROLE")
        cur.execute("CREATE SCHEMA prior_exact_vendor AUTHORIZATION prior_exact_storage")
        cur.execute("SET ROLE prior_exact_storage")
        for table in ("order_observation_seen","order_observation_auto_receipt","order_observation_deferred_comment",
                      "order_observation_route","order_observation_alert_claim","order_observation_cutover_claim"):
            cur.execute("CREATE TABLE prior_exact_vendor."+table+" (identity text PRIMARY KEY)")
        cur.execute("RESET ROLE")
        actual=(ROOT/"docs/sql/wokker-vendor-prior-day.sql").read_text()
        assert actual.count("DO $prior_guard$")==2 and actual.count("END $prior_guard$;")==2
        # Exact production statements and guards retained. Only names are
        # mapped to a distinct schema/roles/database in the disposable DB.
        script=actual.replace("current_database()<>'postgres'","current_database()<>'yandex_collector_test'")
        for original,replacement in (("postgres","prior_exact_operator"),
                ("supabase_admin","prior_exact_grantor"),("wokker_yandex_storage","prior_exact_storage"),
                ("wokker_yandex_runtime","prior_exact_runtime"),("wokker_vendor_reviews","prior_exact_vendor")):
            script=re.sub(r"\b"+original+r"\b",replacement,script)
        query="""SELECT g.rolname,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m
                 JOIN pg_roles r ON r.oid=m.roleid JOIN pg_roles p ON p.oid=m.member
                 JOIN pg_roles g ON g.oid=m.grantor WHERE r.rolname='prior_exact_storage'
                 AND p.rolname='prior_exact_operator' ORDER BY g.rolname"""
        cur.execute(query);original=cur.fetchall()
        assert original==[("prior_exact_grantor",True,False,False)]
        # Fail after the exact temporary grant and DDL; transaction must undo
        # both. This mutation is strictly an isolated fault injection.
        failed=script.replace("RESET ROLE;\nREVOKE","SELECT 1/0;\nRESET ROLE;\nREVOKE",1)
        assert failed!=script
        cur.execute("SET SESSION AUTHORIZATION prior_exact_operator")
        with pytest.raises(psycopg2.errors.DivisionByZero):cur.execute(failed)
        cur.execute("ROLLBACK");cur.execute("RESET SESSION AUTHORIZATION")
        cur.execute(query);assert cur.fetchall()==original
        cur.execute("SELECT to_regclass('prior_exact_vendor.order_observation_prior_day_claim'),to_regclass('prior_exact_vendor.order_observation_prior_day_approval')")
        assert cur.fetchone()==(None,None)
        cur.execute("SET SESSION AUTHORIZATION prior_exact_operator")
        cur.execute(script)
        cur.execute("RESET SESSION AUTHORIZATION")
        cur.execute(query);assert cur.fetchall()==original
        cur.execute("""SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,r.rolname FROM pg_class c
                     JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_roles r ON r.oid=c.relowner
                     WHERE n.nspname='prior_exact_vendor' AND c.relname IN
                     ('order_observation_prior_day_claim','order_observation_prior_day_approval') ORDER BY c.relname""")
        assert cur.fetchall()==[("order_observation_prior_day_approval",True,True,"prior_exact_storage"),
                                ("order_observation_prior_day_claim",True,True,"prior_exact_storage")]
        cur.execute("""SELECT has_table_privilege('prior_exact_runtime','prior_exact_vendor.order_observation_prior_day_claim','SELECT'),
                    has_table_privilege('prior_exact_runtime','prior_exact_vendor.order_observation_prior_day_claim','INSERT'),
                    has_column_privilege('prior_exact_runtime','prior_exact_vendor.order_observation_prior_day_claim','state','UPDATE'),
                    has_column_privilege('prior_exact_runtime','prior_exact_vendor.order_observation_prior_day_claim','observation_hash','UPDATE'),
                    has_table_privilege('prior_exact_runtime','prior_exact_vendor.order_observation_prior_day_claim','DELETE')""")
        assert cur.fetchone()==(True,True,True,False,False)
    db.close()
