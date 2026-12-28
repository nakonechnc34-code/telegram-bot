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
STAGES = ("notification-outbox-draft", "notification-delivery-draft", "notification-supervisor-draft",
          "native-push-pilot", "notification-position-policy-draft", "push-news-runtime",
          "push-news-position-policy-stage", "push-schedule-runtime-draft",
          "ios-news-subscription-draft", "ios-news-publications-draft", "ios-news-claim-draft")
INSTALL = (SQL / "wokker-notification-unified.sql").read_text()
WEB = (SQL / "wokker-notification-unified-portal.sql").read_text()
PAUSE = (SQL / "wokker-notification-unified-rollback.sql").read_text()
REMOVE = (SQL / "wokker-notification-unified-remove-empty.sql").read_text()



# The 7 names observed in the earlier catalogue-only inventory. Other objects
# in this fixture are known repository DDL, not asserted to exist in production.
LEGACY_RELATIONS = (
    "public.wokker_notification_outbox", "public.wokker_notification_recipient_claims",
    "public.wokker_notification_deliveries", "public.wokker_native_push_devices",
    "wokker_push_runtime.news_settings", "wokker_push_policy.position_matrix",
    "wokker_push_policy.position_denials",
)
LEGACY_ROLES = (NEWS, "wokker_push_news_definer")
MISSING_ROLES = (SCHEDULE, IOS, PORTAL, "wokker_push_schedule_definer")


def _transaction_body(sql):
    # The reviewed stages have a single outer transaction. Do not remove
    # PL/pgSQL BEGIN blocks or execute a partially committed cutover.
    lines = sql.splitlines(keepends=True)
    assert sum(line.strip() == "BEGIN;" for line in lines) == 1
    assert sum(line.strip() == "COMMIT;" for line in lines) == 1
    return "".join(line for line in lines if line.strip() not in ("BEGIN;", "COMMIT;"))


def _inventory(c):
    sql = (SQL / "wokker-notification-staff-inventory.sql").read_text()
    c.execute(sql[sql.index("WITH required_rel"):sql.rindex("ROLLBACK;")])
    return c.fetchone()[0]


def _snapshot_legacy(c):
    # Synthetic rows only; compare digests without printing device data.
    result = {}
    for rel in LEGACY_RELATIONS:
        c.execute(f"""SELECT encode(sha256(convert_to(coalesce(
            jsonb_agg(row_data ORDER BY row_data)::text,'[]'),'UTF8')),'hex')
            FROM (SELECT to_jsonb(t)-'binding'-'point_v7' AS row_data FROM {rel} t) q""")
        result[rel] = c.fetchone()[0]
    c.execute("""SELECT encode(sha256(convert_to(pg_get_functiondef(
                 'wokker_push_runtime.take_news()'::regprocedure),'UTF8')),'hex')""")
    result["take_news"] = c.fetchone()[0]
    return result


def _assert_partial_shape(c):
    inventory = _inventory(c)
    assert {name for name, row in inventory["relations"].items() if row["present"]} == set(LEGACY_RELATIONS)
    assert {name for name, row in inventory["roles"].items() if row["present"]} == set(LEGACY_ROLES)
    assert not any(inventory["columns"].values())
    assert all(inventory["relations"][rel]["rls"] for rel in LEGACY_RELATIONS)
    c.execute("SELECT count(*) FROM pg_policy WHERE polrelid=ANY(%s::regclass[])", (list(LEGACY_RELATIONS),))
    assert c.fetchone() == (0,)
    for role in LEGACY_ROLES:
        record = inventory["roles"][role]
        assert not any(record[k] for k in ("superuser", "bypass_rls", "create_role", "create_db", "membership_count"))
    assert not inventory["roles"]["wokker_push_news_definer"]["login"]
    assert inventory["roles"][NEWS]["login"]


def _install_missing_predecessors(c):
    _assert_partial_shape(c)
    for role in MISSING_ROLES:
        access = "LOGIN" if role in (SCHEDULE, IOS) else "NOLOGIN"
        c.execute(f"CREATE ROLE {role} {access} NOSUPERUSER NOBYPASSRLS")
    for stage in STAGES[6:]:
        c.execute(_transaction_body((SQL / f"wokker-{stage}.sql").read_text()))


@pytest.fixture(scope="module")
def restored(tmp_path_factory, request):
    partial = getattr(request, "param", False)
    if os.getenv("WOKKER_WORK_CI_DSN") != DSN:
        pytest.skip("Only the dedicated disposable PostgreSQL service")
    suffix = uuid4().hex
    source, copy = "wk_before_" + suffix, "wk_after_" + suffix
    dump = tmp_path_factory.mktemp("wk") / "prior.dump"
    made, databases = [], []
    with closing(psycopg2.connect(DSN)) as admin, admin.cursor() as c:
        admin.autocommit = True
        try:
            for role in ROLES:
                if partial and role in MISSING_ROLES:
                    continue
                access = "LOGIN" if role in (NEWS, SCHEDULE, IOS) else "NOLOGIN"
                c.execute(f"CREATE ROLE {role} {access} NOSUPERUSER NOBYPASSRLS")
                made.append(role)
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
                for stage in (STAGES[:6] if partial else STAGES):
                    cur.execute((SQL / f"wokker-{stage}.sql").read_text())
                cur.execute("""
                    INSERT INTO restaurants(key,name) VALUES ('wk-fixture','Synthetic point');
                    INSERT INTO positions(name) VALUES ('Холодный цех');
                    INSERT INTO users(user_id,full_name,login,position,restaurant_key)
                        VALUES (78421,'Synthetic','fixture','Холодный цех','wk-fixture');
                    INSERT INTO web_sessions(token,user_id) VALUES ('a1',78421),('i1',78421);
                    INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,installed,
                            expires_at,work_consent)
                        VALUES ('a1',repeat('0',64),'synthetic-device-token-wk',16,now()+interval '1 hour',true);
                """)
                if partial:
                    cur.execute("""
                        INSERT INTO wokker_push_runtime.news_settings VALUES(true,now()-interval '1 hour');
                        INSERT INTO wokker_notification_outbox(id,kind,occurrence) VALUES (1,'news.published','news:1');
                        INSERT INTO wokker_notification_recipient_claims(outbox_id,user_id) VALUES(1,78421);
                        INSERT INTO wokker_notification_deliveries(outbox_id,user_id,state,generation,attempts,expires_at)
                            VALUES(1,78421,'accepted',1,1,now()+interval '1 hour');
                    """)
                    for rel in LEGACY_RELATIONS:
                        cur.execute(f"ALTER TABLE {rel} ENABLE ROW LEVEL SECURITY")
                    _assert_partial_shape(cur)
                else:
                    cur.execute("""INSERT INTO wokker_ios_news.subscriptions(session_key,endpoint,p256dh,auth)
                        VALUES ('i1','https://web.push.apple.com/synthetic',repeat('a',87),repeat('a',22))""")
            subprocess.run(["pg_dump", "--format=custom", "--file", str(dump), uri], check=True)
            dest = uri.rsplit("/", 1)[0] + "/" + copy
            subprocess.run(["pg_restore", "--exit-on-error", "--dbname", dest, str(dump)], check=True)
            c.execute(f"GRANT CREATE ON DATABASE {copy} TO {OWNER}")
            with closing(psycopg2.connect(dest)) as conn, conn.cursor() as cur:
                conn.autocommit = True
                if partial:
                    # Trial on the restored copy. Legacy RLS and active row remain
                    # unchanged, and an aborted install must leave precisely the
                    # original catalogue and data. A second transaction installs
                    # the same missing stages only on this disposable database.
                    _assert_partial_shape(cur)
                    before = _snapshot_legacy(cur)
                    for commit in (False, True):
                        cur.execute("BEGIN")
                        try:
                            _install_missing_predecessors(cur)
                            inventory = _inventory(cur)
                            assert sum(r["present"] for r in inventory["relations"].values()) == 15
                            assert all(r["present"] for r in inventory["roles"].values())
                            assert sum(inventory["columns"].values()) == 2
                            assert _snapshot_legacy(cur) == before
                            cur.execute("COMMIT" if commit else "ROLLBACK")
                        except BaseException:
                            cur.execute("ROLLBACK")
                            raise
                        if not commit:
                            _assert_partial_shape(cur)
                            assert _snapshot_legacy(cur) == before
                        else:
                            made.extend(MISSING_ROLES)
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
    script = (SQL / f"wokker-notification-staff-{name}.sql").read_text().strip()
    assert script.endswith("ROLLBACK;")
    with q.actor(role) as c:
        try:
            c.execute(script.removesuffix("ROLLBACK;"))
            return c.fetchall()
        finally:
            c.execute("ROLLBACK")



@pytest.mark.parametrize("restored", [True], indirect=True, ids=["observed-partial"])
def test_partial_install_is_paused_without_reopening_legacy(query, restored):
    q = query
    with q.actor("ci") as c:
        before = _snapshot_legacy(c)
        assert _inventory(c)["relations"]["public.wokker_notification_deliveries"]["rls"]
    # A trusted synthetic administrator can see the full legacy queue despite
    # RLS. A restricted installer cannot infer emptiness from hidden rows.
    assert q("SELECT count(*) FROM wokker_notification_deliveries WHERE state IN ('ready','leased','sending')", role="ci") == [(0,)]
    assert q("SELECT count(*) FROM wokker_push_runtime.take_news()", role=NEWS) == [(0,)]
    install_paused = "BEGIN;\n" + _transaction_body(INSTALL) + _transaction_body(WEB) + _transaction_body(PAUSE) + "\nCOMMIT;"
    q(install_paused)
    inventory = _preflight(q, "inventory")[0][0]
    assert all(row["present"] for row in inventory["relations"].values())
    assert all(row["present"] for row in inventory["roles"].values())
    # Staff activation's eighth field must not require performing activation.
    assert {name for name, present in inventory["columns"].items() if not present} == {
        "wokker_ios_news_queue.activation.staff"}
    prepare = (SQL / "wokker-notification-staff-prepare-ios.sql").read_text()
    with q.actor("ci") as c:
        c.execute("BEGIN")
        c.execute("INSERT INTO wokker_ios_news_queue.activation(starts_at,ends_at) VALUES(now(),now()+interval '1 hour')")
        c.execute("SAVEPOINT reject_active")
        with pytest.raises(RaiseException, match="Unsafe or already prepared"):
            c.execute(_transaction_body(prepare))
        c.execute("ROLLBACK TO reject_active")
        assert not _inventory(c)["columns"]["wokker_ios_news_queue.activation.staff"]
        c.execute("ROLLBACK")
    with q.actor("ci") as c:
        c.execute("BEGIN")
        c.execute(_transaction_body(prepare))
        assert all(_inventory(c)["columns"].values())
        c.execute("ROLLBACK")
        assert not _inventory(c)["columns"]["wokker_ios_news_queue.activation.staff"]
    q(prepare, role="ci")
    assert all(_preflight(q, "inventory")[0][0]["columns"].values())
    with pytest.raises(RaiseException, match="Unsafe or already prepared"):
        q(prepare, role="ci")
    # No activation; even the preparation's owner cannot insert an unbounded
    # pilot (the existing seven-day limit still applies without staff=true).
    with pytest.raises(psycopg2.errors.CheckViolation):
        q("INSERT INTO wokker_ios_news_queue.activation(starts_at,ends_at) VALUES(now(),'infinity')", role="ci")
    assert all(inventory["relations"][rel]["rls"] for rel in LEGACY_RELATIONS)
    assert q("SELECT paused,cardinality(reserved),android_uid IS NULL,v7_points FROM wokker_work.installation") == [(True,0,True,False)]
    for rel in ("wokker_work.targets","wokker_work.rollout","wokker_work.schedule_subscriptions",
                "wokker_push_policy.news_rollout","wokker_push_schedule.settings",
                "wokker_ios_news_queue.activation","wokker_ios_news.subscriptions"):
        assert q(f"SELECT count(*) FROM {rel}", role="ci") == [(0,)]
    assert q("SELECT count(*) FROM wokker_work.windows()", role=PORTAL) == [(0,)]
    assert q("SELECT count(*) FROM wokker_work.android_news(78421)", role=NEWS) == [(0,)]
    assert q("SELECT count(*) FROM wokker_work.android_schedule(current_date,78421)", role=SCHEDULE) == [(0,)]
    assert q("SELECT count(*) FROM wokker_work.ios_take('news.published','fixture',NULL)", role=IOS) == [(0,)]
    assert q("SELECT count(*) FROM wokker_push_runtime.take_news()", role=NEWS) == [(0,)]
    for role in (NEWS,SCHEDULE,IOS):
        for sql in ("SELECT provider_token FROM public.wokker_native_push_devices",
                    "SELECT endpoint FROM wokker_ios_news.subscriptions",
                    "SELECT * FROM wokker_work.targets",
                    "SELECT * FROM wokker_work.installation"):
            with pytest.raises(InsufficientPrivilege):
                q(sql, role=role)
    with q.actor("ci") as c:
        assert _snapshot_legacy(c) == before
    # Empty unified installation may be removed; never remove existing
    # claims, devices, activation or legacy RLS. Keep predecessor stages.
    q(PAUSE)
    q(REMOVE, role="ci")
    assert q("SELECT to_regnamespace('wokker_work') IS NULL", role="ci") == [(True,)]
    with q.actor("ci") as c:
        assert _snapshot_legacy(c) == before
    q(install_paused)
    q(install_paused)
    assert q("SELECT paused,cardinality(reserved),android_uid IS NULL FROM wokker_work.installation") == [(True,0,True)]
    with q.actor("ci") as c:
        assert _snapshot_legacy(c) == before


