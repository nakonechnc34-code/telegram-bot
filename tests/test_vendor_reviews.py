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
def test_owner_binding_complete_baseline_and_no_replay(monkeypatch):
    # This fixture is deliberately allowed only in its fresh dedicated CI database.
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="vendor_review_test"
    try:
        with conn,conn.cursor() as c:
            c.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES (11,true,false,'Админ'),(12,true,false,'Админ');
            INSERT INTO public.web_sessions VALUES ('synthetic_owner_session',11,NOW()),('other_session',12,NOW());
            INSERT INTO public.restaurants VALUES ('alpha','Альфа','open'),('closed','Закрыт','closed');
            INSERT INTO public.sales_telegram_schedules VALUES(-1001234567890,3);""")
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
        transport=Mock()
        monkeypatch.setattr(v,"api",lambda:transport)
        preflight=Mock()
        monkeypatch.setattr(v,"verify_group",preflight)
        sender=Mock(return_value=100)
        monkeypatch.setattr(v,"send",sender)
        def act(op,payload): return v.action(KEY,OWNER,op,payload)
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
        assert act("enable",rev)["binding"]["enabled"]
        assert act("snapshot",dict(rev,snapshot=snapshot([row("a"),row("b",5)])))["binding"]["baseline_ready"]
        assert sender.call_count==1
        assert act("dispatch",rev)["binding"]["counts"]=={"baseline":2}
        # Existing IDs edited to low rating are not reinterpreted as new.
        next_rows=[row("a"),row("b",1),dict(row("c",2),visible_order_number="261224-0123456",order_number_confirmed=True),row("e",4),row("f",5)]
        assert act("snapshot",dict(rev,snapshot=snapshot(next_rows)))["binding"]["counts"]["pending"]==3
        assert act("dispatch",rev)["binding"]["counts"]["sent"]==1
        assert act("dispatch",rev)["binding"]["counts"]["sent"]==2
        assert act("dispatch",rev)["binding"]["counts"]["sent"]==3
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
        assert act("dispatch",rev)["binding"]["counts"]["unconfirmed"]==1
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
        counts=act("snapshot",dict(newrev,snapshot=snapshot(latest)))["binding"]["counts"]
        assert counts["not_eligible"]==1 and counts["pending"]==1
        assert act("dispatch",newrev)["binding"]["counts"]["sent"]==1
        assert "🟢 Хороший отзыв" in sender.call_args.args[3]
        act("disable",newrev)
        third={"revision":save(revision=newrev["revision"])["binding"]["revision"]}
        preflight.side_effect=RuntimeError("closed or unavailable forum")
        assert act("test",third)["binding"]["test_state"]=="unconfirmed"
        assert sender.call_count==7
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

def test_verified_vendor_number_format():
    assert v.valid_order_number("261224-0123456") and v.valid_order_number("240229-0000001")
    for value in ("261231-123456", "260229-1234567","261332-1234567","12345678901","opaque"):
        assert not v.valid_order_number(value)
