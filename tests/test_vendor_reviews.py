import os
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import Mock
import psycopg2
import pytest
from routes import vendor_reviews as v

TOPIC="https://t.me/c/1234567890/8/100"
KEY="synthetic_owner_session"
OWNER=11
DSN=os.getenv("VENDOR_REVIEW_TEST_DSN")


def row(h,rating=1,issue=None):
    issue=issue or ("missing_salad" if rating<=3 else "suggestion" if rating==4 else "tasty")
    return {"source_hash":h*64,"source_date":datetime.now(v.MOSCOW).date().isoformat(),
            "restaurant_key":"alpha","rating":rating,"issue":issue}


def snapshot(rows,**overrides):
    now=datetime.now(timezone.utc)
    day=now.astimezone(v.MOSCOW).date()
    return dict({"complete":True,"unfiltered":True,"expected_count":len(rows),
        "observed_at":now.isoformat(),"from_date":(day-timedelta(days=2)).isoformat(),
        "through_date":day.isoformat(),"reviews":rows},**overrides)


def test_snapshot_privacy_and_full_coverage():
    now=datetime.now(timezone.utc)
    assert v.parse_snapshot(snapshot([row("a")]),now)[1][0][4]=="missing_salad"
    for payload in [snapshot([row("a"),row("a")]),snapshot([row("a")],complete=False),
                    snapshot([row("a")],unfiltered=False),snapshot([row("a")],expected_count=2),
                    snapshot([dict(row("a"),phone="111")]),snapshot([row("a",issue="Личный текст")]),snapshot([dict(row("a"),visible_order_number="123",order_number_confirmed=False)]),snapshot([dict(row("a"),visible_order_number="12345678901",order_number_confirmed=True)]),snapshot([dict(row("a"),visible_order_number="https://invalid",order_number_confirmed=True)]),snapshot([row("a",rating=5,issue="missing_salad")]),
                    snapshot([row("a",rating=True)]),snapshot([row("a")],observed_at="2020-01-01T00:00:00Z")]:
        with pytest.raises(ValueError):
            v.parse_snapshot(payload,now)




