"""Executable synthetic staging harness. Fixture-only; never imports application web config."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import sys


class NoWebImports:
    def find_spec(self,name,*args):
        if name.split(".")[0] in {"db","config","dotenv","routes","aiohttp","app"}:
            raise AssertionError("operational import forbidden")


def main():
    allowed={"WOKKER_WORK_CI_DSN","WOKKER_FIXTURE_SCHEMA","WOKKER_FIXTURE_ROLE","WOKKER_NOTIFICATION_OUTBOX_NEWS","LC_ALL"}
    if (len(sys.argv)!=1 or set(os.environ)-allowed or
            os.environ.get("WOKKER_WORK_CI_DSN")!="postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci"):
        return 2
    schema=os.environ.get("WOKKER_FIXTURE_SCHEMA","")
    role=os.environ.get("WOKKER_FIXTURE_ROLE","")
    if not re.fullmatch(r"lock_probe_[a-f0-9]{32}",schema) or not re.fullmatch(r"notify_probe_[a-f0-9]{32}",role):
        return 2
    sys.meta_path.insert(0,NoWebImports())
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    import psycopg2
    from psycopg2 import sql
    from psycopg2.extras import RealDictCursor
    from utils import wokker_notification_authorization as auth,wokker_notification_delivery as durable
    from utils.wokker_notification_contract import Event,Kind,eligible,event_enabled

    @contextmanager
    def tx():
        db=psycopg2.connect(os.environ["WOKKER_WORK_CI_DSN"])
        try:
            with db,db.cursor() as c:
                c.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
                c.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(schema)))
                yield db,c
        finally:
            db.close()

    with tx() as (db,c):
        rows=durable.acquire(c,1,event_id=13)
    if not rows:
        print("fixture_idle")
        return 0
    [lease]=rows
    with tx() as (db,c),db.cursor(cursor_factory=RealDictCursor) as policy:
        c.execute(sql.SQL("SELECT {}.admission_lock(%s,%s,%s,%s)").format(sql.Identifier(schema)),
                  (lease.outbox_id,lease.user_id,"synthetic",lease.generation))
        authorized=c.fetchone()[0]
        if authorized:
            policy.execute("SELECT user_id,position,restaurant_key,is_super_admin FROM staff_projection WHERE user_id=%s",
                           (lease.user_id,))
            account=policy.fetchone()
            event=Event(Kind.NEWS_PUBLISHED,"news:13")
            scope=auth.load_scope(policy,event,account) if account and event_enabled(event.kind) else None
            authorized=scope is not None and eligible(event,scope)
        proceed=durable.authorize_send(c,lease,live_authorized=authorized)
    if not proceed:
        print("fixture_suppressed")
        return 0
    # Fake provider performs an independent NOWAIT lock check; no token leaves DB.
    with tx() as (_,c):
        c.execute("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s FOR UPDATE NOWAIT",(13,))
        assert c.fetchone()==("sending",)
    with tx() as (_,c):
        assert durable.finish(c,lease,durable.ProviderOutcome.ACCEPTED)=="accepted"
    print("fixture_accepted")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
