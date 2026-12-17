"""Synthetic only: PostgreSQL row-lock privilege proof, not installable production DDL."""
from contextlib import contextmanager
import os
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
            c.execute(sql.SQL("""
                CREATE TABLE {s}.people(id bigint PRIMARY KEY,active boolean NOT NULL);
                CREATE TABLE {s}.sessions(session_key text PRIMARY KEY,account bigint NOT NULL);
                CREATE TABLE {s}.devices(session_key text PRIMARY KEY,consent boolean NOT NULL,ends timestamptz NOT NULL);
                CREATE TABLE {s}.outbox(id bigint PRIMARY KEY,kind text NOT NULL);
                CREATE TABLE {s}.delivery(event_id bigint,account bigint,generation bigint, state text,deadline timestamptz,
                    PRIMARY KEY(event_id,account));
                INSERT INTO {s}.people VALUES (7,true),(8,true);
                INSERT INTO {s}.sessions VALUES ('synthetic',7),('other',8);
                INSERT INTO {s}.devices VALUES ('synthetic',true,now()+interval '1 hour'),
                    ('other',true,now()+interval '1 hour');
                INSERT INTO {s}.outbox VALUES (11,'news.published'),(12,'medbook.expired');
                INSERT INTO {s}.delivery VALUES (11,7,2,'leased',now()+interval '5 minutes'),
                    (12,7,2,'leased',now()+interval '5 minutes');
                CREATE FUNCTION {s}.admission_lock(ev bigint,who bigint,session_value text,fence bigint)
                RETURNS boolean LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $fn$
                SELECT EXISTS(SELECT 1 FROM {s}.delivery q
                  JOIN {s}.outbox o ON o.id=q.event_id
                  JOIN {s}.people u ON u.id=q.account
                  JOIN {s}.sessions s ON s.account=u.id
                  JOIN {s}.devices d ON d.session_key=s.session_key
                  WHERE q.event_id=ev AND q.account=who AND q.generation=fence
                    AND q.state='leased' AND q.deadline>pg_catalog.clock_timestamp()
                    AND o.kind IN ('schedule.published','order.submitted','news.published')
                    AND u.active AND s.session_key=session_value AND d.consent
                    AND d.ends>pg_catalog.clock_timestamp()
                  FOR SHARE OF q,o,u,s,d)
                $fn$;
                REVOKE ALL ON FUNCTION {s}.admission_lock(bigint,bigint,text,bigint) FROM PUBLIC;
                GRANT USAGE ON SCHEMA {s} TO {worker},{other};
                GRANT EXECUTE ON FUNCTION {s}.admission_lock(bigint,bigint,text,bigint) TO {worker};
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
        with tx() as c:
            c.execute(sql.SQL("UPDATE {}.devices SET consent=false WHERE session_key='synthetic'").format(schema))
        with tx() as c:
            assume(c,actor)
            assert call(c) is False
    finally:
        with tx() as c:
            c.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE; DROP ROLE IF EXISTS {}; DROP ROLE IF EXISTS {}").format(
                schema,actor,outsider))
