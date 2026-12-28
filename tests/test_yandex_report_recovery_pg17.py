"""Isolated PG17 recovery of exactly two operator-proven unsent cards."""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit
from uuid import uuid4
import base64,json,os,re

from PIL import Image
import psycopg2
import pytest

DSN=os.getenv("WOKKER_YANDEX_DISPATCH_DIAG_DSN")
ROOT=Path(__file__).resolve().parents[1]
pytestmark=pytest.mark.skipif(not DSN,reason="isolated PG17 only")


def test_exact_operator_migration_membership_and_rollback():
    db=psycopg2.connect(DSN)
    assert db.info.dbname=="yandex_dispatch_diag_test" and 170000<=db.server_version<180000
    db.autocommit=True
    with db.cursor() as cur:
        cur.execute("CREATE ROLE recovery_exact_operator NOLOGIN CREATEROLE BYPASSRLS")
        cur.execute("CREATE ROLE recovery_exact_grantor NOLOGIN")
        cur.execute("CREATE ROLE recovery_exact_storage NOLOGIN")
        cur.execute("CREATE ROLE recovery_exact_runtime NOLOGIN")
        cur.execute("GRANT recovery_exact_storage TO recovery_exact_grantor WITH ADMIN TRUE")
        cur.execute("SET ROLE recovery_exact_grantor")
        cur.execute("GRANT recovery_exact_storage TO recovery_exact_operator WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
        cur.execute("RESET ROLE")
        cur.execute("CREATE SCHEMA recovery_exact_ratings AUTHORIZATION recovery_exact_storage")
        cur.execute("SET ROLE recovery_exact_storage")
        cur.execute("""CREATE TABLE recovery_exact_ratings.dispatch
                    (schedule_id uuid,report_date date,scheduled_at timestamptz,kind text,
                     PRIMARY KEY(schedule_id,report_date,scheduled_at,kind))""")
        cur.execute("RESET ROLE")
        actual=(ROOT/"docs/sql/wokker-yandex-proven-unsent-recovery.sql").read_text()
        assert actual.count("DO $recovery_guard$")==2 and actual.count("END $recovery_guard$;")==2
        script=actual.replace("current_database()<>'postgres'","current_database()<>'yandex_dispatch_diag_test'")
        for original,replacement in (("postgres","recovery_exact_operator"),("supabase_admin","recovery_exact_grantor"),
               ("wokker_yandex_storage","recovery_exact_storage"),("wokker_yandex_runtime","recovery_exact_runtime"),
               ("wokker_yandex_ratings","recovery_exact_ratings")):
            script=re.sub(r"\b"+original+r"\b",replacement,script)
        query="""SELECT g.rolname,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m
                 JOIN pg_roles r ON r.oid=m.roleid JOIN pg_roles p ON p.oid=m.member
                 JOIN pg_roles g ON g.oid=m.grantor WHERE r.rolname='recovery_exact_storage'
                 AND p.rolname='recovery_exact_operator' ORDER BY g.rolname"""
        cur.execute(query);original=cur.fetchall()
        assert original==[("recovery_exact_grantor",True,False,False)]
        failed=script.replace("RESET ROLE;\nREVOKE","SELECT 1/0;\nRESET ROLE;\nREVOKE",1)
        assert failed!=script
        cur.execute("SET SESSION AUTHORIZATION recovery_exact_operator")
        with pytest.raises(psycopg2.errors.DivisionByZero):cur.execute(failed)
        cur.execute("ROLLBACK");cur.execute("RESET SESSION AUTHORIZATION")
        cur.execute(query);assert cur.fetchall()==original
        cur.execute("SELECT to_regclass('recovery_exact_ratings.proven_unsent_recovery')")
        assert cur.fetchone()==(None,)
        cur.execute("SET SESSION AUTHORIZATION recovery_exact_operator")
        cur.execute(script);cur.execute("RESET SESSION AUTHORIZATION")
        cur.execute(query);assert cur.fetchall()==original
        cur.execute("""SELECT c.relrowsecurity,c.relforcerowsecurity,r.rolname FROM pg_class c
                       JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_roles r ON r.oid=c.relowner
                       WHERE n.nspname='recovery_exact_ratings' AND c.relname='proven_unsent_recovery'""")
        assert cur.fetchone()==(True,True,"recovery_exact_storage")
    db.close()


@pytest.mark.parametrize("mode",["normal","upload_unknown","commit_ack","final_rollback","final_ack","revalidate_lock","wrong_scope","stale_rating","changed_source"])
def test_real_ledger_exact_source_and_no_replay(monkeypatch,mode):
    from routes import yandex_ratings as r
    from utils import yandex_report_recovery as recovery
    from utils import yandex_review_digest as digest
    from utils.yandex_db import Unavailable
    at=datetime(2026,12,28,15,30,tzinfo=r.MOSCOW)
    now=at+timedelta(minutes=50)
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return now.astimezone(tz) if tz else now.replace(tzinfo=None)
    monkeypatch.setattr(recovery,"datetime",Clock)
    sid,rev,mapping_rev=str(uuid4()),str(uuid4()),str(uuid4())
    pts=[{"key":k,"name":k} for k in sorted(r.VENDOR_TERRITORY_KEYS)]
    network=[{"key":k,"name":k} for k in sorted(r.VENDOR_NETWORK_KEYS)]
    mapping={p["key"]:{"vendor":"source-"+p["key"]} for p in network}
    ratings={p["key"]:{"source_key":mapping[p["key"]]["vendor"],"tenths":47,
                "number_of_five_star_reviews":i+1,"next_user_rating":48} for i,p in enumerate(network)}
    setup=psycopg2.connect(DSN);setup.autocommit=True
    assert setup.info.dbname=="yandex_dispatch_diag_test" and 170000<=setup.server_version<180000
    with setup.cursor() as cur:
        cur.execute("SELECT to_regnamespace('wokker_yandex_ratings'),to_regnamespace('wokker_vendor_reviews')")
        assert cur.fetchone()==(None,None)
        for file in ("wokker-vendor-reviews.sql","wokker-yandex-ratings.sql","wokker-vendor-all-service-digest.sql"):
            cur.execute((ROOT/"docs/sql"/file).read_text())
        cur.execute("DO $$ BEGIN CREATE ROLE wokker_yandex_runtime NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
        actual=(ROOT/"docs/sql/wokker-yandex-proven-unsent-recovery.sql").read_text()
        table="CREATE TABLE wokker_yandex_ratings.proven_unsent_recovery"+actual.split("CREATE TABLE wokker_yandex_ratings.proven_unsent_recovery",1)[1].split("RESET ROLE;",1)[0]
        cur.execute(table)
        cur.execute("""INSERT INTO wokker_yandex_ratings.binding
          (schedule_id,revision,owner_id,territory_id,chat_id,topic_id,topic_link,
           daily_time,weekdays,overview_periods,include_overview,test_state,enabled_at)
          VALUES(%s,%s,11,21,-1001234567890,8,'synthetic','15:30',ARRAY[0,2,4],%s::jsonb,true,'sent',%s)""",
          (sid,rev,json.dumps(r.VENDOR_PERIODS),at-timedelta(days=2)))
        cur.execute("INSERT INTO wokker_yandex_ratings.settings(singleton,owner_id,revision,mapping) VALUES(true,11,%s,%s::jsonb)",(mapping_rev,json.dumps(mapping)))
        observed=now-timedelta(minutes=91 if mode=="stale_rating" else 10)
        cur.execute("INSERT INTO wokker_yandex_ratings.snapshot(source,report_date,revision,observed_at,ratings) VALUES('vendor',%s,%s,%s,%s::jsonb)",(at.date(),mapping_rev,observed,json.dumps(ratings)))
        start,end=at.date()-timedelta(days=3),at.date()-timedelta(days=1)
        cur.execute("INSERT INTO wokker_vendor_reviews.daily_snapshot_all(report_date,start_date,end_date,observed_at) VALUES(%s,%s,%s,%s)",(at.date(),start,end,now-timedelta(minutes=15)))
        for p in network:
            for day in (start,start+timedelta(days=1),end):
                cur.execute("""INSERT INTO wokker_vendor_reviews.daily_counts_all
                  (report_date,start_date,end_date,restaurant_key,source_date,low_count,high_count,all_count)
                  VALUES(%s,%s,%s,%s,%s,1,2,3)""",(at.date(),start,end,p["key"],day))
        for kind in ("ratings","overview"):
            period=(start,end) if kind=="overview" else (None,None)
            cur.execute("""INSERT INTO wokker_yandex_ratings.dispatch
                (schedule_id,report_date,revision,scheduled_at,chat_id,topic_id,kind,period_from,period_through,state)
                VALUES(%s,%s,%s,%s,-1001234567890,8,%s,%s,%s,'attempted')""",(sid,at.date(),rev,at,kind,*period))
    g=dict(owner_id=11,schedule_id=sid,revision=rev,report_date=at.date().isoformat(),
           scheduled_at=at.isoformat(),chat_id=-1001234567890,topic_id=8,
           not_before=(now-timedelta(minutes=1)).isoformat(),until=(now+timedelta(minutes=30)).isoformat(),
           evidence={"ratings":"a"*64,"overview":"b"*64})
    if mode=="wrong_scope":g["topic_id"]=9
    monkeypatch.setenv(recovery.FLAG,"1")
    monkeypatch.setenv(recovery.SCOPE,json.dumps(g))
    monkeypatch.setenv(r.VENDOR_ONLY_SCHEDULE_ID,sid)
    monkeypatch.setenv(digest.ALL_FLAG,"1")
    monkeypatch.setattr(r,"owner",lambda:11)
    monkeypatch.setattr(r,"worker_enabled",lambda:True)
    monkeypatch.setattr(r,"overview_available",lambda:True)
    monkeypatch.setattr(r,"owner_current",lambda *a:None)
    monkeypatch.setattr(r,"actor",lambda cur,key,uid:None if key=="owner" and uid==11 else (_ for _ in ()).throw(PermissionError()))
    monkeypatch.setattr(r,"target_ok",lambda *a:None)
    monkeypatch.setattr(r,"scope_points",lambda *a:pts)
    monkeypatch.setattr(r,"points",lambda *a:network)
    monkeypatch.setattr(r,"api",lambda:object())
    monkeypatch.setattr(r,"private_topic",lambda *a:None)
    uploads=[];calls=0;send_attempt=False
    @contextmanager
    def pool():
        nonlocal calls
        calls+=1
        db=psycopg2.connect(DSN);holder=None
        try:
            if send_attempt and calls==3 and mode=="revalidate_lock":
                holder=psycopg2.connect(DSN)
                with holder.cursor() as c:c.execute("SELECT 1 FROM wokker_yandex_ratings.binding WHERE schedule_id=%s FOR UPDATE",(sid,))
            with db:
                yield db
                if send_attempt and calls==3 and mode=="final_rollback":raise Unavailable()
            if send_attempt and ((calls==2 and mode=="commit_ack") or (calls==3 and mode=="final_ack")):raise Unavailable()
        finally:
            db.close()
            if holder is not None:holder.rollback();holder.close()
    monkeypatch.setattr(r,"get_conn",pool)
    def send(client,chat,topic,png):
        assert (chat,topic)==(-1001234567890,8)
        uploads.append(png)
        if mode=="upload_unknown" and len(uploads)==1:raise IOError("unknown")
        return 123+len(uploads)
    monkeypatch.setattr(r,"send_photo",send)
    def body(kind):return dict(schedule_id=sid,revision=rev,report_date=at.date().isoformat(),kind=kind)
    def preview(kind):return recovery.action("owner",11,"recovery_preview",body(kind))
    def states():
        with setup.cursor() as cur:
            cur.execute("SELECT kind,state,receipt FROM wokker_yandex_ratings.proven_unsent_recovery")
            recovered={k:(s,p) for k,s,p in cur.fetchall()}
            cur.execute("SELECT state,receipt FROM wokker_yandex_ratings.dispatch")
            assert cur.fetchall()==[("attempted",None),("attempted",None)]
            return recovered
    try:
        monkeypatch.setenv(recovery.FLAG,"0")
        with pytest.raises(r.Conflict):preview("ratings")
        monkeypatch.setenv(recovery.FLAG,"1")
        with pytest.raises(PermissionError):recovery.action("other",11,"recovery_preview",body("ratings"))
        if mode=="wrong_scope":
            with pytest.raises(r.Conflict):preview("ratings")
            assert states()=={} and not uploads
            return
        if mode=="stale_rating":
            with pytest.raises(r.Conflict):preview("ratings")
            assert preview("overview")["available"] is True
            return
        p=preview("ratings")
        assert p["available"] is True
        img=Image.open(BytesIO(base64.b64decode(p["image"])))
        assert img.width==1080 and img.height>700
        approval=dict(body("ratings"),confirmed=True,version=p["version"])
        with pytest.raises(r.Conflict):recovery.action("owner",11,"recover_report",dict(approval,version="0"*64))
        if mode=="changed_source":
            with setup.cursor() as cur:cur.execute("UPDATE wokker_yandex_ratings.snapshot SET observed_at=%s",(now-timedelta(minutes=5),))
            with pytest.raises(r.Conflict):recovery.action("owner",11,"recover_report",approval)
            assert states()=={} and not uploads
            return
        calls=0;send_attempt=True
        if mode in ("commit_ack","final_rollback","final_ack"):
            with pytest.raises(Unavailable):recovery.action("owner",11,"recover_report",approval)
            expected=("sent",124) if mode=="final_ack" else ("attempted",None)
            assert states()=={"ratings":expected}
            assert len(uploads)==(0 if mode=="commit_ack" else 1)
        else:
            result=recovery.action("owner",11,"recover_report",approval)
            assert result["state"]==("unconfirmed" if mode=="upload_unknown" else "sent")
            assert len(uploads)==1 and uploads[0]==base64.b64decode(p["image"])
        before=uploads[:]
        assert preview("ratings")["available"] is False
        with pytest.raises(r.Conflict):recovery.action("owner",11,"recover_report",approval)
        assert uploads==before
        send_attempt=False
        q=preview("overview");assert q["available"] is True
        result=recovery.action("owner",11,"recover_report",dict(body("overview"),confirmed=True,version=q["version"]))
        # Unknown first ratings upload does not hold or block overview.
        assert result["state"]==("unconfirmed" if mode=="upload_unknown" and not before else "sent")
        assert uploads[-1]==base64.b64decode(q["image"])
        assert "overview" in states()
    finally:
        with setup.cursor() as cur:
            cur.execute("DROP SCHEMA wokker_yandex_ratings CASCADE; DROP SCHEMA wokker_vendor_reviews CASCADE")
        setup.close()