@pytest.mark.skipif(not DSN,reason="requires isolated PostgreSQL")
def test_existing_vendor_schema_preserves_dedupe():
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="vendor_review_test"
    try:
        with conn,conn.cursor() as c:
            c.execute("""-- Manual Operator SQL; not a startup migration. Run only on an isolated
-- copy first. Runtime must be the verified least-privilege owner of this
-- private schema (or explicit constrained RLS policies). Never grant BYPASSRLS.
BEGIN;
CREATE SCHEMA IF NOT EXISTS wokker_vendor_reviews;
REVOKE ALL ON SCHEMA wokker_vendor_reviews FROM PUBLIC;
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.binding (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    revision uuid NOT NULL UNIQUE,
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    chat_id bigint NOT NULL CHECK (chat_id < 0),
    topic_id integer NOT NULL CHECK (topic_id > 1),
    topic_link text NOT NULL CHECK (char_length(topic_link) <= 250),
    complaint_enabled boolean NOT NULL DEFAULT true,
    neutral_enabled boolean NOT NULL DEFAULT true,
    praise_enabled boolean NOT NULL DEFAULT true,
    CHECK (complaint_enabled OR neutral_enabled OR praise_enabled),
    interval_minutes integer NOT NULL CHECK (interval_minutes IN (15,30,60)),
    test_state text NOT NULL CHECK (test_state IN ('untested','attempted','sent','unconfirmed')),
    test_receipt bigint CHECK (test_receipt IS NULL OR test_receipt>0),
    tested_at timestamptz,
    CHECK ((test_state='sent')=(test_receipt IS NOT NULL AND tested_at IS NOT NULL)),
    enabled_at timestamptz,
    baseline_at timestamptz,
    last_checked timestamptz,
    last_count integer CHECK (last_count BETWEEN 0 AND 500)
);
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.seen (
    source_hash text PRIMARY KEY CHECK (source_hash ~ '^[0-9a-f]{64}$'),
    revision uuid NOT NULL,
    first_seen timestamptz NOT NULL DEFAULT clock_timestamp(),
    source_date date NOT NULL,
    restaurant_key text NOT NULL CHECK (char_length(restaurant_key) BETWEEN 1 AND 100),
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    issue text NOT NULL CHECK (issue IN ('details','no_comment','missing_item','missing_salad','wrong_order','quality','cold','late','packaging','other','suggestion','tasty','service','fast','good_order')),
    state text NOT NULL CHECK (state IN ('baseline','not_eligible','pending','attempted','sent','unconfirmed','suppressed')),
    visible_order_number text CHECK (visible_order_number IS NULL OR (state IN ('pending','attempted') AND visible_order_number ~ '^[0-9]{6}-[0-9]{7}$')),
    attempted_at timestamptz,
    receipt bigint
);
CREATE INDEX IF NOT EXISTS vendor_review_pending_idx ON wokker_vendor_reviews.seen(revision,state,first_seen);
ALTER TABLE wokker_vendor_reviews.binding ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.seen ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_vendor_reviews FROM PUBLIC;
COMMIT;
""")
            c.execute("""INSERT INTO wokker_vendor_reviews.binding(singleton,revision,owner_id,chat_id,topic_id,
                topic_link,interval_minutes,test_state,test_receipt,tested_at) VALUES(true,'11111111-1111-4111-8111-111111111111',11,-1001234567890,8,'synthetic',15,'sent',100,NOW())""")
            c.execute("""INSERT INTO wokker_vendor_reviews.seen(source_hash,revision,source_date,restaurant_key,rating,issue,state)
                VALUES(%s,'11111111-1111-4111-8111-111111111111',CURRENT_DATE,'alpha',1,'details','baseline')""",("a"*64,))
            c.execute((Path(__file__).resolve().parents[1]/"docs/sql/wokker-review-sources-migration.sql").read_text())
            c.execute("SELECT source,source_hash,state FROM wokker_vendor_reviews.seen")
            assert c.fetchone()==("vendor","a"*64,"baseline")
            c.execute("SELECT test_state,vendor_enabled,maps_enabled FROM wokker_vendor_reviews.binding")
            assert c.fetchone()==("sent",True,False)
            c.execute("SELECT count(*) FROM wokker_vendor_reviews.source_status")
            assert c.fetchone()[0]==0
    finally:
        with conn,conn.cursor() as c: c.execute("DROP SCHEMA IF EXISTS wokker_vendor_reviews CASCADE")
        conn.close()

