"""Synthetic only: PostgreSQL row-lock privilege proof, not installable production DDL."""
import asyncio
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
    trusted=sql.Identifier("notify_trusted_"+ident)
    fixture_token=uuid4().hex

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
            c.execute(sql.SQL("CREATE ROLE {} NOLOGIN; CREATE ROLE {} NOLOGIN; CREATE ROLE {} NOLOGIN; CREATE SCHEMA {}").format(actor,outsider,trusted,schema))
            c.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(schema))
            c.execute(Path("docs/sql/wokker-notification-outbox-draft.sql").read_text())
            c.execute(Path("docs/sql/wokker-notification-delivery-draft.sql").read_text())
            c.execute(sql.SQL("""
                CREATE TABLE {s}.people(id bigint PRIMARY KEY,active boolean NOT NULL);
                CREATE TABLE {s}.sessions(session_key text PRIMARY KEY,account bigint NOT NULL);
                CREATE TABLE {s}.devices(session_key text PRIMARY KEY,consent boolean NOT NULL,ends timestamptz NOT NULL,provider_token text);
                CREATE TABLE {s}.news(id bigint PRIMARY KEY,status text,restaurant_key text);
                CREATE TABLE {s}.restaurants(key text PRIMARY KEY,name text,force_status text);
                CREATE VIEW {s}.staff_projection AS
                    SELECT id AS user_id,'Сотрудник'::text AS position,NULL::text AS restaurant_key,
                      false AS is_super_admin FROM {s}.people WHERE active;
                INSERT INTO {s}.people VALUES (7,true),(8,true);
                INSERT INTO {s}.sessions VALUES ('synthetic',7),('other',8);
                INSERT INTO {s}.devices VALUES ('synthetic',true,now()+interval '1 hour',NULL),
                    ('other',true,now()+interval '1 hour',NULL);
                INSERT INTO {s}.news VALUES (11,'published',NULL),(13,'published',NULL);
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
                CREATE FUNCTION {s}.selected_token(ev bigint,who bigint,session_value text,fence bigint)
                RETURNS text LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $fn$
                WITH bounded AS MATERIALIZED (
                  SELECT d.provider_token,d.session_key FROM {s}.wokker_notification_deliveries q
                  JOIN {s}.wokker_notification_outbox o ON o.id=q.outbox_id
                  JOIN {s}.people u ON u.id=q.user_id
                  JOIN {s}.sessions s ON s.account=u.id
                  JOIN {s}.devices d ON d.session_key=s.session_key
                  WHERE q.outbox_id=ev AND q.user_id=who AND q.generation=fence
                    AND q.state='sending' AND q.lease_until>pg_catalog.clock_timestamp()
                    AND o.kind IN ('schedule.published','order.submitted','news.published')
                    AND u.active AND d.consent AND d.ends>pg_catalog.clock_timestamp()
                  ORDER BY d.session_key LIMIT 2 FOR SHARE OF q,o,u,s,d)
                SELECT CASE WHEN count(*)=1 AND min(session_key)=session_value THEN min(provider_token) END FROM bounded
                $fn$;
                REVOKE ALL ON FUNCTION {s}.selected_token(bigint,bigint,text,bigint) FROM PUBLIC;
                GRANT USAGE ON SCHEMA {s} TO {trusted};
                GRANT EXECUTE ON FUNCTION {s}.admission_lock(bigint,bigint,text,bigint),
                    {s}.selected_token(bigint,bigint,text,bigint) TO {trusted};
                GRANT SELECT ON {s}.staff_projection,{s}.news,{s}.restaurants,{s}.wokker_notification_deliveries TO {trusted};
                GRANT UPDATE(state,generation,lease_until,attempts,eligible_at) ON {s}.wokker_notification_deliveries TO {trusted};
            """).format(s=schema,worker=actor,other=outsider,trusted=trusted))
            c.execute(sql.SQL("UPDATE {}.devices SET provider_token=%s WHERE session_key='synthetic'").format(schema),(fixture_token,))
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

        from psycopg2.extras import RealDictCursor
        from utils import wokker_notification_authorization as canonical,wokker_notification_delivery as durable
        from utils.wokker_notification_contract import Event,Kind,eligible

        def token_for(c,ev=11,uid=7,session="synthetic",generation=2):
            c.execute(sql.SQL("SELECT {}.selected_token(%s,%s,%s,%s)").format(schema),(ev,uid,session,generation))
            return c.fetchone()[0]

        with pytest.raises(InsufficientPrivilege),tx() as c:
            assume(c,actor)
            token_for(c)
        with pytest.raises(InsufficientPrivilege),tx() as c:
            assume(c,trusted)
            c.execute(sql.SQL("SELECT provider_token FROM {}.devices").format(schema))
        with tx() as c:
            c.execute(sql.SQL("INSERT INTO {}.sessions VALUES ('second',7)").format(schema))
            c.execute(sql.SQL("INSERT INTO {}.devices VALUES ('second',true,now()+interval '1 hour',NULL)").format(schema))
        lease=durable.Lease(11,7,2)

        def admit(c):
            c.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(schema))
            assert call(c)
            with c.connection.cursor(cursor_factory=RealDictCursor) as policy:
                policy.execute("SELECT user_id,position,restaurant_key,is_super_admin FROM staff_projection WHERE user_id=7")
                event=Event(Kind.NEWS_PUBLISHED,"news:11")
                access=canonical.load_scope(policy,event,policy.fetchone())
                assert access and eligible(event,access)
            assert durable.authorize_send(c,lease,live_authorized=True)

        with tx() as c:
            assume(c,trusted)
            assert token_for(c) is None  # No work-provider boundary yet.
            c.execute("SAVEPOINT ambiguous")
            admit(c)
            assert token_for(c) is None  # Two opted-in registrations are ambiguous.
            c.execute("ROLLBACK TO SAVEPOINT ambiguous")
        with tx() as c:
            c.execute(sql.SQL("UPDATE {}.devices SET consent=false WHERE session_key='second'").format(schema))
        with tx() as c:
            assume(c,trusted)
            admit(c)
            assert token_for(c,generation=1) is None and token_for(c,uid=8) is None
            assert token_for(c,session="other") is None and token_for(c,ev=12) is None
            released=token_for(c)
            if released!=fixture_token:
                pytest.fail("trusted admission did not return the one selected registration")
        from utils.wokker_notification_private_pipe import Handoff,bind_private_pipe
        with tx() as c:
            # A separate DB connection verifies the network boundary committed
            # and released admission locks before the child gets its one frame.
            c.execute(sql.SQL("SELECT state FROM {}.wokker_notification_deliveries WHERE outbox_id=11 FOR UPDATE NOWAIT").format(schema))
            assert c.fetchone()==("sending",)
        child=Path(__file__).with_name("wokker_notification_fake_pipe_child.py").resolve()
        pipe=bind_private_pipe(child)
        result=asyncio.run(pipe(released))
        del released
        with tx() as c:
            c.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(schema))
            # Synthetic fixture only: child ACK stands in for a fake provider.
            if result is not Handoff.CHILD_ACK:
                assert durable.finish(c,lease,durable.ProviderOutcome.UNCERTAIN)=="uncertain"
                pytest.fail("synthetic private pipe did not acknowledge")
            assert durable.finish(c,lease,durable.ProviderOutcome.ACCEPTED)=="accepted"

        with tx() as c:
            c.execute(sql.SQL("UPDATE {}.devices SET consent=false WHERE session_key='synthetic'").format(schema))
        with tx() as c:
            assume(c,actor)
            assert call(c) is False
            assume(c,trusted)
            assert token_for(c) is None
    finally:
        with tx() as c:
            c.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE; DROP ROLE IF EXISTS {}; DROP ROLE IF EXISTS {}; DROP ROLE IF EXISTS {}").format(
                schema,actor,outsider,trusted))
