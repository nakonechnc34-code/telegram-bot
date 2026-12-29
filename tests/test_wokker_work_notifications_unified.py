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
from psycopg2.errors import InsufficientPrivilege, RaiseException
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
                    CREATE TABLE news(id integer PRIMARY KEY,status text,restaurant_key text,title text DEFAULT 'Fixture news');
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
            env = dict(WOKKER_NOTIFICATION_UNIFIED="1", WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID="1", WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE="1",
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
            def activate(uid=1,login="fixture"):
                query("SELECT wokker_work.select_android_pilot(%s,%s)", (uid,login))
                query("""INSERT INTO wokker_work.rollout(channel,kind,pilot_login,ends_at)
                         SELECT ch,k,CASE WHEN ch='ios' THEN 'fixture' END,clock_timestamp()+interval '1 day'
                         FROM unnest(ARRAY['ios','android']) ch CROSS JOIN unnest(ARRAY['news.published','schedule.published']) k""")

            def consent(schedule=True,session="apple"):
                return ios.sync_save(session,"https://web.push.apple.com/synthetic",{
                    "p256dh":public,"auth":base64.urlsafe_b64encode(b"a"*16).decode().rstrip("=")},schedule)

            def publish(rev, items=((1,1,600),), date=day, breaks=None):
                shifts = json.dumps([dict(employee_id=uid,role_id=role,start=start,end=start+90,
                                          **({} if breaks is None else {'breaks':breaks.get(uid,[]) if isinstance(breaks,dict) else breaks}))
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

            def take(uid=1):
                return query("SELECT * FROM wokker_work.android_schedule(%s,%s)",(day,uid),role=ROLES[3])

            def take_news(uid=1):
                return query("SELECT * FROM wokker_work.android_news(%s)",(uid,),role=ROLES[2])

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
    assert db.take()==db.take(2)==[]
    assert db.query("SELECT uid FROM wokker_work.targets WHERE event_id=%s", (second,))==[]
    assert db.take()==db.apple()==[]
    db.query("INSERT INTO wokker_notification_outbox(kind,occurrence) VALUES ('android.release','release:99')")
    assert db.apple("android.release")==[]
    assert db.query("SELECT 1 FROM wokker_work.targets WHERE kind='android.release'")==[]
    with pytest.raises(InsufficientPrivilege):
        db.query("SELECT endpoint FROM wokker_ios_news.subscriptions",role=ROLES[4])
    with pytest.raises(InsufficientPrivilege):
        db.query("SELECT * FROM wokker_work.android_news(1)",role=ROLES[3])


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
    # Opting in again changes the binding and cannot re-authorize the pilot.
    assert db.take()==[]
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
            c.execute("SELECT * FROM wokker_work.android_schedule(%s,1)", (db.day,))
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
                    assert await run_schedule_cycle(pool,sender=provide,enabled=True,unified=True,pilot_uid=1,first_day=db.day)=="accepted"
                else:
                    assert await run_news_cycle(pool,sender=provide,enabled=True,position_policy=True,unified=True,pilot_uid=1)=="accepted"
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
    assert db.take()[0][:2]==(latest,1)
    assert db.take()==db.take(2)==[]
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
    assert db.query("SELECT * FROM wokker_work.android_schedule(%s,1)", (wrong,), ROLES[3]) == []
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
    assert not native.enabled()
    monkeypatch.delenv("WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID")
    assert native.enabled()


def test_android_pilot_strict_configuration_and_no_legacy_fallback():
    from utils.wokker_notification_contract import ANDROID_PILOT_UID, android_mode_valid, android_pilot_uid
    from utils.wokker_notification_schedule_startup import _GATES, _enabled

    mode = {"WOKKER_NOTIFICATION_UNIFIED":"1", "WOKKER_SCHEDULE_PUBLICATION_START":"2026-01-01",
            **dict.fromkeys(_GATES,"1")}
    assert not _enabled(mode)
    for invalid in ("", "0", "01", "-1", " 1", "1 ", "1,2", "*", "１", "1\n", str(2**63), True, 1, None):
        env = {**mode, ANDROID_PILOT_UID:invalid}
        assert android_pilot_uid(env) is None and not android_mode_valid(env)
        assert not _enabled(env)
    valid = {**mode, ANDROID_PILOT_UID:"42"}
    assert _enabled(valid) and android_pilot_uid(valid)==42
    for value in ("0", "yes", None):
        assert not android_mode_valid(dict(valid,WOKKER_NOTIFICATION_UNIFIED=value))
    # No pool acquisition or call to a provider for an absent or malformed selection.
    for uid in (None, 0, "1,2", True, 2**63):
        assert asyncio.run(run_news_cycle(None, sender=None, enabled=True, position_policy=True,
                                          unified=True, pilot_uid=uid)) is None
        assert asyncio.run(run_schedule_cycle(None, sender=None, enabled=True, first_day="2026-01-01",
                                              unified=True, pilot_uid=uid)) is None


def android_consents(db):
    return db.query("""SELECT session_key,binding,work_consent,expires_at,installed,token_digest
                       FROM wokker_native_push_devices ORDER BY session_key""")


def test_no_default_selection_or_automatic_replacement(db):
    before = android_consents(db)
    with pytest.raises(RaiseException):
        db.query("""INSERT INTO wokker_work.rollout(channel,kind,ends_at)
                    VALUES ('android','news.published',now()+interval '1 hour')""")
    choose = "SELECT wokker_work.select_android_pilot(%s,%s)"
    for pair in ((None,None), (0,"fixture"), (1,"second"), (1,"*"), (1," fixture"),
                 (5,"guest"), (6,"fired"), (7,"removed"), (999,"fixture")):
        with pytest.raises(RaiseException):
            db.query(choose, pair)
    db.query("INSERT INTO users(user_id,login,position,restaurant_key) VALUES (10,'FIXTURE','Холодный цех','a')")
    with pytest.raises(RaiseException):
        db.query(choose, (1,"fixture"))
    db.query("DELETE FROM users WHERE user_id=10")
    db.query("""INSERT INTO web_sessions(token,user_id) VALUES ('another',1);
                INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,work_consent,installed,expires_at)
                VALUES ('another',md5('extra'),'synthetic-extra-android-1',true,16,now()+interval '1 day')""")
    with pytest.raises(RaiseException):
        db.query(choose, (1,"fixture"))
    db.query("DELETE FROM web_sessions WHERE token='another'")
    assert android_consents(db)==before
    db.activate()
    with pytest.raises(RaiseException):
        db.query(choose, (2,"second"))
    with pytest.raises(RaiseException):
        db.query("SELECT wokker_work.clear_android_pilot(2)")
    db.news(401)
    db.publish(1,[(1,1,600),(2,2,605)])
    db.query("SELECT wokker_work.clear_android_pilot(1)")
    assert db.take()==db.take_news()==[]
    assert db.query("SELECT state,count(*) FROM wokker_work.targets GROUP BY state")==[("suppressed",2)]
    assert db.query("SELECT channel,count(*) FROM wokker_work.rollout GROUP BY channel")==[("ios",2)]
    db.news(402)
    db.publish(2,[(1,1,665),(2,2,660)])
    assert not db.query("SELECT 1 FROM wokker_push_runtime.take_news_with_position_policy()",role=ROLES[2])
    assert not db.query("SELECT 1 FROM wokker_push_schedule.take_schedule()",role=ROLES[3])
    assert android_consents(db)==before
    # Deliberate reassignment requires fresh windows. No catch-up.
    db.query(choose,(2,"second"))
    db.query("""INSERT INTO wokker_work.rollout(channel,kind,ends_at)
                SELECT 'android',kind,clock_timestamp()+interval '1 hour' FROM wokker_work.rollout WHERE channel='ios'""")
    assert not db.take(2) and not db.take_news(2)
    db.news(403)
    db.publish(3,[(1,1,670),(2,2,680)])
    assert db.take()==db.take_news()==[]
    assert db.take(2)[0][1]==db.take_news(2)[0][1]==2
    assert android_consents(db)==before


def test_android_exact_one_recipient_real_cycles_restart_and_taps(db,monkeypatch):
    from utils.wokker_notification_contract import ANDROID_PILOT_UID
    before = android_consents(db)
    db.activate(2,"second")
    monkeypatch.setenv(ANDROID_PILOT_UID, "2")
    assert db.consent() and db.consent(schedule=False)
    # A newly eligible employee at the same point, in the same position, has their own opt-in.
    db.query("""INSERT INTO users(user_id,login,position,restaurant_key) VALUES (9,'newcomer','Горячий цех','a');
                INSERT INTO web_sessions(token,user_id) VALUES ('android-9',9);
                INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,work_consent,installed,expires_at)
                VALUES ('android-9',md5('extra'),'synthetic-extra-android-9',true,16,now()+interval '1 day')""")
    rows=[(1,1,550),(2,2,640),(2,2,820),(9,2,700)]
    article=db.news(201)
    shift=db.publish(1,rows)
    assert db.publish(1,rows) is None
    assert db.query("SELECT channel,uid,count(*) FROM wokker_work.targets GROUP BY 1,2 ORDER BY 1")==[
        ("android",2,2),("ios",1,2)]
    assert db.take(1)==db.take_news(1)==db.take(9)==db.take_news(9)==[]
    assert db.query("SELECT 1 FROM wokker_push_runtime.take_news()",role=ROLES[2])==[]
    assert db.query("SELECT 1 FROM wokker_push_schedule.take_schedule()",role=ROLES[3])==[]
    calls=[]
    async def transport(token):
        calls.append(token)
        return SimpleNamespace(outcome=ProviderOutcome.ACCEPTED)

    async def run(uid):
        result=[]
        for role in ROLES[2:4]:
            async with asyncpg.create_pool(host="127.0.0.1",port=5432,database=db.name,user=role,
                                           password="ci-test-only",min_size=1,max_size=1) as pool:
                if role==ROLES[2]:
                    state=await run_news_cycle(pool,sender=transport,enabled=True,unified=True,
                                               position_policy=True,pilot_uid=uid)
                else:
                    state=await run_schedule_cycle(pool,sender=transport,enabled=True,unified=True,
                                                   first_day=db.day,pilot_uid=uid)
                result.append(state)
        return result

    assert asyncio.run(run(1))==[None,None] and not calls
    assert asyncio.run(run(2))==["accepted","accepted"]
    # All pools are closed between cycles. A restart cannot create a second claim.
    assert asyncio.run(run(2))==[None,None]
    assert calls==["synthetic-fixture-token-2"]*2
    assert db.query("SELECT user_id,count(*) FROM wokker_notification_recipient_claims GROUP BY 1")==[(2,2)]
    assert native.read_staff_delivery("android-2",2,article)["title"]=="Fixture news"
    assert native.read_staff_delivery("android-2",2,shift)["shifts"]==[[640,730],[820,910]]
    for uid in (1,9):
        for event in (article,shift):
            assert native.read_staff_delivery(f"android-{uid}",uid,event) is None
    monkeypatch.setenv(ANDROID_PILOT_UID,"1")
    assert native.read_staff_delivery("android-2",2,article) is None
    monkeypatch.setenv(ANDROID_PILOT_UID,"2")
    db.publish(2,[(1,1,550),(2,2,640),(2,2,820),(9,2,780)])
    assert asyncio.run(run(2))==[None,None]
    db.publish(3,[(1,1,550),(2,2,650),(2,2,820),(9,2,780)])
    assert asyncio.run(run(2))==[None,"accepted"]
    assert calls==["synthetic-fixture-token-2"]*3
    assert db.apple(NEWS) and db.apple()
    assert android_consents(db)[:len(before)]==before
    db.query("SELECT wokker_work.clear_android_pilot(2)")
    assert native.read_staff_delivery("android-2",2,article) is None


@pytest.mark.parametrize("change",[
    "UPDATE users SET is_fired=true WHERE user_id=1",
    "UPDATE users SET restaurant_key='b' WHERE user_id=1",
    "UPDATE users SET position='Повар' WHERE user_id=1",
    "UPDATE users SET login='renamed' WHERE user_id=1",
    "INSERT INTO users(user_id,login) VALUES (9,'FIXTURE')",
    "UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='android-1'",
    "UPDATE wokker_native_push_devices SET provider_token='synthetic-replacement-01' WHERE session_key='android-1'",
    "DELETE FROM web_sessions WHERE token='android-1'",
    "INSERT INTO control_guest_identity_history VALUES (1)",
    "INSERT INTO wokker_push_policy.position_denials SELECT 'cold_shop',kind FROM wokker_work.rollout WHERE channel='android'",
])
def test_android_revoked_pilot_cannot_receive_or_open_either_topic(db,change):
    db.activate()
    first = db.news(301)
    db.publish(1,[(1,1,500),(2,2,510)])
    sent_shift = db.take()[0][0]
    assert db.take_news()[0][0]==first
    assert native.read_staff_delivery("android-1",1,first)
    assert native.read_staff_delivery("android-1",1,sent_shift)
    db.news(302)
    db.publish(2,[(1,1,610),(2,2,610)])
    db.query(change)
    assert db.take()==db.take_news()==[]
    assert native.read_staff_delivery("android-1",1,first) is None
    assert native.read_staff_delivery("android-1",1,sent_shift) is None
    db.news(303)
    db.publish(3,[(1,1,660),(2,2,660)])
    assert db.take()==db.take_news()==db.take(2)==db.take_news(2)==[]
    assert db.query("SELECT DISTINCT user_id FROM wokker_notification_recipient_claims")==[(1,)]


def test_parallel_android_selections_and_lost_receipts(db):
    def choose(pair):
        try:
            db.query("SELECT wokker_work.select_android_pilot(%s,%s)", pair)
            return pair[0]
        except RaiseException:
            return None

    with ThreadPoolExecutor(2) as pool:
        winners = list(pool.map(choose, [(1,"fixture"), (2,"second")]))
    assert winners.count(None)==1
    uid = next(x for x in winners if x)
    db.query("""INSERT INTO wokker_work.rollout(channel,kind,ends_at)
                SELECT 'android',kind,clock_timestamp()+interval '1 hour' FROM
                unnest(ARRAY['news.published','schedule.published']) kind""")
    db.publish(1,[(1,1,580),(2,2,620)])
    db.news(501)
    assert db.take(uid)[0][1] == db.take_news(uid)[0][1] == uid
    db.query("""UPDATE wokker_work.targets SET lease_until=now()-interval '1 second';
                UPDATE wokker_notification_deliveries SET lease_until=now()-interval '1 second'""")
    db.query("SELECT wokker_work.clear_android_pilot(%s)",(uid,))
    assert db.query("SELECT state,count(*) FROM wokker_work.targets GROUP BY state")==[("uncertain",2)]
    assert db.query("SELECT state,count(*) FROM wokker_notification_deliveries GROUP BY state")==[("uncertain",2)]
    assert db.take(uid)==db.take_news(uid)==[]
    assert not db.query("SELECT 1 FROM wokker_push_runtime.take_news_with_position_policy()",role=ROLES[2])
    assert not db.query("SELECT 1 FROM wokker_push_schedule.take_schedule()",role=ROLES[3])


def test_iphone_does_not_depend_on_android_selection(db, monkeypatch):
    monkeypatch.delenv("WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID")
    assert db.consent() and db.consent(schedule=False)
    db.query("""INSERT INTO wokker_work.rollout(channel,kind,pilot_login,ends_at)
                SELECT 'ios',kind,'fixture',clock_timestamp()+interval '1 hour' FROM
                unnest(ARRAY['news.published','schedule.published']) kind""")
    db.publish(1)
    db.news(601)
    assert db.take()==db.take_news()==[]
    assert db.query("SELECT DISTINCT channel,uid FROM wokker_work.targets")==[("ios",1)]
    assert ios._open_work("apple",db.apple(NEWS)[0][0])=={"target":"news"}
    assert ios._open_work("apple",db.apple()[0][0])=={"target":"personal_schedule","week":"current"}


def test_missing_or_invalid_selector_never_initializes_android_workers():
    from contextlib import asynccontextmanager
    from unittest.mock import AsyncMock
    from aiohttp import web
    from utils.wokker_notification_aiohttp_lifecycle_draft import _GATES
    from utils.wokker_notification_startup import notification_startup
    from utils.wokker_notification_schedule_startup import schedule_notification_startup
    from utils.wokker_notification_contract import ANDROID_PILOT_UID

    env = dict(dict.fromkeys(_GATES,"1"),
               WOKKER_NOTIFICATION_UNIFIED="1", WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS="1",
               WOKKER_WORK_NOTIFICATION_RUNTIME_SCHEDULE="1", WOKKER_WORK_PUSH_STAFF_DELIVERY="1",
               WOKKER_WORK_NOTIFICATION_NEWS_POSITION_POLICY="1", WOKKER_NOTIFICATION_OUTBOX_NEWS="1",
               WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE="1", WOKKER_SCHEDULE_PUBLICATION_START="2026-01-01",
               WOKKER_WORK_NOTIFICATION_DATABASE_URL="synthetic-news",
               WOKKER_SCHEDULE_NOTIFICATION_DATABASE_URL="synthetic-shift",
               WOKKER_WORK_NOTIFICATION_DATABASE_NAME="fixture", WOKKER_SCHEDULE_NOTIFICATION_DATABASE_NAME="fixture",
               WOKKER_WORK_NOTIFICATION_SENDER_EMAIL="fixture", WOKKER_SCHEDULE_NOTIFICATION_SENDER_EMAIL="fixture")

    async def verify():
        pool = AsyncMock(side_effect=AssertionError("unexpected worker startup"))
        for flags in ({},env,{**env,ANDROID_PILOT_UID:"1,2"},
                      {**env,ANDROID_PILOT_UID:"2","WOKKER_NOTIFICATION_UNIFIED":"0"}):
            app = web.Application()
            for start in (notification_startup, schedule_notification_startup):
                async with asynccontextmanager(start(env=flags,open_pool=pool))(app):
                    assert len(app)==0
        pool.assert_not_awaited()

    asyncio.run(verify())

# The common publication is the deduplication key. Removal of the last
# assignment is a private subtype, never a new addressable audience.
CANCEL = "WOKKER_NOTIFICATION_SCHEDULE_CANCELLATIONS"
IOS_CANCEL = "WOKKER_IOS_SCHEDULE_CANCELLATION_SENDER"


def cancellation_window(db, monkeypatch, *, enable=True, activate=True):
    if activate:
        db.activate()
    assert db.consent()
    if enable:
        monkeypatch.setenv(CANCEL, "1")
        db.env.update({CANCEL: "1", IOS_CANCEL: "1"})
    db.query("""UPDATE wokker_work.rollout SET cancellations_from=clock_timestamp()
                WHERE kind='schedule.published'""")


def cancel_take(db, channel="android", uid=1):
    if channel == "android":
        return db.query("""SET LOCAL wokker_work.allow_cancellation='on';
                        SELECT outbox_id FROM wokker_work.android_schedule(%s,%s)""", (db.day,uid), ROLES[3])
    return db.query("""SET LOCAL wokker_work.allow_cancellation='on';
                    SELECT handle::text FROM wokker_work.ios_take(%s,'fixture',%s)""", (SCHEDULE,db.day), ROLES[4])


def test_cancel_only_last_published_personal_shift(db, monkeypatch):
    # The predecessor may predate the pilot. Consent must exist at removal.
    db.publish(1,[(1,1,540),(1,1,880),(2,2,810)])
    cancellation_window(db,monkeypatch)
    db.query("UPDATE schedule_days SET shifts='[]',revision=2")
    assert not db.query("SELECT 1 FROM wokker_work.targets")
    # Removing one of two shifts is a single ordinary personal change.
    partial = db.publish(3,[(1,1,540),(2,2,810)])
    assert db.take()[0][0] == partial and len(db.apple()) == 1
    assert native.read_staff_delivery("android-1",1,partial)["shifts"] == [[540,630]]
    db.publish(4,[(1,1,540)])
    assert not cancel_take(db) and not cancel_take(db,"ios")
    db.query("UPDATE schedule_days SET shifts='[]',revision=5")
    assert not db.query("SELECT 1 FROM wokker_work.targets WHERE cancelled_from IS NOT NULL")
    cancelled = db.publish(6,[])
    assert db.publish(6,[]) is None
    db.publish(7,[(2,2,550)])  # unrelated edit before delivery
    assert db.query("""SELECT event_id,channel,uid,cancelled_from FROM wokker_work.targets
                       WHERE cancelled_from IS NOT NULL ORDER BY 2""") == [
                           (cancelled,"android",1,4),(cancelled,"ios",1,4)]
    assert not cancel_take(db,uid=2)
    assert cancel_take(db) == [(cancelled,)]
    handle = cancel_take(db,"ios")[0][0]
    assert not cancel_take(db) and not cancel_take(db,"ios")
    assert native.read_staff_delivery("android-1",1,partial) is None
    assert native.read_staff_delivery("android-1",1,cancelled) == {
        "target":"personal_schedule","day":str(db.day),"notice":str(cancelled),"shifts":[]}
    assert ios._open_work("apple",handle) == {
        "target":"personal_schedule","week":"current","cancelled_day":str(db.day)}
    assert native.read_staff_delivery("android-2",2,cancelled) is None
    assert ios._open_work("not-pilot",handle) is None
    db.publish(8,[(2,2,560)])
    assert not cancel_take(db) and not cancel_take(db,"ios")
    db.publish(9)
    assert not ios._open_work("apple",handle)
    assert not native.read_staff_delivery("android-1",1,cancelled)
    db.publish(10,[])
    assert not ios._open_work("apple",handle)
    assert not native.read_staff_delivery("android-1",1,cancelled)


def test_cancel_stub_transports_restart_revoke_and_preserve_consent(db, monkeypatch):
    db.publish(1)
    cancellation_window(db,monkeypatch)
    def consents():
        return android_consents(db), db.query("SELECT binding,consented_at FROM wokker_work.schedule_subscriptions")
    before = consents()
    tomorrow = db.day + timedelta(days=7)
    db.publish(1,date=tomorrow)
    db.publish(3,[],date=tomorrow)
    android, apple = [], []

    async def provide(token):
        android.append(token)
        return SimpleNamespace(outcome=ProviderOutcome.ACCEPTED)

    class Transport:
        def request(self, method, url, **kw):
            assert url == "https://web.push.apple.com/synthetic" and method == "POST"
            assert kw["retries"] is kw["redirect"] is False
            assert kw["headers"]["Content-Encoding"] == "aes128gcm"
            assert str(tomorrow).encode() not in kw["body"]
            apple.append(1)
            return SimpleNamespace(status=201,close=lambda:None,release_conn=lambda:None)

        def clear(self):
            pass

    async def run():
        for role in ROLES[3:]:
            async with asyncpg.create_pool(host="127.0.0.1",port=5432,database=db.name,user=role,
                                           password="ci-test-only",min_size=1,max_size=2) as pool:
                def cycle():
                    if role == ROLES[3]:
                        return run_schedule_cycle(pool,sender=provide,enabled=True,unified=True,pilot_uid=1,
                                                  first_day=db.day,cancellations=True)
                    return run_ios_cycle(pool,"schedule",db.env,transport_factory=Transport)
                await asyncio.gather(cycle(),cycle())

    asyncio.run(run())
    asyncio.run(run())
    assert android == ["synthetic-fixture-token-1"] and apple == [1]
    assert consents() == before
    event, handle = db.query("""SELECT event_id,handle::text FROM wokker_work.targets
                                WHERE channel='ios' AND state='accepted'""")[0]
    assert ios._open_work("apple",handle) == {
        "target":"personal_schedule","week":"next","cancelled_day":str(tomorrow)}
    legacy_expected={"notice":str(event),"target":"personal_schedule","day":str(tomorrow),"shifts":[]}
    before_taps=(db.query("SELECT event_id,channel,uid,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2,3"),
                 db.query("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2"),
                 db.query("SELECT outbox_id,user_id,claimed_at FROM wokker_notification_recipient_claims ORDER BY 1,2"))
    assert native.read_staff_delivery("android-1",1,event)==legacy_expected
    assert ios._open_work("apple",handle)=={"target":"personal_schedule","week":"next","cancelled_day":str(tomorrow)}
    assert native.read_staff_delivery("android-1",1,event)==legacy_expected
    assert (db.query("SELECT event_id,channel,uid,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2,3"),
            db.query("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2"),
            db.query("SELECT outbox_id,user_id,claimed_at FROM wokker_notification_recipient_claims ORDER BY 1,2"))==before_taps
    db.query("UPDATE users SET position='Повар' WHERE user_id=1")
    assert not ios._open_work("apple",handle)
    assert not native.read_staff_delivery("android-1",1,event)


@pytest.mark.parametrize("change", [
    "UPDATE users SET restaurant_key='b' WHERE user_id=1",
    "UPDATE users SET position='Горячий цех' WHERE user_id=1",
    "UPDATE users SET is_fired=true WHERE user_id=1",
    "DELETE FROM web_sessions WHERE user_id=1",
    "INSERT INTO wokker_push_policy.position_denials VALUES ('cold_shop','schedule.published')",
    """UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='android-1';
       DELETE FROM wokker_work.schedule_subscriptions""",
    "UPDATE restaurants SET force_status='closed' WHERE key='a'",
])
def test_cancel_access_checked_on_claim_and_tap(db,monkeypatch,change):
    db.publish(1)
    db.publish(1,date=db.day+timedelta(days=1))
    cancellation_window(db,monkeypatch)
    event = db.publish(2,[])
    assert cancel_take(db) == [(event,)]
    handle = cancel_take(db,"ios")[0][0]
    db.publish(2,[],date=db.day+timedelta(days=1))
    db.query(change)
    assert not cancel_take(db) and not cancel_take(db,"ios")
    assert not ios._open_work("apple",handle)
    assert not native.read_staff_delivery("android-1",1,event)


def test_cancellation_disabled_by_default_and_separate_channel_gates(db,monkeypatch):
    from utils.wokker_notification_contract import cancellations_enabled

    assert not cancellations_enabled({})
    db.publish(1)
    db.activate()
    assert db.consent()
    db.publish(2,[])
    assert not db.query("SELECT 1 FROM wokker_work.targets")
    db.publish(3)
    monkeypatch.setenv(CANCEL, "1")
    db.publish(4,[])  # no database activation
    db.publish(5)
    monkeypatch.delenv(CANCEL)
    cancellation_window(db,monkeypatch,enable=False,activate=False)
    db.publish(6,[])  # database activation alone is insufficient
    assert not db.query("SELECT 1 FROM wokker_work.targets WHERE cancelled_from IS NOT NULL")
    monkeypatch.setenv(CANCEL, "1")
    db.publish(7)
    db.publish(8,[])
    assert db.take() == db.apple() == []  # old workers cannot consume cancellations
    assert db.query("SELECT DISTINCT state FROM wokker_work.targets") == [("suppressed",)]
    db.publish(9)
    db.query("UPDATE wokker_native_push_devices SET installed=14")
    db.publish(10,[])
    assert not cancel_take(db)
    assert len(cancel_take(db,"ios")) == 1


def test_restored_shift_never_replays_previous_removal(db,monkeypatch):
    db.publish(1)
    cancellation_window(db,monkeypatch)
    old = db.publish(2,[])
    db.publish(4)
    latest = db.publish(5,[])
    assert cancel_take(db) == [(latest,)]
    assert len(cancel_take(db,"ios")) == 1
    assert db.query("SELECT DISTINCT state FROM wokker_work.targets WHERE event_id=%s",(old,)) == [("suppressed",)]
    assert not cancel_take(db) and not cancel_take(db,"ios")


def test_no_cancellation_for_foreign_or_invalid_prior_assignment(db,monkeypatch):
    db.publish(1,[(1,2,550),(2,2,650)])
    cancellation_window(db,monkeypatch)
    db.publish(2,[])
    db.publish(4)
    db.query("""UPDATE schedule_day_publications SET shifts=jsonb_set(shifts,'{0,assignment_home}','"b"')
                WHERE revision=4""")
    db.publish(5,[])
    assert not db.query("SELECT 1 FROM wokker_work.targets WHERE cancelled_from IS NOT NULL")
    assert not cancel_take(db) and not cancel_take(db,"ios")


def test_repository_draft_repeated_publication_and_pilot_shutdown(db,monkeypatch):
    from utils import schedule_repository as store
    monkeypatch.setattr(store, "get_conn", db.connect)
    db.query("""ALTER TABLE restaurants ADD COLUMN territory_manager_id bigint, ADD COLUMN hours text;
                ALTER TABLE schedule_day_publications ADD COLUMN published_by bigint""")
    db.publish(1,[(1,1,550),(2,2,670)])
    cancellation_window(db,monkeypatch)
    db.query("UPDATE schedule_days SET revision=4,shifts='[]'")
    assert not db.query("SELECT 1 FROM wokker_work.targets")
    with pytest.raises(store.ScheduleForbidden):
        store.publish_day(2,"a",db.day,4)
    with pytest.raises(store.ScheduleConflict):
        store.publish_day(8,"a",db.day,3)
    assert not db.query("SELECT 1 FROM wokker_work.targets")
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: store.publish_day(8,"a",db.day,4)["published"], range(2)))
    assert sorted(results) == [False,True]
    assert db.query("SELECT uid,channel,cancelled_from FROM wokker_work.targets ORDER BY channel") == [
        (1,"android",1),(1,"ios",1)]
    db.query("SELECT wokker_work.clear_android_pilot(1)")
    assert not cancel_take(db) and not cancel_take(db,uid=2)
    assert len(cancel_take(db,"ios")) == 1
    assert not db.query("SELECT 1 FROM wokker_push_schedule.take_schedule()", role=ROLES[3])


def test_cancel_activation_cutoff_and_new_consent(db,monkeypatch):
    db.publish(1)
    cancellation_window(db,monkeypatch)
    db.query("""UPDATE wokker_work.rollout SET cancellations_from=clock_timestamp()+interval '1 hour'
                WHERE kind='schedule.published'""")
    db.publish(2,[])
    assert not db.query("SELECT 1 FROM wokker_work.targets")
    db.query("""UPDATE wokker_work.rollout SET cancellations_from=clock_timestamp()
                WHERE kind='schedule.published'""")
    assert not cancel_take(db) and not cancel_take(db,"ios")
    db.publish(3)
    db.publish(4,[])
    db.query("""UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='android-1';
                UPDATE wokker_native_push_devices SET work_consent=true WHERE session_key='android-1';
                DELETE FROM wokker_work.schedule_subscriptions""")
    assert db.consent()
    assert not cancel_take(db) and not cancel_take(db,"ios")


def test_cancellation_uncertain_after_restart_and_no_retry(db,monkeypatch):
    db.publish(1)
    cancellation_window(db,monkeypatch)
    db.publish(2,[])
    assert cancel_take(db) and cancel_take(db,"ios")
    db.query("""UPDATE wokker_work.targets SET lease_until=now()-interval '1 second';
                UPDATE wokker_notification_deliveries SET lease_until=now()-interval '1 second'""")
    for _ in range(2):
        assert not cancel_take(db) and not cancel_take(db,"ios")
    assert db.query("SELECT channel,state FROM wokker_work.targets ORDER BY channel") == [
        ("android","uncertain"),("ios","uncertain")]
    assert db.query("SELECT state FROM wokker_notification_deliveries") == [("uncertain",)]

STAFF_SQL = Path("docs/sql/wokker-notification-staff-activate.sql").read_text()
PAUSE_SQL = Path("docs/sql/wokker-notification-unified-rollback.sql").read_text()


def staff_env(db,monkeypatch):
    for name in ("WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID","WOKKER_IOS_NEWS_PILOT_LOGIN"):
        monkeypatch.delenv(name,raising=False)
        db.env.pop(name,None)
    db.env.update(WOKKER_NOTIFICATION_AUDIENCE="staff",WOKKER_NOTIFICATION_SCHEDULE_CANCELLATIONS="1",
                  WOKKER_ANDROID_SCHEDULE_CANCELLATION_SENDER="1",WOKKER_IOS_SCHEDULE_CANCELLATION_SENDER="1")
    for key,value in db.env.items():
        monkeypatch.setenv(key,value)


def activate_staff(db):
    db.query(PAUSE_SQL)
    db.query("DELETE FROM wokker_work.rollout")
    db.query("""SELECT set_config('wokker_work.start_at',(clock_timestamp()+interval '200 ms')::text,false);
                SELECT set_config('wokker_work.first_day',%s,false);""" + STAFF_SQL,(str(db.day),))
    db.query("SELECT pg_sleep(greatest(0,extract(epoch FROM max(starts_at)-clock_timestamp()))) FROM wokker_work.rollout")


def staff_apple(db,session,*,schedule=True):
    return ios.sync_save(session, "https://web.push.apple.com/synthetic-"+session,
                         {"p256dh":db.public,"auth":base64.urlsafe_b64encode(b"a"*16).decode().rstrip("=")},schedule)


def staff_run(db):
    android,apple=[],[]

    async def provide(token):
        android.append(token)
        return SimpleNamespace(outcome=ProviderOutcome.ACCEPTED)

    class Transport:
        def request(self,method,url,**kw):
            assert url.startswith("https://web.push.apple.com/synthetic-") and method == "POST"
            assert kw["retries"] is kw["redirect"] is False
            assert kw["headers"]["Content-Encoding"] == "aes128gcm"
            apple.append(url.rsplit("-",1)[1])
            return SimpleNamespace(status=201,close=lambda:None,release_conn=lambda:None)
        def clear(self):
            pass

    async def run():
        from utils.wokker_notification_batch import drain_staff
        from utils.wokker_notification_news_runtime import admit_news_runtime
        from utils.wokker_notification_schedule_startup import _admit
        for role in ROLES[2:]:
            async with asyncpg.create_pool(host="127.0.0.1",port=5432,database=db.name,user=role,
                                           password="ci-test-only",min_size=1,max_size=2) as pool:
                if role==ROLES[2]:
                    assert await admit_news_runtime(pool,("news",),db.name,position_policy=True)
                    await drain_staff(lambda:run_news_cycle(pool,sender=provide,enabled=True,
                        unified=True,position_policy=True,staff=True),lambda:True)
                if role==ROLES[3]:
                    assert await _admit(pool,db.name)
                    await drain_staff(lambda:run_schedule_cycle(pool,sender=provide,enabled=True,
                        unified=True,first_day=db.day,staff=True,cancellations=True),lambda:True)
                if role==ROLES[4]:
                    assert await pool.fetchval(_ADMIT,db.name)
                    for topic in ("news","schedule"):
                        await drain_staff(lambda:run_ios_cycle(pool,topic,db.env,transport_factory=Transport),lambda:True)

    asyncio.run(run())
    return sorted(int(token.rsplit("-",1)[1]) for token in android),sorted(apple)


def test_staff_release_two_channels_current_rights_and_no_history(db,monkeypatch):
    staff_env(db,monkeypatch)
    db.query("""UPDATE wokker_native_push_devices SET installed=18 WHERE session_key='android-2';
                INSERT INTO web_sessions(token,user_id) VALUES ('cook',4),('guest',5),('gone',6)""")
    for session in ("apple","not-pilot"):
        assert staff_apple(db,session) and staff_apple(db,session,schedule=False)
    assert not staff_apple(db,"cook") and staff_apple(db,"cook",schedule=False)
    assert not staff_apple(db,"guest",schedule=False) and not staff_apple(db,"gone",schedule=False)
    def consent_snapshot():
        return (android_consents(db),db.query("SELECT binding FROM wokker_work.schedule_subscriptions ORDER BY 1"),
                db.query("SELECT binding FROM wokker_ios_news.subscriptions ORDER BY 1"))
    before=consent_snapshot()
    db.news(501)
    db.publish(1,[(1,1,550),(2,2,650)])
    activate_staff(db)
    matrix=editor.edit_matrix(8)
    assert all("Окно для сотрудников" in row["status"] for row in matrix["kinds"]
               if row["key"] in (NEWS,SCHEDULE))
    assert db.query("SELECT count(*),count(DISTINCT starts_at) FROM wokker_work.windows() w JOIN wokker_work.rollout r USING(kind,channel)")==[(4,1)]
    assert not db.query("SELECT 1 FROM wokker_work.targets")
    assert staff_run(db)==([],[])
    news=db.news(502)
    assert not db.take_news(1) and not db.apple(NEWS)  # legacy selectors cannot consume staff targets
    assert staff_run(db)==([1,2,3,4],["apple","cook","pilot"])
    assert staff_run(db)==([],[])
    assert native.read_staff_delivery("android-2",2,news)["target"]=="news"
    assert not native.read_staff_delivery("android-1",2,news)
    # Only the current employee's changed breaks should notify.
    db.publish(2,[(1,1,550),(2,2,650)],breaks={1:[[580,590]]})
    assert staff_run(db)==([1],["apple"])
    changed=db.publish(3,[(1,1,550),(2,2,690)],breaks={1:[[580,590]]})
    assert staff_run(db)==([2],["pilot"])
    assert not native.read_staff_delivery("android-1",1,changed)
    db.query("UPDATE schedule_days SET shifts='[]',revision=4")
    assert staff_run(db)==([],[])
    event=db.publish(5,[])
    assert not db.publish(5,[])
    assert staff_run(db)==([1,2],["apple","pilot"])
    assert staff_run(db)==([],[])
    for uid in (1,2):
        assert native.read_staff_delivery(f"android-{uid}",uid,event)["shifts"]==[]
    token=db.query("SELECT handle::text FROM wokker_work.targets WHERE uid=2 AND channel='ios' AND event_id=%s",(event,))[0][0]
    assert ios._open_work("not-pilot",token)["cancelled_day"]==str(db.day)
    assert not ios._open_work("apple",token)
    assert before==consent_snapshot()
    db.query("UPDATE users SET restaurant_key='b' WHERE user_id=2")
    assert not native.read_staff_delivery("android-2",2,event) and not ios._open_work("not-pilot",token)
    db.news(503)
    db.query(PAUSE_SQL)
    assert staff_run(db)==([],[])
    assert not native.read_staff_delivery("android-1",1,event)
    activate_staff(db)
    assert before==consent_snapshot() and staff_run(db)==([],[])
    assert not native.read_staff_delivery("android-1",1,event)


@pytest.mark.parametrize("version,allowed",[(14,False),(16,True),(17,False),(18,True),(19,False)])
def test_staff_cancellation_version_allowlist(db,monkeypatch,version,allowed):
    staff_env(db,monkeypatch)
    db.query("UPDATE wokker_native_push_devices SET installed=%s WHERE session_key='android-1'",(version,))
    db.publish(1)
    activate_staff(db)
    event=db.publish(2,[])
    assert staff_run(db)==([1] if allowed else [],[])
    assert bool(native.read_staff_delivery("android-1",1,event)) is allowed
    db.query("UPDATE wokker_native_push_devices SET installed=17 WHERE session_key='android-1'")
    assert not native.read_staff_delivery("android-1",1,event)


def test_staff_activation_cannot_inherit_an_implicit_or_conflicting_selector():
    from utils.wokker_notification_contract import staff_audience, android_mode_valid, valid_target
    base={"WOKKER_NOTIFICATION_UNIFIED":"1","WOKKER_NOTIFICATION_AUDIENCE":"staff"}
    assert staff_audience(base) and android_mode_valid(base)
    assert not valid_target(True,None,False) and not valid_target(True,1,True)
    for conflict in ({"WOKKER_NOTIFICATION_UNIFIED":"0"},{"WOKKER_NOTIFICATION_AUDIENCE":"*"},
                     {"WOKKER_NOTIFICATION_AUDIENCE":""},{"WOKKER_IOS_NEWS_PILOT_LOGIN":"abc"},
                     {"WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID":"1"},{"WOKKER_WORK_PUSH_ENABLED":"1"}):
        env={**base,**conflict}
        assert not staff_audience(env) and not android_mode_valid(env) and not topics(env)


def test_staff_roles_matrix_revocation_recovery_and_multiple_devices(db,monkeypatch):
    staff_env(db,monkeypatch)
    db.query("""INSERT INTO positions VALUES (4,'Управляющий смены');
                INSERT INTO users(user_id,login,position,restaurant_key) VALUES
                    (11,'manager','Управляющий смены','a'),(12,'hr','HR','a'),
                    (13,'territory','Территориальный управляющий','a'),(14,'unknown','Другая','a');
                INSERT INTO web_sessions(token,user_id) VALUES ('manager-ios',11),('other-android',1);
                INSERT INTO web_sessions(token,user_id) SELECT 'android-'||user_id,user_id FROM users WHERE user_id>=11;
                UPDATE web_sessions SET last_used_at=now()-interval '2 days' WHERE token='android-1';
                INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,work_consent,installed,expires_at)
                 SELECT token,md5(token),'synthetic-fixture-token-'||CASE WHEN user_id=1 THEN 101 ELSE user_id END,
                        true,18,now()+interval '1 day' FROM web_sessions WHERE token='other-android' OR
                        (user_id>=11 AND token LIKE 'android-%%')""")
    assert staff_apple(db,"manager-ios") and staff_apple(db,"manager-ios",schedule=False)
    activate_staff(db)
    news=db.news(701)
    db.query("UPDATE users SET is_fired=true WHERE user_id=3")
    db.query("DELETE FROM web_sessions WHERE token='android-2'")
    db.query("UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='android-4'")
    assert staff_run(db)==([11,12,13,101],["ios"])
    assert not native.read_staff_delivery("android-1",1,news)
    assert native.read_staff_delivery("other-android",1,news)["target"]=="news"
    shifts=[(1,1,610),(11,4,770),(4,3,830)]
    event=db.publish(1,shifts)
    assert staff_run(db)==([11,101],["ios"])
    assert native.read_staff_delivery("android-11",11,event)["shifts"]==[[770,860]]
    handle=db.query("SELECT handle::text FROM wokker_work.targets WHERE event_id=%s AND channel='ios'",(event,))[0][0]
    db.publish(2,[(1,1,610)])
    editor.edit_matrix(8,(("shift_manager",SCHEDULE),),0)
    assert not native.read_staff_delivery("android-11",11,event)
    assert not ios._open_work("manager-ios",handle)
    editor.edit_matrix(8,(),1)
    assert staff_run(db)==([],[])
    db.publish(3,shifts)
    assert staff_run(db)==([11],["ios"])
    db.publish(4,[])
    db.query("DELETE FROM web_sessions WHERE token='other-android'")
    # A transport may have accepted the request. Expired claims are terminal.
    db.query("SET LOCAL wokker_work.staff='on'; SET LOCAL wokker_work.allow_cancellation='on'; "
             "SELECT * FROM wokker_work.android_schedule(%s,NULL)",(db.day,),ROLES[3])
    db.query("SET LOCAL wokker_work.staff='on'; SET LOCAL wokker_work.allow_cancellation='on'; "
             "SELECT handle FROM wokker_work.ios_take(%s,NULL,%s)",(SCHEDULE,db.day),ROLES[4])
    db.query("""UPDATE wokker_work.targets SET lease_until=now()-interval '1 second' WHERE state='sending';
                UPDATE wokker_notification_deliveries SET lease_until=now()-interval '1 second' WHERE state='sending'""")
    assert staff_run(db)==([],[]) and staff_run(db)==([],[])
    assert db.query("SELECT count(*) FROM wokker_work.targets WHERE staff AND state='uncertain'")==[(2,)]


def test_staff_no_replay_before_cutoff_and_no_legacy_fallback(db,monkeypatch):
    staff_env(db,monkeypatch)
    db.query(PAUSE_SQL)
    with pytest.raises(RaiseException):
        db.query("""SELECT set_config('wokker_work.start_at',(clock_timestamp()-interval '1 minute')::text,false);
                    SELECT set_config('wokker_work.first_day',%s,false);""" + STAFF_SQL,(str(db.day),))
    assert db.query("SELECT paused FROM wokker_work.installation")==[(True,)]
    activate_staff(db)
    db.query("""INSERT INTO news(id,status) VALUES(702,'published');
                INSERT INTO wokker_notification_outbox(kind,occurrence) VALUES('news.published','news:702')""")
    assert not db.query("SELECT 1 FROM wokker_work.targets")
    db.news(703)
    assert not db.take_news() and not db.apple(NEWS)
    assert not db.query("SELECT * FROM wokker_push_runtime.take_news_with_position_policy()",role=ROLES[2])
    db.query("INSERT INTO wokker_notification_outbox(kind,occurrence) VALUES('android.release','release:123')")
    assert staff_run(db)==([1,2,3,4],[])
    assert not db.query("SELECT 1 FROM wokker_work.targets WHERE kind='android.release'")


def test_staff_fanout_across_worker_restarts(db,monkeypatch):
    staff_env(db,monkeypatch)
    db.query("""INSERT INTO users(user_id,login,position,restaurant_key)
                SELECT i,'synthetic'||i,'Повар','a' FROM generate_series(100,239) i;
                INSERT INTO users(user_id,login,position,restaurant_key)
                VALUES (240,'SYNTHETIC239','Повар','a');
                INSERT INTO web_sessions(token,user_id)
                SELECT 'android-'||user_id,user_id FROM users WHERE user_id>=100;
                INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,work_consent,installed,expires_at)
                SELECT token,md5(token),'synthetic-fixture-token-'||user_id,true,18,now()+interval '1 day'
                FROM web_sessions WHERE user_id>=100""")
    activate_staff(db)
    event = db.news(704)
    # Both sides of an ambiguous login fail closed. No per-cycle pilot limit.
    expected = [1,2,3,4,*range(100,239)]
    assert db.query("SELECT uid FROM wokker_work.targets WHERE event_id=%s ORDER BY uid",(event,)) == [
        (uid,) for uid in expected]
    sent = []
    for _ in range(5):
        android,apple = staff_run(db)
        assert not apple and len(android)<=128
        if not android:
            break
        sent.extend(android)
    assert sorted(sent)==expected and staff_run(db)==([],[])
    assert db.query("SELECT count(*) FROM wokker_work.targets WHERE state='accepted'")==[(len(expected),)]


def test_v7_point_projection_staged_and_fail_closed(db, monkeypatch):
    from psycopg2.extras import RealDictCursor
    from routes import mobile_week
    cap = mobile_week.V7_NOTICE_CAPABILITY
    monkeypatch.setenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED", "1")
    monkeypatch.delenv("WOKKER_NOTIFICATION_V7_POINT_PROJECTION", raising=False)

    def publication(point, revision, items):
        with db.connect() as conn, conn.cursor() as cur:
            data = json.dumps(items)
            cur.execute("""INSERT INTO schedule_days VALUES (%s,%s,%s,%s::jsonb)
                ON CONFLICT(restaurant_key,work_date) DO UPDATE SET revision=EXCLUDED.revision,shifts=EXCLUDED.shifts;
                INSERT INTO schedule_day_publications VALUES (%s,%s,%s,%s::jsonb)""",
                        (point, db.day, revision, data)*2)

    def project(revision, *, capability=cap, point="b", session="android-1",
                uid=1, cancelled_from=None):
        with db.connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE user_id=%s", (uid,))
            account = cur.fetchone()
            return mobile_week.read_v7_notice_projection(cur, account, session, db.day,
                    point, revision, capability=capability, cancelled_from=cancelled_from)

    visit = dict(employee_id=1, role_id=2, start=750, end=840, assignment_home="a")
    other = dict(employee_id=3, role_id=1, start=600, end=690)
    home = dict(employee_id=1, role_id=1, start=540, end=630)
    publication("a", 1, [home])
    publication("b", 1, [visit, other])
    assert project(1) is None  # disabled by default, no public API
    monkeypatch.setenv("WOKKER_NOTIFICATION_V7_POINT_PROJECTION", "1")
    result = project(1)
    assert result["point_shifts"] == [{"restaurant":"Point B","position":"Горячий цех","start":750,"end":840}]
    assert result["restaurant"] == "Point B" and result["cancelled_at_point"] is False
    assert project(1, capability=None) is None and project(1, capability="legacy") is None
    assert project(1, session="android-3") is None
    assert project(1, uid=2, session="android-2") is None
    assert project(1, point="unknown") is None
    # Gate applies even to a valid explicit assignment.
    monkeypatch.setenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED", "0")
    assert project(1) is None
    monkeypatch.setenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED", "1")
    db.query("UPDATE restaurants SET force_status='closed' WHERE key='b'")
    assert project(1) is None
    db.query("UPDATE restaurants SET force_status='open' WHERE key='b'")
    db.query("UPDATE positions SET is_archived=true WHERE id=2")
    assert project(1) is None
    db.query("UPDATE positions SET is_archived=false WHERE id=2")
    db.query("UPDATE users SET restaurant_key='b' WHERE user_id=1")
    assert project(1) is None
    db.query("UPDATE users SET restaurant_key='a' WHERE user_id=1")
    publication("b", 2, [other])
    assert project(1) is None
    cancel = project(2, cancelled_from=1)
    assert cancel["cancelled_at_point"] is True and cancel["restaurant"] == "Point B"
    assert cancel["point_shifts"] == result["point_shifts"]  # cancelled ranges, not whole day
    assert project(1, point="a")["point_shifts"][0]["restaurant"] == "Point A"
    assert project(2, cancelled_from=1) == cancel
    assert not db.query("SELECT 1 FROM wokker_work.targets")  # no enqueue/delivery side effects
    publication("b", 3, [visit, other])
    publication("b", 4, [other])
    assert project(2, cancelled_from=1) is None  # restoration invalidates the first cancellation
    assert project(4, cancelled_from=1) is None  # not immediate predecessor
    assert project(4, cancelled_from=3)["cancelled_at_point"] is True
    publication("b", 5, [{**visit, "assignment_home":"b"}, other])
    assert project(5) is None
    publication("b", 6, [{k:v for k,v in visit.items() if k != "assignment_home"}, other])
    assert project(6) is None
    db.query("DELETE FROM web_sessions WHERE token='android-1'")
    assert project(4,cancelled_from=3) is None


def _exercise_v7_projection_boundary(db,monkeypatch,event,handle,expected):
    """Test-only bounded V7 facade for the already-known synthetic role/point map.

    Actual reader LOGIN gets only two fixed entrypoints. A separate NOLOGIN
    definer has narrowly enumerated internal column reads and exact V7 OPEN
    execution. The pre-existing OPEN owner in this synthetic template is not
    the production least-privilege graph; do not install this fixture.
    """
    from routes.mobile_week import V7_NOTICE_CAPABILITY, _today
    from utils.schedule_access import publication_start
    from utils.wokker_notification_contract import (STAFF_TRANSACTION, cancellations_enabled,
        event_enabled, staff_audience, v7_point_enabled, v7_point_transaction)
    from utils.wokker_notification_news_runtime import _POSITION_LOCK

    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN and db.name.startswith("wk_case_")
    owner="wk_v7_bound_owner"
    reader="wk_v7_bound_reader"
    schema="wk_v7_bound_fixture"
    password="synthetic-v7-boundary-only"
    cap=V7_NOTICE_CAPABILITY

    def snapshot():
        return (db.query("SELECT event_id,channel,uid,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2,3"),
                db.query("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2"),
                db.query("SELECT outbox_id,user_id,claimed_at FROM wokker_notification_recipient_claims ORDER BY 1,2"))

    before=snapshot()
    db.query("""CREATE ROLE wk_v7_bound_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;
                CREATE ROLE wk_v7_bound_reader LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;
                CREATE SCHEMA wk_v7_bound_fixture AUTHORIZATION wk_v7_bound_owner""")
    try:
        db.query("ALTER ROLE wk_v7_bound_reader PASSWORD %s",(password,))
        db.query("""GRANT USAGE ON SCHEMA public,wokker_work TO wk_v7_bound_owner;
            GRANT EXECUTE ON FUNCTION wokker_work.v7_android_open(bigint,bigint,text),
                 wokker_work.v7_ios_open(uuid,text) TO wk_v7_bound_owner;
            GRANT SELECT (user_id,login,position,restaurant_key,is_fired,is_super_admin,office_employee)
                ON public.users TO wk_v7_bound_owner;
            GRANT SELECT (key,name,force_status) ON public.restaurants TO wk_v7_bound_owner;
            GRANT SELECT (id,name,is_archived) ON public.positions TO wk_v7_bound_owner;
            GRANT SELECT (restaurant_key,work_date,revision,shifts) ON public.schedule_day_publications TO wk_v7_bound_owner;

            -- Internal helper: not callable by reader, and receives point/date/
            -- revision/lineage only from a successfully verified entrypoint.
            -- Fixture scope is exactly employee 1, home A, visit B and known
            -- exact active role map. No approximation of Unicode normalization.
            CREATE FUNCTION wk_v7_bound_fixture.project(
                target_point text,target_day date,target_rev integer,target_cancelled integer,employee bigint)
            RETURNS TABLE(work_day date,point_label text,is_cancelled boolean,own_items jsonb)
            LANGUAGE sql VOLATILE SECURITY INVOKER SET search_path=pg_catalog AS $fn$
                WITH known AS (
                    SELECT r.name FROM public.users u
                    JOIN public.restaurants r ON r.key=target_point
                    WHERE employee=1 AND u.user_id=employee AND u.login='fixture'
                      AND u.position='Холодный цех' AND u.restaurant_key='a'
                      AND target_point='b' AND r.name='Point B' AND r.force_status='open'
                      AND NOT u.is_fired AND NOT u.is_super_admin AND NOT u.office_employee
                      AND EXISTS (SELECT 1 FROM public.restaurants h WHERE h.key='a'
                            AND h.name='Point A' AND h.force_status='open')
                      AND (SELECT count(*) FROM public.positions p WHERE NOT p.is_archived)=3
                      AND EXISTS (SELECT 1 FROM public.positions p WHERE p.id=1 AND p.name='Холодный цех' AND NOT p.is_archived)
                      AND EXISTS (SELECT 1 FROM public.positions p WHERE p.id=2 AND p.name='Горячий цех' AND NOT p.is_archived)
                      AND EXISTS (SELECT 1 FROM public.positions p WHERE p.id=3 AND p.name='Повар' AND NOT p.is_archived)
                ), pubs AS MATERIALIZED (
                    SELECT p.revision,p.shifts FROM public.schedule_day_publications p
                    WHERE p.restaurant_key=target_point AND p.work_date=target_day
                      AND p.revision>=coalesce(target_cancelled,target_rev)
                ), shape AS (
                    SELECT coalesce(bool_and(jsonb_typeof(p.shifts)='array' AND NOT EXISTS (
                      SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(p.shifts)='array'
                         THEN p.shifts ELSE '[]'::jsonb END) e(item)
                      WHERE jsonb_typeof(e.item) IS DISTINCT FROM 'object')),false) AS ok
                    FROM pubs p
                ), own_rows AS (
                    SELECT e.item FROM pubs p
                    CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(p.shifts)='array'
                        THEN p.shifts ELSE '[]'::jsonb END) e(item)
                    WHERE p.revision=coalesce(target_cancelled,target_rev)
                      AND e.item->'employee_id'=to_jsonb(employee)
                ), parsed AS (
                    SELECT x.item,
                      CASE WHEN jsonb_typeof(x.item->'start')='number' AND x.item->>'start' ~ '^(0|[1-9][0-9]{0,3})$'
                           THEN (x.item->>'start')::int END AS begin_at,
                      CASE WHEN jsonb_typeof(x.item->'end')='number' AND x.item->>'end' ~ '^[1-9][0-9]{0,3}$'
                           THEN (x.item->>'end')::int END AS end_at
                    FROM own_rows x
                ), bounded AS (
                    SELECT jsonb_build_object('restaurant',k.name,'position',p.name,
                               'start',x.begin_at,'end',x.end_at) AS item,x.begin_at,x.end_at,p.name
                    FROM parsed x CROSS JOIN known k
                    JOIN public.positions p ON p.id=2 AND p.name='Горячий цех' AND NOT p.is_archived
                    WHERE jsonb_typeof(x.item->'employee_id')='number' AND x.item->>'employee_id'='1'
                      AND jsonb_typeof(x.item->'role_id')='number' AND x.item->>'role_id'='2'
                      AND x.item->>'assignment_home'='a' AND x.begin_at>=0 AND x.begin_at<x.end_at AND x.end_at<=1440
                )
                SELECT target_day,k.name,target_cancelled IS NOT NULL,
                    (SELECT jsonb_agg(b.item ORDER BY b.begin_at,b.end_at,b.name) FROM bounded b)
                FROM known k CROSS JOIN shape sh
                WHERE sh.ok AND (SELECT count(*) FROM own_rows) BETWEEN 1 AND 16
                  AND (SELECT count(*) FROM own_rows)=(SELECT count(*) FROM bounded)
                  AND ((target_cancelled IS NULL AND (SELECT max(p.revision) FROM pubs p)=target_rev)
                    OR (target_cancelled IS NOT NULL AND target_cancelled<target_rev
                      AND EXISTS (SELECT 1 FROM pubs p WHERE p.revision=target_rev)
                      AND (SELECT max(p.revision) FROM pubs p WHERE p.revision<target_rev)=target_cancelled
                      AND NOT EXISTS (SELECT 1 FROM pubs p
                         CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(p.shifts)='array'
                            THEN p.shifts ELSE '[]'::jsonb END) e(item)
                         WHERE p.revision>=target_rev AND e.item->'employee_id'=to_jsonb(employee))))
            $fn$;
            ALTER FUNCTION wk_v7_bound_fixture.project(text,date,integer,integer,bigint) OWNER TO wk_v7_bound_owner;

            -- Use separate internal statements in a VOLATILE function: OPEN
            -- takes live locks, then projection reads same transaction state.
            -- No client-selected point, date, revision or cancellation input.
            CREATE FUNCTION wk_v7_bound_fixture.android_result(ev bigint,employee bigint,request_session text)
            RETURNS TABLE(work_day date,point_label text,is_cancelled boolean,own_items jsonb)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $fn$
            DECLARE verified record;
            BEGIN
                BEGIN
                    SELECT t.* INTO STRICT verified FROM wokker_work.v7_android_open(ev,employee,request_session) t;
                EXCEPTION WHEN NO_DATA_FOUND OR TOO_MANY_ROWS THEN RETURN;
                END;
                RETURN QUERY SELECT p.work_day,p.point_label,p.is_cancelled,p.own_items
                  FROM wk_v7_bound_fixture.project(verified.restaurant_key,verified.work_date,verified.revision,
                                                    verified.cancelled_from,employee) p;
            END $fn$;
            ALTER FUNCTION wk_v7_bound_fixture.android_result(bigint,bigint,text) OWNER TO wk_v7_bound_owner;

            CREATE FUNCTION wk_v7_bound_fixture.ios_result(ref uuid,request_session text)
            RETURNS TABLE(work_day date,point_label text,is_cancelled boolean,own_items jsonb)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $fn$
            DECLARE verified record;
            BEGIN
                BEGIN
                    SELECT t.* INTO STRICT verified FROM wokker_work.v7_ios_open(ref,request_session) t;
                EXCEPTION WHEN NO_DATA_FOUND OR TOO_MANY_ROWS THEN RETURN;
                END;
                RETURN QUERY SELECT p.work_day,p.point_label,p.is_cancelled,p.own_items
                  FROM wk_v7_bound_fixture.project(verified.restaurant_key,verified.work_date,verified.revision,
                                                    verified.cancelled_from,verified.uid) p;
            END $fn$;
            ALTER FUNCTION wk_v7_bound_fixture.ios_result(uuid,text) OWNER TO wk_v7_bound_owner;
            REVOKE ALL ON ALL FUNCTIONS IN SCHEMA wk_v7_bound_fixture FROM PUBLIC;
            GRANT USAGE ON SCHEMA wk_v7_bound_fixture TO wk_v7_bound_reader;
            GRANT EXECUTE ON FUNCTION wk_v7_bound_fixture.android_result(bigint,bigint,text),
                wk_v7_bound_fixture.ios_result(uuid,text) TO wk_v7_bound_reader""")
        assert db.query("""SELECT NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
                            AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolreplication
                            FROM pg_roles WHERE rolname='wk_v7_bound_owner'""")==[(True,)]
        assert db.query("""SELECT NOT pg_has_role('wk_v7_bound_reader','wk_v7_bound_owner','MEMBER'),
                            NOT pg_has_role('wk_v7_bound_reader','wk_v7_bound_owner','SET'),
                            NOT has_table_privilege('wk_v7_bound_owner','public.schedule_day_publications','SELECT'),
                            NOT has_table_privilege('wk_v7_bound_owner','public.schedule_day_publications','UPDATE')""")==[(True,True,True,True)]
        assert db.query("""SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                          WHERE n.nspname='wk_v7_bound_fixture' AND p.proowner='wk_v7_bound_owner'::regrole
                            AND p.proconfig=ARRAY['search_path=pg_catalog'] AND p.prosecdef
                            AND p.proname IN ('android_result','ios_result')""")==[(2,)]
        assert db.query("""SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                          WHERE n.nspname='wk_v7_bound_fixture' AND p.proowner='wk_v7_bound_owner'::regrole
                            AND p.proconfig=ARRAY['search_path=pg_catalog'] AND NOT p.prosecdef AND p.proname='project'
                            AND NOT has_function_privilege('wk_v7_bound_reader',p.oid,'EXECUTE')""")==[(1,)]
        with closing(psycopg2.connect(DSN,dbname=db.name,user=reader,password=password)) as conn,conn.cursor() as c:
            for sql in ("SELECT * FROM public.users","SELECT * FROM public.positions",
                        "SELECT * FROM public.schedule_day_publications","SELECT * FROM public.web_sessions",
                        "SELECT * FROM wokker_work.targets","SELECT * FROM wokker_work.v7_android_open(1,1,'bad')",
                        "SELECT * FROM wokker_work.v7_ios_open(NULL,NULL)",
                        "SELECT * FROM wokker_work.android_schedule(NULL,1)",
                        "SELECT * FROM wk_v7_bound_fixture.project('b',current_date,1,NULL,1)",
                        "UPDATE public.schedule_day_publications SET shifts='[]'","SET ROLE wk_v7_bound_owner"):
                with pytest.raises(InsufficientPrivilege):
                    c.execute(sql)
                conn.rollback()

        def run(channel,capability=cap,session=None,uid=1):
            if (capability!=cap or not staff_audience(os.environ) or not v7_point_enabled(os.environ)
                    or not event_enabled(Kind.SCHEDULE_PUBLISHED) or not publication_start()
                    or (channel=="android" and not native.staff_delivery_enabled())
                    or (channel=="ios" and not ios.schedule_enrollment())):
                return None
            key=session or ("android-1" if channel=="android" else "apple")
            with closing(psycopg2.connect(DSN,dbname=db.name,user=reader,password=password)) as conn,conn,conn.cursor() as c:
                c.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)",_POSITION_LOCK)
                c.execute(STAFF_TRANSACTION)
                c.execute(v7_point_transaction(os.environ))
                if cancellations_enabled(os.environ):
                    c.execute("SET LOCAL wokker_work.allow_cancellation='on'")
                if channel=="android":
                    c.execute("SELECT * FROM wk_v7_bound_fixture.android_result(%s,%s,%s)",(event,uid,key))
                else:
                    c.execute("SELECT * FROM wk_v7_bound_fixture.ios_result(%s::uuid,%s)",(handle,key))
                rows=c.fetchall()
                if len(rows)!=1 or not v7_point_enabled(os.environ) or not event_enabled(Kind.SCHEDULE_PUBLISHED):
                    return None
                work_day,label,cancelled,items=rows[0]
                today=_today()
                monday=today-timedelta(days=today.weekday())
                if (not max(publication_start(),today)<=work_day<=monday+timedelta(days=13)
                        or not isinstance(items,list) or not 1<=len(items)<=16):
                    return None
                result={"target":"personal_schedule","capability":cap,"day":work_day.isoformat(),
                        "week":"next" if work_day>=monday+timedelta(days=7) else "current",
                        "restaurant":label,"cancelled_at_point":cancelled,"point_shifts":items}
                return {"notice":str(event),**result} if channel=="android" else result

        for _ in range(2):
            assert run("android")==({"notice":str(event),**expected} if expected else None)
            assert run("ios")==expected
        assert run("android",capability=None) is None and run("ios",capability="legacy") is None
        assert run("android",session="android-2",uid=2) is None and run("ios",session="not-pilot") is None
        if expected is not None:
            with monkeypatch.context() as mp:
                mp.setenv("WOKKER_NOTIFICATION_V7_ANDROID_VERSION","20")
                assert run("android") is None and run("ios") is None
            db.query("UPDATE restaurants SET force_status='closed' WHERE key='b'")
            try:
                assert run("android") is None and run("ios") is None
            finally:
                db.query("UPDATE restaurants SET force_status='open' WHERE key='b'")
            db.query("UPDATE positions SET is_archived=true WHERE id=2")
            try:
                assert run("android") is None and run("ios") is None
            finally:
                db.query("UPDATE positions SET is_archived=false WHERE id=2")
            saved=db.query("SELECT token,last_used_at FROM web_sessions WHERE token IN ('android-1','apple') ORDER BY token")
            try:
                db.query("UPDATE web_sessions SET last_used_at=now()-interval '31 days' WHERE token IN ('android-1','apple')")
                assert run("android") is None and run("ios") is None
            finally:
                for key,stamp in saved:
                    db.query("UPDATE web_sessions SET last_used_at=%s WHERE token=%s",(stamp,key))
            # The exact known source revision contains the explicit visit.
            # Untrusted cross-assignment home proof must invalidate both lanes.
            revision_source=db.query("SELECT shifts FROM schedule_day_publications WHERE restaurant_key='b' AND revision=3")[0][0]
            assert revision_source[0]["employee_id"]==1 and revision_source[0]["assignment_home"]=="a"
            bad=[{**revision_source[0],"assignment_home":"b"},*revision_source[1:]]
            try:
                db.query("UPDATE schedule_day_publications SET shifts=%s::jsonb WHERE restaurant_key='b' AND revision=3",(json.dumps(bad),))
                assert run("android") is None and run("ios") is None
            finally:
                db.query("UPDATE schedule_day_publications SET shifts=%s::jsonb WHERE restaurant_key='b' AND revision=3",(json.dumps(revision_source),))
            assert run("android")=={"notice":str(event),**expected}
            assert run("ios")==expected
    finally:
        db.query("""DROP SCHEMA wk_v7_bound_fixture CASCADE;
                    DROP OWNED BY wk_v7_bound_reader;
                    DROP OWNED BY wk_v7_bound_owner;
                    DROP ROLE wk_v7_bound_reader;
                    DROP ROLE wk_v7_bound_owner""")
    assert snapshot()==before


