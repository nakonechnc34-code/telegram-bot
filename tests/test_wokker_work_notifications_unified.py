"""No provider, real PostgreSQL locks, actors, session-bound click and isolated worker roles."""
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, closing
from datetime import timedelta
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import psycopg2
from psycopg2.errors import InsufficientPrivilege
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from routes import portal_ios_news as ios, notification_positions as editor, wokker_work_notifications as native
from utils.wokker_notification_contract import Kind, Event, enqueue_if_enabled, restaurant_ref
from utils.wokker_notification_delivery import ProviderOutcome
from utils.wokker_notification_ios_runtime import run_ios_cycle, topics, _ADMIT
from utils.wokker_notification_news_runtime import run_news_cycle
from utils.wokker_notification_schedule_runtime import run_schedule_cycle

DSN = "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci"
SCHEDULE, NEWS = "schedule.published", "news.published"
ROLES = ("wokker_push_news_definer", "wokker_push_schedule_definer", "wokker_push_news_sender",
         "wokker_push_schedule_sender", "wokker_push_ios_sender")


def test_no_channel_inherits_another_switch():
    assert not topics({})
    env = dict(WOKKER_NOTIFICATION_UNIFIED="1", WOKKER_IOS_NEWS_PILOT_LOGIN="fixture",
               WOKKER_IOS_NEWS_ENROLLMENT="1", WOKKER_IOS_SCHEDULE_ENROLLMENT="1",
               WOKKER_IOS_NEWS_SENDER="1", WOKKER_NOTIFICATION_OUTBOX_NEWS="1",
               WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE="1", WOKKER_IOS_SCHEDULE_SENDER="1",
               WOKKER_SCHEDULE_PUBLICATION_START="2026-01-01")
    assert topics(env) == ("news","schedule")
    for gate in env:
        copy = dict(env)
        del copy[gate]
        assert len(topics(copy)) < 2
    assert topics(dict(env, WOKKER_IOS_NEWS_SENDER="0")) == ("schedule",)
    assert topics(dict(env, WOKKER_IOS_SCHEDULE_SENDER="true")) == ("news",)


@pytest.fixture(scope="module")
def template():
    if os.getenv("WOKKER_WORK_CI_DSN") != DSN:
        pytest.skip("requires dedicated disposable loopback test database")
    name = "wk_template_" + uuid4().hex
    made = []
    with closing(psycopg2.connect(DSN)) as admin, admin.cursor() as c:
        admin.autocommit = True
        c.execute(f"CREATE DATABASE {name}")
        try:
            for role in ROLES:
                c.execute(f"CREATE ROLE {role} " + ("NOLOGIN" if role.endswith("definer") else "LOGIN PASSWORD 'ci-test-only'"))
                made.append(role)
            with closing(psycopg2.connect(DSN, dbname=name)) as conn, conn.cursor() as cur:
                conn.autocommit = True
                cur.execute("""
                    CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE, position text,
                        restaurant_key text, is_fired bool NOT NULL DEFAULT false, is_super_admin bool NOT NULL DEFAULT false,
                        office_employee bool NOT NULL DEFAULT false, is_admin bool NOT NULL DEFAULT false);
                    CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint, last_used_at timestamptz NOT NULL DEFAULT now());
                    CREATE TABLE restaurants(key text PRIMARY KEY,name text NOT NULL,force_status text);
                    CREATE TABLE positions(id integer PRIMARY KEY,name text,is_archived bool NOT NULL DEFAULT false);
                    CREATE TABLE control_guest_identity_history(user_id bigint);
                    CREATE TABLE schedule_days(restaurant_key text, work_date date, revision int, shifts jsonb,
                                               PRIMARY KEY(restaurant_key,work_date));
                    CREATE TABLE schedule_day_publications(restaurant_key text,work_date date,revision int, shifts jsonb,
                        PRIMARY KEY(restaurant_key,work_date,revision));
                    CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text);
                    CREATE TABLE news(id integer PRIMARY KEY,status text,restaurant_key text);
                """)
                for path in ("notification-outbox-draft", "notification-delivery-draft", "notification-supervisor-draft",
                             "native-push-pilot", "notification-position-policy-draft", "push-news-runtime",
                             "push-news-position-policy-stage", "push-schedule-runtime-draft",
                             "ios-news-subscription-draft", "ios-news-publications-draft",
                             "ios-news-claim-draft", "notification-unified"):
                    cur.execute(Path("docs/sql/wokker-" + path + ".sql").read_text())
            yield name
        finally:
            c.execute(f"DROP DATABASE {name}")
            for role in made:
                c.execute(f"DROP ROLE {role}")