def test_rehearsal(query, restored, monkeypatch):
    q = query
    # Catalogue inventory also works before the new schema exists.
    inventory = _preflight(q, "inventory")[0][0]
    assert inventory["relations"]["public.wokker_notification_deliveries"]["present"]
    assert not inventory["relations"]["wokker_work.installation"]["present"]
    assert inventory["roles"][NEWS]["login"] and not inventory["roles"][NEWS]["superuser"]
    assert not inventory["roles"][PORTAL]["login"]
    assert _preflight(q, "legacy-news-drain") == [(False, False, False)]
    with pytest.raises(InsufficientPrivilege):
        _preflight(q, "legacy-news-drain", PORTAL)
    q(INSTALL)
    q(WEB)
    _exercise_android_bounded_candidate_order(q,restored)
    inventory = _preflight(q, "inventory")[0][0]
    assert inventory["relations"]["wokker_work.targets"]["force_rls"]
    assert inventory["columns"]["wokker_work.rollout.staff"]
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
    q("""INSERT INTO wokker_push_runtime.news_settings VALUES (true,clock_timestamp());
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
    # Real accepted fixture, not just an empty/paused catalogue. The OPEN
    # capability is not HTTP-ready: its transitive live() takes FOR SHARE locks,
    # forbidden in transaction READ ONLY even for SECURITY DEFINER.
    before_tap = q("SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2")
    before_claims = q("SELECT count(*) FROM wokker_notification_recipient_claims")
    fixture_event = q("SELECT event_id FROM wokker_work.targets WHERE channel='android' ORDER BY event_id LIMIT 1")[0][0]
    fixture_handle = handles[0][0]
    with q.actor(PORTAL) as c:
        for statement, params in (
            ("SELECT wokker_work.android_open(%s,78421,'a1')", (fixture_event,)),
            ("SELECT * FROM wokker_work.ios_open(%s,'i1','fixture')", (fixture_handle,)),
        ):
            c.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            try:
                with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction) as rejected:
                    c.execute(statement, params)
                assert rejected.value.pgcode == "25006"
            finally:
                c.execute("ROLLBACK")
        # A normal existing locked transaction accepts the same fixture.
        # This is not permission to change OPEN's separate pool mode.
        c.execute("BEGIN")
        try:
            c.execute("SELECT wokker_work.android_open(%s,78421,'a1')",(fixture_event,))
            assert c.fetchone()==(True,)
            c.execute("SELECT count(*) FROM wokker_work.ios_open(%s,'i1','fixture')",(fixture_handle,))
            assert c.fetchone()==(1,)
        finally:
            c.execute("ROLLBACK")
    assert q("SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2")==before_tap
    assert q("SELECT count(*) FROM wokker_notification_recipient_claims")==before_claims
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
    _exercise_locked_open_login(q,restored,android[0],handles[0])
    _exercise_ios_news_final_projection(q,restored,handles[0],handles[1],monkeypatch)
    _exercise_android_news_final_projection(q,restored,android[0],android[1],monkeypatch)
    _exercise_android_legacy_schedule_projection(q,restored,day,android[1],android[0],monkeypatch)
    _exercise_ios_legacy_schedule_projection(q,restored,day,handles[1],handles[0],monkeypatch)
    _exercise_ios_dual_tap_transaction(q,restored,day,handles[0],handles[1],monkeypatch)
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


def _exercise_android_bounded_candidate_order(q,restored):
    """Test-only first LIMIT20 stage of Android latest, not final admission.

    Keep ORDER in candidate search, as the real route limits *before* staff
    excludes orders. Never grant a direct read of source/account tables.
    """
    import inspect
    import re
    from config import SESSION_TTL_DAYS
    from routes.wokker_work_notifications import read_staff_delivery,staff_delivery_access

    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    assert SESSION_TTL_DAYS==30  # fixture function below pins existing server policy
    original=inspect.getsource(read_staff_delivery)
    match=re.search(r'cur\.execute\("""(SELECT o\.id,o\.kind,o\.occurrence,o\.restaurant_key,o\.created_at[\s\S]*?ORDER BY o\.id DESC LIMIT 20)"""',original)
    assert match, "Review the bounded capability if the canonical source query changes"
    canonical=match.group(1)
    account={"user_id":78421,"login":"fixture","position":"Сотрудник",
             "is_fired":False,"is_super_admin":False,"restaurant_key":"wk-fixture"}
    # This fixture is limited to precisely the known admitted synthetic
    # position. Do not claim SQL/Python role equivalence beyond this record.
    assert staff_delivery_access(account)
    role="wk_test_android_candidates"
    password="synthetic-android-order-only"
    signature="wokker_work.wk_test_android_candidate_ids(text,bigint,bigint)"
    ids=list(range(800001,800031))
    q("CREATE ROLE wk_test_android_candidates LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",role="ci")
    made=False
    saved=q("SELECT last_used_at FROM web_sessions WHERE token='a1'",role="ci")[0][0]
    saved_position=q("SELECT position FROM users WHERE user_id=78421",role="ci")[0][0]
    saved_consent,saved_binding=q("SELECT work_consent,binding FROM wokker_native_push_devices WHERE session_key='a1'",role="ci")[0]
    assert saved_consent is True
    try:
        # Temporary synthetic admitted employee position; restore fixture exactly.
        q("UPDATE users SET position='Сотрудник' WHERE user_id=78421",role="ci")
        # Exact identity/consent/session lock, fixed candidate ordering.
        # Only the single synthetic admitted role is represented here.
        q("""CREATE FUNCTION wokker_work.wk_test_android_candidate_ids(
              request_session text,employee bigint,notice bigint)
             RETURNS TABLE(event_id bigint) LANGUAGE plpgsql SECURITY DEFINER
             SET search_path=pg_catalog AS $$
             BEGIN
               PERFORM 1 FROM public.web_sessions s
                 JOIN public.users u ON u.user_id=s.user_id
                 JOIN public.wokker_native_push_devices d ON d.session_key=s.token
                 WHERE s.token=request_session AND u.user_id=employee AND d.work_consent
                   AND d.installed>=12 AND d.expires_at>clock_timestamp()
                   AND s.last_used_at>clock_timestamp()-30*interval '1 day'
                   AND NOT coalesce(u.is_fired,false) AND u.login IS NOT NULL
                   AND u.position='Сотрудник' AND NOT coalesce(u.is_super_admin,false)
                 FOR SHARE OF d,s,u;
               IF NOT FOUND THEN RETURN; END IF;
               RETURN QUERY SELECT o.id FROM public.wokker_notification_deliveries d
                 JOIN public.wokker_notification_outbox o ON o.id=d.outbox_id
                 WHERE d.user_id=employee AND d.expires_at>clock_timestamp()
                   AND (d.state='accepted' OR (d.state='sending' AND d.lease_until>clock_timestamp()))
                   AND o.kind IN ('news.published','order.submitted','schedule.published')
                   AND (notice IS NULL OR o.id=notice)
                 ORDER BY o.id DESC LIMIT 20;
             END $$;
             REVOKE ALL ON FUNCTION wokker_work.wk_test_android_candidate_ids(text,bigint,bigint) FROM PUBLIC;
             GRANT USAGE ON SCHEMA wokker_work TO wk_test_android_candidates;
             GRANT EXECUTE ON FUNCTION wokker_work.wk_test_android_candidate_ids(text,bigint,bigint) TO wk_test_android_candidates""")
        made=True
        q("ALTER ROLE wk_test_android_candidates PASSWORD %s",(password,),role="ci")
        # No rollout exists in this isolated installation: no provider or target
        # can be created by these deliberately invalid synthetic occurrences.
        assert not q("SELECT 1 FROM wokker_work.rollout")
        q("""INSERT INTO wokker_notification_outbox(id,kind,occurrence,restaurant_key)
             SELECT n, CASE mod(n,3) WHEN 0 THEN 'news.published' WHEN 1 THEN 'schedule.published'
                            ELSE 'order.submitted' END,'bounded-fixture-'||n::text,
                   CASE WHEN mod(n,3)=0 THEN NULL ELSE 'wk-fixture' END
               FROM unnest(%s::bigint[]) n;
             INSERT INTO wokker_notification_recipient_claims(outbox_id,user_id)
               SELECT n,78421 FROM unnest(%s::bigint[]) n;
             INSERT INTO wokker_notification_deliveries(outbox_id,user_id,state,generation,attempts,
                         eligible_at,expires_at,lease_until)
               SELECT n,78421,CASE WHEN n IN (800029,800026) THEN 'sending'
                     WHEN n=800028 THEN 'uncertain' ELSE 'accepted' END,1,1,
                     now()-interval '2 hours',
                     CASE WHEN n=800027 THEN now()-interval '1 hour' ELSE now()+interval '1 hour' END,
                     CASE WHEN n=800029 THEN now()-interval '1 minute'
                          WHEN n=800026 THEN now()+interval '30 minutes' ELSE NULL END
               FROM unnest(%s::bigint[]) n""",(ids,ids,ids),"ci")
        ncode=q("SELECT count(*) FROM wokker_work.targets")[0][0]
        before=q("""SELECT outbox_id,user_id,state,generation,attempts,expires_at,lease_until
                    FROM wokker_notification_deliveries WHERE outbox_id=ANY(%s) ORDER BY outbox_id""",(ids,),"ci")
        expected=list(reversed([n for n in ids if n not in (800029,800028,800027)]))[:20]
        assert len(expected)==20 and len([n for n in expected if n%3==2])>0
        assert [row[0] for row in q(canonical,(78421,None,None),"ci")]==expected
        with closing(psycopg2.connect(restored,user=role,password=password)) as db,db.cursor() as c:
            for sql in ("SELECT * FROM public.users","SELECT * FROM public.web_sessions",
                        "SELECT * FROM public.wokker_notification_deliveries",
                        "SELECT * FROM public.wokker_notification_outbox",
                        "SELECT * FROM wokker_work.targets","SELECT wokker_work.android_open(1,1,'bad')",
                        "UPDATE public.wokker_notification_deliveries SET state='accepted'",
                        "SET ROLE wk_test_owner"):
                with pytest.raises(InsufficientPrivilege):
                    c.execute(sql)
                db.rollback()
            def read(session='a1',employee=78421,notice=None):
                c.execute("SELECT event_id FROM "+signature.split("(")[0]+"(%s,%s,%s)",(session,employee,notice))
                result=[row[0] for row in c.fetchall()]
                db.rollback()
                return result
            assert read()==expected
            assert read()==expected
            # Explicit notice lookup is independent of the latest top-20 limit.
            assert ids[0] not in expected and read(notice=ids[0])==[ids[0]]
            for excluded in (800029,800028,800027):
                assert read(notice=excluded)==[]
            assert read(session='i1')==[] and read(employee=78422)==[] and read(session='unknown')==[]
            q("UPDATE web_sessions SET last_used_at=now()-interval '31 days' WHERE token='a1'",role="ci")
            assert read()==[]
            q("UPDATE web_sessions SET last_used_at=%s WHERE token='a1'",(saved,),"ci")
            assert read()==expected
            q("UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='a1'",role="ci")
            try:
                assert read()==[]
            finally:
                q("UPDATE wokker_native_push_devices SET work_consent=true WHERE session_key='a1'",role="ci")
                # The actual consent trigger rotates binding. Restore the exact
                # disposable fixture identity in a separate statement.
                q("UPDATE wokker_native_push_devices SET binding=%s WHERE session_key='a1'",(saved_binding,),"ci")
            assert read()==expected
        assert q("SELECT count(*) FROM wokker_work.targets")[0][0]==ncode
        assert q("""SELECT outbox_id,user_id,state,generation,attempts,expires_at,lease_until
                    FROM wokker_notification_deliveries WHERE outbox_id=ANY(%s) ORDER BY outbox_id""",(ids,),"ci")==before
        assert q("SELECT count(*) FROM wokker_notification_recipient_claims WHERE outbox_id=ANY(%s)",(ids,),"ci")==[(len(ids),)]
    finally:
        q("UPDATE web_sessions SET last_used_at=%s WHERE token='a1'",(saved,),"ci")
        q("UPDATE users SET position=%s WHERE user_id=78421",(saved_position,),"ci")
        q("UPDATE wokker_native_push_devices SET work_consent=%s WHERE session_key='a1'",(saved_consent,),"ci")
        q("UPDATE wokker_native_push_devices SET binding=%s WHERE session_key='a1'",(saved_binding,),"ci")
        q("DELETE FROM wokker_notification_outbox WHERE id=ANY(%s)",(ids,),"ci")
        if made:
            q("DROP FUNCTION "+signature)
        q("DROP OWNED BY wk_test_android_candidates",role="ci")
        q("DROP ROLE wk_test_android_candidates",role="ci")
    assert not q("SELECT id FROM wokker_notification_outbox WHERE id=ANY(%s)",(ids,),"ci")


def _exercise_locked_open_login(q,restored,event,handle):
    """Prove existing locked reads using only two EXECUTE grants in a disposable DB.

    No HTTP caller, user-facing projection or production installer is supplied.
    The staff setting is from the trusted existing server constant, never input.
    """
    from utils.wokker_notification_contract import STAFF_TRANSACTION
    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    role="wk_test_locked_open"
    password="synthetic-lock-fixture-only"
    android="SELECT wokker_work.android_open(%s,78421,'a1')"
    ios="SELECT count(*) FROM wokker_work.ios_open(%s,'i1',NULL)"
    state_sql="""SELECT event_id,channel,state,handle,lease_until
                 FROM wokker_work.targets ORDER BY 1,2"""
    before=q(state_sql)
    before_claim=q("SELECT count(*) FROM wokker_notification_recipient_claims")
    before_delivery=q("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2")
    saved=q("SELECT token,last_used_at FROM web_sessions WHERE token IN ('a1','i1') ORDER BY token",role="ci")
    assert len(saved)==2
    q("CREATE ROLE wk_test_locked_open LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",role="ci")
    try:
        q("ALTER ROLE wk_test_locked_open PASSWORD %s",(password,),role="ci")
        q("""GRANT USAGE ON SCHEMA wokker_work TO wk_test_locked_open;
            GRANT EXECUTE ON FUNCTION wokker_work.android_open(bigint,bigint,text),
            wokker_work.ios_open(uuid,text,text) TO wk_test_locked_open""")
        with closing(psycopg2.connect(restored,user=role,password=password)) as db,db.cursor() as c:
            c.execute("""SELECT current_user,session_user,
                         NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication),
                         NOT pg_has_role('wk_test_owner','MEMBER'),
                         NOT pg_has_role('wokker_work_portal','SET'),
                         NOT has_schema_privilege('public','CREATE')
                         FROM pg_roles WHERE rolname=current_user""")
            assert c.fetchone()==(role,role,True,True,True,True)
            db.rollback()
            for statement in (
                "SELECT * FROM public.users",
                "SELECT * FROM public.web_sessions",
                "SELECT * FROM wokker_work.targets",
                "UPDATE public.users SET is_fired=true WHERE user_id=78421",
                "DELETE FROM public.web_sessions WHERE token='a1'",
                "SELECT * FROM wokker_work.ios_take('news.published',NULL,NULL)",
                "SELECT wokker_work.ios_finish('00000000-0000-4000-8000-000000000001','accepted')",
                "SET ROLE wk_test_owner",
            ):
                with pytest.raises(InsufficientPrivilege):
                    c.execute(statement)
                db.rollback()
            # Staff notification cannot open outside the server's scoped mode.
            c.execute(android,(event,))
            assert c.fetchone()==(False,)
            c.execute(ios,(handle,))
            assert c.fetchone()==(0,)
            db.rollback()

            def tap(android_expected,ios_expected):
                c.execute(STAFF_TRANSACTION)
                c.execute(android,(event,))
                assert c.fetchone()==(android_expected,)
                c.execute(ios,(handle,))
                assert c.fetchone()==(ios_expected,)

            tap(True,1)
            # Locks hold through the same actual ordinary transaction, even
            # when the authenticated caller has no raw UPDATE privilege.
            with q.actor("ci") as other:
                for sql in ("SELECT user_id FROM users WHERE user_id=78421 FOR UPDATE NOWAIT",
                            "SELECT token FROM web_sessions WHERE token='a1' FOR UPDATE NOWAIT",
                            "SELECT token FROM web_sessions WHERE token='i1' FOR UPDATE NOWAIT"):
                    with pytest.raises(psycopg2.errors.LockNotAvailable):
                        other.execute(sql)
                other.execute("SET lock_timeout='100ms'")
                with pytest.raises(psycopg2.errors.LockNotAvailable):
                    other.execute("UPDATE web_sessions SET last_used_at=now()-interval '31 days' WHERE token='a1'")
            # Repeat tap in the locked transaction leaves delivery unchanged.
            tap(True,1)
            db.rollback()

            q("UPDATE web_sessions SET last_used_at=now()-interval '31 days' WHERE token IN ('a1','i1')",role="ci")
            tap(False,0)
            db.rollback()
            # Exact original session timestamps, not a fresh artificial login.
            for token,timestamp in saved:
                q("UPDATE web_sessions SET last_used_at=%s WHERE token=%s",(timestamp,token),"ci")
            tap(True,1)
            db.rollback()
    finally:
        for token,timestamp in saved:
            q("UPDATE web_sessions SET last_used_at=%s WHERE token=%s",(timestamp,token),"ci")
        q("DROP OWNED BY wk_test_locked_open",role="ci")
        q("DROP ROLE wk_test_locked_open",role="ci")
    assert q(state_sql)==before
    assert q("SELECT count(*) FROM wokker_notification_recipient_claims")==before_claim
    assert q("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2")==before_delivery


def _exercise_ios_news_final_projection(q,restored,handle,schedule_handle,monkeypatch):
    """Test-only one-projection capability; no migration or runtime route wiring.

    Keep Python's exact existing staff policy rather than approximate Unicode
    casefold/whitespace semantics in SQL. Only the authenticated session-bound
    News admission record is returned to the trusted caller, not raw tables.
    """
    import asyncio
    import sys
    import types
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from psycopg2.extras import RealDictCursor
    from routes import portal_ios_news as ios
    from routes import portal_session as portal
    from utils.wokker_notification_contract import Kind, STAFF_TRANSACTION, event_enabled
    from utils.wokker_notification_news_runtime import _POSITION_LOCK

    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    role="wk_test_ios_news_projection"
    password="synthetic-ios-projection-only"
    function="wokker_work.wk_test_ios_news_projection_input"
    signature=function+"(uuid,text)"
    before=q("SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2")
    claims=q("SELECT count(*) FROM wokker_notification_recipient_claims")
    created=False
    q("CREATE ROLE wk_test_ios_news_projection LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",role="ci")
    try:
        # This fixed fixture function is deliberately NOT a shipping installer.
        # It is scoped to the News branch, not schedule/pilot or enrollment.
        q("""CREATE FUNCTION wokker_work.wk_test_ios_news_projection_input(ref uuid,session_key text)
             RETURNS TABLE(kind text,login text,staff_position text,is_fired boolean)
             LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
             SELECT t.kind,u.login,u.position,u.is_fired
             FROM wokker_work.ios_open(ref,session_key,NULL) t
             JOIN public.users u ON t.uid=u.user_id
             WHERE t.kind='news.published'
             $$;
             REVOKE ALL ON FUNCTION wokker_work.wk_test_ios_news_projection_input(uuid,text) FROM PUBLIC;
             GRANT USAGE ON SCHEMA wokker_work TO wk_test_ios_news_projection;
             GRANT EXECUTE ON FUNCTION wokker_work.wk_test_ios_news_projection_input(uuid,text) TO wk_test_ios_news_projection""")
        created=True
        q("ALTER ROLE wk_test_ios_news_projection PASSWORD %s",(password,),role="ci")

        @contextmanager
        def existing_connection():
            with closing(psycopg2.connect(restored)) as db,db:
                yield db

        def candidate(key,ref,capability=None):
            # Trusted server flags: same staff mode and event gate. The fixture
            # never installs this function in the app, and supports News only.
            from utils.wokker_notification_contract import staff_audience
            if not staff_audience(os.environ) or not event_enabled(Kind.NEWS_PUBLISHED):
                return None
            with closing(psycopg2.connect(restored,user=role,password=password)) as db,db,db.cursor(cursor_factory=RealDictCursor) as c:
                c.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)",_POSITION_LOCK)
                c.execute(STAFF_TRANSACTION)
                c.execute('SELECT kind,login,staff_position AS "position",is_fired FROM '+function+"(%s::uuid,%s)",(ref,key))
                rows=c.fetchall()
                if len(rows)!=1:
                    return None
                row=rows[0]
                if not ios._matches_audience(row) or not ios._staff_account(row):
                    return None
                return {"target":"news"} if row["kind"]==Kind.NEWS_PUBLISHED.value and event_enabled(Kind.NEWS_PUBLISHED) else None

        with closing(psycopg2.connect(restored,user=role,password=password)) as db,db.cursor() as c:
            for sql in ("SELECT * FROM public.users","SELECT * FROM public.web_sessions",
                        "SELECT * FROM wokker_work.targets","SELECT * FROM wokker_work.ios_open(NULL,NULL,NULL)",
                        "SELECT * FROM wokker_work.ios_take('news.published',NULL,NULL)",
                        "UPDATE public.users SET is_fired=true WHERE user_id=78421"):
                with pytest.raises(InsufficientPrivilege):
                    c.execute(sql)
                db.rollback()
        assert q("SELECT NOT has_function_privilege('wk_test_ios_news_projection','wokker_work.ios_open(uuid,text,text)','EXECUTE')",role="ci")==[(True,)]
        assert q("SELECT p.prosecdef AND p.proconfig=ARRAY['search_path=pg_catalog'] AND p.proowner=n.nspowner "
                 "FROM pg_proc p JOIN pg_namespace n ON p.pronamespace=n.oid WHERE p.oid=%s::regprocedure",(signature,),role="ci")==[(True,)]
        original=ios._open_work
        with monkeypatch.context() as mp:
            for name in ("WOKKER_IOS_NEWS_PILOT_LOGIN","WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID",
                         "WOKKER_WORK_PUSH_LOGINS","WOKKER_WORK_PUSH_ENABLED","WOKKER_NOTIFICATION_V7_POINT_PROJECTION"):
                mp.delenv(name,raising=False)
            for name in ("WOKKER_NOTIFICATION_UNIFIED","WOKKER_NOTIFICATION_OUTBOX_NEWS"):
                mp.setenv(name,"1")
            mp.setenv("WOKKER_NOTIFICATION_AUDIENCE","staff")
            mp.setattr(ios,"get_conn",existing_connection)
            async def through_http(fn):
                mp.setattr(ios,"_open_work",fn)
                # Synthetic fixture uses 'i1'/'a1' instead of HMAC session keys.
                # Preserve actual Host/Origin/mobile marker and body validation;
                # substitute only the fixture session-key mapping, pilot and public-key availability.
                mp.setattr(ios,"_request_db_key",lambda req:{"m."+"a"*43:"i1","m."+"b"*43:"a1"}.get(req.cookies.get(portal.PORTAL_COOKIE_NAME)))
                mp.setattr(ios,"public_key",lambda:"synthetic-availability")
                mp.setitem(sys.modules,"routes.portal_pilot",types.SimpleNamespace(primary_enabled=lambda r:True))
                app=web.Application()
                ios.register(app)
                async with TestClient(TestServer(app)) as client:
                    async def post(payload,cookie="m."+"a"*43,origin=portal.PORTAL_ORIGIN):
                        response=await client.post("/api/portal/mobile/ios-work/open",json=payload,
                            headers={"Host":portal.PORTAL_HOST,"Origin":origin,"Cookie":f"{portal.PORTAL_COOKIE_NAME}={cookie}"})
                        assert response.headers["Cache-Control"]=="no-store"
                        return response.status,await response.json()
                    payload={"handle":str(handle)}
                    return [await post(payload),
                            await post({**payload,"capability":"personal_schedule_point_v7"}),
                            await post(payload,"m."+"b"*43),
                            await post(payload,origin="https://elsewhere.test"),
                            await post({"handle":"not-a-uuid"}),
                            await post({"handle":"00000000-0000-4000-8000-000000000001"})]
            expected=[(200,{"target":"news"}),(200,{"target":"news"}),
                      (403,{"error":"forbidden"}),(403,{"error":"forbidden"}),
                      (400,{"error":"invalid_request"}),(403,{"error":"forbidden"})]
            assert asyncio.run(through_http(original))==expected
            assert asyncio.run(through_http(candidate))==expected
            assert candidate("i1",str(schedule_handle)) is None
            mp.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS","0")
            assert original("i1",str(handle)) is None
            assert candidate("i1",str(handle)) is None
    finally:
        if created:
            q("DROP FUNCTION "+signature)
        q("DROP OWNED BY wk_test_ios_news_projection",role="ci")
        q("DROP ROLE wk_test_ios_news_projection",role="ci")
    assert q("SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2")==before
    assert q("SELECT count(*) FROM wokker_notification_recipient_claims")==claims


def _exercise_android_news_final_projection(q,restored,event,schedule_event,monkeypatch):
    """Test-only final Android News response for one admitted synthetic role.

    Unlike the first candidate list, this proof returns the final bounded title
    only after same-transaction current delivery/session/source/position checks.
    It deliberately does not grant a general SQL policy translation, schedule
    projection or production installer.
    """
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from routes import wokker_native as native
    from routes import wokker_work_notifications as work
    from utils.wokker_notification_contract import Kind, STAFF_TRANSACTION, event_enabled, staff_audience
    from utils.wokker_notification_news_runtime import _POSITION_LOCK, position_policy_enabled

    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    role="wk_test_android_news_projection"
    password="synthetic-android-news-projection-only"
    signature="wokker_work.wk_test_android_news_projection(text,bigint,bigint)"
    function=signature.split("(")[0]
    account=q("SELECT to_jsonb(u) FROM users u WHERE user_id=78421",role="ci")[0][0]
    assert account["login"]=="fixture" and account["position"]=="Холодный цех"
    # Exact admitted role in this fixture, not a production role allowlist.
    assert work.staff_delivery_access(account) and work.home_access(account).get("news") is True
    news_id,old_title=q("""SELECT n.id,n.title FROM news n JOIN wokker_notification_outbox o
                            ON o.occurrence='news:'||n.id::text WHERE o.id=%s""",(event,),"ci")[0]
    state_sql="""SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2"""
    before=q(state_sql)
    before_claim=q("SELECT count(*) FROM wokker_notification_recipient_claims")
    before_delivery=q("""SELECT outbox_id,user_id,state,generation,attempts,lease_until
                         FROM wokker_notification_deliveries ORDER BY 1,2""")
    made=False
    saved_session=q("SELECT last_used_at FROM web_sessions WHERE token='a1'",role="ci")[0][0]
    q("CREATE ROLE wk_test_android_news_projection LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",role="ci")
    try:
        # Fixed News-only projection for an exact admitted fixture account.
        # SQL does not approximate Unicode role rules; the one known synthetic
        # identity has already passed the original Python policy above.
        q("""CREATE FUNCTION wokker_work.wk_test_android_news_projection(
                 request_session text,employee bigint,notice_id bigint)
             RETURNS TABLE(notice bigint,title text) LANGUAGE plpgsql SECURITY DEFINER
             SET search_path=pg_catalog AS $fn$
             BEGIN
               PERFORM 1 FROM public.web_sessions s
                 JOIN public.users u ON u.user_id=s.user_id
                 JOIN public.wokker_native_push_devices d ON d.session_key=s.token
                 WHERE s.token=request_session AND u.user_id=employee AND d.work_consent
                   AND d.installed>=12 AND d.expires_at>clock_timestamp()
                   AND s.last_used_at>clock_timestamp()-30*interval '1 day'
                   AND u.login='fixture' AND u.position='Холодный цех'
                   AND NOT coalesce(u.is_fired,false) AND NOT coalesce(u.is_super_admin,false)
                 FOR SHARE OF d,s,u;
               IF NOT FOUND THEN RETURN; END IF;
               RETURN QUERY SELECT o.id,coalesce(left(n.title,240),'') FROM public.wokker_notification_deliveries d
                 JOIN public.wokker_notification_outbox o ON o.id=d.outbox_id
                 JOIN public.news n ON o.occurrence='news:'||n.id::text
                 WHERE d.user_id=employee AND o.id=notice_id
                   AND d.expires_at>clock_timestamp()
                   AND (d.state='accepted' OR (d.state='sending' AND d.lease_until>clock_timestamp()))
                   AND o.kind='news.published' AND o.restaurant_key IS NULL
                   AND n.status='published' AND nullif(n.restaurant_key,'') IS NULL
                   AND wokker_work.android_open(o.id,employee,request_session)
                   AND wokker_push_policy.news_position_allowed('Холодный цех',o.created_at);
             END $fn$;
             REVOKE ALL ON FUNCTION wokker_work.wk_test_android_news_projection(text,bigint,bigint) FROM PUBLIC;
             GRANT USAGE ON SCHEMA wokker_work TO wk_test_android_news_projection;
             GRANT EXECUTE ON FUNCTION wokker_work.wk_test_android_news_projection(text,bigint,bigint) TO wk_test_android_news_projection""")
        made=True
        q("ALTER ROLE wk_test_android_news_projection PASSWORD %s",(password,),role="ci")
        with closing(psycopg2.connect(restored,user=role,password=password)) as db,db.cursor() as c:
            for sql in ("SELECT * FROM public.users","SELECT * FROM public.news",
                        "SELECT * FROM public.web_sessions","SELECT * FROM wokker_work.targets",
                        "SELECT * FROM public.wokker_notification_deliveries",
                        "SELECT wokker_work.android_open(1,1,'bad')","SELECT * FROM wokker_work.android_news(1)",
                        "UPDATE public.news SET title='forbidden'","SET ROLE wk_test_owner"):
                with pytest.raises(InsufficientPrivilege):
                    c.execute(sql)
                db.rollback()
        # Real accepted fixture, with title exceeding the existing 240 limit.
        long_title="Synthetic title "+("я"*250)
        q("UPDATE news SET title=%s WHERE id=%s",(long_title,news_id),"ci")

        @contextmanager
        def existing_connection():
            with closing(psycopg2.connect(restored)) as db,db:
                yield db

        def candidate(key,uid,notice_id=None,capability=None):
            def admitted():
                return (work.staff_delivery_enabled() and staff_audience(os.environ)
                        and position_policy_enabled() and event_enabled(Kind.NEWS_PUBLISHED))
            if not admitted() or type(notice_id) is not int or notice_id<=0:
                return None
            with closing(psycopg2.connect(restored,user=role,password=password)) as db,db,db.cursor() as c:
                c.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)",_POSITION_LOCK)
                c.execute(STAFF_TRANSACTION)
                c.execute("SELECT notice,title FROM "+function+"(%s,%s,%s)",(key,uid,notice_id))
                rows=c.fetchall()
                if len(rows)!=1 or not admitted():
                    return None
                return {"notice":str(rows[0][0]),"target":"news","title":rows[0][1]}

        original=work.read_staff_delivery
        with monkeypatch.context() as mp:
            for name in ("WOKKER_IOS_NEWS_PILOT_LOGIN","WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID",
                         "WOKKER_WORK_PUSH_LOGINS","WOKKER_WORK_PUSH_ENABLED","WOKKER_NOTIFICATION_V7_POINT_PROJECTION"):
                mp.delenv(name,raising=False)
            for name in ("WOKKER_NOTIFICATION_UNIFIED","WOKKER_NOTIFICATION_OUTBOX_NEWS",
                         "WOKKER_WORK_PUSH_STAFF_DELIVERY","WOKKER_WORK_NOTIFICATION_NEWS_POSITION_POLICY"):
                mp.setenv(name,"1")
            mp.setenv("WOKKER_NOTIFICATION_AUDIENCE","staff")
            mp.setattr(work,"get_conn",existing_connection)
            async def through_http(fn):
                mp.setattr(work,"read_staff_delivery",fn)
                # Synthetic auth mapping, preserving actual request shape/status.
                # Native bearer cryptographic verification is not re-proven here.
                mp.setattr(native,"_secret",lambda req:b"fixture")
                mp.setattr(native,"_request_key",lambda req,secret:{"Fixture a1":"a1","Fixture i1":"i1"}.get(req.headers.get("Authorization")))
                async def actor(req,secret):
                    return account if req.headers.get("Authorization") in ("Fixture a1","Fixture i1") else None
                mp.setattr(native,"_native_user",actor)
                app=web.Application()
                path=native.PREFIX+"/updates/push/work/open"
                app.router.add_post(path,native._work_push_status)
                async with TestClient(TestServer(app)) as client:
                    async def post(payload,auth="Fixture a1"):
                        response=await client.post(path,json=payload,
                                                   headers={"Authorization":auth})
                        return response.status,await response.json()
                    payload={"notice":str(event)}
                    return [await post(payload),await post({**payload,"capability":"personal_schedule_point_v7"}),
                            await post(payload,"Fixture i1"),await post(payload,"invalid"),
                            await post({"notice":"invalid"}),await post({"notice":"9223372036854775807"}),
                            await post({**payload,"capability":"invalid"})]
            expected_notice={"notice":str(event),"target":"news","title":long_title[:240]}
            expected=[(200,{"notice":expected_notice}),(200,{"notice":expected_notice}),
                      (200,{"notice":None}),(401,{"error":"unauthorized"}),
                      (400,{"error":"invalid_notice"}),(200,{"notice":None}),(400,{"error":"invalid_notice"})]
            assert asyncio.run(through_http(original))==expected
            assert asyncio.run(through_http(candidate))==expected
            assert candidate("a1",78421,schedule_event) is None
            q("UPDATE web_sessions SET last_used_at=now()-interval '31 days' WHERE token='a1'",role="ci")
            try:
                assert original("a1",78421,event) is None
                assert candidate("a1",78421,event) is None
            finally:
                q("UPDATE web_sessions SET last_used_at=%s WHERE token='a1'",(saved_session,),"ci")
            mp.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS","0")
            assert original("a1",78421,event) is None
            assert candidate("a1",78421,event) is None
            mp.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS","1")
            # Matrix gate independently blocks this final response.
            mp.setenv("WOKKER_WORK_NOTIFICATION_NEWS_POSITION_POLICY","0")
            assert original("a1",78421,event) is None
            assert candidate("a1",78421,event) is None
    finally:
        q("UPDATE web_sessions SET last_used_at=%s WHERE token='a1'",(saved_session,),"ci")
        q("UPDATE news SET title=%s WHERE id=%s",(old_title,news_id),"ci")
        if made:
            q("DROP FUNCTION "+signature)
        q("DROP OWNED BY wk_test_android_news_projection",role="ci")
        q("DROP ROLE wk_test_android_news_projection",role="ci")
    assert q(state_sql)==before
    assert q("SELECT count(*) FROM wokker_notification_recipient_claims")==before_claim
    assert q("""SELECT outbox_id,user_id,state,generation,attempts,lease_until
                FROM wokker_notification_deliveries ORDER BY 1,2""")==before_delivery


def _exercise_android_legacy_schedule_projection(q,restored,day,event,news_event,monkeypatch):
    """Test-only own-shift legacy point projection, no V7/cancellation claim.

    The capability is restricted to the known admitted synthetic employee,
    exact current home point and accepted non-V7/non-cancelled source target.
    It returns no other employee, session, raw publication or device fields.
    """
    from datetime import timedelta
    from routes import mobile_week
    from routes import wokker_work_notifications as work
    from utils.schedule_access import publication_start
    from utils.wokker_notification_contract import Kind, STAFF_TRANSACTION, event_enabled, staff_audience
    from utils.wokker_notification_news_runtime import _POSITION_LOCK

    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    role="wk_test_android_legacy_schedule_projection"
    password="synthetic-legacy-schedule-only"
    signature="wokker_work.wk_test_android_legacy_schedule_projection(text,bigint,bigint)"
    function=signature.split("(")[0]
    account=q("SELECT to_jsonb(u) FROM users u WHERE user_id=78421",role="ci")[0][0]
    assert account["login"]=="fixture" and account["position"]=="Холодный цех"
    assert account["restaurant_key"]=="wk-fixture"
    assert work.staff_delivery_access(account) and work.home_access(account).get("directory") is True
    before=q("SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2")
    claims=q("SELECT count(*) FROM wokker_notification_recipient_claims")
    deliveries=q("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2")
    saved_status=q("SELECT force_status FROM restaurants WHERE key='wk-fixture'",role="ci")[0][0]
    made=False
    q("CREATE ROLE wk_test_android_legacy_schedule_projection LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",role="ci")
    try:
        # Fixed fixture identity/position is deliberate. Do not extrapolate its
        # exact title to arbitrary Python-normalized production positions.
        q("""CREATE FUNCTION wokker_work.wk_test_android_legacy_schedule_projection(
                 request_session text,employee bigint,notice_id bigint)
             RETURNS TABLE(notice bigint,work_day date,own_shifts jsonb)
             LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
             DECLARE own_role integer; role_count integer;
             BEGIN
               PERFORM 1 FROM public.web_sessions s
                 JOIN public.users u ON u.user_id=s.user_id
                 JOIN public.wokker_native_push_devices d ON d.session_key=s.token
                 WHERE s.token=request_session AND u.user_id=employee AND d.work_consent
                   AND d.installed>=12 AND d.expires_at>clock_timestamp()
                   AND s.last_used_at>clock_timestamp()-30*interval '1 day'
                   AND u.login='fixture' AND u.position='Холодный цех' AND u.restaurant_key='wk-fixture'
                   AND NOT u.is_fired AND NOT u.is_super_admin AND NOT u.office_employee
                 FOR SHARE OF d,s,u;
               IF NOT FOUND THEN RETURN; END IF;
               SELECT count(*),min(p.id) INTO role_count,own_role FROM (
                   SELECT id FROM public.positions WHERE name='Холодный цех' AND NOT is_archived
                   ORDER BY id LIMIT 2 FOR SHARE
               ) p;
               IF role_count<>1 THEN RETURN; END IF;
               RETURN QUERY SELECT o.id,t.work_date,shifts.items
                 FROM public.wokker_notification_deliveries d
                 JOIN public.wokker_notification_outbox o ON o.id=d.outbox_id
                 JOIN wokker_work.targets t ON t.event_id=o.id AND t.uid=d.user_id AND t.channel='android'
                 JOIN public.schedule_day_publications p ON p.restaurant_key=o.restaurant_key
                     AND p.work_date=t.work_date AND p.revision=t.revision
                 CROSS JOIN LATERAL (
                    SELECT jsonb_agg(jsonb_build_array(x.item->'start',x.item->'end')
                             ORDER BY x.item->'start',x.item->'end') AS items
                    FROM (SELECT e.item FROM jsonb_array_elements(p.shifts) e(item)
                          WHERE e.item->'employee_id'=to_jsonb(employee)
                            AND e.item->'role_id'=to_jsonb(own_role)
                          ORDER BY e.item->'start',e.item->'end' LIMIT 16) x
                 ) shifts
                 WHERE d.user_id=employee AND o.id=notice_id AND d.expires_at>clock_timestamp()
                   AND (d.state='accepted' OR (d.state='sending' AND d.lease_until>clock_timestamp()))
                   AND o.kind='schedule.published' AND o.restaurant_key='wk-fixture'
                   AND t.kind='schedule.published' AND NOT t.point_v7 AND t.cancelled_from IS NULL
                   AND shifts.items IS NOT NULL AND wokker_work.android_open(o.id,employee,request_session);
             END $fn$;
             REVOKE ALL ON FUNCTION wokker_work.wk_test_android_legacy_schedule_projection(text,bigint,bigint) FROM PUBLIC;
             GRANT USAGE ON SCHEMA wokker_work TO wk_test_android_legacy_schedule_projection;
             GRANT EXECUTE ON FUNCTION wokker_work.wk_test_android_legacy_schedule_projection(text,bigint,bigint) TO wk_test_android_legacy_schedule_projection""")
        made=True
        q("ALTER ROLE wk_test_android_legacy_schedule_projection PASSWORD %s",(password,),role="ci")
        with closing(psycopg2.connect(restored,user=role,password=password)) as db,db.cursor() as c:
            for sql in ("SELECT * FROM public.users","SELECT * FROM public.web_sessions",
                        "SELECT * FROM public.schedule_day_publications","SELECT * FROM wokker_work.targets",
                        "SELECT * FROM public.positions","SELECT wokker_work.android_open(1,1,'bad')",
                        "SELECT * FROM wokker_work.android_schedule(NULL,1)",
                        "UPDATE public.schedule_day_publications SET shifts='[]'","SET ROLE wk_test_owner"):
                with pytest.raises(InsufficientPrivilege):
                    c.execute(sql)
                db.rollback()

        @contextmanager
        def existing_connection():
            with closing(psycopg2.connect(restored)) as db,db:
                yield db

        def candidate(key,uid,notice_id=None,capability=None):
            def admitted():
                return (work.staff_delivery_enabled() and staff_audience(os.environ)
                        and event_enabled(Kind.SCHEDULE_PUBLISHED) and publication_start())
            if not admitted() or type(notice_id) is not int or notice_id<=0:
                return None
            with closing(psycopg2.connect(restored,user=role,password=password)) as db,db,db.cursor() as c:
                c.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)",_POSITION_LOCK)
                c.execute(STAFF_TRANSACTION)
                c.execute("SELECT notice,work_day,own_shifts FROM "+function+"(%s,%s,%s)",(key,uid,notice_id))
                rows=c.fetchall()
                if len(rows)!=1 or not admitted():
                    return None
                notice,work_day,shifts=rows[0]
                today=mobile_week._today()
                monday=today-timedelta(days=today.weekday())
                if (not max(publication_start(),today)<=work_day<=monday+timedelta(days=13)
                        or not isinstance(shifts,list) or not 1<=len(shifts)<=16
                        or any(not isinstance(shift,list) or len(shift)!=2 or
                               any(type(v) is not int for v in shift) or not 0<=shift[0]<shift[1]<=1440 for shift in shifts)):
                    return None
                return {"notice":str(notice),"target":"personal_schedule","day":work_day.isoformat(),"shifts":sorted(shifts)}

        original=work.read_staff_delivery
        with monkeypatch.context() as mp:
            for name in ("WOKKER_IOS_NEWS_PILOT_LOGIN","WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID",
                         "WOKKER_WORK_PUSH_LOGINS","WOKKER_WORK_PUSH_ENABLED","WOKKER_NOTIFICATION_V7_POINT_PROJECTION",
                         "WOKKER_NOTIFICATION_SCHEDULE_CANCELLATIONS","WOKKER_NOTIFICATION_OUTBOX_SCHEDULE"):
                mp.delenv(name,raising=False)
            for name in ("WOKKER_NOTIFICATION_UNIFIED","WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE","WOKKER_WORK_PUSH_STAFF_DELIVERY"):
                mp.setenv(name,"1")
            mp.setenv("WOKKER_NOTIFICATION_AUDIENCE","staff")
            mp.setenv("WOKKER_SCHEDULE_PUBLICATION_START",str(day))
            mp.setattr(work,"get_conn",existing_connection)
            assert mobile_week.candidate(account)
            expected={"notice":str(event),"target":"personal_schedule","day":day.isoformat(),"shifts":[[555,1020]]}
            for cap in (None,"personal_schedule_point_v7"):
                assert original("a1",78421,event,cap)==expected
                assert candidate("a1",78421,event,cap)==expected
            for key,uid in (("i1",78421),("a1",78422)):
                assert original(key,uid,event) is None
                assert candidate(key,uid,event) is None
            assert candidate("a1",78421,news_event) is None
            mp.setenv("WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE","0")
            assert original("a1",78421,event) is None
            assert candidate("a1",78421,event) is None
            mp.setenv("WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE","1")
            q("UPDATE restaurants SET force_status='closed' WHERE key='wk-fixture'",role="ci")
            try:
                assert original("a1",78421,event) is None
                assert candidate("a1",78421,event) is None
            finally:
                q("UPDATE restaurants SET force_status=%s WHERE key='wk-fixture'",(saved_status,),"ci")
    finally:
        q("UPDATE restaurants SET force_status=%s WHERE key='wk-fixture'",(saved_status,),"ci")
        if made:
            q("DROP FUNCTION "+signature)
        q("DROP OWNED BY wk_test_android_legacy_schedule_projection",role="ci")
        q("DROP ROLE wk_test_android_legacy_schedule_projection",role="ci")
    assert q("SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2")==before
    assert q("SELECT count(*) FROM wokker_notification_recipient_claims")==claims
    assert q("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2")==deliveries


def _exercise_ios_legacy_schedule_projection(q,restored,day,handle,news_handle,monkeypatch):
    """Test-only final iOS week destination for an admitted ordinary shift.

    No shift ranges/identity data leave this disposable role. V7 and explicit
    cancellation must be separate capabilities, not inferred from no shifts.
    """
    from datetime import timedelta
    from routes import mobile_week
    from routes import portal_ios_news as ios
    from utils.schedule_access import publication_start
    from utils.wokker_notification_contract import Kind, STAFF_TRANSACTION, event_enabled, staff_audience
    from utils.wokker_notification_news_runtime import _POSITION_LOCK

    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    role="wk_test_ios_legacy_schedule"
    password="synthetic-ios-legacy-only"
    signature="wokker_work.wk_test_ios_legacy_schedule(uuid,text)"
    function=signature.split("(")[0]
    account=q("SELECT to_jsonb(u) FROM users u WHERE user_id=78421",role="ci")[0][0]
    assert account["login"]=="fixture" and account["position"]=="Холодный цех"
    assert account["restaurant_key"]=="wk-fixture" and ios._staff_account(account)
    before=q("SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2")
    claims=q("SELECT count(*) FROM wokker_notification_recipient_claims")
    deliveries=q("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2")
    saved_status=q("SELECT force_status FROM restaurants WHERE key='wk-fixture'",role="ci")[0][0]
    made=False
    q("CREATE ROLE wk_test_ios_legacy_schedule LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",role="ci")
    try:
        # Fixed source and admitted fixture role; no generic role policy
        # translation or raw publication array granted to the calling login.
        q("""CREATE FUNCTION wokker_work.wk_test_ios_legacy_schedule(ref uuid,request_session text)
             RETURNS TABLE(work_day date) LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
             SELECT t.work_date FROM wokker_work.ios_open(ref,request_session,NULL) t
             JOIN public.users u ON t.uid=u.user_id
             JOIN public.schedule_day_publications p ON p.restaurant_key=u.restaurant_key
                    AND p.work_date=t.work_date AND p.revision=t.revision
             WHERE t.kind='schedule.published'
               AND u.login='fixture' AND u.position='Холодный цех' AND u.restaurant_key='wk-fixture'
               AND NOT u.is_fired AND NOT u.is_super_admin AND NOT u.office_employee
               AND (SELECT count(*) FROM public.positions r
                    WHERE r.name='Холодный цех' AND NOT r.is_archived)=1
               AND EXISTS (SELECT 1 FROM public.positions r, jsonb_array_elements(p.shifts) x
                    WHERE r.name='Холодный цех' AND NOT r.is_archived
                      AND x->'employee_id'=to_jsonb(u.user_id) AND x->'role_id'=to_jsonb(r.id))
             $fn$;
             REVOKE ALL ON FUNCTION wokker_work.wk_test_ios_legacy_schedule(uuid,text) FROM PUBLIC;
             GRANT USAGE ON SCHEMA wokker_work TO wk_test_ios_legacy_schedule;
             GRANT EXECUTE ON FUNCTION wokker_work.wk_test_ios_legacy_schedule(uuid,text) TO wk_test_ios_legacy_schedule""")
        made=True
        q("ALTER ROLE wk_test_ios_legacy_schedule PASSWORD %s",(password,),role="ci")
        with closing(psycopg2.connect(restored,user=role,password=password)) as db,db.cursor() as c:
            for sql in ("SELECT * FROM public.users","SELECT * FROM public.web_sessions",
                        "SELECT * FROM public.schedule_day_publications","SELECT * FROM public.positions",
                        "SELECT * FROM wokker_work.targets","SELECT * FROM wokker_work.ios_open(NULL,NULL,NULL)",
                        "SELECT * FROM wokker_work.ios_take('schedule.published',NULL,NULL)",
                        "UPDATE public.schedule_day_publications SET shifts='[]'","SET ROLE wk_test_owner"):
                with pytest.raises(InsufficientPrivilege):
                    c.execute(sql)
                db.rollback()

        @contextmanager
        def existing_connection():
            with closing(psycopg2.connect(restored)) as db,db:
                yield db

        def candidate(key,ref,capability=None):
            def admitted():
                return (staff_audience(os.environ) and ios.schedule_enrollment()
                        and event_enabled(Kind.SCHEDULE_PUBLISHED) and publication_start())
            if not admitted():
                return None
            with closing(psycopg2.connect(restored,user=role,password=password)) as db,db,db.cursor() as c:
                c.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)",_POSITION_LOCK)
                c.execute(STAFF_TRANSACTION)
                c.execute("SELECT work_day FROM "+function+"(%s::uuid,%s)",(ref,key))
                rows=c.fetchall()
                if len(rows)!=1 or not admitted():
                    return None
                work_day=rows[0][0]
                today=mobile_week._today()
                monday=today-timedelta(days=today.weekday())
                if not max(publication_start(),today)<=work_day<=monday+timedelta(days=13):
                    return None
                return {"target":"personal_schedule","week":"next" if (work_day-today).days+today.weekday()>=7 else "current"}

        original=ios._open_work
        with monkeypatch.context() as mp:
            for name in ("WOKKER_IOS_NEWS_PILOT_LOGIN","WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID",
                         "WOKKER_WORK_PUSH_LOGINS","WOKKER_WORK_PUSH_ENABLED","WOKKER_NOTIFICATION_V7_POINT_PROJECTION",
                         "WOKKER_NOTIFICATION_SCHEDULE_CANCELLATIONS","WOKKER_NOTIFICATION_OUTBOX_SCHEDULE"):
                mp.delenv(name,raising=False)
            for name in ("WOKKER_NOTIFICATION_UNIFIED","WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE","WOKKER_IOS_SCHEDULE_ENROLLMENT"):
                mp.setenv(name,"1")
            mp.setenv("WOKKER_NOTIFICATION_AUDIENCE","staff")
            mp.setenv("WOKKER_SCHEDULE_PUBLICATION_START",str(day))
            mp.setattr(ios,"get_conn",existing_connection)
            assert mobile_week.candidate(account)
            expected={"target":"personal_schedule","week":"current"}
            for cap in (None,"personal_schedule_point_v7"):
                assert original("i1",str(handle),cap)==expected
                assert candidate("i1",str(handle),cap)==expected
            assert original("a1",str(handle)) is None and candidate("a1",str(handle)) is None
            assert candidate("i1",str(news_handle)) is None
            mp.setenv("WOKKER_IOS_SCHEDULE_ENROLLMENT","0")
            assert original("i1",str(handle)) is None and candidate("i1",str(handle)) is None
            mp.setenv("WOKKER_IOS_SCHEDULE_ENROLLMENT","1")
            q("UPDATE restaurants SET force_status='closed' WHERE key='wk-fixture'",role="ci")
            try:
                assert original("i1",str(handle)) is None and candidate("i1",str(handle)) is None
            finally:
                q("UPDATE restaurants SET force_status=%s WHERE key='wk-fixture'",(saved_status,),"ci")
    finally:
        q("UPDATE restaurants SET force_status=%s WHERE key='wk-fixture'",(saved_status,),"ci")
        if made:
            q("DROP FUNCTION "+signature)
        q("DROP OWNED BY wk_test_ios_legacy_schedule",role="ci")
        q("DROP ROLE wk_test_ios_legacy_schedule",role="ci")
    assert q("SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2")==before
    assert q("SELECT count(*) FROM wokker_notification_recipient_claims")==claims
    assert q("SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2")==deliveries



def _exercise_ios_dual_tap_transaction(q, restored, day, news_handle, schedule_handle, monkeypatch):
    """One bounded fixture LOGIN for both ordinary iOS HTTP taps.

    No production ACL, generic position mapping, or route wiring: reuse trusted
    Python role policy and exact fixture point only. In this experiment reject
    V7/cancellation modes before acquisition instead of pretending parity.
    """
    import asyncio
    import sys
    import types
    from datetime import timedelta
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from psycopg2.extras import RealDictCursor
    from psycopg2.errors import LockNotAvailable
    from routes import portal_ios_news as ios
    from routes import portal_session as portal
    from routes import mobile_week
    from utils.schedule_access import publication_start
    from utils.wokker_notification_contract import Kind, STAFF_TRANSACTION, event_enabled, staff_audience, cancellations_enabled, v7_point_enabled
    from utils.wokker_notification_news_runtime import _POSITION_LOCK

    assert os.getenv("WOKKER_WORK_CI_DSN") == DSN
    assert restored.startswith(DSN.rsplit("/", 1)[0]+"/wk_after_")
    role = "wk_test_ios_dual_tap"
    password = "synthetic-dual-tap-only"
    signature = "wokker_work.wk_test_ios_dual_tap(uuid,text)"
    function = signature.split("(")[0]
    snapshot_sql = (
        "SELECT event_id,channel,state,handle,lease_until FROM wokker_work.targets ORDER BY 1,2",
        "SELECT count(*) FROM wokker_notification_recipient_claims",
        "SELECT outbox_id,user_id,state,generation,attempts,lease_until FROM wokker_notification_deliveries ORDER BY 1,2",
    )
    before = [q(sql) for sql in snapshot_sql]
    q("CREATE ROLE wk_test_ios_dual_tap LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION", role="ci")
    made = False
    try:
        # Trusted fixture (not a migration). Shared function accepts only the
        # exact server-validated handle/session, never client-specified point,
        # role, revision, or kind. Use separate statements after row lock.
        q("""CREATE FUNCTION wokker_work.wk_test_ios_dual_tap(ref uuid,request_session text)
            RETURNS TABLE(kind text,work_day date,login text,staff_position text,is_fired boolean)
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
            DECLARE admitted record; p record; r record; shift jsonb; valid_count integer := 0;
            BEGIN
              SELECT t.kind,t.work_date,t.revision,u.user_id,u.login,u.position,u.restaurant_key,
                     u.is_fired,u.is_super_admin,u.office_employee INTO admitted
              FROM wokker_work.ios_open(ref,request_session,NULL) t JOIN public.users u ON t.uid=u.user_id;
              IF NOT FOUND OR admitted.login IS DISTINCT FROM 'fixture'
                  OR admitted.position IS DISTINCT FROM 'Холодный цех' OR admitted.is_fired THEN RETURN; END IF;
              IF admitted.kind = 'news.published' THEN
                RETURN QUERY SELECT admitted.kind::text,NULL::date,admitted.login::text,admitted.position::text,admitted.is_fired;
                RETURN;
              END IF;
              IF admitted.kind IS DISTINCT FROM 'schedule.published'
                  OR admitted.restaurant_key IS DISTINCT FROM 'wk-fixture'
                  OR admitted.is_super_admin OR admitted.office_employee THEN RETURN; END IF;
              PERFORM 1 FROM public.restaurants x WHERE x.key=admitted.restaurant_key
                AND coalesce(x.force_status,'') IN ('','open') FOR SHARE;
              IF NOT FOUND THEN RETURN; END IF;
              -- Permit exactly this reviewed synthetic active role, not
              -- lower()/casefold equivalence for arbitrary production maps.
              PERFORM 1 FROM public.positions x WHERE NOT x.is_archived ORDER BY x.id FOR SHARE;
              IF (SELECT count(*) FROM public.positions x WHERE NOT x.is_archived
                  AND x.name='Холодный цех') <> 1 THEN RETURN; END IF;
              SELECT x.id INTO r FROM public.positions x WHERE NOT x.is_archived AND x.name='Холодный цех';
              PERFORM 1 FROM public.schedule_days d WHERE d.restaurant_key=admitted.restaurant_key
                  AND d.work_date=admitted.work_date FOR SHARE;
              IF NOT FOUND THEN RETURN; END IF;
              SELECT x.revision,x.shifts INTO p FROM public.schedule_day_publications x
                  WHERE x.restaurant_key=admitted.restaurant_key AND x.work_date=admitted.work_date
                  ORDER BY x.revision DESC LIMIT 1;
              IF NOT FOUND OR p.revision<>admitted.revision OR jsonb_typeof(p.shifts)<>'array' THEN RETURN; END IF;
              FOR shift IN SELECT x FROM jsonb_array_elements(p.shifts) x
                  WHERE x->'employee_id'=to_jsonb(admitted.user_id) AND x->'role_id'=to_jsonb(r.id)
              LOOP
                IF jsonb_typeof(shift->'start') IS DISTINCT FROM 'number'
                    OR jsonb_typeof(shift->'end') IS DISTINCT FROM 'number'
                    OR (shift->>'start') !~ '^[0-9]{1,4}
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


