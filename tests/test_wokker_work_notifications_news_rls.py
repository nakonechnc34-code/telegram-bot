"""Only synthetic SQL in a disposable, empty CI database. No transport."""
from contextlib import closing
import os
from pathlib import Path
from uuid import uuid4

import psycopg2
import pytest

DSN = "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci"
SQL = Path("docs/sql")
OWNER = "wokker_push_news_definer"
WORKER = "wokker_push_news_sender"
SETTINGS = "wokker_push_runtime.news_settings"
LOOKUP = f"SELECT activated_at IS NOT NULL FROM {SETTINGS} WHERE singleton"
TAKE = "SELECT outbox_id,user_id,generation FROM wokker_push_runtime.take_news()"


@pytest.fixture
def legacy():
    if os.getenv("WOKKER_WORK_CI_DSN") != DSN:
        pytest.skip("dedicated disposable PostgreSQL only")
    name = "wk_rls_" + uuid4().hex
    with closing(psycopg2.connect(DSN)) as admin, admin.cursor() as db:
        admin.autocommit = True
        db.execute(f"CREATE DATABASE {name}")
        try:
            with closing(psycopg2.connect(DSN.rsplit('/', 1)[0] + '/' + name)) as conn, conn.cursor() as c:
                # All roles and objects disappear on disconnect, even after a failed assertion.
                c.execute(f"""CREATE ROLE {OWNER} NOLOGIN NOSUPERUSER NOBYPASSRLS;
                    CREATE ROLE {WORKER} LOGIN NOSUPERUSER NOBYPASSRLS;
                    CREATE TABLE users(user_id bigint PRIMARY KEY, login text, position text, is_fired bool);
                    CREATE TABLE news(id bigint PRIMARY KEY, status text, restaurant_key text);
                    CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint, last_used_at timestamptz)""")
                for stage in ("notification-outbox-draft", "notification-delivery-draft", "native-push-pilot",
                              "notification-position-policy-draft", "push-news-runtime"):
                    script = (SQL / f"wokker-{stage}.sql").read_text()
                    c.execute(script.replace("BEGIN;", "").replace("COMMIT;", ""))
                c.execute("""
                    DROP TABLE wokker_native_push_receipts, wokker_notification_medbook_state;
                    INSERT INTO wokker_push_runtime.news_settings VALUES(true,now()-interval '1 hour');
                    INSERT INTO users VALUES (1,'a','Повар',true),(2,'b','Повар',false),(3,'c','Повар',false);
                    INSERT INTO web_sessions SELECT user_id::text,user_id,now() FROM users;
                    INSERT INTO wokker_native_push_devices
                        (session_key,token_digest,provider_token,work_consent,installed,expires_at)
                        SELECT token,lpad(token,64,'0'),repeat('x',24)||token,user_id<>2,19,now()+interval '1 hour'
                        FROM web_sessions;
                    INSERT INTO news VALUES (1,'published',NULL),(2,'published','local'),(3,'published',NULL);
                    INSERT INTO wokker_notification_outbox(id,kind,occurrence,created_at) VALUES
                        (1,'news.published','news:1',now()-interval '2 hours'),
                        (2,'news.published','news:2',now()),(3,'news.published','news:3',now());
                """)
                yield c
        finally:
            db.execute(f"DROP DATABASE {name}")


def test_legacy_settings_lock_is_not_delivery_readiness(legacy):
    c = legacy

    def rows(role, query):
        c.execute(f"SET LOCAL ROLE {role}")
        c.execute(query)
        result = c.fetchall()
        c.execute("RESET ROLE")
        return result

    def denied(role, query):
        c.execute("SAVEPOINT forbidden")
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            rows(role, query)
        c.execute("ROLLBACK TO forbidden")

    # Positive control on reference DDL before modelling the observed RLS state.
    c.execute("SAVEPOINT reference")
    assert rows(WORKER, TAKE) == [(3, 3, 1)]
    assert rows(WORKER, "SELECT wokker_push_runtime.finish_news(3,3,1,'accepted')") == [('accepted',)]
    assert rows(WORKER, TAKE) == []
    c.execute("ROLLBACK TO reference")
    for table in (SETTINGS, "public.wokker_notification_outbox", "public.wokker_notification_recipient_claims",
                  "public.wokker_notification_deliveries", "public.wokker_native_push_devices",
                  "wokker_push_policy.position_matrix", "wokker_push_policy.position_denials"):
        c.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    report = (SQL / "wokker-notification-staff-news-acl.sql").read_text()
    c.execute(report[report.index("WITH actors"):report.rindex("ROLLBACK;")])
    acl = c.fetchone()[0]
    assert acl[OWNER]["functions"]["wokker_push_runtime.take_news()"]["owned"]
    assert not acl[WORKER]["functions"]["wokker_push_runtime.take_news_with_position_policy()"]["present"]
    assert acl[OWNER]["tables"][SETTINGS]["columns"]["singleton"]["update"]
    assert not acl[WORKER]["tables"][SETTINGS]["columns"]["activated_at"]["read"]
    assert acl[OWNER]["tables"][SETTINGS]["policies"] == 0
    c.execute(LOOKUP)
    assert c.fetchall() == [(True,)]
    locked = LOOKUP + " FOR SHARE"
    assert rows(OWNER, LOOKUP) == []
    assert rows(OWNER, locked) == []
    assert rows(WORKER, TAKE) == []
    c.execute("SAVEPOINT policy_trial")
    c.execute(f"CREATE POLICY news_read ON {SETTINGS} FOR SELECT TO {OWNER} USING (singleton)")
    assert rows(OWNER, LOOKUP) == [(True,)]
    assert rows(OWNER, locked) == []
    c.execute(f"""CREATE POLICY news_lock ON {SETTINGS} FOR UPDATE TO {OWNER}
                  USING (singleton) WITH CHECK (false)""")
    assert rows(OWNER, locked) == [(True,)]
    denied(OWNER, f"UPDATE {SETTINGS} SET singleton=true")
    denied(OWNER, f"UPDATE {SETTINGS} SET activated_at=now()")
    denied(WORKER, LOOKUP)
    denied(WORKER, "SELECT user_id FROM users")
    denied(WORKER, "SELECT provider_token FROM wokker_native_push_devices")
    assert rows(OWNER, "SELECT provider_token FROM wokker_native_push_devices") == []
    assert rows(OWNER, "SELECT id FROM wokker_notification_outbox") == []
    assert rows(WORKER, TAKE) == []
    c.execute("ROLLBACK TO policy_trial")
    assert rows(OWNER, LOOKUP) == []
    assert rows(OWNER, locked) == []
    assert rows(WORKER, TAKE) == []
    c.execute("SELECT count(*) FROM wokker_notification_recipient_claims")
    assert c.fetchone() == (0,)