@pytest.mark.skipif(not DSN,reason="requires isolated PostgreSQL")
def test_owner_binding_complete_baseline_and_no_replay(monkeypatch):
    # This fixture is deliberately allowed only in its fresh dedicated CI database.
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="vendor_review_test"
    try:
        with conn,conn.cursor() as c:
            c.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text,full_name text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES (11,true,false,'Админ'),(12,true,false,'Админ');
            INSERT INTO public.web_sessions VALUES ('synthetic_owner_session',11,NOW()),('other_session',12,NOW());
            INSERT INTO public.restaurants VALUES ('alpha','Альфа','open'),('closed','Закрыт','closed');
            INSERT INTO public.sales_telegram_schedules VALUES(-1001234567890,3);""")
            c.execute("CREATE SCHEMA wokker_yandex_acl")
            c.execute((Path(__file__).resolve().parents[1]/"docs/sql/wokker-yandex-dedicated.sql").read_text().split("-- BEGIN GUARDS: disposable PostgreSQL tests execute these definitions only.\n",1)[1].split("-- END GUARDS",1)[0])
            c.execute((Path(__file__).resolve().parents[1]/"docs/sql/wokker-vendor-reviews.sql").read_text())
        @contextmanager
        def pool():
            db=psycopg2.connect(DSN)
            try:
                with db: yield db
            finally: db.close()
        monkeypatch.setattr(v,"get_conn",pool)
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_ADMIN","1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","11")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_TEST","1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_SEND","1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED","1")
        monkeypatch.setenv("WOKKER_MAPS_REVIEW_SHARE_VERIFIED","1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_PROOF_GENERATION","aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
        monkeypatch.setenv("WOKKER_MAPS_REVIEW_PROOF_GENERATION","bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
        transport=Mock()
        monkeypatch.setattr(v,"api",lambda:transport)
        preflight=Mock()
        monkeypatch.setattr(v,"verify_group",preflight)
        sender=Mock(return_value=100)
        monkeypatch.setattr(v,"send",sender)
        def act(op,payload):
            if op in ("snapshot","dispatch"): payload=dict({"source":"vendor"},**payload)
            result=v.action(KEY,OWNER,op,payload)
            return result
        def save(link=TOPIC,revision=None,**extra):
            return act("save",dict({"revision":revision,"topic_link":link,"complaint_enabled":True,
                "neutral_enabled":True,"praise_enabled":True,"interval_minutes":15},**extra))
        with pytest.raises(PermissionError): v.action("other_session",OWNER,"read",{})
        with pytest.raises(PermissionError): v.action("other_session",OWNER,"scope",{})
        assert act("scope",{})=={"allowed":True}
        with pytest.raises(ValueError): act("scope",{"extra":True})
        with pytest.raises(v.Conflict): save("https://t.me/c/1234567890/3/100")
        initial=save()["binding"]
        rev={"revision":initial["revision"]}
        sender.assert_not_called()
        with pytest.raises(v.Conflict): act("enable",rev)
        assert act("test",rev)["binding"]["test_state"]=="sent"
        with conn,conn.cursor() as c:
            c.execute("SELECT test_receipt,tested_at FROM wokker_vendor_reviews.binding")
            receipt,when=c.fetchone()
            assert receipt==100 and when is not None
        assert sender.call_count==1 and sender.call_args.args[2]==8
        with pytest.raises(v.Conflict): act("test",rev)
        monkeypatch.delenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED",raising=False)
        with pytest.raises(v.Conflict):act("enable",rev)
        assert not act("read",{})["binding"]["enabled"]
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED","1")
        assert act("enable",rev)["binding"]["enabled"]
        assert act("snapshot",dict(rev,snapshot=snapshot([row("a"),row("b",5)])))["binding"]["sources"]["vendor"]["baseline_ready"]
        assert sender.call_count==1
        assert act("dispatch",rev)["binding"]["sources"]["vendor"]["counts"]=={"baseline":2}
        # Existing IDs edited to low rating are not reinterpreted as new.
        next_rows=[row("a"),row("b",1),dict(row("c",2),visible_order_number="261224-0123456",order_number_confirmed=True),row("e",4),row("f",5)]
        assert act("snapshot",dict(rev,snapshot=snapshot(next_rows)))["binding"]["sources"]["vendor"]["counts"]["pending"]==3
        assert act("dispatch",rev)["binding"]["sources"]["vendor"]["counts"]["sent"]==1
        assert act("dispatch",rev)["binding"]["sources"]["vendor"]["counts"]["sent"]==2
        assert act("dispatch",rev)["binding"]["sources"]["vendor"]["counts"]["sent"]==3
        messages=[c.args[3] for c in sender.call_args_list[1:]]
        assert any("🔴 Жалоба" in m and "Не доложили салат" in m and "Заказ № 261224-0123456" in m and "⭐⭐ 2/5" in m for m in messages)
        assert all("Обнаружено:" not in m and "Дата отзыва:" in m for m in messages)
        assert any("🟡 Отзыв" in m and "4/5" in m for m in messages)
        assert any("🟢 Хороший отзыв" in m and "5/5" in m for m in messages)
        act("snapshot",dict(rev,snapshot=snapshot(next_rows)))
        act("dispatch",rev)
        assert sender.call_count==4
        with conn,conn.cursor() as c:
            c.execute("SELECT count(*) FROM wokker_vendor_reviews.seen WHERE visible_order_number IS NOT NULL")
            assert c.fetchone()[0]==0
        # Unknown/inactive restaurant causes entire snapshot rejection.
        with pytest.raises(ValueError):
            act("snapshot",dict(rev,snapshot=snapshot(next_rows+[dict(row("d"),restaurant_key="closed")])))
        act("snapshot",dict(rev,snapshot=snapshot(next_rows+[row("d")])))
        sender.side_effect=TimeoutError()
        assert act("dispatch",rev)["binding"]["sources"]["vendor"]["counts"]["unconfirmed"]==1
        act("dispatch",rev)
        assert sender.call_count==5
        assert not act("disable",rev)["binding"]["enabled"]
        with pytest.raises(v.Conflict): act("dispatch",rev)
        new=save(revision=rev["revision"],neutral_enabled=False)["binding"]
        assert not new["neutral_enabled"] and new["complaint_enabled"] and new["praise_enabled"]
        newrev={"revision":new["revision"]}
        sender.side_effect=None
        assert act("test",newrev)["binding"]["test_state"]=="sent"
        act("enable",newrev)
        act("snapshot",dict(newrev,snapshot=snapshot(next_rows+[row("d")])))
        latest=next_rows+[row("d"),row("1",4),row("2",5)]
        counts=act("snapshot",dict(newrev,snapshot=snapshot(latest)))["binding"]["sources"]["vendor"]["counts"]
        assert counts["not_eligible"]==1 and counts["pending"]==1
        assert act("dispatch",newrev)["binding"]["sources"]["vendor"]["counts"]["sent"]==1
        assert "🟢 Хороший отзыв" in sender.call_args.args[3]
        vendor_before=act("read",{})["binding"]["sources"]["vendor"]
        with pytest.raises(v.Conflict): act("source",dict(newrev,source="maps",enabled=True))
        card={"restaurant_key":"alpha","card_id":"123456789012","card_url":"https://yandex.com/maps/org/alpha/123456789012/reviews/","verified":True}
        act("cards",dict(newrev,cards=[card]))
        act("source",dict(newrev,source="maps",enabled=True))
        assert act("read",{})["binding"]["sources"]["vendor"]==vendor_before
        def maps_snapshot(rows):
            return snapshot([dict(x,card_id=card["card_id"]) for x in rows],cards=[{"card_id":card["card_id"],"complete":True,"expected_count":len(rows)}])
        # Same hash in different source is independent; first maps snapshot silent.
        first=[row("c",1)]
        maps_rev=dict(newrev,source="maps")
        assert act("snapshot",dict(maps_rev,snapshot=maps_snapshot(first)))["binding"]["sources"]["maps"]["baseline_ready"]
        assert act("dispatch",maps_rev)["binding"]["sources"]["maps"]["counts"]=={"baseline":1}
        fresh=first+[row("a",5)]
        assert act("snapshot",dict(maps_rev,snapshot=maps_snapshot(fresh)))["binding"]["sources"]["maps"]["counts"]["pending"]==1
        assert act("dispatch",maps_rev)["binding"]["sources"]["maps"]["counts"]["sent"]==1
        assert "Источник: Яндекс Карты" in sender.call_args.args[3] and "Заказ №" not in sender.call_args.args[3]
        fresh2=fresh+[row("e",5)]
        assert act("snapshot",dict(maps_rev,snapshot=maps_snapshot(fresh2)))["binding"]["sources"]["maps"]["counts"]["pending"]==1
        sent_before=sender.call_count
        monkeypatch.delenv("WOKKER_MAPS_REVIEW_SHARE_VERIFIED",raising=False)
        with pytest.raises(v.Conflict):act("snapshot",dict(maps_rev,snapshot=maps_snapshot(fresh2)))
        with pytest.raises(v.Conflict):act("dispatch",maps_rev)
        with pytest.raises(v.Conflict):v.finish(KEY,OWNER,newrev["revision"],"e"*64,source="maps")
        monkeypatch.setenv("WOKKER_MAPS_REVIEW_SHARE_VERIFIED","1")
        assert act("read",{})["binding"]["sources"]["maps"]["armed"] is False
        with pytest.raises(v.Conflict):act("dispatch",maps_rev)
        rearmed=act("rearm",maps_rev)["binding"]["sources"]["maps"]
        assert rearmed["armed"] is True and not rearmed["baseline_ready"]
        act("snapshot",dict(maps_rev,snapshot=maps_snapshot(fresh2)))
        act("dispatch",maps_rev)
        assert sender.call_count==sent_before
        act("source",dict(maps_rev,enabled=False))
        act("source",dict(maps_rev,enabled=True))
        act("snapshot",dict(maps_rev,snapshot=maps_snapshot(fresh)))
        act("dispatch",maps_rev)
        assert act("read",{})["binding"]["sources"]["vendor"]==vendor_before
        act("disable",newrev)
        third={"revision":save(revision=newrev["revision"])["binding"]["revision"]}
        preflight.side_effect=RuntimeError("closed or unavailable forum")
        assert act("test",third)["binding"]["test_state"]=="unconfirmed"
        assert sender.call_count==8
        with pytest.raises(v.Conflict): act("enable",third)
        with conn,conn.cursor() as c: c.execute("UPDATE public.users SET is_super_admin=false WHERE user_id=11")
        with pytest.raises(PermissionError): act("read",{})
    finally:
        conn.close()

def test_http_owner_route_fails_closed(monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    async def scenario():
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","11")
        monkeypatch.delenv("WOKKER_VENDOR_REVIEW_ADMIN",raising=False)
        app=web.Application()
        app.add_routes(v.routes)
        fake_action=Mock(return_value={"allowed":True})
        monkeypatch.setattr(v,"action",fake_action)
        monkeypatch.setattr(v,"_request_db_key",lambda request:"synthetic" if request.headers.get("X-Test-Session")=="yes" else None)
        monkeypatch.setattr(v,"is_mobile_portal_session",lambda request:request.headers.get("X-Test-Mobile")=="yes")
        headers={"Host":"wokkeruser.ru","Origin":"https://wokkeruser.ru","X-Test-Session":"yes"}
        async with TestClient(TestServer(app)) as client:
            url=v.PREFIX+"/read"
            assert (await client.post(url,headers=headers,json={})).status==404
            monkeypatch.setenv("WOKKER_VENDOR_REVIEW_ADMIN","1")
            assert (await client.post(url,headers=dict(headers,Origin="https://other.invalid"),json={})).status==403
            assert (await client.post(url,headers={**headers,"X-Test-Mobile":"yes"},json={})).status==403
            assert (await client.post(url,headers={**headers,"X-Test-Session":"no"},json={})).status==403
            assert (await client.post(url,headers=headers,data="{}",)).status==400
            fake_action.assert_not_called()
            response=await client.post(url,headers=headers,json={})
            assert response.status==200 and response.headers["Cache-Control"]=="no-store"
            fake_action.assert_called_once_with("synthetic",11,"read",{})
            fake_action.reset_mock()
            payload={"observation_readiness":True}
            for denied in (dict(headers,Origin="https://other.invalid"),{**headers,"X-Test-Mobile":"yes"},{**headers,"X-Test-Session":"no"}):
                assert (await client.post(url,headers=denied,json=payload)).status==403
            fake_action.assert_not_called()
            response=await client.post(url,headers=headers,json=payload)
            assert response.status==200 and response.headers["Cache-Control"]=="no-store"
            fake_action.assert_called_once_with("synthetic",11,"read",payload)
            assert (await client.post(url,headers=headers,data='{"x":1,"x":2}',skip_auto_headers={"Content-Type"},)).status==400
    asyncio.run(scenario())

def test_categories_and_empty_comment():
    now=datetime.now(timezone.utc)
    base={"name":"Тест <ресторан>","source_date":now.astimezone(v.MOSCOW).date(),"first_seen":now}
    for rating,prefix in [(1,"🔴"),(2,"🔴"),(3,"🔴"),(4,"🟡"),(5,"🟢")]:
        msg=v.render(dict(base,rating=rating,issue="no_comment"))
        assert msg.startswith("<b>"+prefix) and "Без комментария" in msg
        assert "<b>Тест &lt;ресторан&gt;</b>" in msg and "Обнаружено:" not in msg and "МСК" not in msg and "Дата отзыва:" in msg
        assert "⭐"*rating+" "+str(rating)+"/5" in msg
        assert "Источник: Яндекс Еда" in msg and "Заказ №" not in msg
    assert "Подробности в Vendor" in v.render(dict(base,rating=5,issue="details"))
    assert not v.eligible({"complaint_enabled":True,"neutral_enabled":False,"praise_enabled":True},4)

    assert 'Заказ № 261224-0123456' in v.render(dict(base,rating=5,issue='details',visible_order_number='261224-0123456'))
    assert 'Заказ №' not in v.render(dict(base,rating=5,issue='details',visible_order_number='opaque-long-123'))

def test_vendor_number_and_maps_card_coverage():
    assert v.valid_order_number("261224-0123456")
    assert v.valid_order_number("240229-0000001")
    for value in ("261231-123456", "260229-1234567","261332-1234567","12345678901","opaque"):
        assert not v.valid_order_number(value)
    card={"restaurant_key":"alpha","card_id":"123456789012","card_url":"https://yandex.com/maps/org/alpha/123456789012/reviews/","verified":True}
    assert v.validate_card(card)[0]=="alpha"
    for extra in ({"verified":False},{"card_url":"https://evil.invalid/maps/org/alpha/123456789012/"},{"card_id":"999"}):
        with pytest.raises(ValueError): v.validate_card(dict(card,**extra))
    raw=dict(row("a"),card_id=card["card_id"])
    payload=snapshot([raw],cards=[{"card_id":card["card_id"],"complete":True,"expected_count":1}])
    assert v.parse_snapshot(payload,datetime.now(timezone.utc),"maps",{card["card_id"]:"alpha"})
    for bad in (dict(payload,cards=[]),dict(payload,reviews=[dict(raw,visible_order_number="261224-1234567",order_number_confirmed=True)]),
                dict(payload,cards=[{"card_id":card["card_id"],"complete":False,"expected_count":1}])):
        with pytest.raises(ValueError): v.parse_snapshot(bad,datetime.now(timezone.utc),"maps",{card["card_id"]:"alpha"})
    with pytest.raises(ValueError):
        v.parse_snapshot(payload,datetime.now(timezone.utc),"maps",{card["card_id"]:"alpha","123":"beta"})
    now=datetime.now(timezone.utc)
    assert "Заказ №" not in v.render(dict(name="Альфа",rating=5,issue="no_comment",source="maps",
        source_date=now.date(),first_seen=now,visible_order_number="261224-1234567"))


def test_proof_boolean_without_generation_fails_closed(monkeypatch):
    monkeypatch.setenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED","1")
    monkeypatch.delenv("WOKKER_VENDOR_REVIEW_PROOF_GENERATION",raising=False)
    assert not v.review_ids_verified("vendor")
    monkeypatch.setenv("WOKKER_VENDOR_REVIEW_PROOF_GENERATION","not-a-generation")
    assert not v.review_ids_verified("vendor")

def test_prior_owner_http_route_exact_aggregate_and_denials(monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from utils import vendor_prior_day_actions as prior
    async def scenario():
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","11")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_ADMIN","1")
        app=web.Application();app.add_routes(v.routes)
        result={"count":35,"decision_digest":"a"*64,"checked_at":"2026-12-28T06:00:00+00:00","delivery":"not_started"}
        preview=Mock(return_value=result);monkeypatch.setattr(prior,"preview",preview)
        monkeypatch.setattr(v,"_request_db_key",lambda req:"synthetic" if req.headers.get("X-Test-Session")=="yes" else None)
        monkeypatch.setattr(v,"is_mobile_portal_session",lambda req:req.headers.get("X-Test-Mobile")=="yes")
        headers={"Host":"wokkeruser.ru","Origin":"https://wokkeruser.ru","X-Test-Session":"yes"}
        async with TestClient(TestServer(app)) as client:
            url=v.PREFIX+"/territories"
            for denied in (dict(headers,Origin="https://other.invalid"),{**headers,"X-Test-Mobile":"yes"},{**headers,"X-Test-Session":"no"}):
                assert (await client.post(url,headers=denied,json={"operation":"prior_preview"})).status==403
            preview.assert_not_called()
            response=await client.post(url,headers=headers,json={"operation":"prior_preview"})
            assert response.status==200 and response.headers["Cache-Control"]=="no-store"
            assert await response.json()==result
            assert preview.call_args.args[:2]==("synthetic",11)
            assert (await client.post(url,headers=headers,json={"operation":"prior_preview","manifest":{}})).status==400
            ident="00000000-0000-4000-8000-000000000001"
            for operation,method,extra in [
                ("prior_approve","approve",{"count":35,"decision_digest":"a"*64,"checked_at":result["checked_at"],"confirm":True}),
                ("prior_policy","source_policy",{"approval_id":ident}),
                ("prior_issue","install_scope",{"approval_id":ident,"confirm":True}),
                ("prior_send","send_selected",{"approval_id":ident,"index":0,"confirm":True}),
                ("prior_send_ready","send_ready",{"approval_id":ident,"start":0,"confirm":True}),
                ("prior_status","status",{"approval_id":ident})]:
                call=Mock(return_value={"state":"synthetic_aggregate"})
                monkeypatch.setattr(prior,method,call)
                response=await client.post(url,headers=headers,json={"operation":operation,**extra})
                assert response.status==200 and await response.json()=={"state":"synthetic_aggregate"}
                assert call.call_args.args[:2]==("synthetic",11)

    asyncio.run(scenario())