@pytest.mark.parametrize("restored", ["dedicated-login"], indirect=True, ids=["dedicated-login-paused"])
def test_direct_logins_keep_sender_lanes_and_open_capability_separate(query, restored):
    """Existing exact installer on synthetic restored DB; no provider/network.

    Unlike SET ROLE tests, these are direct authenticated loopback logins.
    Passwords below are disposable fixture values only, never deployment
    credentials. The normal application/legacy role and DSN are not changed.
    """
    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    q=query
    with q.actor("ci") as c:
        before=_snapshot_legacy(c)
    install_paused="BEGIN;\n"+_transaction_body(INSTALL)+_transaction_body(WEB)+_transaction_body(PAUSE)+"\nCOMMIT;"
    q(install_paused)
    q((SQL/"wokker-notification-staff-prepare-ios.sql").read_text(),role="ci")
    inventory=_preflight(q,"inventory")[0][0]
    assert all(v["present"] for v in inventory["relations"].values())
    assert all(v["present"] for v in inventory["roles"].values())
    assert all(inventory["columns"].values())
    assert q("SELECT paused,cardinality(reserved),android_uid IS NULL FROM wokker_work.installation")==[(True,0,True)]
    # Only the existing trusted backend group receives the current portal SQL.
    # An additional standalone login must not inherit its raw key columns.
    assert q("""SELECT NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls FROM pg_roles
                WHERE rolname='wokker_work_portal'""",role="ci")==[(True,)]
    assert q("""SELECT has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','endpoint','SELECT'),
                has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','p256dh','SELECT'),
                has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','auth','SELECT')""",
             role="ci")==[(True,True,True)]

    open_role="wokker_push_open_reader"
    passwords={NEWS:"news-throwaway-only",SCHEDULE:"schedule-throwaway-only",
               IOS:"ios-throwaway-only",open_role:"open-throwaway-only"}
    funcs={
        NEWS:("wokker_work.android_news(bigint)",),
        SCHEDULE:("wokker_work.android_schedule(date,bigint)",),
        IOS:("wokker_work.ios_take(text,text,date)","wokker_work.ios_finish(uuid,text)"),
        open_role:("wokker_work.windows()","wokker_work.android_open(bigint,bigint,text)",
                  "wokker_work.ios_open(uuid,text,text)","wokker_work.v7_android_open(bigint,bigint,text)",
                  "wokker_work.v7_ios_open(uuid,text)"),
    }
    # This OPEN-only role is deliberately not the existing portal role. Its
    # claims are narrower than the current mixed account/enrollment HTTP route;
    # the fixture does not wire that route or imply a production login is ready.
    q("CREATE ROLE wokker_push_open_reader LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",
      role="ci")
    try:
        for role in (*funcs,):
            assert role in (NEWS,SCHEDULE,IOS,open_role)
            q(f"ALTER ROLE {role} PASSWORD %s",(passwords[role],),role="ci")
        q("GRANT USAGE ON SCHEMA wokker_work TO wokker_push_open_reader")
        q("GRANT EXECUTE ON FUNCTION "+", ".join(funcs[open_role])+" TO wokker_push_open_reader")
        all_funcs=tuple(f for lane in funcs.values() for f in lane)
        target_names=("wokker_work.targets","wokker_work.installation","wokker_work.schedule_subscriptions",
                      "public.wokker_native_push_devices","wokker_ios_news.subscriptions")
        with q.actor("ci") as c:
            c.execute("SELECT %s::regprocedure::oid",(funcs[NEWS][0],))
            assert c.fetchone()[0]
            c.execute("SELECT x::regclass::oid FROM unnest(%s::text[]) x",(list(target_names),))
            table_ids=tuple(row[0] for row in c.fetchall())
        for role,allowed in funcs.items():
            with closing(psycopg2.connect(restored,user=role,password=passwords[role])) as cn,cn.cursor() as c:
                c.execute("""SELECT current_user,session_user,current_database(),
                   rolcanlogin,NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication),
                   NOT has_database_privilege(current_database(),'CREATE'),
                   NOT has_schema_privilege('public','CREATE'),
                   NOT pg_has_role(%s,'MEMBER'), NOT pg_has_role(%s,'SET'),
                   NOT pg_has_role(%s,'MEMBER'), NOT pg_has_role(%s,'SET')
                   FROM pg_roles WHERE rolname=current_user""",(OWNER,OWNER,PORTAL,PORTAL))
                assert c.fetchone()==(role,role,restored.rsplit("/",1)[1],True,True,True,True,True,True,True,True)
                for f in all_funcs:
                    c.execute("SELECT has_function_privilege(%s,'EXECUTE')",(f,))
                    assert c.fetchone()==(f in allowed,)
                for oid in table_ids:
                    c.execute("""SELECT has_any_column_privilege(%s::oid,'SELECT,INSERT,UPDATE,REFERENCES'),
                                      has_table_privilege(%s::oid,'DELETE,TRUNCATE,TRIGGER')""",(oid,oid))
                    assert c.fetchone()==(False,False)
                cn.rollback()
                for sql in ("SELECT provider_token FROM public.wokker_native_push_devices",
                            "SELECT endpoint FROM wokker_ios_news.subscriptions",
                            "SELECT endpoint,p256dh,auth FROM wokker_work.schedule_subscriptions",
                            "SELECT * FROM wokker_work.targets",
                            "SELECT * FROM wokker_work.installation"):
                    with pytest.raises(InsufficientPrivilege):
                        c.execute(sql)
                    cn.rollback()
                if role==open_role:
                    c.execute("SELECT count(*) FROM wokker_work.windows()")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT wokker_work.android_open(-1,-1,'synthetic-missing')")
                    assert c.fetchone()==(False,)
                    c.execute("SELECT count(*) FROM wokker_work.ios_open('00000000-0000-4000-8000-000000000001','synthetic-missing',NULL)")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT count(*) FROM wokker_work.v7_android_open(-1,-1,'synthetic-missing')")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT count(*) FROM wokker_work.v7_ios_open('00000000-0000-4000-8000-000000000001','synthetic-missing')")
                    assert c.fetchone()==(0,)
                    cn.rollback()
        _exercise_open_only_runtime(q,restored,passwords[open_role])
    finally:
        q("DROP OWNED BY wokker_push_open_reader",role="ci")
        q("DROP ROLE wokker_push_open_reader",role="ci")
        for role in (NEWS,SCHEDULE,IOS):
            q(f"ALTER ROLE {role} PASSWORD NULL",role="ci")
    with q.actor("ci") as c:
        assert _snapshot_legacy(c)==before
    q(PAUSE)
    q(REMOVE,role="ci")
    assert q("SELECT to_regnamespace('wokker_work') IS NULL",role="ci")==[(True,)]
    with q.actor("ci") as c:
        assert _snapshot_legacy(c)==before


