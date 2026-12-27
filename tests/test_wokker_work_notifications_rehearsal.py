"""Destructive fixtures are restricted to a new pair of loopback CI databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import psycopg2
import pytest
from psycopg2.errors import InsufficientPrivilege, RaiseException

DSN = "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci"
OWNER, PORTAL, PROBE = "wk_test_owner", "wokker_work_portal", "wk_test_probe"
NEWS, SCHEDULE, IOS = "wokker_push_news_sender", "wokker_push_schedule_sender", "wokker_push_ios_sender"
LEGACY = "wk_test_old_ios"
ROLES = (OWNER, PORTAL, PROBE, LEGACY, NEWS, SCHEDULE, IOS,
         "wokker_push_news_definer", "wokker_push_schedule_definer")
SQL = Path("docs/sql")
LEGACY_ROLES = (OWNER, PROBE, LEGACY, NEWS, "wokker_push_news_definer")
STAGES = ("notification-outbox-draft", "notification-delivery-draft", "notification-supervisor-draft",
          "native-push-pilot", "notification-position-policy-draft", "push-news-runtime",
          "push-news-position-policy-stage", "push-schedule-runtime-draft",
          "ios-news-subscription-draft", "ios-news-publications-draft", "ios-news-claim-draft")
INSTALL = (SQL / "wokker-notification-unified.sql").read_text()
WEB = (SQL / "wokker-notification-unified-portal.sql").read_text()
PAUSE = (SQL / "wokker-notification-unified-rollback.sql").read_text()
REMOVE = (SQL / "wokker-notification-unified-remove-empty.sql").read_text()



def _read_only_script(cursor, name):
    script = (SQL / f"wokker-notification-staff-{name}.sql").read_text().strip()
    assert script.endswith("ROLLBACK;")
    try:
        cursor.execute(script.removesuffix("ROLLBACK;"))
        return cursor.fetchall()
    finally:
        cursor.execute("ROLLBACK")


def _assert_partial_legacy(cursor):
    inventory = _read_only_script(cursor, "inventory")[0][0]
    # Model the exact observed 7/19 relations, 2/6 roles, 0/8 columns.
    # This proves migration of a synthetic analogue, not production equivalence.
    assert {name for name, row in inventory["relations"].items() if row["present"]} == {
        "public.wokker_notification_outbox", "public.wokker_notification_recipient_claims",
        "public.wokker_notification_deliveries", "public.wokker_native_push_devices",
        "wokker_push_runtime.news_settings", "wokker_push_policy.position_matrix",
        "wokker_push_policy.position_denials",
    }
    assert {name for name, row in inventory["roles"].items() if row["present"]} == {
        NEWS, "wokker_push_news_definer",
    }
    assert len(inventory["columns"]) == 8 and not any(inventory["columns"].values())
    assert inventory["legacy_news"]["settings_default_deny"] is False
    cursor.execute("""SELECT to_regclass('public.wokker_notification_medbook_state') IS NULL,
                             to_regclass('public.wokker_native_push_receipts') IS NULL""")
    assert cursor.fetchall() == [(True, True)]
    assert _read_only_script(cursor, "legacy-news-drain") == [(True, False, False)]
    cursor.execute("SELECT pg_get_functiondef('wokker_push_runtime.take_news()'::regprocedure)")
    legacy = cursor.fetchone()[0]
    cursor.execute("SELECT installed,work_consent FROM public.wokker_native_push_devices")
    assert cursor.fetchall() == [(16, True)]
    return legacy


def _assert_legacy_rls_default_deny(cursor):
    # Demonstrate the observed zero-policy RLS failure on the synthetic copy.
    # Roll back it entirely. Later migration exercises the reviewed reference
    # fixture, not a reconstruction of actual legacy production ACLs.
    cursor.execute("BEGIN")
    try:
        for rel in ("public.wokker_notification_outbox", "public.wokker_notification_recipient_claims",
                    "public.wokker_notification_deliveries", "public.wokker_native_push_devices",
                    "wokker_push_runtime.news_settings", "wokker_push_policy.position_matrix",
                    "wokker_push_policy.position_denials"):
            cursor.execute(f"ALTER TABLE {rel} ENABLE ROW LEVEL SECURITY")
        sql = (SQL / "wokker-notification-staff-inventory.sql").read_text()
        cursor.execute(sql[sql.index("WITH required_rel"):sql.rindex("ROLLBACK;")])
        inventory = cursor.fetchone()[0]
        assert inventory["legacy_news"]["take_news_owner"] == "wokker_push_news_definer"
        assert inventory["legacy_news"]["take_news_security_definer"]
        assert inventory["legacy_news"]["settings_default_deny"] is True
        assert all(row["rls"] and row["policy_count"] == 0
                   for row in inventory["relations"].values() if row["present"])
        # Exact guarded settings lookup used before the legacy function scans
        # any candidates or acquires its advisory lock. Never call take() here.
        cursor.execute("SELECT activated_at IS NOT NULL FROM wokker_push_runtime.news_settings WHERE singleton")
        assert cursor.fetchall() == [(True,)]
        cursor.execute("SET LOCAL ROLE wokker_push_news_definer")
        cursor.execute("""SELECT activated_at IS NOT NULL FROM wokker_push_runtime.news_settings
                           WHERE singleton FOR SHARE""")
        assert cursor.fetchall() == []
    finally:
        cursor.execute("ROLLBACK")


@pytest.fixture(scope="module")
def restored(tmp_path_factory):
    if os.getenv("WOKKER_WORK_CI_DSN") != DSN:
        pytest.skip("Only the dedicated disposable PostgreSQL service")
    suffix = uuid4().hex
    source, copy = "wk_before_" + suffix, "wk_after_" + suffix
    dump = tmp_path_factory.mktemp("wk") / "prior.dump"
    made, databases = [], []
    with closing(psycopg2.connect(DSN)) as admin, admin.cursor() as c:
        admin.autocommit = True
        try:
            def make_role(role):
                access = "LOGIN" if role in (NEWS, SCHEDULE, IOS) else "NOLOGIN"
                c.execute(f"CREATE ROLE {role} {access} NOSUPERUSER NOBYPASSRLS")
                made.append(role)
            for role in LEGACY_ROLES:
                make_role(role)
            for name in (source, copy):
                c.execute(f"CREATE DATABASE {name}")
                databases.append(name)
            uri = DSN.rsplit("/", 1)[0] + "/" + source
            env = dict(os.environ, DATABASE_URL=uri, ENV="test", ADMIN_PASSWORD="isolated-migration-test")
            subprocess.run([sys.executable, "-c",
                            "from app import run_migrations; from db import close_pool; "
                            "run_migrations(); run_migrations(); close_pool()"], check=True, env=env)
            with closing(psycopg2.connect(uri)) as conn, conn.cursor() as cur:
                conn.autocommit = True
                for stage in STAGES[:6]:
                    cur.execute((SQL / f"wokker-{stage}.sql").read_text())
                # The actual legacy installation lacks these two unrelated tables.
                # Remove only empty objects from our freshly created disposable fixture.
                cur.execute("""DROP TABLE public.wokker_notification_medbook_state;
                               DROP TABLE public.wokker_native_push_receipts;""")
                assert _read_only_script(cur, "legacy-news-drain") == [(False, False, False)]
                cur.execute("""
                    INSERT INTO restaurants(key,name) VALUES ('wk-fixture','Synthetic point');
                    INSERT INTO positions(name) VALUES ('Холодный цех');
                    INSERT INTO users(user_id,full_name,login,position,restaurant_key)
                        VALUES (78421,'Synthetic','fixture','Холодный цех','wk-fixture');
                    INSERT INTO web_sessions(token,user_id) VALUES ('a1',78421),('i1',78421);
                    INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,installed,
                            expires_at,work_consent)
                        VALUES ('a1',repeat('0',64),'synthetic-device-token-wk',16,now()+interval '1 hour',true);
                    INSERT INTO wokker_push_runtime.news_settings VALUES (true,clock_timestamp());
                """)
                legacy_function = _assert_partial_legacy(cur)
                _assert_legacy_rls_default_deny(cur)
                assert _assert_partial_legacy(cur) == legacy_function
            subprocess.run(["pg_dump", "--format=custom", "--file", str(dump), uri], check=True)
            dest = uri.rsplit("/", 1)[0] + "/" + copy
            subprocess.run(["pg_restore", "--exit-on-error", "--dbname", dest, str(dump)], check=True)
            with closing(psycopg2.connect(dest)) as conn, conn.cursor() as cur:
                conn.autocommit = True
                assert _assert_partial_legacy(cur) == legacy_function
            for role in ROLES:
                if role not in LEGACY_ROLES:
                    make_role(role)
            c.execute(f"GRANT CREATE ON DATABASE {copy} TO {OWNER}")
            with closing(psycopg2.connect(dest)) as conn, conn.cursor() as cur:
                conn.autocommit = True
                # Start only with the five missing prerequisites. Never re-run
                # already-present draft DDL or create unrelated medbook/OTA objects.
                for stage in STAGES[6:]:
                    cur.execute((SQL / f"wokker-{stage}.sql").read_text())
                cur.execute("SELECT pg_get_functiondef('wokker_push_runtime.take_news()'::regprocedure)")
                assert cur.fetchone()[0] == legacy_function
                cur.execute("""INSERT INTO wokker_ios_news.subscriptions(session_key,endpoint,p256dh,auth)
                    VALUES ('i1','https://web.push.apple.com/synthetic',repeat('a',87),repeat('a',22));""")
                # Existing table owner, distinct from all sender, web and legacy roles.
                cur.execute("""
                    GRANT USAGE ON SCHEMA wokker_push_runtime,wokker_push_schedule,wokker_push_policy,
                        wokker_ios_news,wokker_ios_news_queue TO wk_test_owner;
                    GRANT CREATE ON SCHEMA public,wokker_ios_news TO wk_test_owner;
                    ALTER TABLE wokker_native_push_devices OWNER TO wk_test_owner;
                    ALTER TABLE wokker_ios_news.subscriptions OWNER TO wk_test_owner;
                    GRANT SELECT, REFERENCES ON web_sessions,wokker_notification_outbox TO wk_test_owner;
                    GRANT SELECT ON users,restaurants,positions,control_guest_identity_history,schedule_days,
                        schedule_day_publications,news,wokker_push_runtime.news_settings,wokker_push_schedule.settings,
                        wokker_push_policy.position_matrix,wokker_push_policy.position_denials,
                        wokker_push_policy.news_rollout,wokker_push_policy.news_position_resume,
                        wokker_ios_news_queue.current_publications TO wk_test_owner;
                    GRANT UPDATE(user_id) ON users,web_sessions TO wk_test_owner;
                    GRANT UPDATE(work_date) ON schedule_days,schedule_day_publications TO wk_test_owner;
                    GRANT UPDATE(id) ON positions,news,wokker_notification_outbox TO wk_test_owner;
                    GRANT UPDATE(key) ON restaurants TO wk_test_owner;
                    GRANT UPDATE(singleton) ON wokker_push_runtime.news_settings,wokker_push_schedule.settings
                        TO wk_test_owner;
                    GRANT TRIGGER ON wokker_notification_outbox,wokker_push_policy.position_denials,
                        wokker_notification_recipient_claims,wokker_notification_deliveries,
                        wokker_ios_news_queue.attempts TO wk_test_owner;
                    GRANT SELECT, INSERT ON wokker_notification_recipient_claims TO wk_test_owner;
                    GRANT SELECT, INSERT, UPDATE(state,lease_until) ON wokker_notification_deliveries TO wk_test_owner;
                    GRANT EXECUTE ON FUNCTION wokker_push_schedule.position_key(text),
                         wokker_push_schedule.normal_title(text),wokker_push_policy.news_position_key(text),
                         wokker_push_policy.news_position_allowed(text,timestamptz) TO wk_test_owner;
                    GRANT USAGE ON SCHEMA wokker_ios_news_queue TO wk_test_old_ios;
                    GRANT EXECUTE ON FUNCTION wokker_ios_news_queue.claim_news(integer,bigint)
                        TO wk_test_old_ios,wk_test_owner;
                """)
                for rel in ("wokker_push_policy.position_matrix", "wokker_push_policy.position_denials",
                            "wokker_push_policy.news_rollout", "wokker_push_policy.news_position_resume",
                            "wokker_push_runtime.news_settings", "wokker_push_schedule.settings"):
                    cur.execute(f"CREATE POLICY test_work_read ON {rel} FOR SELECT TO {OWNER} USING (true)")
            yield dest
        finally:
            for name in reversed(databases):
                c.execute(f"DROP DATABASE {name}")
            for role in reversed(made):
                c.execute(f"DROP ROLE {role}")


@pytest.fixture()
def query(restored):
    @contextmanager
    def actor(role):
        assert role in (*ROLES, "ci")
        with closing(psycopg2.connect(restored)) as conn, conn.cursor() as c:
            conn.autocommit = True
            c.execute(f"SET ROLE {role}")
            yield c

    def run(statement, args=None, role=OWNER):
        with actor(role) as c:
            c.execute(statement, args)
            return c.fetchall() if c.description else []

    run.actor = actor
    return run


def _preflight(q, name, role="ci"):
    with q.actor(role) as c:
        return _read_only_script(c, name)


def test_rehearsal(query, restored, monkeypatch):
    q = query
    # Catalogue inventory also works before the new schema exists.
    inventory = _preflight(q, "inventory")[0][0]
    assert inventory["relations"]["public.wokker_notification_deliveries"]["present"]
    assert not inventory["relations"]["wokker_work.installation"]["present"]
    assert not inventory["columns"]["wokker_native_push_devices.binding"]
    assert sum(inventory["columns"].values()) == 2
    assert sum(row["present"] for row in inventory["relations"].values()) == 15
    assert all(row["present"] for row in inventory["roles"].values())
    assert inventory["roles"][NEWS]["login"] and not inventory["roles"][NEWS]["superuser"]
    assert not inventory["roles"][PORTAL]["login"]
    assert _preflight(q, "legacy-news-drain") == [(True, False, False)]
    with pytest.raises(InsufficientPrivilege):
        _preflight(q, "legacy-news-drain", PORTAL)
    q(INSTALL)
    q(WEB)
    inventory = _preflight(q, "inventory")[0][0]
    assert inventory["relations"]["wokker_work.targets"]["force_rls"]
    assert inventory["relations"]["wokker_work.targets"]["policy_count"] > 0
    assert inventory["columns"]["wokker_work.rollout.staff"]
    assert inventory["columns"]["wokker_native_push_devices.binding"]
    assert all(row["present"] for row in inventory["relations"].values())
    assert q("""SELECT to_regclass('public.wokker_notification_medbook_state') IS NULL,
                       to_regclass('public.wokker_native_push_receipts') IS NULL""") == [(True, True)]
    assert {key for key, present in inventory["columns"].items() if not present} == {
        "wokker_ios_news_queue.activation.staff"
    }
    windows = _preflight(q, "window-preflight")[0][0]
    assert windows["windows"] == 0 and not windows["targets_unresolved"]
    assert windows["installation"]["no_android_pilot"]
    with pytest.raises(InsufficientPrivilege):
        _preflight(q, "window-preflight", PORTAL)
    q(INSTALL)
    q(WEB)
    assert q("SELECT current_user,rolsuper,rolbypassrls,rolcanlogin FROM pg_roles WHERE rolname=current_user") == [
        (OWNER, False, False, False)]
    assert q("SELECT count(*) FROM wokker_work.windows()", role=PORTAL) == [(0,)]
    q(PAUSE)
    q(REMOVE, role='ci')
    assert q("SELECT to_regnamespace('wokker_work') IS NULL") == [(True,)]
    assert q("SELECT work_consent,installed FROM wokker_native_push_devices") == [(True, 16)]
    q(INSTALL)
    q(WEB)
    with pytest.raises(RaiseException, match="installation mismatch"):
        q(INSTALL.replace("interval '2 days'", "interval '3 days'"))
    # Before cutover, the previous workers still operate on their original claims.
    day = q("SELECT (now() AT TIME ZONE 'Europe/Moscow')::date")[0][0]
    q("""UPDATE wokker_push_runtime.news_settings SET activated_at=clock_timestamp() WHERE singleton;
         INSERT INTO wokker_push_policy.news_rollout VALUES (true,clock_timestamp());
         INSERT INTO wokker_push_schedule.settings VALUES (true,clock_timestamp(),%s);
         INSERT INTO wokker_ios_news_queue.activation(starts_at,ends_at) VALUES (now(),now()+interval '1 hour');
    """, (day,), "ci")
    establish_consent(q)
    def consents():
        return (q("SELECT binding,work_consent,expires_at,installed FROM wokker_native_push_devices"),
                q("SELECT binding,consented_at FROM wokker_ios_news.subscriptions"),
                q("SELECT binding,consented_at FROM wokker_work.schedule_subscriptions"))
    snapshot = consents()
    publish(q, day, 1)
    # No delivery is created until legacy take_news claims a recipient.
    assert _preflight(q, "legacy-news-drain") == [(True, False, True)]
    assert _preflight(q, "legacy-news-drain") == [(True, False, True)]
    assert q("SELECT count(*) FROM wokker_work.targets") == [(0,)]
    for worker in (NEWS, SCHEDULE, LEGACY):
        assert len(take_old(q, worker, 1)) == 1
        assert not take_old(q, worker, 1)
    assert _preflight(q, "legacy-news-drain") == [(True, True, False)]
    # A previous request may have reached the provider. Keep the durable fence.
    with pytest.raises(RaiseException, match="selection unavailable"):
        q("SELECT wokker_work.select_android_pilot(78421,'fixture')")
    finish_android(q, "uncertain")
    assert _preflight(q, "legacy-news-drain") == [(True, False, False)]
    q("SELECT wokker_work.select_android_pilot(78421,'fixture')")
    q("""INSERT INTO wokker_work.rollout(channel,kind,pilot_login,ends_at)
         SELECT ch,k,CASE WHEN ch='ios' THEN 'fixture' END,clock_timestamp()+interval '1 hour'
         FROM unnest(ARRAY['ios','android']) ch CROSS JOIN unnest(ARRAY['news.published','schedule.published']) k""")
    for topic in (NEWS, SCHEDULE, "ios-news", "ios-schedule"):
        assert not take_new(q, topic, day)
    publish(q, day, 2)
    assert q("SELECT count(*) FROM wokker_work.targets WHERE state='pending'") == [(4,)]
    before = q("SELECT event_id,channel,handle,binding,epoch FROM wokker_work.targets ORDER BY 1,2")
    q(INSTALL)
    q(WEB)
    assert before == q("SELECT event_id,channel,handle,binding,epoch FROM wokker_work.targets ORDER BY 1,2")
    assert snapshot == consents()
    assert q("SELECT android_uid FROM wokker_work.installation")==[(78421,)]
    q("REVOKE CREATE ON SCHEMA public,wokker_ios_news FROM wk_test_owner", role="ci")
    verify_roles(q)
    # Simulate the end of one deployment and workers starting on a second replica.
    for role in (NEWS, SCHEDULE, LEGACY):
        assert not take_old(q, role, 2)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for topic, legacy in ((NEWS, NEWS), (SCHEDULE, SCHEDULE), ("ios-news", LEGACY), ("ios-schedule", None)):
            reads = [pool.submit(take_new, q, topic, day) for _ in range(3)]
            stale = [pool.submit(take_old, q, legacy, 2) for _ in range(2)] if legacy else []
            assert sum(len(f.result()) for f in reads) == 1
            assert not any(f.result() for f in stale)
    assert q("SELECT count(*) FROM wokker_work.targets WHERE state='sending'") == [(4,)]
    with pytest.raises(RaiseException, match="Drain active"):
        q(PAUSE)
    assert q("SELECT paused FROM wokker_work.installation") == [(False,)]
    with pytest.raises(RaiseException, match="Drain active Android"):
        q("SELECT wokker_work.clear_android_pilot(78421)")
    finish_android(q, "accepted")
    handles = q("SELECT handle::text FROM wokker_work.targets WHERE channel='ios'")
    for handle, in handles:
        assert q("SELECT wokker_work.ios_finish(%s,'accepted')", (handle,), IOS) == [("accepted",)]
        assert q("SELECT count(*) FROM wokker_work.ios_open(%s,'i1','fixture')", (handle,), PORTAL) == [(1,)]
        assert q("SELECT count(*) FROM wokker_work.ios_open(%s,'a1','fixture')", (handle,), PORTAL) == [(0,)]
    assert q("SELECT count(*) FROM wokker_work.targets WHERE state='accepted'") == [(4,)]
    for event_id, in q("SELECT event_id FROM wokker_work.targets WHERE channel='android'"):
        assert q("SELECT wokker_work.android_open(%s,78421,'a1')", (event_id,), PORTAL) == [(True,)]
        assert q("SELECT wokker_work.android_open(%s,78421,NULL)", (event_id,), PORTAL) == [(False,)]
    for worker in (NEWS, SCHEDULE, LEGACY):
        assert not take_old(q, worker, 2)
    for topic in (NEWS, SCHEDULE, "ios-news", "ios-schedule"):
        assert not take_new(q, topic, day)
    publish(q, day, 3)
    q(PAUSE)
    q(PAUSE)
    with pytest.raises(RaiseException, match="Keep the installed"):
        q(REMOVE, role="ci")
    q(INSTALL)
    assert q("SELECT paused FROM wokker_work.installation") == [(True,)]
    assert q("SELECT count(*) FROM wokker_work.windows()", role=PORTAL) == [(0,)]
    q("DELETE FROM wokker_work.rollout")
    assert q("SELECT cardinality(reserved) FROM wokker_work.installation") == [(4,)]
    publish(q, day, 4)
    for worker in (NEWS, SCHEDULE, LEGACY):
        assert not take_old(q, worker, 4)
    for topic in (NEWS, SCHEDULE, "ios-news", "ios-schedule"):
        assert not take_new(q, topic, day)
    assert q("SELECT state,count(*) FROM wokker_work.targets GROUP BY state ORDER BY state") == [
        ("accepted", 4), ("suppressed", 4)]
    assert q("SELECT count(*) FROM wokker_notification_recipient_claims") == [(4,)]
    assert q("SELECT count(*) FROM wokker_ios_news_queue.attempts", role="ci") == [(2,)]
    q("SELECT wokker_work.clear_android_pilot(78421)")
    assert snapshot == consents()
    # Staff activation is a manual, separate administrative operation.
    # Prove a new cutoff and both real sender roles against the restored schema.
    activate = (SQL / "wokker-notification-staff-activate.sql").read_text()
    with pytest.raises(InsufficientPrivilege):
        q("UPDATE wokker_work.rollout SET staff=true",role=PORTAL)
    # A legacy news delivery has no unified target. The operator must not
    # open staff windows with any ready/leased/sending legacy row remaining.
    # Preserve the old activation and the durable delivery row on refusal.
    legacy_event, = q("SELECT id FROM wokker_notification_outbox WHERE occurrence='news:1'", role="ci")[0]
    assert q("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s AND user_id=78421",
             (legacy_event,), "ci") == [("uncertain",)]
    assert not q("SELECT 1 FROM wokker_work.targets WHERE event_id=%s", (legacy_event,))
    old_activation = q("SELECT generation,starts_at,ends_at FROM wokker_ios_news_queue.activation", role="ci")
    for state in ("ready", "leased", "sending"):
        q("""UPDATE wokker_notification_deliveries SET state=%s,
                 lease_until=CASE WHEN %s IN ('leased','sending') THEN now()+interval '5 seconds' ELSE NULL END
             WHERE outbox_id=%s AND user_id=78421""", (state,state,legacy_event), "ci")
        with pytest.raises(RaiseException, match="Pause, close old windows, drain attempts"):
            q("""SELECT set_config('wokker_work.start_at',(clock_timestamp()+interval '60 seconds')::text,false);
                 SELECT set_config('wokker_work.first_day',%s,false);""" + activate,(str(day),),"ci")
        assert q("SELECT paused FROM wokker_work.installation") == [(True,)]
        assert not q("SELECT 1 FROM wokker_work.rollout")
        assert q("SELECT generation,starts_at,ends_at FROM wokker_ios_news_queue.activation", role="ci") == old_activation
        assert q("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s AND user_id=78421",
                 (legacy_event,), "ci") == [(state,)]
    q("UPDATE wokker_notification_deliveries SET state='uncertain',lease_until=NULL WHERE outbox_id=%s AND user_id=78421",
      (legacy_event,), "ci")
    q("""SELECT set_config('wokker_work.start_at',(clock_timestamp()+interval '300 ms')::text,false);
         SELECT set_config('wokker_work.first_day',%s,false);""" + activate,(str(day),),"ci")
    q("SELECT pg_sleep(greatest(0,extract(epoch FROM max(starts_at)-clock_timestamp()))) FROM wokker_work.rollout")
    assert q("SELECT count(*) FROM wokker_work.windows()", role=PORTAL) == [(4,)]
    windows = _preflight(q, "window-preflight")[0][0]
    assert windows["windows"] == windows["open_windows"] == 4
    columns = _preflight(q, "inventory")[0][0]["columns"]
    assert len(columns) == 8 and all(columns.values())
    assert not windows["installation"]["paused"]
    assert windows["publication_day"] == str(day)
    assert not q("SELECT 1 FROM wokker_work.targets WHERE state='pending'")
    q(INSTALL)
    assert consents() == snapshot
    publish(q,day,5,staff=True)
    assert q("SELECT count(*) FROM wokker_work.targets WHERE staff AND state='pending'")==[(4,)]
    for topic in (NEWS,SCHEDULE,"ios-news","ios-schedule"):
        assert not take_new(q,topic,day)
    active = "SET LOCAL wokker_work.staff='on'; "
    android = [q(active+"SELECT outbox_id FROM wokker_work.android_news(NULL)",role=NEWS)[0][0],
               q(active+"SELECT outbox_id FROM wokker_work.android_schedule(%s,NULL)",(day,),SCHEDULE)[0][0]]
    handles = [q(active+"SELECT handle FROM wokker_work.ios_take(%s,NULL,%s)",(kind,day),IOS)[0][0]
               for kind in ("news.published","schedule.published")]
    finish_android(q,"accepted")
    for event in android:
        assert q(active+"SELECT wokker_work.android_open(%s,78421,'a1')",(event,),PORTAL)==[(True,)]
    for handle in handles:
        assert q("SELECT wokker_work.ios_finish(%s,'accepted')",(handle,),IOS)==[("accepted",)]
        assert q(active+"SELECT count(*) FROM wokker_work.ios_open(%s,'i1',NULL)",(handle,),PORTAL)==[(1,)]
    # A shutdown after provider I/O but before recording a result must not
    # require restarting a sender or admitting another delivery to recover.
    publish(q,day,6,staff=True)
    assert q(active+"SELECT outbox_id FROM wokker_work.android_news(NULL)",role=NEWS)
    assert q(active+"SELECT handle FROM wokker_work.ios_take('news.published',NULL,NULL)",role=IOS)
    with pytest.raises(RaiseException, match="Drain active"):
        q(PAUSE)
    q("""UPDATE wokker_work.targets SET lease_until=now()-interval '1 second' WHERE state='sending';
         UPDATE wokker_notification_deliveries SET lease_until=now()-interval '1 second' WHERE state='sending'""")
    q(PAUSE)
    q(PAUSE)
    assert q("SELECT state,count(*) FROM wokker_work.targets WHERE staff GROUP BY state ORDER BY state")==[
        ("accepted",4),("suppressed",2),("uncertain",2)]
    assert not q("SELECT 1 FROM wokker_work.windows()",role=PORTAL)
    assert not q(active+"SELECT handle FROM wokker_work.ios_take('news.published',NULL,NULL)",role=IOS)
    assert not q(active+"SELECT outbox_id FROM wokker_work.android_news(NULL)",role=NEWS)
    assert consents()==snapshot
    q("DELETE FROM wokker_ios_news_queue.activation WHERE singleton AND staff",role="ci")
    q("DELETE FROM wokker_work.rollout WHERE staff")
    # Restart into a different generation. Exercise the real schedule publisher
    # (including its DB access checks) and the news transaction on the restored DB.
    q("""SELECT set_config('wokker_work.start_at',(clock_timestamp()+interval '2 seconds')::text,false);
         SELECT set_config('wokker_work.first_day',%s,false);""" + activate,(str(day),),"ci")
    _publish_as_staff(q,restored,monkeypatch,day)
    q(PAUSE)
    assert consents()==snapshot
    q("DELETE FROM wokker_work.schedule_subscriptions WHERE session_key='i1'", role=PORTAL)
    assert q("SELECT count(*) FROM wokker_work.schedule_subscriptions") == [(0,)]


def establish_consent(q):
    q("""INSERT INTO wokker_work.schedule_subscriptions(session_key,endpoint,p256dh,auth)
          VALUES ('i1','https://web.push.apple.com/synthetic',repeat('a',87),repeat('a',22))
          ON CONFLICT(session_key) DO UPDATE SET endpoint=excluded.endpoint,p256dh=excluded.p256dh,
              auth=excluded.auth,consented_at=clock_timestamp()""", role=PORTAL)


def publish(q, day, rev, staff=False):
    from utils.wokker_notification_contract import restaurant_ref
    from psycopg2.extras import Json
    role = q("SELECT id FROM positions WHERE name='Холодный цех'")[0][0]
    shifts = Json([dict(employee_id=78421, role_id=role, start=550+rev, end=1020)])
    prefix = "SET LOCAL wokker_work.staff='on'; " if staff else ""
    q(prefix+"""INSERT INTO news(id,title,status) VALUES (%s,'Synthetic','published');
         INSERT INTO wokker_notification_outbox(kind,occurrence) VALUES ('news.published',%s);
         INSERT INTO schedule_days(restaurant_key,work_date,revision,shifts) VALUES ('wk-fixture',%s,%s,%s)
          ON CONFLICT(restaurant_key,work_date) DO UPDATE SET revision=EXCLUDED.revision,shifts=EXCLUDED.shifts;
         INSERT INTO schedule_day_publications(restaurant_key,work_date,revision,shifts) VALUES ('wk-fixture',%s,%s,%s);
         INSERT INTO wokker_notification_outbox(kind,occurrence,restaurant_key)
          VALUES ('schedule.published',%s,'wk-fixture')""",
      (rev, f"news:{rev}", day, rev, shifts, day, rev, shifts, f"pub:{restaurant_ref('wk-fixture')}:{day}:{rev}"), "ci")


def take_old(q, role, rev):
    if role == LEGACY:
        return q("SELECT 1 FROM wokker_ios_news_queue.claim_news(%s,78421)", (rev,), role)
    fn = "wokker_push_runtime.take_news_with_position_policy" if role == NEWS else "wokker_push_schedule.take_schedule"
    return q(f"SELECT 1 FROM {fn}()", role=role)


def take_new(q, topic, day):
    if topic == NEWS:
        return q("SELECT 1 FROM wokker_work.android_news(78421)", role=NEWS)
    if topic == SCHEDULE:
        return q("SELECT 1 FROM wokker_work.android_schedule(%s,78421)", (day,), SCHEDULE)
    kind = "news.published" if topic == "ios-news" else "schedule.published"
    return q("SELECT 1 FROM wokker_work.ios_take(%s,'fixture',%s)", (kind, day), IOS)


def finish_android(q, state):
    for role, name in ((NEWS, "wokker_push_runtime.finish_news"), (SCHEDULE, "wokker_push_schedule.finish_schedule")):
        kind = "news.published" if role == NEWS else "schedule.published"
        (event,) = q("""SELECT d.outbox_id FROM wokker_notification_deliveries d
                        JOIN wokker_notification_outbox o ON o.id=d.outbox_id
                        WHERE o.kind=%s AND d.state='sending'""", (kind,))[0]
        assert q(f"SELECT {name}(%s,78421,1,%s)", (event,state), role) == [(state,)]


def verify_roles(q):
    assert q("""SELECT count(*) FROM pg_class WHERE relnamespace='wokker_work'::regnamespace
                AND relrowsecurity AND relforcerowsecurity AND row_security_active(oid)""") == [(4,)]
    for role in (PORTAL, NEWS, SCHEDULE, IOS, LEGACY):
        with pytest.raises(InsufficientPrivilege):
            q("SELECT wokker_work.select_android_pilot(78421,'fixture')", role=role)
        with pytest.raises(InsufficientPrivilege):
            q("SELECT wokker_work.clear_android_pilot(78421)", role=role)
        for table in ("targets", "installation", "rollout"):
            with pytest.raises(InsufficientPrivilege):
                q(f"SELECT * FROM wokker_work.{table}", role=role)
        with pytest.raises(InsufficientPrivilege):
            q("SELECT * FROM wokker_work.take('news.published','ios','fixture',NULL)", role=role)
    q("GRANT USAGE ON SCHEMA wokker_work TO wk_test_probe; "
      "GRANT SELECT,INSERT,UPDATE ON wokker_work.targets,wokker_work.rollout TO wk_test_probe")
    assert q("SELECT count(*) FROM wokker_work.targets", role=PROBE) == [(0,)]
    assert q("SELECT count(*) FROM wokker_work.rollout", role=PROBE) == [(0,)]
    assert q("UPDATE wokker_work.targets SET state='accepted' RETURNING 1", role=PROBE) == []
    with pytest.raises(InsufficientPrivilege):
        q("INSERT INTO wokker_work.rollout(channel,kind,ends_at) VALUES ('android','news.published',now()+interval '1 hour')",
          role=PROBE)


def _publish_as_staff(q, restored, monkeypatch, day):
    from routes import news_outbox
    from utils import schedule_repository as schedule

    @contextmanager
    def connect():
        with closing(psycopg2.connect(restored)) as conn, conn:
            yield conn

    monkeypatch.setattr(schedule, "get_conn", connect)
    for name in ("WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID","WOKKER_IOS_NEWS_PILOT_LOGIN",
                 "WOKKER_WORK_PUSH_LOGINS","WOKKER_WORK_PUSH_ENABLED","WOKKER_NOTIFICATION_OUTBOX_SCHEDULE"):
        monkeypatch.delenv(name, raising=False)
    for name in ("WOKKER_NOTIFICATION_UNIFIED","WOKKER_NOTIFICATION_OUTBOX_NEWS",
                 "WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE","WOKKER_NOTIFICATION_SCHEDULE_CANCELLATIONS"):
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", str(day))
    monkeypatch.setenv("WOKKER_NOTIFICATION_AUDIENCE", "staff")

    def article(identifier):
        with connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO news(id,title,status) VALUES (%s,'Synthetic','published')",(identifier,))
            assert news_outbox.published(cur,identifier,None)
            assert not news_outbox.published(cur,identifier,None)

    def pending():
        return q("""SELECT kind,channel,revision,cancelled_from FROM wokker_work.targets
                    WHERE state='pending' ORDER BY kind,channel""")

    article(70)
    assert not pending()
    q("SELECT pg_sleep(greatest(0,extract(epoch FROM max(starts_at)-clock_timestamp()))) FROM wokker_work.rollout")
    assert not pending()
    article(71)
    assert pending()==[("news.published",ch,None,None) for ch in ("android","ios")]
    q("""INSERT INTO users(user_id,full_name,login,position,is_super_admin)
         VALUES (78422,'Supervisor','syntheticowner','Суперадмин',true);
         UPDATE schedule_days SET shifts=jsonb_set(shifts,'{0,breaks}','[[600,620]]'),revision=7
         WHERE restaurant_key='wk-fixture' AND work_date=%s""",(day,),"ci")
    with pytest.raises(schedule.ScheduleForbidden):
        schedule.publish_day(78421,"wk-fixture",day,7)
    assert len(pending())==2
    assert schedule.publish_day(78422,"wk-fixture",day,7)["published"]
    assert not schedule.publish_day(78422,"wk-fixture",day,7)["published"]
    assert pending()[2:]==[("schedule.published",ch,7,None) for ch in ("android","ios")]
    q("""UPDATE schedule_days SET shifts='[]',revision=8
         WHERE restaurant_key='wk-fixture' AND work_date=%s""",(day,),"ci")
    assert len(pending())==4
    assert schedule.publish_day(78422,"wk-fixture",day,8)["published"]
    active = "SET LOCAL wokker_work.staff='on'; SET LOCAL wokker_work.allow_cancellation='on'; "
    assert q(active+"SELECT outbox_id FROM wokker_work.android_schedule(%s,NULL)",(day,),SCHEDULE)
    assert q(active+"SELECT handle FROM wokker_work.ios_take('schedule.published',NULL,%s)",(day,),IOS)
    assert q("SELECT channel,revision,cancelled_from FROM wokker_work.targets WHERE state='sending' ORDER BY channel")==[
        ("android",8,7),("ios",8,7)]
    assert q(active+"SELECT outbox_id FROM wokker_work.android_news(NULL)",role=NEWS)
    assert q(active+"SELECT handle FROM wokker_work.ios_take('news.published',NULL,NULL)",role=IOS)
    finish_android(q,"accepted")
    for handle, in q("SELECT handle FROM wokker_work.targets WHERE state='sending' AND channel='ios'"):
        assert q("SELECT wokker_work.ios_finish(%s,'accepted')",(handle,),IOS)==[("accepted",)]
