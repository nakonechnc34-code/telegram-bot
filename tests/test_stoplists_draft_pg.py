"""Explicit isolated stop-list draft PostgreSQL rehearsal; never production."""
import os
from contextlib import contextmanager
from pathlib import Path
import psycopg2
from psycopg2.extensions import parse_dsn
import pytest
from routes import stoplists_draft as draft


DSN=os.getenv("STOPLIST_DRAFT_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv("STOPLIST_DRAFT_TEST_ISOLATED")!="1",reason="isolated stop-list PostgreSQL fixture not configured")


@pytest.fixture
def isolated(monkeypatch):
    cfg=parse_dsn(DSN)
    assert cfg.get("host") in ("127.0.0.1","localhost") and cfg.get("dbname")=="stoplists_draft_test" and cfg.get("user")=="stoplists_fixture"
    @contextmanager
    def connect():
        conn=psycopg2.connect(DSN)
        try:
            with conn: yield conn
        finally:
            conn.close()
    with connect() as db,db.cursor() as cur:
        cur.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,
            position text,full_name text);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,sort integer,territory_manager_id bigint);
            INSERT INTO public.users VALUES (91,true,false,'Владелец','A'),(92,true,false,'Владелец','B'),
              (10,false,false,'ТУ','Территория A'),(20,false,false,'ТУ','Территория B'),
              (93,false,false,'HR','HR'),(94,true,true,'Владелец','Уволен');
            INSERT INTO public.restaurants VALUES ('city','Москва-Сити','open',1,10),('other','Океания','open',2,20),
              ('closed','Закрыт','closed',3,10),('office','Офис','open',4,10);""")
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/stoplists-plan-drafts-review-only.sql").read_text())
    monkeypatch.setattr(draft,"get_conn",connect)
    yield connect
    with connect() as db,db.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS public.stoplists_plan_drafts,public.restaurants,public.users")


def test_actual_scope_revision_idempotency_and_missing_table(isolated):
    plan={"territory":"10","restaurants":["city"],"chat":"-100123","topic":"","time":"",
          "days":[],"report":False,"monitor":True}
    uid="55555555-5555-5555-5555-555555555555"
    body={"id":uid,"revision":0,"plan":plan}
    assert [p["key"] for p in draft.catalog(91)]==["city","other"]
    for actor in (93,94):
        with pytest.raises(PermissionError): draft.save_draft(actor,body)
    for restaurant in ("closed","office","other"):
        with pytest.raises(ValueError): draft.save_draft(91,{**body,"plan":{**plan,"restaurants":[restaurant]}})
    saved=draft.save_draft(91,body)
    assert saved=={"id":uid,"revision":1,"saved":True,"active":False}
    assert draft.save_draft(91,body)==saved
    with pytest.raises(draft.RevisionConflict): draft.save_draft(92,body)
    assert draft.list_drafts(92)=={"drafts":[],"active":False}
    update={**body,"revision":1,"plan":{**plan,"topic":"42"}}
    assert draft.save_draft(91,update)["revision"]==2
    with pytest.raises(draft.RevisionConflict): draft.save_draft(91,update)
    with pytest.raises(draft.RevisionConflict): draft.save_draft(91,body)
    assert draft.list_drafts(91)["drafts"]==[{"id":uid,"revision":2,"plan":update["plan"],"needs_recheck":False}]
    with isolated() as db,db.cursor() as cur:
        cur.execute("UPDATE public.restaurants SET force_status='closed' WHERE key='city'")
    assert draft.list_drafts(91)["drafts"][0]["needs_recheck"] is True
    with pytest.raises(ValueError): draft.save_draft(91,{**update,"revision":2})
    with isolated() as db,db.cursor() as cur:
        cur.execute("UPDATE public.users SET is_super_admin=FALSE WHERE user_id=91")
    with pytest.raises(PermissionError): draft.list_drafts(91)
    with isolated() as db,db.cursor() as cur:
        cur.execute("DROP TABLE public.stoplists_plan_drafts")
    with pytest.raises(psycopg2.DatabaseError): draft.list_drafts(92)