def _exercise_open_only_runtime(q,restored,password):
    """Same isolated restored fixture/role; no extra restore or real TLS/provider."""
    import asyncio
    import asyncpg
    import re
    import ssl
    from utils import wokker_notification_open_pool as adapter

    database=restored.rsplit("/",1)[1]
    fixture_env={
        adapter.DSN:f"postgresql://{adapter.ROLE}.abcdefghijklmnopqrst:unused@aws-0-eu-central-1.pooler.supabase.com:5432/{database}?sslmode=verify-full",
        adapter.DATABASE:database,
    }
    def check_params(params):
        assert params["user"]==adapter.ROLE+".abcdefghijklmnopqrst"
        assert params["database"]==database
        assert params["ssl"].check_hostname and params["ssl"].verify_mode==ssl.CERT_REQUIRED

    async def direct_connect(**params):
        check_params(params)
        return await asyncpg.connect(restored,user=adapter.ROLE,password=password,statement_cache_size=0)

    async def direct_pool(**params):
        check_params(params)
        assert params["min_size"]==params["max_size"]==1
        return await asyncpg.create_pool(restored,user=adapter.ROLE,password=password,
                                          min_size=1,max_size=1,statement_cache_size=0)

    async def preflight():
        return await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1"},connect=direct_connect)

    async def actual_runtime():
        async def forbidden(**_):
            raise AssertionError("OFF path opened a connection")
        assert await adapter.preflight(env={},connect=forbidden)=={"status":"off"}
        async with adapter.open_runtime(env={},create_pool=forbidden) as off:
            assert off is None
        assert (await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1",adapter.ENABLE:"1"},
                                          connect=forbidden))["status"]=="blocked_configuration"
        assert (await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1",
                                            "DATABASE_URL":fixture_env[adapter.DSN]},
                                          connect=forbidden))["status"]=="blocked_configuration"
        conn=await direct_connect(**{**adapter._config(fixture_env)[0],"ssl":adapter._config(fixture_env)[1]})
        try:
            assert (await adapter.inspect_catalogue(conn,database))["status"]=="blocked_transaction"
        finally:
            await conn.close()
        env={**fixture_env,adapter.ENABLE:"1"}
        async with adapter.open_runtime(env=env,create_pool=direct_pool) as runtime:
            assert await runtime.windows()==()
            assert await runtime.android_open(1,1,"synthetic-missing") is False
            ref="00000000-0000-4000-8000-000000000001"
            assert await runtime.ios_open(ref,"synthetic-missing") is None
            assert await runtime.v7_android_open(1,1,"synthetic-missing") is None
            assert await runtime.v7_ios_open(ref,"synthetic-missing") is None
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.android_open(0,1,"synthetic-missing")
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.v7_ios_open("not-a-uuid","synthetic-missing")
            env[adapter.ENABLE]="0"
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.windows()

    initial=asyncio.run(preflight())
    assert initial["status"]=="open_catalogue_verified",initial
    assert initial["functions_verified"]==5
    assert all(initial["role"].values())
    asyncio.run(actual_runtime())
    # Each privilege expansion must fail before OPEN functions become usable.
    tests=(
        ("GRANT SELECT ON public.wokker_native_push_devices TO wokker_push_open_reader",
         "REVOKE SELECT ON public.wokker_native_push_devices FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_direct_data"),
        ("GRANT EXECUTE ON FUNCTION wokker_work.android_news(bigint) TO wokker_push_open_reader",
         "REVOKE EXECUTE ON FUNCTION wokker_work.android_news(bigint) FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_extra_execute"),
        ("GRANT wokker_work_portal TO wokker_push_open_reader",
         "REVOKE wokker_work_portal FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_membership"),
        ("ALTER ROLE wokker_push_open_reader BYPASSRLS",
         "ALTER ROLE wokker_push_open_reader NOBYPASSRLS",
         "blocked_role_or_privileges","role_safe"),
        ("GRANT EXECUTE ON FUNCTION wokker_work.windows() TO PUBLIC",
         "REVOKE EXECUTE ON FUNCTION wokker_work.windows() FROM PUBLIC",
         "blocked_function_contract",None),
    )
    for grant,revoke,status,reason in tests:
        q(grant,role="ci")
        try:
            report=asyncio.run(preflight())
            assert report["status"]==status,report
            if reason:
                assert report["role"][reason] is False
        finally:
            q(revoke,role="ci")
        assert asyncio.run(preflight())["status"]=="open_catalogue_verified"

    # Same signature/owner/ACL but wrong implementation must not pass.
    original=re.search(r"^CREATE FUNCTION wokker_work\.windows\(\)[\s\S]*? AS \$\$[\s\S]*?\$\$;",INSTALL,re.MULTILINE)
    assert original is not None
    q("""CREATE OR REPLACE FUNCTION wokker_work.windows() RETURNS TABLE(kind text,channel text)
       LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
       SELECT NULL::text,NULL::text WHERE false
       $$;""")
    try:
        report=asyncio.run(preflight())
        assert report["status"]=="blocked_function_contract" and report["functions_verified"]==4
    finally:
        q(original.group(0).replace("CREATE FUNCTION","CREATE OR REPLACE FUNCTION",1))
    assert asyncio.run(preflight())["status"]=="open_catalogue_verified"
 OR (shift->>'end') !~ '^[0-9]{1,4}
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


