from datetime import datetime,timezone,timedelta
from pathlib import Path
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
from uuid import uuid4
import os

import psycopg2
from psycopg2.extras import Json
import pytest
from routes import yandex_collector as a,vendor_reviews as v
from utils import yandex_collector_contract as c,vendor_review_worker as w

ROOT=Path(__file__).resolve().parents[1]
DSN=os.getenv("YANDEX_WORKER_TEST_DSN")
VENDOR={"alpha":"Synthetic address Alpha","beta":"Synthetic address Beta"}
MAPS={"alpha":"1234567890","beta":"1234567891"}
KEY=b"k"*32
OWNER=11
SESSION="synthetic_owner_session"
TOPIC="https://t.me/c/1234567890/8/100"


def make_payload(source,ids,now=None,old=False):
    now=now or datetime.now(timezone.utc)
    today=now.astimezone(c.MOSCOW).date()
    lo=today-timedelta(days=2)
    point_rows=[]
    mapping=VENDOR if source=="vendor" else MAPS
    for point,source_key in mapping.items():
        rows=[]
        for i in ids if point=="alpha" else ():
            rows.append({"stable_id":"synthetic-"+str(i),"stable_id_kind":"visible_review_id","stable_id_confirmed":True,
                "source_date":(lo if old and i=="old" else today).isoformat(),"rating":5,"issue":"tasty"})
        point_rows.append({"restaurant_key":point,"source_key":source_key,"complete":True,"pagination_complete":True,
            "expected_count":len(rows),"rows":rows,"days":[]})
    obs={"source":source,"interface":"authorized_visible_ui","complete":True,"observed_at":now.isoformat(),
        "from_date":lo.isoformat(),"through_date":today.isoformat(),"all_ratings":True,
        "service":"yandex_eats" if source=="vendor" else "maps","service_filter_confirmed":True,"points":point_rows}
    return c.build_payload(source+"_reviews",mapping,obs,now,KEY)