def test_v7_point_capture_delivery_open_and_legacy_isolation(db,monkeypatch):
    from routes.mobile_week import V7_NOTICE_CAPABILITY
    from utils.wokker_notification_contract import v7_android_registration
    staff_env(db,monkeypatch)
    db.env.update(WOKKER_NOTIFICATION_V7_POINT_PROJECTION="1",
                  WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED="1",
                  WOKKER_NOTIFICATION_V7_ANDROID_VERSION="19")
    for key,value in db.env.items():
        monkeypatch.setenv(key,value)
    assert not v7_android_registration(db.env,16,V7_NOTICE_CAPABILITY)
    assert not v7_android_registration(db.env,18,V7_NOTICE_CAPABILITY)
    assert v7_android_registration(db.env,19,V7_NOTICE_CAPABILITY)
    assert not v7_android_registration(db.env,20,V7_NOTICE_CAPABILITY)
    db.query("""UPDATE wokker_native_push_devices SET installed=19,point_v7=true WHERE session_key='android-1';
                UPDATE wokker_native_push_devices SET installed=18 WHERE session_key='android-2';""")
    keys={"p256dh":db.public,"auth":base64.urlsafe_b64encode(b"a"*16).decode().rstrip("=")}
    assert ios.sync_save("apple","https://web.push.apple.com/synthetic-apple",keys,True,True)
    assert staff_apple(db,"not-pilot")
    home=dict(employee_id=1,role_id=1,start=540,end=630)
    visit=dict(employee_id=1,role_id=2,start=750,end=840,assignment_home="a")
    legacy_visit=dict(employee_id=2,role_id=2,start=850,end=940,assignment_home="a")
    def publish(point,revision,items):
        with db.connect() as conn, conn.cursor() as cur:
            data=json.dumps(items)
            cur.execute("""INSERT INTO schedule_days VALUES (%s,%s,%s,%s::jsonb)
                ON CONFLICT(restaurant_key,work_date) DO UPDATE SET revision=EXCLUDED.revision,shifts=EXCLUDED.shifts;
                INSERT INTO schedule_day_publications VALUES (%s,%s,%s,%s::jsonb)""",
                        (point,db.day,revision,data)*2)
            return enqueue_if_enabled(cur,Event(Kind.SCHEDULE_PUBLISHED,
                         f"pub:{restaurant_ref(point)}:{db.day}:{revision}",point))
    publish("a",1,[home])
    publish("b",1,[visit,legacy_visit])
    activate_staff(db)
    # Environment alone does not permit a V7 point target.
    publish("b",2,[{**visit,"end":850},legacy_visit])
    assert staff_run(db)==([],[])
    db.query("UPDATE wokker_work.installation SET v7_points=true,v7_android_version=19")
    event=publish("b",3,[visit,legacy_visit])
    assert db.query("SELECT channel,uid,point_v7 FROM wokker_work.targets WHERE event_id=%s ORDER BY channel",(event,))==[
        ("android",1,True),("ios",1,True)]
    assert staff_run(db)==([1],["apple"])
    assert staff_run(db)==([],[])
    handle=db.query("SELECT handle::text FROM wokker_work.targets WHERE event_id=%s AND channel='ios'",(event,))[0][0]
    assert not native.read_staff_delivery("android-1",1,event)
    assert not ios._open_work("apple",handle)
    assert not native.read_staff_delivery("android-2",2,event,V7_NOTICE_CAPABILITY)
    assert not ios._open_work("not-pilot",handle,V7_NOTICE_CAPABILITY)
    # A single bounded final projection contract for both channels. The
    # native Android wrapper adds only the notice identity; iOS gets the same
    # point-specific data and neither exposes employee/role/session/raw arrays.
    expected={"target":"personal_schedule","capability":V7_NOTICE_CAPABILITY,
              "day":db.day.isoformat(),"week":"current","restaurant":"Point B",
              "cancelled_at_point":False,
              "point_shifts":[{"restaurant":"Point B","position":"Горячий цех","start":750,"end":840}]}
    def durable_snapshot():
        return (db.query("SELECT event_id,channel,uid,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2,3"),
                db.query("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2"),
                db.query("SELECT outbox_id,user_id,claimed_at FROM wokker_notification_recipient_claims ORDER BY 1,2"))
    before=durable_snapshot()
    assert native.read_staff_delivery("android-1",1,event,V7_NOTICE_CAPABILITY)=={"notice":str(event),**expected}
    assert ios._open_work("apple",handle,V7_NOTICE_CAPABILITY)==expected
    assert native.read_staff_delivery("android-1",1,event,V7_NOTICE_CAPABILITY)=={"notice":str(event),**expected}
    assert ios._open_work("apple",handle,V7_NOTICE_CAPABILITY)==expected
    assert durable_snapshot()==before
    _exercise_v7_projection_boundary(db,monkeypatch,event,handle,expected)
    monkeypatch.setenv("WOKKER_NOTIFICATION_V7_ANDROID_VERSION","20")
    assert not native.read_staff_delivery("android-1",1,event,V7_NOTICE_CAPABILITY)
    assert not ios._open_work("apple",handle,V7_NOTICE_CAPABILITY)
    monkeypatch.setenv("WOKKER_NOTIFICATION_V7_ANDROID_VERSION","19")
    cancelled=publish("b",4,[legacy_visit])
    assert staff_run(db)==([1],["apple"])
    assert staff_run(db)==([],[])
    cancel_handle=db.query("SELECT handle::text FROM wokker_work.targets WHERE event_id=%s AND channel='ios'",(cancelled,))[0][0]
    cancelled_expected={**expected,"cancelled_at_point":True}
    before_cancel_taps=durable_snapshot()
    # Removed ranges at Point B, not an empty whole day or a false removal at A.
    assert native.read_staff_delivery("android-1",1,cancelled,V7_NOTICE_CAPABILITY)=={"notice":str(cancelled),**cancelled_expected}
    assert ios._open_work("apple",cancel_handle,V7_NOTICE_CAPABILITY)==cancelled_expected
    assert not native.read_staff_delivery("android-1",1,cancelled)
    assert not ios._open_work("apple",cancel_handle)
    assert not native.read_staff_delivery("android-2",2,cancelled,V7_NOTICE_CAPABILITY)
    assert not ios._open_work("not-pilot",cancel_handle,V7_NOTICE_CAPABILITY)
    assert native.read_staff_delivery("android-1",1,cancelled,V7_NOTICE_CAPABILITY)=={"notice":str(cancelled),**cancelled_expected}
    assert ios._open_work("apple",cancel_handle,V7_NOTICE_CAPABILITY)==cancelled_expected
    assert durable_snapshot()==before_cancel_taps
    _exercise_v7_projection_boundary(db,monkeypatch,cancelled,cancel_handle,cancelled_expected)
    assert db.query("SELECT shifts FROM schedule_day_publications WHERE restaurant_key='a' AND revision=1")[0][0]==[home]
    publish("b",5,[visit,legacy_visit])
    assert not native.read_staff_delivery("android-1",1,cancelled,V7_NOTICE_CAPABILITY)
    assert not ios._open_work("apple",cancel_handle,V7_NOTICE_CAPABILITY)
    _exercise_v7_projection_boundary(db,monkeypatch,cancelled,cancel_handle,None)
    db.query("UPDATE wokker_native_push_devices SET installed=18 WHERE session_key='android-1'")
    assert not native.read_staff_delivery("android-1",1,event,V7_NOTICE_CAPABILITY)
    assert ios.sync_save("apple",None,None,True)
    assert not ios._open_work("apple",handle,V7_NOTICE_CAPABILITY)


