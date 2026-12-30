"""Isolated committed claim diagnostics. Never call Telegram or production."""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg2
import pytest

DSN=os.getenv("WOKKER_YANDEX_DISPATCH_DIAG_DSN")
pytestmark=pytest.mark.skipif(not DSN,reason="requires disposable PostgreSQL 17")


@pytest.mark.parametrize("mode",["connect","lock_transient","lock_persistent","lock_exhausted_released","lock_rollback_loss",
                             "statement_timeout","retry_window","update","commit_rollback","commit_ack","upload","preflight"])
def test_dispatch_failure_phase_and_no_replay(monkeypatch,caplog,mode):
    from routes import yandex_ratings as r
    from scripts.sales_telegram_demo import DemoError
    from utils.yandex_db import Unavailable
    url=urlsplit(DSN)
    assert url.hostname=="127.0.0.1" and url.path=="/yandex_dispatch_diag_test"
    now=datetime.now(timezone.utc)
    sid,rev=str(uuid4()),str(uuid4())
    setup=psycopg2.connect(DSN)
    assert setup.info.dbname=="yandex_dispatch_diag_test" and 170000<=setup.server_version<180000
    setup.autocommit=True
    with setup.cursor() as cur:
        cur.execute("SELECT to_regnamespace('wokker_yandex_ratings')")
        assert cur.fetchone()==(None,)
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/wokker-yandex-ratings.sql").read_text())
        cur.execute("""INSERT INTO wokker_yandex_ratings.binding
          (schedule_id,revision,owner_id,territory_id,chat_id,topic_id,topic_link,
           daily_time,weekdays,overview_periods,include_overview,test_state,enabled_at)
          VALUES(%s,%s,11,21,-1001234567890,8,'synthetic','00:00',ARRAY[0,1,2,3,4,5,6],
                 %s::jsonb,true,'sent',%s)""",(sid,rev,json.dumps({str(i):[2,1] for i in range(7)}),
                                               now-timedelta(days=2)))
        if mode=="update":
            cur.execute("""CREATE FUNCTION wokker_yandex_ratings.fail_update() RETURNS trigger
              LANGUAGE plpgsql AS $fail$ BEGIN
                IF NEW.kind='ratings' THEN RAISE EXCEPTION 'synthetic secret diagnostic sentinel'; END IF;
                RETURN NEW;
              END $fail$;
              CREATE TRIGGER fail_update BEFORE UPDATE ON wokker_yandex_ratings.dispatch
              FOR EACH ROW EXECUTE FUNCTION wokker_yandex_ratings.fail_update()""")
    calls=0
    preflights=0
    uploads=[]
    persistent_holder=None
    @contextmanager
    def pool():
        nonlocal calls,persistent_holder
        calls+=1
        current=calls
        finish=(current==6)
        if finish and mode=="connect":
            raise Unavailable()
        db=psycopg2.connect(DSN)
        holder=None
        try:
            if finish and mode in {"lock_transient","lock_rollback_loss","lock_persistent","lock_exhausted_released","retry_window"}:
                holder=psycopg2.connect(DSN)
                with holder.cursor() as cur:
                    cur.execute("SELECT 1 FROM wokker_yandex_ratings.binding WHERE schedule_id=%s FOR UPDATE",(sid,))
                if mode in {"lock_persistent","lock_exhausted_released"}:
                    persistent_holder=holder
                    holder=None
            try:
                with db:
                    yield db
                    if finish and mode=="commit_rollback":
                        raise psycopg2.OperationalError("synthetic secret diagnostic sentinel")
            except r._PreSendRetry:
                if finish and mode=="lock_rollback_loss":
                    # Simulate the connection wrapper losing rollback ACK:
                    # caller must not see the private retry control marker.
                    raise Unavailable() from None
                raise
            if finish and mode=="commit_ack":
                raise Unavailable()
        finally:
            db.close()
            if holder is not None:
                holder.rollback()
                holder.close()
            # Hold through all three send attempts; in the released case the
            # fresh fourth verification can safely settle skipped, otherwise
            # even that attempt is fenced and the original stays attempted.
            release_call=8 if mode=="lock_exhausted_released" else 9
            if persistent_holder is not None and current==release_call:
                persistent_holder.rollback()
                persistent_holder.close()
                persistent_holder=None
    def preflight(*args):
        nonlocal preflights
        preflights+=1
        if mode=="preflight" and preflights==1:
            raise DemoError("synthetic secret diagnostic sentinel")
    def send(client,chat,topic,png):
        assert chat==-1001234567890 and topic==8 and png in (b"ratings",b"overview")
        kind=png.decode()
        uploads.append(kind)
        if mode=="upload" and kind=="ratings":
            raise DemoError("synthetic secret diagnostic sentinel")
        return 111111 if kind=="ratings" else 222222
    monkeypatch.setattr(r,"get_conn",pool)
    monkeypatch.setattr(r,"owner",lambda:11)
    monkeypatch.setattr(r,"worker_enabled",lambda:True)
    monkeypatch.setattr(r,"overview_available",lambda:True)
    monkeypatch.setattr(r,"owner_current",lambda *a:None)
    def target(cur,*args):
        if mode=="statement_timeout" and calls==6:
            cur.execute("SET LOCAL statement_timeout='5ms'")
            cur.execute("SELECT pg_sleep(0.1)")
    monkeypatch.setattr(r,"target_ok",target)
    monkeypatch.setattr(r,"_FINISH_RETRY_DELAYS",(0.01,0.02))
    clock_value=[0.0]
    def payload(cur,b,at,now,kind):
        if mode=="retry_window" and calls==7 and kind=="ratings":
            clock_value[0]=r._FINISH_RETRY_WINDOW+1
        return kind.encode()
    if mode=="retry_window":
        monkeypatch.setattr(r,"monotonic",lambda:clock_value[0])
    monkeypatch.setattr(r,"ready_payload",payload)
    monkeypatch.setattr(r,"api",lambda:object())
    monkeypatch.setattr(r,"private_topic",preflight)
    monkeypatch.setattr(r,"send_photo",send)
    try:
        retry={}
        r.tick(now,retry)
        def states():
            with setup.cursor() as cur:
                cur.execute("SELECT kind,state,receipt FROM wokker_yandex_ratings.dispatch ORDER BY kind")
                return {k:(s,p) for k,s,p in cur.fetchall()}
        rows=states()
        assert rows["overview"]==("sent",222222)
        assert rows.get("ratings")=={
            "connect":("attempted",None),"lock_transient":("sent",111111),
            "lock_persistent":("attempted",None),"lock_exhausted_released":("skipped",None),
            "lock_rollback_loss":("attempted",None),"statement_timeout":("sent",111111),
            "retry_window":("skipped",None),
            "update":("attempted",None),"commit_rollback":("attempted",None),
            "commit_ack":("sent",111111),"upload":("unconfirmed",None),"preflight":None}[mode]
        no_photo={"connect","lock_persistent","lock_exhausted_released","lock_rollback_loss","preflight","retry_window"}
        assert uploads==(["overview"] if mode in no_photo else ["ratings","overview"])
        expected={
            "connect":"phase=finish_connection reason=database_unavailable provider=not_called",
            "lock_transient":"phase=revalidate reason=timeout_or_lock provider=not_called",
            "lock_persistent":"phase=revalidate reason=timeout_or_lock provider=not_called",
            "lock_exhausted_released":"phase=revalidate reason=timeout_or_lock provider=not_called",
            "lock_rollback_loss":"phase=revalidate reason=timeout_or_lock provider=not_called",
            "statement_timeout":"phase=revalidate reason=timeout_or_lock provider=not_called",
            "retry_window":"phase=revalidate reason=timeout_or_lock provider=not_called",
            "update":"phase=finalize_update reason=database_error provider=validated_receipt_returned",
            "commit_rollback":"phase=finalize_commit reason=database_error provider=validated_receipt_returned",
            "commit_ack":"phase=finalize_commit reason=database_unavailable provider=validated_receipt_returned",
            "upload":"phase=send_photo reason=provider_error provider=send_photo_called_unknown",
            "preflight":"phase=provider_preflight reason=provider_error provider=not_called"}[mode]
        assert "kind=ratings "+expected in caplog.text
        if mode.startswith("lock") or mode=="statement_timeout":
            assert "kind=ratings phase=finalize_update reason=aborted_transaction" not in caplog.text
        # Actual connection count: admission plus separate fenced preflight adds
        # three connections; ordinary two kinds uses ten connections,
        # transient/statement/window one additional; exhaustion exactly three
        # more (two pre-send retries plus a single no-send verification).
        assert calls==({"lock_transient":11,"statement_timeout":11,"retry_window":11,
                        "lock_persistent":13,"lock_exhausted_released":13,"preflight":8}.get(mode,10))
        if mode=="lock_rollback_loss":
            assert caplog.text.count("kind=ratings phase=revalidate reason=timeout_or_lock")==1
        assert "synthetic secret diagnostic sentinel" not in caplog.text
        assert sid not in caplog.text and "-1001234567890" not in caplog.text and "111111" not in caplog.text
        before=uploads[:]
        # Same-day next pass with new process-local cooldown state. Durable
        # exact attempted rows never re-enter provider; preflight was
        # claim-free and only the original cooldown is preserved here.
        r.tick(now,retry if mode=="preflight" else {})
        assert uploads==before and states()==rows
    finally:
        if persistent_holder is not None:
            persistent_holder.rollback()
            persistent_holder.close()
        with setup.cursor() as cur:
            cur.execute("DROP SCHEMA wokker_yandex_ratings CASCADE")
        setup.close()