@pytest.mark.parametrize("restored", ["dedicated-login"], indirect=True, ids=["dedicated-login-paused"])
def test_direct_logins_keep_sender_lanes_and_open_capability_separate(query, restored):
    """Existing exact installer on synthetic restored DB; no provider/network.

    Unlike SET ROLE tests, these are direct authenticated loopback logins.
    Passwords below are disposable fixture values only, never deployment
    credentials. The normal application/legacy role and DSN are not changed.
    """
    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    q=query
    with q.actor("ci") as c:
        before=_snapshot_legacy(c)
    install_paused="BEGIN;\n"+_transaction_body(INSTALL)+_transaction_body(WEB)+_transaction_body(PAUSE)+"\nCOMMIT;"
    q(install_paused)
    q((SQL/"wokker-notification-staff-prepare-ios.sql").read_text(),role="ci")
    inventory=_preflight(q,"inventory")[0][0]
    assert all(v["present"] for v in inventory["relations"].values())
    assert all(v["present"] for v in inventory["roles"].values())
    assert all(inventory["columns"].values())
    assert q("SELECT paused,cardinality(reserved),android_uid IS NULL FROM wokker_work.installation")==[(True,0,True)]
    # Only the existing trusted backend group receives the current portal SQL.
    # An additional standalone login must not inherit its raw key columns.
    assert q("""SELECT NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls FROM pg_roles
                WHERE rolname='wokker_work_portal'""",role="ci")==[(True,)]
    assert q("""SELECT has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','endpoint','SELECT'),
                has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','p256dh','SELECT'),
                has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','auth','SELECT')""",
             role="ci")==[(True,True,True)]

    open_role="wokker_push_open_reader"
    passwords={NEWS:"news-throwaway-only",SCHEDULE:"schedule-throwaway-only",
               IOS:"ios-throwaway-only",open_role:"open-throwaway-only"}
    funcs={
        NEWS:("wokker_work.android_news(bigint)",),
        SCHEDULE:("wokker_work.android_schedule(date,bigint)",),
        IOS:("wokker_work.ios_take(text,text,date)","wokker_work.ios_finish(uuid,text)"),
        open_role:("wokker_work.windows()","wokker_work.android_open(bigint,bigint,text)",
                  "wokker_work.ios_open(uuid,text,text)","wokker_work.v7_android_open(bigint,bigint,text)",
                  "wokker_work.v7_ios_open(uuid,text)"),
    }
    # This OPEN-only role is deliberately not the existing portal role. Its
    # claims are narrower than the current mixed account/enrollment HTTP route;
    # the fixture does not wire that route or imply a production login is ready.
    q("CREATE ROLE wokker_push_open_reader LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",
      role="ci")
    try:
        for role in (*funcs,):
            assert role in (NEWS,SCHEDULE,IOS,open_role)
            q(f"ALTER ROLE {role} PASSWORD %s",(passwords[role],),role="ci")
        q("GRANT USAGE ON SCHEMA wokker_work TO wokker_push_open_reader")
        q("GRANT EXECUTE ON FUNCTION "+", ".join(funcs[open_role])+" TO wokker_push_open_reader")
        all_funcs=tuple(f for lane in funcs.values() for f in lane)
        target_names=("wokker_work.targets","wokker_work.installation","wokker_work.schedule_subscriptions",
                      "public.wokker_native_push_devices","wokker_ios_news.subscriptions")
        with q.actor("ci") as c:
            c.execute("SELECT %s::regprocedure::oid",(funcs[NEWS][0],))
            assert c.fetchone()[0]
            c.execute("SELECT x::regclass::oid FROM unnest(%s::text[]) x",(list(target_names),))
            table_ids=tuple(row[0] for row in c.fetchall())
        for role,allowed in funcs.items():
            with closing(psycopg2.connect(restored,user=role,password=passwords[role])) as cn,cn.cursor() as c:
                c.execute("""SELECT current_user,session_user,current_database(),
                   rolcanlogin,NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication),
                   NOT has_database_privilege(current_database(),'CREATE'),
                   NOT has_schema_privilege('public','CREATE'),
                   NOT pg_has_role(%s,'MEMBER'), NOT pg_has_role(%s,'SET'),
                   NOT pg_has_role(%s,'MEMBER'), NOT pg_has_role(%s,'SET')
                   FROM pg_roles WHERE rolname=current_user""",(OWNER,OWNER,PORTAL,PORTAL))
                assert c.fetchone()==(role,role,restored.rsplit("/",1)[1],True,True,True,True,True,True,True,True)
                for f in all_funcs:
                    c.execute("SELECT has_function_privilege(%s,'EXECUTE')",(f,))
                    assert c.fetchone()==(f in allowed,)
                for oid in table_ids:
                    c.execute("""SELECT has_any_column_privilege(%s::oid,'SELECT,INSERT,UPDATE,REFERENCES'),
                                      has_table_privilege(%s::oid,'DELETE,TRUNCATE,TRIGGER')""",(oid,oid))
                    assert c.fetchone()==(False,False)
                cn.rollback()
                for sql in ("SELECT provider_token FROM public.wokker_native_push_devices",
                            "SELECT endpoint FROM wokker_ios_news.subscriptions",
                            "SELECT endpoint,p256dh,auth FROM wokker_work.schedule_subscriptions",
                            "SELECT * FROM wokker_work.targets",
                            "SELECT * FROM wokker_work.installation"):
                    with pytest.raises(InsufficientPrivilege):
                        c.execute(sql)
                    cn.rollback()
                if role==open_role:
                    c.execute("SELECT count(*) FROM wokker_work.windows()")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT wokker_work.android_open(-1,-1,'synthetic-missing')")
                    assert c.fetchone()==(False,)
                    c.execute("SELECT count(*) FROM wokker_work.ios_open('00000000-0000-4000-8000-000000000001','synthetic-missing',NULL)")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT count(*) FROM wokker_work.v7_android_open(-1,-1,'synthetic-missing')")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT count(*) FROM wokker_work.v7_ios_open('00000000-0000-4000-8000-000000000001','synthetic-missing')")
                    assert c.fetchone()==(0,)
                    cn.rollback()
        _exercise_open_only_runtime(q,restored,passwords[open_role])
    finally:
        q("DROP OWNED BY wokker_push_open_reader",role="ci")
        q("DROP ROLE wokker_push_open_reader",role="ci")
        for role in (NEWS,SCHEDULE,IOS):
            q(f"ALTER ROLE {role} PASSWORD NULL",role="ci")
    with q.actor("ci") as c:
        assert _snapshot_legacy(c)==before
    q(PAUSE)
    q(REMOVE,role="ci")
    assert q("SELECT to_regnamespace('wokker_work') IS NULL",role="ci")==[(True,)]
    with q.actor("ci") as c:
        assert _snapshot_legacy(c)==before