@pytest.fixture
def db(template, monkeypatch):
    name = "wk_case_" + uuid4().hex
    with closing(psycopg2.connect(DSN)) as admin, admin.cursor() as c:
        admin.autocommit = True
        c.execute(f"CREATE DATABASE {name} TEMPLATE {template}")
        try:
            @contextmanager
            def connect():
                with closing(psycopg2.connect(DSN, dbname=name)) as conn, conn:
                    yield conn

            def query(statement, params=(), role=None):
                with connect() as conn, conn.cursor() as cur:
                    if role:
                        assert role in ROLES
                        cur.execute("SET LOCAL ROLE " + role)
                    cur.execute(statement, params)
                    return cur.fetchall() if cur.description else []

            for module in (ios,editor,native):
                monkeypatch.setattr(module,"get_conn",connect)
            day = query("SELECT (now() AT TIME ZONE 'Europe/Moscow')::date")[0][0]
            key = ec.generate_private_key(ec.SECP256R1())
            public = base64.urlsafe_b64encode(key.public_key().public_bytes(
                serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)).decode().rstrip("=")
            env = dict(WOKKER_NOTIFICATION_UNIFIED="1", WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE="1",
                WOKKER_NOTIFICATION_OUTBOX_NEWS="1", WOKKER_WORK_PUSH_STAFF_DELIVERY="1",
                WOKKER_WORK_NOTIFICATION_NEWS_POSITION_POLICY="1", WOKKER_IOS_NEWS_ENROLLMENT="1",
                WOKKER_IOS_SCHEDULE_ENROLLMENT="1", WOKKER_IOS_SCHEDULE_SENDER="1", WOKKER_IOS_NEWS_SENDER="1",
                WOKKER_IOS_NEWS_PILOT_LOGIN="fixture", WOKKER_IOS_NEWS_PUBLIC_KEY=public,
                WOKKER_IOS_NEWS_VAPID_SUBJECT="mailto:pilot@example.test",
                WOKKER_IOS_NEWS_PRIVATE_PEM=key.private_bytes(serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode(),
                WOKKER_SCHEDULE_PUBLICATION_START=day.isoformat())
            for k,v in env.items():
                monkeypatch.setenv(k,v)
            query("""
              INSERT INTO restaurants VALUES ('a','Point A','open'),('b','Point B','open');
              INSERT INTO positions VALUES (1,'Холодный цех'),(2,'Горячий цех'),(3,'Повар');
              INSERT INTO users(user_id,login,position,restaurant_key) VALUES
                (1,'fixture','Холодный цех','a'), (2,'second','Горячий цех','a'),
                (3,'foreign','Холодный цех','b'), (4,'cook','Повар','a'), (5,'guest','Холодный цех','a'),
                (6,'fired','Холодный цех','a'), (7,'removed','Холодный цех','a'), (8,'admin','Суперадмин',NULL);
              UPDATE users SET is_fired=true WHERE user_id=6;
              UPDATE users SET is_super_admin=true WHERE user_id=8;
              INSERT INTO control_guest_identity_history VALUES (5);
              INSERT INTO web_sessions(token,user_id) SELECT 'android-'||user_id,user_id FROM users WHERE user_id<>8;
              INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,work_consent,installed,expires_at)
                SELECT token,md5(token),'synthetic-fixture-token-'||user_id,user_id<>7,16,now()+interval '1 day' FROM web_sessions;
              INSERT INTO web_sessions(token,user_id) VALUES ('apple',1),('not-pilot',2);
              INSERT INTO wokker_push_runtime.news_settings VALUES (true,clock_timestamp());
              INSERT INTO wokker_push_policy.news_rollout VALUES (true,clock_timestamp());
              INSERT INTO wokker_push_schedule.settings VALUES (true,clock_timestamp(),%s);
              INSERT INTO wokker_ios_news_queue.activation(starts_at,ends_at) VALUES (now(),now()+interval '1 day');
            """,(day,))
            def activate():
                query("""INSERT INTO wokker_work.rollout(channel,kind,pilot_login,ends_at)
                         SELECT ch,k,CASE WHEN ch='ios' THEN 'fixture' END,clock_timestamp()+interval '1 day'
                         FROM unnest(ARRAY['ios','android']) ch CROSS JOIN unnest(ARRAY['news.published','schedule.published']) k""")

            def consent(schedule=True,session="apple"):
                return ios.sync_save(session,"https://web.push.apple.com/synthetic",{
                    "p256dh":public,"auth":base64.urlsafe_b64encode(b"a"*16).decode().rstrip("=")},schedule)

            def publish(rev, items=((1,1,600),), date=day, breaks=None):
                shifts = json.dumps([dict(employee_id=uid,role_id=role,start=start,end=start+90,
                                          **({} if breaks is None else {'breaks':breaks}))
                                     for uid,role,start in items])
                with connect() as conn, conn.cursor() as cur:
                    cur.execute("""INSERT INTO schedule_days VALUES ('a',%s,%s,%s)
                        ON CONFLICT(restaurant_key,work_date) DO UPDATE SET revision=EXCLUDED.revision,shifts=EXCLUDED.shifts;
                        INSERT INTO schedule_day_publications VALUES ('a',%s,%s,%s) ON CONFLICT DO NOTHING""",
                        (date,rev,shifts)*2)
                    return enqueue_if_enabled(cur,Event(Kind.SCHEDULE_PUBLISHED,f"pub:{restaurant_ref('a')}:{date}:{rev}","a"))

            def news(i):
                with connect() as conn, conn.cursor() as cur:
                    cur.execute("INSERT INTO news(id,status) VALUES (%s,'published')",(i,))
                    return enqueue_if_enabled(cur, Event(Kind.NEWS_PUBLISHED,f"news:{i}"))

            def take():
                return query("SELECT * FROM wokker_work.android_schedule(%s)",(day,),role=ROLES[3])

            def apple(kind=SCHEDULE):
                return query("SELECT handle::text FROM wokker_work.ios_take(%s,'fixture',%s)",(kind,day),ROLES[4])

            yield SimpleNamespace(**locals())
        finally:
            c.execute(f"DROP DATABASE {name}")


def test_published_personal_changes_only_and_android_only_apk(db):
    assert db.consent() and not db.consent(session="not-pilot")
    db.publish(1,[(2,2,520)])
    assert db.take()==db.apple()==[]
    db.activate()
    rows = [(1,1,600),(1,1,810),(2,2,520),(3,1,600),(4,3,600),(5,1,600),(6,1,600),(7,1,600)]
    first=db.publish(2,rows)
    assert db.publish(2,rows) is None
    assert db.take()==[(first,1,1,"synthetic-fixture-token-1")]
    assert len(db.apple())==1
    assert db.take()==db.apple()==[]
    db.publish(3,list(reversed(rows)))
    assert db.take()==db.apple()==[]
    second=db.publish(4,[(1,1,600),(1,1,810),(2,2,650)])
    assert db.take()==[(second,2,1,"synthetic-fixture-token-2")]
    assert db.take()==db.apple()==[]
    db.query("INSERT INTO wokker_notification_outbox(kind,occurrence) VALUES ('android.release','release:99')")
    assert db.apple("android.release")==[]
    assert db.query("SELECT 1 FROM wokker_work.targets WHERE kind='android.release'")==[]
    with pytest.raises(InsufficientPrivilege):
        db.query("SELECT endpoint FROM wokker_ios_news.subscriptions",role=ROLES[4])
    with pytest.raises(InsufficientPrivilege):
        db.query("SELECT * FROM wokker_work.android_news()",role=ROLES[3])


@pytest.mark.parametrize("change",[
    "UPDATE users SET restaurant_key='b' WHERE user_id=1",
    "UPDATE users SET position='Горячий цех' WHERE user_id=1",
    "UPDATE users SET is_fired=true WHERE user_id=1",
    "UPDATE users SET is_super_admin=true WHERE user_id=1",
    "INSERT INTO control_guest_identity_history VALUES (1)",
    "UPDATE restaurants SET force_status='closed' WHERE key='a'",
    "DELETE FROM web_sessions WHERE user_id=1",
    "UPDATE web_sessions SET last_used_at=now()-interval '31 days' WHERE user_id=1",
    "DELETE FROM wokker_work.rollout",
    "UPDATE wokker_native_push_devices SET work_consent=false; DELETE FROM wokker_work.schedule_subscriptions",
])
def test_revocation_before_claim(db,change):
    db.activate()
    assert db.consent()
    db.publish(1)
    db.query(change)
    assert db.take()==db.apple()==[]


def test_new_consent_does_not_authorize_an_old_publication(db):
    db.activate()
    assert db.consent(schedule=False)
    db.publish(1)
    db.query("UPDATE wokker_native_push_devices SET work_consent=false")
    db.query("UPDATE wokker_native_push_devices SET work_consent=true")
    assert db.consent()
    assert db.apple()==db.take()==[]
    db.publish(2,[(1,1,640)])
    assert ios.sync_save("apple",schedule=True) and db.consent()
    assert db.apple()==[]
    assert len(db.take())==1
    db.news(101)
    assert len(db.apple(NEWS))==1


def test_matrix_shared_for_both_channels_and_both_topics(db):
    db.activate()
    assert db.consent() and db.consent(schedule=False)
    db.publish(1)
    db.news(31)
    cells=(("cold_shop",NEWS),("cold_shop",SCHEDULE))
    doc=editor.edit_matrix(8,cells,0)
    assert doc["unified"] and not doc["draft"] and doc["revision"]==1
    with pytest.raises(editor.Conflict):
        editor.edit_matrix(8,(),0)
    editor.edit_matrix(8,(),1)
    assert db.apple(NEWS)==db.take()==db.apple()==[]
    assert db.query("SELECT DISTINCT state FROM wokker_work.targets WHERE uid=1")==[("suppressed",)]
    with pytest.raises(PermissionError):
        editor.edit_matrix(2,(),2)
    assert db.query("SELECT count(*) FROM admin_audit")==[(2,)]


def test_queue_commit_crash_expiry_and_concurrent_claim(db):
    db.activate()
    assert db.consent()
    db.publish(1)
    with pytest.raises(RuntimeError):
        with db.connect() as conn, conn.cursor() as c:
            c.execute("SELECT * FROM wokker_work.android_schedule(%s)", (db.day,))
            assert c.fetchone()
            raise RuntimeError("abort before commit")
    with ThreadPoolExecutor(4) as executor:
        assert sum(len(items) for items in executor.map(lambda _: db.take(),range(4)))==1
        handles=[x for items in executor.map(lambda _: db.apple(),range(4)) for x in items]
        assert len(handles)==1
    db.query("""UPDATE wokker_work.targets SET lease_until=now()-interval '1 second';
                UPDATE wokker_notification_deliveries SET lease_until=now()-interval '1 second'""")
    assert db.take()==db.apple()==[]
    assert db.query("SELECT DISTINCT state FROM wokker_work.targets")==[("uncertain",)]
    assert db.query("SELECT state FROM wokker_notification_deliveries")==[("uncertain",)]
    assert db.query("SELECT wokker_work.ios_finish(%s,'accepted')",handles[0],ROLES[4])==[(None,)]
    assert db.take()==db.apple()==[]


def test_current_revision_and_authorized_tap_only(db):
    db.activate()
    assert db.consent()
    day=db.day+timedelta(days=7-db.day.weekday())
    db.publish(1,date=day)
    current=db.publish(2,[(1,1,660)],date=day)
    assert db.take()[0][0]==current
    token=db.apple()[0][0]
    assert ios._open_work("apple",token)=={"target":"personal_schedule","week":"next"}
    assert ios._open_work("not-pilot",token) is None
    assert native.read_staff_delivery("android-1",1,current)=={
        "target":"personal_schedule","day":day.isoformat(),"shifts":[[660,750]],"notice":str(current)}
    assert native.read_staff_delivery("android-2",2,current) is None
    editor.edit_matrix(8,(("cold_shop",SCHEDULE),),0)
    assert ios._open_work("apple",token) is None
    assert native.read_staff_delivery("android-1",1,current) is None
    db.publish(3,[],date=day)
    editor.edit_matrix(8,(),1)
    assert ios._open_work("apple",token) is None
    assert native.read_staff_delivery("android-1",1,current) is None
    assert db.take()==db.apple()==[]


def test_isolated_transports_and_tap_after_logout(db):
    db.activate()
    assert db.consent() and db.consent(schedule=False)
    db.publish(1)
    db.news(101)
    sends=[]

    class Transport:
        def request(self, method, url, **kwargs):
            assert url=="https://web.push.apple.com/synthetic" and method=="POST"
            assert kwargs["retries"] is False and kwargs["redirect"] is False
            assert kwargs["headers"]["Content-Encoding"]=="aes128gcm"
            assert b"fixture" not in kwargs["body"]
            assert db.query("SELECT 1 FROM wokker_work.targets WHERE channel='ios' AND state='sending'")
            sends.append("apple")
            return SimpleNamespace(status=201,close=lambda:None,release_conn=lambda:None)

        def clear(self):
            pass

    async def provide(token):
        assert token=="synthetic-fixture-token-1"
        assert db.query("SELECT 1 FROM wokker_notification_deliveries WHERE state='sending'")
        sends.append("firebase")
        return SimpleNamespace(outcome=ProviderOutcome.ACCEPTED)

    async def run():
        for role in ROLES[2:]:
            async with asyncpg.create_pool(host="127.0.0.1",port=5432,database=db.name,user=role,
                                           password="ci-test-only",min_size=1,max_size=2) as pool:
                if role==ROLES[4]:
                    assert await pool.fetchval(_ADMIT,db.name)
                    for topic in ("news","schedule"):
                        assert await run_ios_cycle(pool,topic,db.env,transport_factory=Transport)=="accepted"
                        assert await run_ios_cycle(pool,topic,db.env,transport_factory=Transport) is None
                elif role==ROLES[3]:
                    assert await run_schedule_cycle(pool,sender=provide,enabled=True,unified=True,first_day=db.day)=="accepted"
                else:
                    assert await run_news_cycle(pool,sender=provide,enabled=True,position_policy=True,unified=True)=="accepted"
    asyncio.run(run())
    assert sends==["firebase","firebase","apple","apple"]
    tokens=dict(db.query("SELECT kind,handle::text FROM wokker_work.targets WHERE channel='ios'"))
    assert ios._open_work("apple",tokens[NEWS])=={"target":"news"}
    assert ios._open_work("apple",tokens[SCHEDULE])["target"]=="personal_schedule"
    db.query("DELETE FROM web_sessions WHERE user_id=1")
    assert all(ios._open_work("apple",token) is None for token in tokens.values())
    assert native.read_staff_delivery("android-1",1) is None


def test_other_workers_edit_does_not_lose_or_repeat_pending_shift(db):
    db.activate()
    assert db.consent()
    db.publish(1,[(1,1,550),(2,2,810)])
    latest=db.publish(2,[(1,1,550),(2,2,880)])
    assert db.query("SELECT * FROM wokker_push_schedule.take_schedule()",role=ROLES[3])==[]
    assert [db.take()[0][:2],db.take()[0][:2]]==[(latest,1),(latest,2)]
    assert len(db.apple())==1
    db.publish(3,[(1,1,550),(2,2,880)])
    assert db.take()==db.apple()==[]


def test_ios_transport_ambiguity_and_bad_key_are_safe(db):
    db.activate()
    assert db.consent()
    db.publish(1)
    transmitted=[]

    class Uncertain:
        def request(self,*args,**kw):
            transmitted.append(True)
            raise TimeoutError()

        def clear(self):
            pass

    async def run():
        async with asyncpg.create_pool(host="127.0.0.1",port=5432,database=db.name,user=ROLES[4],
                                       password="ci-test-only",min_size=1,max_size=2) as pool:
            invalid=dict(db.env,WOKKER_IOS_NEWS_PUBLIC_KEY="bad")
            assert await run_ios_cycle(pool,"schedule",invalid,transport_factory=Uncertain) is None
            assert await run_ios_cycle(pool,"schedule",db.env,transport_factory=Uncertain)=="uncertain"
            assert await run_ios_cycle(pool,"schedule",db.env,transport_factory=Uncertain) is None
            assert transmitted==[True]
    asyncio.run(run())


def test_iphone_http_consent_open_and_revoke_while_paused(db,monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from routes import portal_pilot

    db.activate()
    monkeypatch.setattr(portal_pilot,"primary_enabled",lambda req:True)
    monkeypatch.setattr(ios,"is_portal_same_origin",lambda req:req.headers.get("Origin")=="https://example.test")
    monkeypatch.setattr(ios,"is_mobile_portal_session",lambda req:req.cookies.get("mobile")=="yes")
    monkeypatch.setattr(ios,"_request_db_key",lambda req:req.cookies.get("session"))
    path="/api/portal/mobile/ios-work/open"
    body={"action":"subscribe","consent":True,"subscription":{"endpoint":"https://web.push.apple.com/synthetic",
          "keys":{"auth":base64.urlsafe_b64encode(b"a"*16).decode().rstrip("="),
                  "p256dh":db.env["WOKKER_IOS_NEWS_PUBLIC_KEY"]}}}

    async def run():
        app=web.Application()
        ios.register(app)
        headers={"Cookie":"mobile=yes; session=apple","Origin":"https://example.test"}
        async with TestClient(TestServer(app)) as client:
            async def post(payload,status,*,url=ios.SCHEDULE_PATH,auth=headers):
                resp=await client.post(url,headers=auth,json=payload)
                assert resp.status==status,await resp.text()
                if status==200:
                    return await resp.json()
            await post(body,403,auth={**headers,"Origin":"https://foreign.example"})
            await post(body,401,auth={**headers,"Cookie":"mobile=yes; session=not-pilot"})
            await post(dict(body,consent=False),400)
            await post(body,204)
            assert db.query("SELECT count(*) FROM wokker_ios_news.subscriptions")==[(0,)]
            db.publish(1)
            token={"handle":db.apple()[0][0]}
            assert await post(token,200,url=path)=={"target":"personal_schedule","week":"current"}
            await post({**token,"user_id":1},400,url=path)
            await post(token,403,url=path,auth={**headers,"Cookie":"mobile=yes; session=not-pilot"})
            monkeypatch.setenv("WOKKER_IOS_SCHEDULE_ENROLLMENT","0")
            await post(body,404)
            await post({"action":"unsubscribe"},204)
            monkeypatch.setenv("WOKKER_IOS_SCHEDULE_ENROLLMENT","1")
            await post(token,403,url=path)
    asyncio.run(run())


def test_mismatched_publication_start_keeps_both_channels_paused(db):
    db.activate()
    assert db.consent()
    db.publish(1)
    wrong = db.day + timedelta(days=1)
    assert db.query("SELECT * FROM wokker_work.android_schedule(%s)", (wrong,), ROLES[3]) == []
    assert db.query("SELECT * FROM wokker_work.ios_take(%s,'fixture',%s)", (SCHEDULE,wrong), ROLES[4]) == []
    assert db.query("SELECT DISTINCT state FROM wokker_work.targets") == [("pending",)]
    assert db.take() and db.apple()


def test_published_break_change_and_no_legacy_reader(db, monkeypatch):
    db.activate()
    assert db.consent()
    db.publish(1)
    assert db.take() and db.apple()
    db.publish(2, breaks=[])
    assert db.take() == db.apple() == []
    event = db.publish(3, breaks=[[620, 630]])
    assert db.take()[0][0] == event and db.apple()
    monkeypatch.setenv("WOKKER_WORK_PUSH_ENABLED", "1")
    monkeypatch.setenv("WOKKER_WORK_PUSH_LOGINS", "fixture")
    monkeypatch.setenv("WOKKER_WORK_PUSH_STAFF_DELIVERY", "0")
    assert not native.enabled()
    assert native.read_current("android-1", 1, event) is None
    monkeypatch.setenv("WOKKER_NOTIFICATION_UNIFIED", "0")
    assert native.enabled()