def test_v7_native_registration_contract_default_off(monkeypatch):
    from routes.wokker_native_push import registration
    token="synthetic-fcm-token-1234567890"
    cap="personal_schedule_point_v7"
    monkeypatch.delenv("WOKKER_NOTIFICATION_V7_POINT_PROJECTION",raising=False)
    assert registration({"token":token,"versionCode":18,"workConsent":True})==(token,18,True)
    assert registration({"token":token,"versionCode":19,"workConsent":True,"pointCapability":cap})==(token,19,True,False)
    assert registration({"token":token,"versionCode":19,"workConsent":False,"pointCapability":cap}) is None
    assert registration({"token":token,"versionCode":19,"workConsent":True,"pointCapability":"invalid"}) is None



def test_password_change_session_revocation_invalidates_pending_and_sent_notices(db,monkeypatch):
    from utils.employee_first_login import revoke_password_sessions
    staff_env(db,monkeypatch)
    assert staff_apple(db,"apple")
    activate_staff(db)
    delivered=db.publish(1,[(1,1,550)])
    assert staff_run(db)==([1],["apple"])
    handle=db.query("SELECT handle::text FROM wokker_work.targets WHERE event_id=%s AND channel='ios'",(delivered,))[0][0]
    assert native.read_staff_delivery("android-1",1,delivered)["target"]=="personal_schedule"
    assert ios._open_work("apple",handle)["target"]=="personal_schedule"
    pending=db.publish(2,[(1,1,650)])
    assert db.query("SELECT count(*) FROM wokker_work.targets WHERE event_id=%s AND state='pending'",(pending,))==[(2,)]
    # Invoke the exact shared password-change revoker against this isolated
    # fixture. No separate fake deletion of notification bindings.
    with db.connect() as conn, conn.cursor() as cur:
        for table in ("sales_sessions","timesheet_sessions","control_sessions"):
            cur.execute("CREATE TABLE "+table+"(user_id bigint)")
            cur.execute("INSERT INTO "+table+" VALUES (1),(2)")
        revoke_password_sessions(cur,1)
    assert not db.query("SELECT 1 FROM web_sessions WHERE user_id=1")
    assert not native.read_staff_delivery("android-1",1,delivered)
    assert not ios._open_work("apple",handle)
    assert staff_run(db)==([],[])
    later=db.publish(3,[(1,1,750)])
    assert not db.query("SELECT 1 FROM wokker_work.targets WHERE event_id=%s AND uid=1",(later,))
    assert staff_run(db)==([],[])
