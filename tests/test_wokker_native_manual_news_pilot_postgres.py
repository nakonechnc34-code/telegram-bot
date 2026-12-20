"""Real SQL in dedicated loopback PostgreSQL only. No Google access or sends."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import time

import pytest


def test_real_postgres_no_domain_write_and_fail_closed(monkeypatch):
    dsn=os.getenv("WOKKER_MANUAL_NEWS_CI_DSN")
    if dsn!="postgresql://ci:ci@127.0.0.1:5432/wokker_manual_news_ci":
        pytest.skip("requires dedicated disposable PostgreSQL")
    import psycopg2
    from routes import wokker_native_push as push, wokker_native_manual_news_pilot as pilot
    @contextmanager
    def connection():
        db=psycopg2.connect(dsn)
        try:
            with db:
                yield db
        finally:
            db.close()
    monkeypatch.setattr(push,"get_conn",connection)
    monkeypatch.setattr(pilot,"home_access",lambda account:{"news":True})
    title="Reviewed public staff test fixture"
    scope=pilot.Scope("dem01",7,hashlib.sha256(title.encode()).hexdigest(),"wokker-test-project")
    with connection() as db,db.cursor() as cur:
        cur.execute("""
            CREATE TABLE users(user_id bigint PRIMARY KEY,login text,is_super_admin bool,is_fired bool,position text,restaurant_key text);
            CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE restaurants(key text PRIMARY KEY,name text,force_status text);
            CREATE TABLE news(id bigint PRIMARY KEY,title text,restaurant_key text,status text);
            INSERT INTO users VALUES (41,'dem01',true,false,'Суперадмин','point-a'),(42,'dem02',true,false,'Админ','point-b');
            INSERT INTO web_sessions VALUES ('test-owner',41,now()),('test-second',41,now()),('test-other',42,now());
            INSERT INTO restaurants VALUES ('point-a','Point A','open'),('point-b','Point B','open');
        """)
        cur.execute("INSERT INTO news VALUES(7,%s,'point-a','published')",(title,))
        cur.execute(Path("docs/sql/wokker-native-push-pilot.sql").read_text())
        cur.execute(Path("docs/sql/wokker-android-manual-news-pilot.sql").read_text())
    until=int(time.time())+3600
    assert push.register("test-owner",41,until,"fake-public-test-owner-token",9,False)
    def lookup(**kwargs):
        return pilot.lookup(scope,connection=connection,**kwargs)
    def notice(key,uid,ident=None):
        return pilot.read_notice(scope,key,uid,ident,connection=connection)
    with pytest.raises(pilot.PilotBlocked,match="requires_explicit_v9_work_consent"):
        lookup()
    assert push.register("test-owner",41,until,"fake-public-test-owner-token",9,True)
    first,_=lookup()
    assert notice("test-owner",41) is None
    assert push.register("test-second",41,until,"fake-public-test-second-owner-token",10,True)
    with pytest.raises(pilot.PilotBlocked,match="device_missing_or_ambiguous"):
        lookup(expected=first,reserve=True)
    push.revoke("test-second")
    assert push.register("test-other",42,until,"fake-public-test-other-token",9,True)
    target, ident=lookup(expected=first,reserve=True)
    assert target==first and ident==pilot.BASE
    assert notice("test-owner",41)=={"notice":str(ident)}
    assert notice("test-owner",41,ident)=={"notice":str(ident),"target":"news","title":"Тест уведомления: "+title}
    assert notice("test-owner",41,ident+1) is None
    assert notice("test-other",42,ident) is None
    with pytest.raises(pilot.PilotBlocked, match="already_claimed_or_quota"):
        lookup(expected=first,reserve=True)
    with connection() as db,db.cursor() as cur:
        cur.execute("SELECT id,title,restaurant_key,status FROM news")
        assert cur.fetchall()==[(7,title,"point-a","published")]
        cur.execute("UPDATE news SET title=title||' changed' WHERE id=7")
    assert notice("test-owner",41,ident) is None
    with connection() as db,db.cursor() as cur:
        cur.execute("UPDATE news SET title=%s WHERE id=7",(title,))
        cur.execute("UPDATE users SET restaurant_key='point-b' WHERE user_id=41")
    assert notice("test-owner",41,ident) is None
    with connection() as db,db.cursor() as cur:
        cur.execute("UPDATE users SET restaurant_key='point-a' WHERE user_id=41")
        cur.execute("UPDATE wokker_android_manual_news_pilot SET expires_at=now()-interval '1 min'")
    assert notice("test-owner",41,ident) is None
    with connection() as db,db.cursor() as cur:
        cur.execute("UPDATE wokker_android_manual_news_pilot SET expires_at=now()+interval '1 min'")
    assert notice("test-owner",41,ident)
    push.revoke("test-owner")
    assert notice("test-owner",41,ident) is None


    # Reuse the same isolated PostgreSQL with another user/news pair, now APK v14.
    from utils import wokker_owner_news_server_test as server
    from utils.wokker_fcm_direct_credentials import _SECRET_B64

    new_title = "Published APK v14 server-test fixture"
    with connection() as db,db.cursor() as cur:
        cur.execute("INSERT INTO news VALUES(8,%s,'point-b','published')", (new_title,))
    assert push.register("test-other",42,until,"fake-public-test-other-token",14,True)
    scope_hash = hashlib.sha256(new_title.encode()).hexdigest()
    expires = int(time.time())+600
    flags = {"WOKKER_NATIVE_ANDROID_ENABLED":"1","WOKKER_NATIVE_ANDROID_UPDATE_ENABLED":"1",
             "WOKKER_ANDROID_PUSH_ENROLL_ALL":"1","WOKKER_NATIVE_ANDROID_ALL_STAFF":"1",
             "WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF":"1",_SECRET_B64:"synthetic"}
    calls = []

    def make_sender(project, get_token):
        assert project == "wokker-62b62" and get_token() == "synthetic-oauth"
        return lambda token,data:calls.append((token, data))

    deps = dict(lookup=lambda scope, **kw:pilot.lookup(scope, connection=connection, **kw),
                read_notice=lambda *args:pilot.read_notice(*args, connection=connection),
                make_sender=make_sender, get_token=lambda *_a, **_kw:"synthetic-oauth")
    check = dict(flags, **{pilot._SERVER_TEST:f"check:dem02:8:{scope_hash}:{expires}"})
    armed = dict(flags, **{pilot._SERVER_TEST:f"send:dem02:8:{scope_hash}:{expires}"})
    assert server.run_owner_news_test(env=check, **deps) == "dry_run_ready"
    assert calls == []
    assert server.run_owner_news_test(env=armed, **deps) == "provider_accepted_not_delivery_proof"
    assert server.run_owner_news_test(env=armed, **deps) == "already_claimed_or_quota"
    assert calls == [("fake-public-test-other-token", {"kind":"work_event"})]
    with connection() as db,db.cursor() as cur:
        cur.execute("SELECT id,title,status FROM news WHERE id=8")
        assert cur.fetchall() == [(8,new_title,"published")]