def _exercise_open_only_runtime(q,restored,password):
    """Same isolated restored fixture/role; no extra restore or real TLS/provider."""
    import asyncio
    import asyncpg
    import re
    import ssl
    from utils import wokker_notification_open_pool as adapter

    database=restored.rsplit("/",1)[1]
    fixture_env={
        adapter.DSN:f"postgresql://{adapter.ROLE}.abcdefghijklmnopqrst:unused@aws-0-eu-central-1.pooler.supabase.com:5432/{database}?sslmode=verify-full",
        adapter.DATABASE:database,
    }
    def check_params(params):
        assert params["user"]==adapter.ROLE+".abcdefghijklmnopqrst"
        assert params["database"]==database
        assert params["ssl"].check_hostname and params["ssl"].verify_mode==ssl.CERT_REQUIRED

    async def direct_connect(**params):
        check_params(params)
        return await asyncpg.connect(restored,user=adapter.ROLE,password=password,statement_cache_size=0)

    async def direct_pool(**params):
        check_params(params)
        assert params["min_size"]==params["max_size"]==1
        return await asyncpg.create_pool(restored,user=adapter.ROLE,password=password,
                                          min_size=1,max_size=1,statement_cache_size=0)

    async def preflight():
        return await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1"},connect=direct_connect)

    async def actual_runtime():
        async def forbidden(**_):
            raise AssertionError("OFF path opened a connection")
        assert await adapter.preflight(env={},connect=forbidden)=={"status":"off"}
        async with adapter.open_runtime(env={},create_pool=forbidden) as off:
            assert off is None
        assert (await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1",adapter.ENABLE:"1"},
                                          connect=forbidden))["status"]=="blocked_configuration"
        assert (await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1",
                                            "DATABASE_URL":fixture_env[adapter.DSN]},
                                          connect=forbidden))["status"]=="blocked_configuration"
        conn=await direct_connect(**{**adapter._config(fixture_env)[0],"ssl":adapter._config(fixture_env)[1]})
        try:
            assert (await adapter.inspect_catalogue(conn,database))["status"]=="blocked_transaction"
        finally:
            await conn.close()
        env={**fixture_env,adapter.ENABLE:"1"}
        async with adapter.open_runtime(env=env,create_pool=direct_pool) as runtime:
            assert await runtime.windows()==()
            assert await runtime.android_open(1,1,"synthetic-missing") is False
            ref="00000000-0000-4000-8000-000000000001"
            assert await runtime.ios_open(ref,"synthetic-missing") is None
            assert await runtime.v7_android_open(1,1,"synthetic-missing") is None
            assert await runtime.v7_ios_open(ref,"synthetic-missing") is None
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.android_open(0,1,"synthetic-missing")
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.v7_ios_open("not-a-uuid","synthetic-missing")
            env[adapter.ENABLE]="0"
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.windows()

    initial=asyncio.run(preflight())
    assert initial["status"]=="open_catalogue_verified",initial
    assert initial["functions_verified"]==5
    assert all(initial["role"].values())
    asyncio.run(actual_runtime())
    # Each privilege expansion must fail before OPEN functions become usable.
    tests=(
        ("GRANT SELECT ON public.wokker_native_push_devices TO wokker_push_open_reader",
         "REVOKE SELECT ON public.wokker_native_push_devices FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_direct_data"),
        ("GRANT EXECUTE ON FUNCTION wokker_work.android_news(bigint) TO wokker_push_open_reader",
         "REVOKE EXECUTE ON FUNCTION wokker_work.android_news(bigint) FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_extra_execute"),
        ("GRANT wokker_work_portal TO wokker_push_open_reader",
         "REVOKE wokker_work_portal FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_membership"),
        ("ALTER ROLE wokker_push_open_reader BYPASSRLS",
         "ALTER ROLE wokker_push_open_reader NOBYPASSRLS",
         "blocked_role_or_privileges","role_safe"),
        ("GRANT EXECUTE ON FUNCTION wokker_work.windows() TO PUBLIC",
         "REVOKE EXECUTE ON FUNCTION wokker_work.windows() FROM PUBLIC",
         "blocked_function_contract",None),
    )
    for grant,revoke,status,reason in tests:
        q(grant,role="ci")
        try:
            report=asyncio.run(preflight())
            assert report["status"]==status,report
            if reason:
                assert report["role"][reason] is False
        finally:
            q(revoke,role="ci")
        assert asyncio.run(preflight())["status"]=="open_catalogue_verified"

    # Same signature/owner/ACL but wrong implementation must not pass.
    original=re.search(r"^CREATE FUNCTION wokker_work\.windows\(\)[\s\S]*? AS \$\$[\s\S]*?\$\$;",INSTALL,re.MULTILINE)
    assert original is not None
    q("""CREATE OR REPLACE FUNCTION wokker_work.windows() RETURNS TABLE(kind text,channel text)
       LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
       SELECT NULL::text,NULL::text WHERE false
       $$;""")
    try:
        report=asyncio.run(preflight())
        assert report["status"]=="blocked_function_contract" and report["functions_verified"]==4
    finally:
        q(original.group(0).replace("CREATE FUNCTION","CREATE OR REPLACE FUNCTION",1))
    assert asyncio.run(preflight())["status"]=="open_catalogue_verified"

                    OR (shift->>'start')::integer >= (shift->>'end')::integer
                    OR (shift->>'end')::integer > 1440 THEN RETURN; END IF;
                valid_count := valid_count+1;
              END LOOP;
              IF valid_count=0 THEN RETURN; END IF;
              RETURN QUERY SELECT admitted.kind::text,admitted.work_date,admitted.login::text,admitted.position::text,admitted.is_fired;
            END $fn$;
            REVOKE ALL ON FUNCTION wokker_work.wk_test_ios_dual_tap(uuid,text) FROM PUBLIC;
            GRANT USAGE ON SCHEMA wokker_work TO wk_test_ios_dual_tap;
            GRANT EXECUTE ON FUNCTION wokker_work.wk_test_ios_dual_tap(uuid,text) TO wk_test_ios_dual_tap""")
        made = True
        q("ALTER ROLE wk_test_ios_dual_tap PASSWORD %s", (password,), role="ci")
        with closing(psycopg2.connect(restored,user=role,password=password)) as db,db.cursor() as c:
            for sql in ("SELECT * FROM public.users","SELECT * FROM public.web_sessions",
                        "SELECT * FROM public.schedule_day_publications","SELECT * FROM public.positions",
                        "SELECT * FROM wokker_work.targets","SELECT * FROM wokker_work.ios_open(NULL,NULL,NULL)",
                        "SELECT * FROM wokker_work.ios_take('news.published',NULL,NULL)",
                        "UPDATE public.users SET is_fired=true","SET ROLE wk_test_owner"):
                with pytest.raises(InsufficientPrivilege):
                    c.execute(sql)
                db.rollback()
        # The actual function acquires the same session locks before returning
        # either projection; another connection cannot revoke until tx ends.
        with closing(psycopg2.connect(restored,user=role,password=password)) as db,db,db.cursor() as c:
            c.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)",_POSITION_LOCK)
            c.execute(STAFF_TRANSACTION)
            for ref in (news_handle,schedule_handle):
                c.execute("SELECT kind,work_day FROM "+function+"(%s::uuid,%s)",(ref,"i1"))
                assert len(c.fetchall())==1
                with closing(psycopg2.connect(restored)) as other,other.cursor() as other_c:
                    with pytest.raises(LockNotAvailable):
                        other_c.execute("SELECT 1 FROM web_sessions WHERE token='i1' FOR UPDATE NOWAIT")
                    other.rollback()

        @contextmanager
        def existing_connection():
            with closing(psycopg2.connect(restored)) as db,db:
                yield db

        def candidate(key,ref,capability=None):
            def ordinary():
                return (staff_audience(os.environ) and not v7_point_enabled(os.environ)
                        and not cancellations_enabled(os.environ))
            if not ordinary():
                return None
            with closing(psycopg2.connect(restored,user=role,password=password)) as db,db,db.cursor(cursor_factory=RealDictCursor) as c:
                c.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)",_POSITION_LOCK)
                c.execute(STAFF_TRANSACTION)
                c.execute('SELECT kind,work_day,login,staff_position AS "position",is_fired FROM '+function+"(%s::uuid,%s)",(ref,key))
                rows=c.fetchall()
                if len(rows)!=1 or not ordinary():
                    return None
                row=rows[0]
                if not ios._matches_audience(row) or not ios._staff_account(row):
                    return None
                if row["kind"]==Kind.NEWS_PUBLISHED.value:
                    return {"target":"news"} if event_enabled(Kind.NEWS_PUBLISHED) else None
                start=publication_start()
                if (row["kind"]!=Kind.SCHEDULE_PUBLISHED.value or not ios.schedule_enrollment()
                        or not event_enabled(Kind.SCHEDULE_PUBLISHED) or not start):
                    return None
                work_day=row["work_day"]
                today=mobile_week._today()
                monday=today-timedelta(days=today.weekday())
                if not max(start,today)<=work_day<=monday+timedelta(days=13):
                    return None
                return {"target":"personal_schedule","week":"next" if (work_day-today).days+today.weekday()>=7 else "current"}

        original=ios._open_work
        with monkeypatch.context() as mp:
            for name in ("WOKKER_IOS_NEWS_PILOT_LOGIN","WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID",
                         "WOKKER_WORK_PUSH_LOGINS","WOKKER_WORK_PUSH_ENABLED","WOKKER_NOTIFICATION_V7_POINT_PROJECTION",
                         "WOKKER_NOTIFICATION_SCHEDULE_CANCELLATIONS","WOKKER_NOTIFICATION_OUTBOX_SCHEDULE"):
                mp.delenv(name,raising=False)
            for name in ("WOKKER_NOTIFICATION_UNIFIED","WOKKER_NOTIFICATION_OUTBOX_NEWS",
                         "WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE","WOKKER_IOS_SCHEDULE_ENROLLMENT"):
                mp.setenv(name,"1")
            mp.setenv("WOKKER_NOTIFICATION_AUDIENCE","staff")
            mp.setenv("WOKKER_SCHEDULE_PUBLICATION_START",str(day))
            mp.setattr(ios,"get_conn",existing_connection)
            async def through_http(fn):
                mp.setattr(ios,"_open_work",fn)
                mp.setattr(ios,"_request_db_key",lambda req:{"m."+"a"*43:"i1","m."+"b"*43:"a1"}.get(req.cookies.get(portal.PORTAL_COOKIE_NAME)))
                mp.setattr(ios,"public_key",lambda:"synthetic-availability")
                mp.setitem(sys.modules,"routes.portal_pilot",types.SimpleNamespace(primary_enabled=lambda r:True))
                app=web.Application()
                ios.register(app)
                async with TestClient(TestServer(app)) as client:
                    async def post(ref,cookie="m."+"a"*43):
                        response=await client.post("/api/portal/mobile/ios-work/open",json={"handle":str(ref)},
                            headers={"Host":portal.PORTAL_HOST,"Origin":portal.PORTAL_ORIGIN,"Cookie":f"{portal.PORTAL_COOKIE_NAME}={cookie}"})
                        assert response.headers["Cache-Control"]=="no-store"
                        return response.status,await response.json()
                    return [await post(news_handle),await post(schedule_handle),
                            await post(news_handle,"m."+"b"*43),await post(schedule_handle,"m."+"b"*43)]
            expected=[(200,{"target":"news"}),(200,{"target":"personal_schedule","week":"current"}),
                      (403,{"error":"forbidden"}),(403,{"error":"forbidden"})]
            assert asyncio.run(through_http(original))==expected
            assert asyncio.run(through_http(candidate))==expected
            mp.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS","0")
            assert asyncio.run(through_http(original))==asyncio.run(through_http(candidate))==[
                (403,{"error":"forbidden"}),expected[1],expected[2],expected[3]]
            mp.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS","1")
            mp.setenv("WOKKER_IOS_SCHEDULE_ENROLLMENT","0")
            assert asyncio.run(through_http(original))==asyncio.run(through_http(candidate))==[
                expected[0],(403,{"error":"forbidden"}),expected[2],expected[3]]
    finally:
        if made:
            q("DROP FUNCTION "+signature)
        q("DROP OWNED BY wk_test_ios_dual_tap",role="ci")
        q("DROP ROLE wk_test_ios_dual_tap",role="ci")
    assert [q(sql) for sql in snapshot_sql]==before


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


@pytest.mark.parametrize("restored", ["dedicated-login"], indirect=True, ids=["dedicated-login-paused"])
def test_direct_logins_keep_sender_lanes_and_open_capability_separate(query, restored):
    """Existing exact installer on synthetic restored DB; no provider/network.

    Unlike SET ROLE tests, these are direct authenticated loopback logins.
    Passwords below are disposable fixture values only, never deployment
    credentials. The normal application/legacy role and DSN are not changed.
    """
    assert os.getenv("WOKKER_WORK_CI_DSN")==DSN
    assert restored.startswith(DSN.rsplit("/",1)[0]+"/wk_after_")
    q=query
    with q.actor("ci") as c:
        before=_snapshot_legacy(c)
    install_paused="BEGIN;\n"+_transaction_body(INSTALL)+_transaction_body(WEB)+_transaction_body(PAUSE)+"\nCOMMIT;"
    q(install_paused)
    q((SQL/"wokker-notification-staff-prepare-ios.sql").read_text(),role="ci")
    inventory=_preflight(q,"inventory")[0][0]
    assert all(v["present"] for v in inventory["relations"].values())
    assert all(v["present"] for v in inventory["roles"].values())
    assert all(inventory["columns"].values())
    assert q("SELECT paused,cardinality(reserved),android_uid IS NULL FROM wokker_work.installation")==[(True,0,True)]
    # Only the existing trusted backend group receives the current portal SQL.
    # An additional standalone login must not inherit its raw key columns.
    assert q("""SELECT NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls FROM pg_roles
                WHERE rolname='wokker_work_portal'""",role="ci")==[(True,)]
    assert q("""SELECT has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','endpoint','SELECT'),
                has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','p256dh','SELECT'),
                has_column_privilege('wokker_work_portal','wokker_work.schedule_subscriptions','auth','SELECT')""",
             role="ci")==[(True,True,True)]

    open_role="wokker_push_open_reader"
    passwords={NEWS:"news-throwaway-only",SCHEDULE:"schedule-throwaway-only",
               IOS:"ios-throwaway-only",open_role:"open-throwaway-only"}
    funcs={
        NEWS:("wokker_work.android_news(bigint)",),
        SCHEDULE:("wokker_work.android_schedule(date,bigint)",),
        IOS:("wokker_work.ios_take(text,text,date)","wokker_work.ios_finish(uuid,text)"),
        open_role:("wokker_work.windows()","wokker_work.android_open(bigint,bigint,text)",
                  "wokker_work.ios_open(uuid,text,text)","wokker_work.v7_android_open(bigint,bigint,text)",
                  "wokker_work.v7_ios_open(uuid,text)"),
    }
    # This OPEN-only role is deliberately not the existing portal role. Its
    # claims are narrower than the current mixed account/enrollment HTTP route;
    # the fixture does not wire that route or imply a production login is ready.
    q("CREATE ROLE wokker_push_open_reader LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION",
      role="ci")
    try:
        for role in (*funcs,):
            assert role in (NEWS,SCHEDULE,IOS,open_role)
            q(f"ALTER ROLE {role} PASSWORD %s",(passwords[role],),role="ci")
        q("GRANT USAGE ON SCHEMA wokker_work TO wokker_push_open_reader")
        q("GRANT EXECUTE ON FUNCTION "+", ".join(funcs[open_role])+" TO wokker_push_open_reader")
        all_funcs=tuple(f for lane in funcs.values() for f in lane)
        target_names=("wokker_work.targets","wokker_work.installation","wokker_work.schedule_subscriptions",
                      "public.wokker_native_push_devices","wokker_ios_news.subscriptions")
        with q.actor("ci") as c:
            c.execute("SELECT %s::regprocedure::oid",(funcs[NEWS][0],))
            assert c.fetchone()[0]
            c.execute("SELECT x::regclass::oid FROM unnest(%s::text[]) x",(list(target_names),))
            table_ids=tuple(row[0] for row in c.fetchall())
        for role,allowed in funcs.items():
            with closing(psycopg2.connect(restored,user=role,password=passwords[role])) as cn,cn.cursor() as c:
                c.execute("""SELECT current_user,session_user,current_database(),
                   rolcanlogin,NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication),
                   NOT has_database_privilege(current_database(),'CREATE'),
                   NOT has_schema_privilege('public','CREATE'),
                   NOT pg_has_role(%s,'MEMBER'), NOT pg_has_role(%s,'SET'),
                   NOT pg_has_role(%s,'MEMBER'), NOT pg_has_role(%s,'SET')
                   FROM pg_roles WHERE rolname=current_user""",(OWNER,OWNER,PORTAL,PORTAL))
                assert c.fetchone()==(role,role,restored.rsplit("/",1)[1],True,True,True,True,True,True,True,True)
                for f in all_funcs:
                    c.execute("SELECT has_function_privilege(%s,'EXECUTE')",(f,))
                    assert c.fetchone()==(f in allowed,)
                for oid in table_ids:
                    c.execute("""SELECT has_any_column_privilege(%s::oid,'SELECT,INSERT,UPDATE,REFERENCES'),
                                      has_table_privilege(%s::oid,'DELETE,TRUNCATE,TRIGGER')""",(oid,oid))
                    assert c.fetchone()==(False,False)
                cn.rollback()
                for sql in ("SELECT provider_token FROM public.wokker_native_push_devices",
                            "SELECT endpoint FROM wokker_ios_news.subscriptions",
                            "SELECT endpoint,p256dh,auth FROM wokker_work.schedule_subscriptions",
                            "SELECT * FROM wokker_work.targets",
                            "SELECT * FROM wokker_work.installation"):
                    with pytest.raises(InsufficientPrivilege):
                        c.execute(sql)
                    cn.rollback()
                if role==open_role:
                    c.execute("SELECT count(*) FROM wokker_work.windows()")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT wokker_work.android_open(-1,-1,'synthetic-missing')")
                    assert c.fetchone()==(False,)
                    c.execute("SELECT count(*) FROM wokker_work.ios_open('00000000-0000-4000-8000-000000000001','synthetic-missing',NULL)")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT count(*) FROM wokker_work.v7_android_open(-1,-1,'synthetic-missing')")
                    assert c.fetchone()==(0,)
                    c.execute("SELECT count(*) FROM wokker_work.v7_ios_open('00000000-0000-4000-8000-000000000001','synthetic-missing')")
                    assert c.fetchone()==(0,)
                    cn.rollback()
        _exercise_open_only_runtime(q,restored,passwords[open_role])
    finally:
        q("DROP OWNED BY wokker_push_open_reader",role="ci")
        q("DROP ROLE wokker_push_open_reader",role="ci")
        for role in (NEWS,SCHEDULE,IOS):
            q(f"ALTER ROLE {role} PASSWORD NULL",role="ci")
    with q.actor("ci") as c:
        assert _snapshot_legacy(c)==before
    q(PAUSE)
    q(REMOVE,role="ci")
    assert q("SELECT to_regnamespace('wokker_work') IS NULL",role="ci")==[(True,)]
    with q.actor("ci") as c:
        assert _snapshot_legacy(c)==before


def _exercise_open_only_runtime(q,restored,password):
    """Same isolated restored fixture/role; no extra restore or real TLS/provider."""
    import asyncio
    import asyncpg
    import re
    import ssl
    from utils import wokker_notification_open_pool as adapter

    database=restored.rsplit("/",1)[1]
    fixture_env={
        adapter.DSN:f"postgresql://{adapter.ROLE}.abcdefghijklmnopqrst:unused@aws-0-eu-central-1.pooler.supabase.com:5432/{database}?sslmode=verify-full",
        adapter.DATABASE:database,
    }
    def check_params(params):
        assert params["user"]==adapter.ROLE+".abcdefghijklmnopqrst"
        assert params["database"]==database
        assert params["ssl"].check_hostname and params["ssl"].verify_mode==ssl.CERT_REQUIRED

    async def direct_connect(**params):
        check_params(params)
        return await asyncpg.connect(restored,user=adapter.ROLE,password=password,statement_cache_size=0)

    async def direct_pool(**params):
        check_params(params)
        assert params["min_size"]==params["max_size"]==1
        return await asyncpg.create_pool(restored,user=adapter.ROLE,password=password,
                                          min_size=1,max_size=1,statement_cache_size=0)

    async def preflight():
        return await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1"},connect=direct_connect)

    async def actual_runtime():
        async def forbidden(**_):
            raise AssertionError("OFF path opened a connection")
        assert await adapter.preflight(env={},connect=forbidden)=={"status":"off"}
        async with adapter.open_runtime(env={},create_pool=forbidden) as off:
            assert off is None
        assert (await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1",adapter.ENABLE:"1"},
                                          connect=forbidden))["status"]=="blocked_configuration"
        assert (await adapter.preflight(env={**fixture_env,adapter.VALIDATE:"1",
                                            "DATABASE_URL":fixture_env[adapter.DSN]},
                                          connect=forbidden))["status"]=="blocked_configuration"
        conn=await direct_connect(**{**adapter._config(fixture_env)[0],"ssl":adapter._config(fixture_env)[1]})
        try:
            assert (await adapter.inspect_catalogue(conn,database))["status"]=="blocked_transaction"
        finally:
            await conn.close()
        env={**fixture_env,adapter.ENABLE:"1"}
        async with adapter.open_runtime(env=env,create_pool=direct_pool) as runtime:
            assert await runtime.windows()==()
            assert await runtime.android_open(1,1,"synthetic-missing") is False
            ref="00000000-0000-4000-8000-000000000001"
            assert await runtime.ios_open(ref,"synthetic-missing") is None
            assert await runtime.v7_android_open(1,1,"synthetic-missing") is None
            assert await runtime.v7_ios_open(ref,"synthetic-missing") is None
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.android_open(0,1,"synthetic-missing")
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.v7_ios_open("not-a-uuid","synthetic-missing")
            env[adapter.ENABLE]="0"
            with pytest.raises(adapter.OpenUnavailable):
                await runtime.windows()

    initial=asyncio.run(preflight())
    assert initial["status"]=="open_catalogue_verified",initial
    assert initial["functions_verified"]==5
    assert all(initial["role"].values())
    asyncio.run(actual_runtime())
    # Each privilege expansion must fail before OPEN functions become usable.
    tests=(
        ("GRANT SELECT ON public.wokker_native_push_devices TO wokker_push_open_reader",
         "REVOKE SELECT ON public.wokker_native_push_devices FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_direct_data"),
        ("GRANT EXECUTE ON FUNCTION wokker_work.android_news(bigint) TO wokker_push_open_reader",
         "REVOKE EXECUTE ON FUNCTION wokker_work.android_news(bigint) FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_extra_execute"),
        ("GRANT wokker_work_portal TO wokker_push_open_reader",
         "REVOKE wokker_work_portal FROM wokker_push_open_reader",
         "blocked_role_or_privileges","no_membership"),
        ("ALTER ROLE wokker_push_open_reader BYPASSRLS",
         "ALTER ROLE wokker_push_open_reader NOBYPASSRLS",
         "blocked_role_or_privileges","role_safe"),
        ("GRANT EXECUTE ON FUNCTION wokker_work.windows() TO PUBLIC",
         "REVOKE EXECUTE ON FUNCTION wokker_work.windows() FROM PUBLIC",
         "blocked_function_contract",None),
    )
    for grant,revoke,status,reason in tests:
        q(grant,role="ci")
        try:
            report=asyncio.run(preflight())
            assert report["status"]==status,report
            if reason:
                assert report["role"][reason] is False
        finally:
            q(revoke,role="ci")
        assert asyncio.run(preflight())["status"]=="open_catalogue_verified"

    # Same signature/owner/ACL but wrong implementation must not pass.
    original=re.search(r"^CREATE FUNCTION wokker_work\.windows\(\)[\s\S]*? AS \$\$[\s\S]*?\$\$;",INSTALL,re.MULTILINE)
    assert original is not None
    q("""CREATE OR REPLACE FUNCTION wokker_work.windows() RETURNS TABLE(kind text,channel text)
       LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
       SELECT NULL::text,NULL::text WHERE false
       $$;""")
    try:
        report=asyncio.run(preflight())
        assert report["status"]=="blocked_function_contract" and report["functions_verified"]==4
    finally:
        q(original.group(0).replace("CREATE FUNCTION","CREATE OR REPLACE FUNCTION",1))
    assert asyncio.run(preflight())["status"]=="open_catalogue_verified"