@pytest.fixture
def env(monkeypatch):
    if not DSN:pytest.skip("dedicated isolated PostgreSQL")
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="yandex_worker_test"
    try:
        with conn,conn.cursor() as cur:
            cur.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text,full_name text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES(11,true,false,'Админ');
            INSERT INTO public.web_sessions VALUES('synthetic_owner_session',11,NOW());""")
            cur.execute("CREATE SCHEMA wokker_yandex_acl")
            cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/wokker-yandex-dedicated.sql").read_text().split("-- BEGIN GUARDS: disposable PostgreSQL tests execute these definitions only.\n",1)[1].split("-- END GUARDS",1)[0])
            for key in VENDOR:cur.execute("INSERT INTO public.restaurants VALUES(%s,%s,'open')",(key,key))
            for file in ("wokker-vendor-reviews.sql","wokker-review-daily-digest.sql","wokker-yandex-ratings.sql","wokker-yandex-collector.sql","wokker-yandex-alert-worker.sql"):
                cur.execute((ROOT/"docs/sql"/file).read_text())
            rev=str(uuid4());bind=str(uuid4())
            mapping={k:{"vendor":VENDOR[k],"maps":MAPS[k]} for k in VENDOR}
            cur.execute("INSERT INTO wokker_yandex_ratings.settings VALUES(true,%s,%s,%s)",(OWNER,rev,Json(mapping)))
            cur.execute("""INSERT INTO wokker_vendor_reviews.binding(singleton,revision,owner_id,chat_id,topic_id,
              topic_link,interval_minutes,vendor_enabled,maps_enabled,test_state,test_receipt,tested_at,enabled_at)
              VALUES(true,%s,%s,-1001234567890,8,%s,15,true,true,'sent',1,NOW(),NOW())""",(bind,OWNER,TOPIC))
            for source in ("vendor","maps"):
                cur.execute("INSERT INTO wokker_vendor_reviews.source_status(source,binding_revision,epoch,enabled_at) VALUES(%s,%s,%s,NOW())",
                    (source,bind,str(uuid4())))
            for k,card in MAPS.items():
                cur.execute("INSERT INTO wokker_vendor_reviews.map_cards VALUES(%s,%s,%s)",(k,card,"https://yandex.com/maps/org/synthetic/"+card+"/reviews/"))
        @contextmanager
        def pool():
            db=psycopg2.connect(DSN)
            try:
                with db:yield db
            finally:db.close()
        for module in (a,w,v):monkeypatch.setattr(module,"get_conn",pool)
        for flag in ("WOKKER_YANDEX_COLLECTOR_ENABLED","WOKKER_VENDOR_REVIEW_ADMIN","WOKKER_VENDOR_REVIEW_SEND","WOKKER_VENDOR_REVIEW_WORKER","WOKKER_YANDEX_RATINGS_ADMIN","WOKKER_VENDOR_REVIEW_IDS_VERIFIED","WOKKER_MAPS_REVIEW_SHARE_VERIFIED"):
            monkeypatch.setenv(flag,"1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","11")
        monkeypatch.setenv("WOKKER_YANDEX_RATINGS_OWNER_ID","11")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_PROOF_GENERATION",str(uuid4()))
        monkeypatch.setenv("WOKKER_MAPS_REVIEW_PROOF_GENERATION",str(uuid4()))
        v.action(SESSION,OWNER,"disable",{"revision":bind})
        v.action(SESSION,OWNER,"enable",{"revision":bind})
        client=Mock()
        provider=Mock(return_value=12345)
        group=Mock(return_value={"id":-1001234567890})
        monkeypatch.setattr(v,"api",lambda:client)
        monkeypatch.setattr(v,"send",provider)
        monkeypatch.setattr(v,"verify_group",group)
        def mint(source):
            item=a.manage(SESSION,OWNER,"mint",{"scope":source+"_reviews","ttl_days":1})
            return item["authorization"].split(" ")[1].split(".")
        def collect(source,token,ids,**kw):
            ident,secret=token
            with conn,conn.cursor() as cur:
                cur.execute("UPDATE wokker_yandex_collector.credential SET last_attempted_at=NOW()-INTERVAL '30 seconds' WHERE credential_id=%s",(ident,))
            data=make_payload(source,ids,**kw)
            response,status=a.ingest(ident,secret,source+"_reviews",data)
            assert status==200 and response["accepted"] is True
            return data
        def claim():
            return w.claim(datetime.now(timezone.utc))
        def finish(claimed):
            return w.finish(claimed,datetime.now(timezone.utc))
        yield conn,mint,collect,claim,finish,provider,group
    finally:
        with conn,conn.cursor() as cur:
            cur.execute("""DROP SCHEMA IF EXISTS wokker_yandex_acl CASCADE; DROP SCHEMA IF EXISTS wokker_yandex_collector CASCADE;
              DROP SCHEMA IF EXISTS wokker_vendor_reviews CASCADE; DROP SCHEMA IF EXISTS wokker_yandex_ratings CASCADE;
              DROP TABLE IF EXISTS public.users,public.web_sessions,public.control_guest_identity_history,
              public.restaurants,public.sales_telegram_schedules,public.telegram_group_reminders""")
        conn.close()


def test_baseline_proof_concurrent_claim_crash_restart_and_uncertain(env,monkeypatch):
    conn,mint,collect,claim,finish,send,group=env
    token=mint("vendor")
    monkeypatch.delenv("WOKKER_VENDOR_REVIEW_WORKER",raising=False)
    collect("vendor",token,[1])
    assert claim() is None
    monkeypatch.setenv("WOKKER_VENDOR_REVIEW_WORKER","1")
    assert claim() is None # no proof from OFF collector snapshot
    collect("vendor",token,[1,"old"],old=True)
    assert claim() is None # baseline and past publication never dispatch
    collect("vendor",token,[1,"old",2],old=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _i:claim(),range(2)))
    claims=[x for x in results if x]
    assert len(claims)==1
    # Crash after commit before send: a fresh process cannot claim it again.
    assert claim() is None
    send.assert_not_called()
    collect("vendor",token,[1,"old",2,3],old=True)
    good=claim();assert good
    assert finish(good)=="sent"
    assert finish(good)=="not_current"
    send.assert_called_once()
    collect("vendor",token,[1,"old",2,3,4],old=True)
    uncertain=claim();assert uncertain
    send.side_effect=TimeoutError
    assert finish(uncertain)=="unconfirmed"
    assert claim() is None
    assert finish(uncertain)=="not_current"
    assert send.call_count==2
    with conn,conn.cursor() as cur:
        cur.execute("SELECT state,COUNT(*) FROM wokker_vendor_reviews.seen GROUP BY state")
        counts=dict(cur.fetchall())
        assert counts["baseline"]==1 and counts["not_eligible"]==1 and counts["attempted"]==1
        assert counts["sent"]==1 and counts["unconfirmed"]==1


def test_revoke_disable_owner_target_and_manual_snapshot_proof(env):
    conn,mint,collect,claim,finish,send,group=env
    token=mint("vendor")
    collect("vendor",token,[1])
    collect("vendor",token,[1,2])
    claimed=claim();assert claimed
    a.manage(SESSION,OWNER,"revoke",{"credential_id":token[0]})
    assert finish(claimed)=="suppressed"
    assert claim() is None
    token=mint("vendor")
    collect("vendor",token,[1,2,3])
    claimed=claim();assert claimed
    with conn,conn.cursor() as cur:cur.execute("UPDATE public.users SET is_fired=true WHERE user_id=11")
    assert finish(claimed)=="suppressed"
    with conn,conn.cursor() as cur:
        cur.execute("UPDATE public.users SET is_fired=false WHERE user_id=11")
        cur.execute("SELECT revision FROM wokker_vendor_reviews.binding")
        rev=str(cur.fetchone()[0])
    # Observed role revocation persisted; restoration requires explicit new baseline.
    with pytest.raises(a.Reject):collect("vendor",token,[1,2,3,4])
    v.action(SESSION,OWNER,"rearm",{"revision":rev,"source":"vendor"})
    collect("vendor",token,[1,2,3,4])
    assert claim() is None
    collect("vendor",token,[1,2,3,4,5])
    claimed=claim();assert claimed
    v.action(SESSION,OWNER,"source",{"revision":rev,"source":"vendor","enabled":False})
    assert finish(claimed)=="suppressed"
    v.action(SESSION,OWNER,"source",{"revision":rev,"source":"vendor","enabled":True})
    collect("vendor",token,[1,2,3,4,5,6])
    assert claim() is None
    collect("vendor",token,[1,2,3,4,5,6,7])
    # Manual owner update of source status means collector proof is no longer exact.
    with conn,conn.cursor() as cur:cur.execute("UPDATE wokker_vendor_reviews.source_status SET last_checked=last_checked+INTERVAL '1 microsecond' WHERE source='vendor'")
    assert claim() is None
    collect("vendor",token,[1,2,3,4,5,6,7,8])
    claimed=claim();assert claimed
    with conn,conn.cursor() as cur:
        cur.execute("UPDATE wokker_vendor_reviews.binding SET revision=%s,enabled_at=NULL",(str(uuid4()),))
    assert finish(claimed)=="suppressed"
    send.assert_not_called()


def test_two_sources_private_target_and_source_specific_baseline(env):
    conn,mint,collect,claim,finish,send,group=env
    vendor=mint("vendor");maps=mint("maps")
    collect("vendor",vendor,[1])
    collect("maps",maps,[1])
    assert claim() is None
    collect("maps",maps,[1,2])
    collect("vendor",vendor,[1,2])
    first=claim();assert first and first[0]=="maps"
    group.return_value={"username":"public-forum"}
    assert finish(first)=="suppressed"
    send.assert_not_called()
    next_claim=claim();assert next_claim and next_claim[0]=="vendor"
    group.return_value={}
    assert finish(next_claim)=="sent"
    send.assert_called_once()
    assert claim() is None


def test_source_evidence_gates_are_independent(env,monkeypatch):
    conn,mint,collect,claim,finish,send,group=env
    vendor=mint("vendor");maps=mint("maps")
    collect("vendor",vendor,[1])
    collect("maps",maps,[1])
    collect("vendor",vendor,[1,2])
    claimed=claim();assert claimed and claimed[0]=="vendor"
    monkeypatch.delenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED",raising=False)
    assert finish(claimed)=="suppressed"
    collect("maps",maps,[1,2])
    claimed=claim();assert claimed and claimed[0]=="maps"
    assert finish(claimed)=="sent"
    send.assert_called_once()


def test_ordinary_restart_same_generation_preserves_fresh_pending(env):
    conn,mint,collect,claim,finish,send,group=env
    token=mint("vendor")
    collect("vendor",token,[1])
    collect("vendor",token,[1,2])
    with conn,conn.cursor() as cur:
        cur.execute("SELECT epoch,baseline_at,proof_generation FROM wokker_vendor_reviews.source_status WHERE source='vendor'")
        before=cur.fetchone()
    # Boot observer sees same persisted generation/owner: no epoch reset.
    assert v.observe_proof_gates() is True
    with conn,conn.cursor() as cur:
        cur.execute("SELECT epoch,baseline_at,proof_generation FROM wokker_vendor_reviews.source_status WHERE source='vendor'")
        assert cur.fetchone()==before
    claimed=claim();assert claimed
    assert finish(claimed)=="sent"
    assert v.observe_proof_gates() is True
    assert claim() is None
    assert finish(claimed)=="not_current"
    send.assert_called_once()


def test_observed_off_on_boot_requires_explicit_new_baseline(env,monkeypatch):
    conn,mint,collect,claim,finish,send,group=env
    token=mint("vendor")
    collect("vendor",token,[1])
    collect("vendor",token,[1,2])
    monkeypatch.delenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED",raising=False)
    assert v.observe_proof_gates() is True
    monkeypatch.setenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED","1")
    assert v.observe_proof_gates() is True
    assert claim() is None
    with pytest.raises(a.Reject):collect("vendor",token,[1,2,3])
    with conn,conn.cursor() as cur:
        cur.execute("SELECT revision FROM wokker_vendor_reviews.binding");rev=str(cur.fetchone()[0])
        cur.execute("SELECT observed_generation FROM wokker_vendor_reviews.source_proof_gate WHERE source='vendor'")
        assert cur.fetchone()[0] is not None
        cur.execute("SELECT COUNT(*) FROM wokker_vendor_reviews.seen WHERE state='suppressed'")
        assert cur.fetchone()[0]==1
    state=v.action(SESSION,OWNER,"rearm",{"revision":rev,"source":"vendor"})
    assert state["binding"]["sources"]["vendor"]["armed"] and not state["binding"]["sources"]["vendor"]["baseline_ready"]
    collect("vendor",token,[1,2,3])
    assert claim() is None
    send.assert_not_called()
    collect("vendor",token,[1,2,3,4])
    next_claim=claim();assert next_claim
    assert finish(next_claim)=="sent"
    send.assert_called_once()


def _external_process():
    """Only invoked by the disposable DB test, never a production entry."""
    import sys
    from utils import review_alert_runtime as runtime
    if not DSN:
        return 64

    @contextmanager
    def pool():
        db=psycopg2.connect(DSN)
        try:
            assert db.info.dbname=="yandex_worker_test"
            with db:yield db
        finally:db.close()

    for module in (a,w,v):
        module.get_conn=pool
    with runtime.admission("external",pool,OWNER):
        claimed=w.claim(datetime.now(timezone.utc))
        assert claimed
        print("claimed",flush=True)
        # Parent forcibly kills after the committed attempted claim.
        sys.stdin.read()
    return 0


def test_external_process_competes_crashes_and_fences_old_claim(env,monkeypatch):
    from utils import review_alert_runtime as runtime
    import subprocess
    import sys
    import select

    conn,mint,collect,claim,finish,send,group=env
    token=mint("vendor")
    collect("vendor",token,[1])
    collect("vendor",token,[1,2])
    epoch=str(uuid4())
    with conn,conn.cursor() as cur:
        cur.execute("""CREATE TABLE wokker_vendor_reviews.alert_worker_control(
            singleton bool PRIMARY KEY,contract_version int,owner_id bigint,mode text,epoch uuid,
            last_attempt timestamptz,last_result text);
            INSERT INTO wokker_vendor_reviews.alert_worker_control VALUES(true,1,%s,'external',%s,NULL,NULL)""",(OWNER,epoch))
    monkeypatch.setenv(runtime.MODE,"external")
    monkeypatch.setenv(runtime.EPOCH,epoch)
    with pytest.raises(runtime.Denied): claim()  # no lease, no claim
    assert w.tick(execution="inline")=="off"
    proc=subprocess.Popen([sys.executable,"-m","tests.test_yandex_alert_worker"],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                          env=os.environ.copy())
    try:
        assert select.select([proc.stdout],[],[],20)[0], "worker did not signal claim"
        assert proc.stdout.readline().strip()=="claimed"
        assert w.tick(execution="external")=="not_ready"  # competing process
        with monkeypatch.context() as legacy:
            legacy.setenv(runtime.MODE,"inline")
            assert w.tick(execution="inline")=="not_ready"
        send.assert_not_called()
    finally:
        proc.kill()
        proc.communicate(timeout=10)
    assert w.tick(execution="external")=="none"  # never replay attempted
    send.assert_not_called()
    collect("vendor",token,[1,2,3])
    assert w.tick(execution="external")=="sent"
    send.assert_called_once()

    # Real PG wall-time expiry: no second authorization or claim with expired
    # lease, no stealing a still-held advisory lock.
    collect("vendor",token,[1,2,3,4])
    with monkeypatch.context() as short:
        short.setattr(runtime,"MAX_CYCLE",timedelta(seconds=1))
        with runtime.admission("external",w.get_conn,OWNER):
            pending=claim(); assert pending
            with conn,conn.cursor() as cur:cur.execute("SELECT pg_sleep(1.05)")
            with pytest.raises(runtime.Denied):finish(pending)
    assert w.tick(execution="external")=="none"
    assert send.call_count==1

    collect("vendor",token,[1,2,3,4,5])
    send.side_effect=TimeoutError
    assert w.tick(execution="external")=="unconfirmed"
    assert w.tick(execution="external")=="none"
    assert send.call_count==2

    # Durable operator epoch change invalidates even a live old session.
    collect("vendor",token,[1,2,3,4,5,6])
    with runtime.admission("external",w.get_conn,OWNER):
        pending=claim();assert pending
        with conn,conn.cursor() as cur:
            cur.execute("UPDATE wokker_vendor_reviews.alert_worker_control SET epoch=%s",(str(uuid4()),))
        with pytest.raises(runtime.Denied):finish(pending)
    assert w.tick(execution="external")=="not_ready"
    assert send.call_count==2
    with conn,conn.cursor() as cur:
        cur.execute("SELECT state,count(*) FROM wokker_vendor_reviews.seen GROUP BY state")
        counts=dict(cur.fetchall())
        assert counts["attempted"]==3 and counts["sent"]==1 and counts["unconfirmed"]==1
        cur.execute("SELECT receipt FROM wokker_vendor_reviews.seen WHERE state='sent'")
        assert cur.fetchone()==(12345,)
        cur.execute("SELECT last_result FROM wokker_vendor_reviews.alert_worker_control")
        assert cur.fetchone()==("none",)


def test_external_entrypoint_off():
    import subprocess
    import sys
    result=subprocess.run([sys.executable,"-m","scripts.review_alert_worker"],
                          env={**os.environ,"WOKKER_REVIEW_ALERT_WORKER_MODE":"off"},
                          capture_output=True,timeout=10)
    assert result.returncode==0


if __name__=="__main__":
    raise SystemExit(_external_process())
