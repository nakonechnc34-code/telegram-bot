"""Synthetic only: PostgreSQL row-lock privilege proof, not installable production DDL."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import pytest


def test_restricted_lock_facade_fences_attempt_and_cannot_modify_personnel_or_sessions():
    dsn=os.getenv("WOKKER_WORK_CI_DSN")
    if dsn!="postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci":
        pytest.skip("requires dedicated disposable PostgreSQL")
    import psycopg2
    from psycopg2 import sql
    from psycopg2.errors import InsufficientPrivilege, LockNotAvailable
    ident=uuid4().hex
    schema=sql.Identifier("lock_probe_"+ident)
    actor=sql.Identifier("notify_probe_"+ident)
    outsider=sql.Identifier("notify_other_"+ident)

    @contextmanager
    def tx():
        db=psycopg2.connect(dsn)
        try:
            with db,db.cursor() as c:
                yield c
        finally:
            db.close()

    def assume(c,role):
        c.execute(sql.SQL("SET LOCAL ROLE {}").format(role))

    def call(c,event=11,user=7,session="synthetic",generation=2):
        c.execute(sql.SQL("SELECT {}.admission_lock(%s,%s,%s,%s)").format(schema),
                  (event,user,session,generation))
        return c.fetchone()[0]

    try:
        with tx() as c:
            c.execute(sql.SQL("CREATE ROLE {} NOLOGIN; CREATE ROLE {} NOLOGIN; CREATE SCHEMA {}").format(actor,outsider,schema))
            c.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(schema))
            c.execute(Path("docs/sql/wokker-notification-outbox-draft.sql").read_text())
            c.execute(Path("docs/sql/wokker-notification-delivery-draft.sql").read_text())
            c.execute(sql.SQL("""
                CREATE TABLE {s}.people(id bigint PRIMARY KEY,active boolean NOT NULL);
                CREATE TABLE {s}.sessions(session_key text PRIMARY KEY,account bigint NOT NULL);
                CREATE TABLE {s}.devices(session_key text PRIMARY KEY,consent boolean NOT NULL,ends timestamptz NOT NULL);
                CREATE TABLE {s}.news(id bigint PRIMARY KEY,status text,restaurant_key text);
                CREATE TABLE {s}.restaurants(key text PRIMARY KEY,name text,force_status text);
                CREATE VIEW {s}.staff_projection AS
                    SELECT id AS user_id,'Сотрудник'::text AS position,NULL::text AS restaurant_key,
                      false AS is_super_admin FROM {s}.people WHERE active;
                INSERT INTO {s}.people VALUES (7,true),(8,true);
                INSERT INTO {s}.sessions VALUES ('synthetic',7),('other',8);
                INSERT INTO {s}.devices VALUES ('synthetic',true,now()+interval '1 hour'),
                    ('other',true,now()+interval '1 hour');
                INSERT INTO {s}.news VALUES (13,'published',NULL);
                INSERT INTO {s}.wokker_notification_outbox(id,kind,occurrence) VALUES
                    (11,'news.published','news:11'),(12,'medbook.expired','episode:synthetic:1'),
                    (13,'news.published','news:13');
                INSERT INTO {s}.wokker_notification_recipient_claims(outbox_id,user_id) VALUES (11,7),(12,7),(13,7);
                INSERT INTO {s}.wokker_notification_deliveries
                  (outbox_id,user_id,generation,state,expires_at,lease_until)
                  VALUES (11,7,2,'leased',now()+interval '1 hour',now()+interval '5 minutes'),
                    (12,7,2,'leased',now()+interval '1 hour',now()+interval '5 minutes'),
                    (13,7,0,'ready',now()+interval '1 hour',NULL);
                CREATE FUNCTION {s}.admission_lock(ev bigint,who bigint,session_value text,fence bigint)
                RETURNS boolean LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $fn$
                SELECT EXISTS(SELECT 1 FROM {s}.wokker_notification_deliveries q
                  JOIN {s}.wokker_notification_outbox o ON o.id=q.outbox_id
                  JOIN {s}.people u ON u.id=q.user_id
                  JOIN {s}.sessions s ON s.account=u.id
                  JOIN {s}.devices d ON d.session_key=s.session_key
                  WHERE q.outbox_id=ev AND q.user_id=who AND q.generation=fence
                    AND q.state='leased' AND q.lease_until>pg_catalog.clock_timestamp()
                    AND o.kind IN ('schedule.published','order.submitted','news.published')
                    AND u.active AND s.session_key=session_value AND d.consent
                    AND d.ends>pg_catalog.clock_timestamp()
                  FOR SHARE OF q,o,u,s,d)
                $fn$;
                REVOKE ALL ON FUNCTION {s}.admission_lock(bigint,bigint,text,bigint) FROM PUBLIC;
                GRANT USAGE ON SCHEMA {s} TO {worker},{other};
                GRANT EXECUTE ON FUNCTION {s}.admission_lock(bigint,bigint,text,bigint) TO {worker};
                GRANT SELECT ON {s}.staff_projection,{s}.news,{s}.restaurants,{s}.wokker_notification_deliveries TO {worker};
                GRANT UPDATE(state,generation,lease_until,attempts,eligible_at) ON {s}.wokker_notification_deliveries TO {worker};
            """).format(s=schema,worker=actor,other=outsider))
        with pytest.raises(InsufficientPrivilege),tx() as c:
            assume(c,outsider)
            call(c)
        with pytest.raises(InsufficientPrivilege),tx() as c:
            assume(c,actor)
            c.execute(sql.SQL("UPDATE {}.people SET active=false WHERE id=7").format(schema))
        with pytest.raises(InsufficientPrivilege),tx() as c:
            assume(c,actor)
            c.execute(sql.SQL("DELETE FROM {}.sessions WHERE session_key='synthetic'").format(schema))
        with tx() as c:
            assume(c,actor)
            c.execute("SET LOCAL search_path=pg_temp,public")
            assert not call(c,generation=1)
            assert not call(c,session="other")
            assert not call(c,event=12)
            assert call(c) is True
            with pytest.raises(LockNotAvailable),tx() as changed:
                changed.execute("SET LOCAL lock_timeout='100ms'")
                changed.execute(sql.SQL("UPDATE {}.devices SET consent=false WHERE session_key='synthetic'").format(schema))
        worker_env={"WOKKER_WORK_CI_DSN":dsn,"WOKKER_FIXTURE_SCHEMA":"lock_probe_"+ident,
                    "WOKKER_FIXTURE_ROLE":"notify_probe_"+ident,"WOKKER_NOTIFICATION_OUTBOX_NEWS":"1",
                    "LC_ALL":"C.UTF-8"}
        argv=[sys.executable,"-I",str(Path(__file__).with_name("wokker_notification_staging_executable.py").resolve())]
        for message in ("fixture_accepted","fixture_idle"):
            result=subprocess.run(argv,env=worker_env,cwd="/",capture_output=True,timeout=10)
            assert result.returncode==0,result.stderr.decode()
            assert result.stdout.decode().split()==[message] and result.stderr==b""
        with tx() as c:
            c.execute(sql.SQL("SELECT state,attempts FROM {}.wokker_notification_deliveries WHERE outbox_id=13").format(schema))
            assert c.fetchone()==("accepted",1)
        with tx() as c:
            c.execute(sql.SQL("UPDATE {}.devices SET consent=false WHERE session_key='synthetic'").format(schema))
        with tx() as c:
            assume(c,actor)
            assert call(c) is False
    finally:
        with tx() as c:
            c.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE; DROP ROLE IF EXISTS {}; DROP ROLE IF EXISTS {}").format(
                schema,actor,outsider))
