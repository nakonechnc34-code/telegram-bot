import json
import os
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock,MagicMock
from PIL import Image
import psycopg2
import pytest
from routes import yandex_ratings as r
from utils import yandex_rating_image as g

DSN=os.getenv("YANDEX_RATING_TEST_DSN")
KEY="synthetic_owner"
OWNER=11
LINK="https://t.me/c/1234567890/8/100"
ACTIVE=[{"key":"a","name":"Альфа"},{"key":"b","name":"Бета"}]
MAPPING=[{"restaurant_key":"a","vendor":"Улица А, 1","maps":"1234"},{"restaurant_key":"b","vendor":"Улица Б, 2","maps":"5678"}]
M=r.parse_mapping(MAPPING,ACTIVE)


def snapshot(source,now=None,**overrides):
    now=now or datetime.now(timezone.utc)
    return dict({"source":source,"complete":True,"observed_at":now.isoformat(),
        "expected_count":2,"rows":[{"restaurant_key":k,"source_key":M[k][source],"rating":value} for k,value in [("a","4,7"),("b",None)]]},**overrides)


def test_input_exact_source_and_freshness():
    now=datetime.now(timezone.utc)
    assert r.normalized_rating("4,5")==45
    assert r.normalized_rating("4.8")==48
    assert r.normalized_rating("5")==50
    for v in [True,4.7,"04.7","4.75","5.1","0","4.7 ","—","4,7 звезды"]:
        with pytest.raises(ValueError):
            r.normalized_rating(v)
    for values in [MAPPING+[MAPPING[0]], [dict(MAPPING[0],maps="https://maps.invalid")], [MAPPING[0],dict(MAPPING[1],maps="1234")]]:
        with pytest.raises(ValueError):
            r.parse_mapping(values,ACTIVE)
    assert r.parse_snapshot(snapshot("vendor",now),now,M,ACTIVE)[2]["b"]["tenths"] is None
    vendor=snapshot("vendor",now)
    vendor["rows"][0].update(number_of_five_star_reviews=5,current_user_rating="4,5",next_user_rating="4,6",needed_confirmed=True)
    assert r.parse_snapshot(vendor,now,M,ACTIVE)[2]["a"]["number_of_five_star_reviews"]==5
    vendor["rows"][0]["needed_confirmed"]=False
    with pytest.raises(ValueError):r.parse_snapshot(vendor,now,M,ACTIVE)
    invalid=[snapshot("vendor",now,complete=False),snapshot("maps",now,expected_count=1),
        snapshot("maps",now,rows=[{"restaurant_key":"a","source_key":"wrong","rating":"4.8"}]),
        snapshot("maps",now,observed_at=(now-timedelta(hours=1)).isoformat())]
    for s in invalid:
        with pytest.raises(ValueError):
            r.parse_snapshot(s,now,M,ACTIVE)


def test_card_colors_complete_and_transport():
    now=datetime.now(r.MOSCOW)
    assert [g.rating_style(n)[0] for n in (44,45,46,47,48,50)]==[g.DARK_RED,g.YELLOW,g.BEIGE,g.LIGHT_GREEN,g.DARK_GREEN,g.DARK_GREEN]
    rows=[{"name":"Альфа","vendor":44,"maps":45,"number_of_five_star_reviews":6,"next_user_rating":45},{"name":"Бета <тест>","vendor":46,"maps":47},
        {"name":"Гамма","vendor":48,"maps":None}]
    image=g.card(now,rows)
    assert image.startswith(b"\x89PNG\r\n\x1a\n")
    img=Image.open(BytesIO(image))
    assert img.width==1080 and img.height>350
    from PIL import ImageColor
    assert img.getpixel((815,63))==ImageColor.getrgb("#eaf5ee")
    assert img.getpixel((347,246))==ImageColor.getrgb(g.DARK_RED)
    assert img.getpixel((576,246))==ImageColor.getrgb(g.YELLOW)
    assert img.getpixel((347,324))==ImageColor.getrgb(g.BEIGE)
    assert img.getpixel((576,324))==ImageColor.getrgb(g.LIGHT_GREEN)
    assert img.getpixel((347,402))==ImageColor.getrgb(g.DARK_GREEN)
    assert ImageColor.getrgb("#d6a11b") not in {color for _,color in img.getcolors(1080*img.height)}
    assert "—" in r.render(now,rows,False) and "&lt;тест&gt;" in r.render(now,rows)
    client=Mock(token="123:synthetic")
    response=MagicMock()
    payload={"ok":True,"result":{"message_id":44,"chat":{"id":-1001234567890,"type":"supergroup"},"message_thread_id":8,"photo":[{}]}}
    response.__enter__.return_value.read.return_value=json.dumps(payload).encode()
    client.opener.open.return_value=response
    assert g.send_photo(client,-1001234567890,8,image)==44
    req=client.opener.open.call_args.args[0]
    assert req.full_url=="https://api.telegram.org/bot123:synthetic/sendPhoto"
    assert b'message_thread_id' in req.data and b'filename="ratings.png"' in req.data
    payload["result"]["message_thread_id"]=9
    response.__enter__.return_value.read.return_value=json.dumps(payload).encode()
    with pytest.raises(Exception): g.send_photo(client,-1001234567890,8,image)


@pytest.mark.skipif(not DSN,reason="requires isolated PostgreSQL")
def test_owner_daily_claim_snapshot_and_reconfigure(monkeypatch):
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="yandex_rating_test"
    try:
        with conn,conn.cursor() as c:
            c.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            CREATE SCHEMA wokker_vendor_reviews;
            CREATE TABLE wokker_vendor_reviews.binding(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES (11,true,false,'Админ'),(12,true,false,'Админ');
            INSERT INTO public.web_sessions VALUES ('synthetic_owner',11,NOW()),('other_session',12,NOW());
            INSERT INTO public.restaurants VALUES ('a','Альфа','open'),('b','Бета','open'),('closed','Закрыт','closed'),('office','Офис','open');
            INSERT INTO public.sales_telegram_schedules VALUES(-1001234567890,3);
            INSERT INTO wokker_vendor_reviews.binding VALUES(-1001234567890,6);""")
            c.execute((Path(__file__).resolve().parents[1]/"docs/sql/wokker-yandex-ratings.sql").read_text())
        @contextmanager
        def pool():
            db=psycopg2.connect(DSN)
            try:
                with db: yield db
            finally: db.close()
        monkeypatch.setattr(r,"get_conn",pool)
        for k,v in {"ADMIN":"1","OWNER_ID":"11","TEST":"1","SEND":"1","WORKER":"1"}.items():
            monkeypatch.setenv("WOKKER_YANDEX_RATINGS_"+k,v)
        transport=Mock()
        monkeypatch.setattr(r,"api",lambda:transport)
        monkeypatch.setattr(r,"private_topic",Mock())
        test_sender=Mock(return_value=100)
        photo_sender=Mock(return_value=101)
        monkeypatch.setattr(r,"send",test_sender)
        monkeypatch.setattr(r,"send_photo",photo_sender)
        def act(op,payload): return r.action(KEY,OWNER,op,payload)
        def save(link=LINK,prev=None,mapping=MAPPING):
            return act("save",{"revision":prev,"topic_link":link,"daily_time":"00:00","mapping":mapping})
        with pytest.raises(PermissionError):r.action("other_session",OWNER,"read",{})
        for topic in (3,6):
            with pytest.raises(r.Conflict):save(f"https://t.me/c/1234567890/{topic}/100")
        initial=save()["binding"]
        rev={"revision":initial["revision"]}
        assert not initial["enabled"]
        with pytest.raises(r.Conflict):act("enable",rev)
        assert act("test",rev)["binding"]["test_state"]=="sent"
        assert test_sender.call_count==1 and photo_sender.call_count==0
        with pytest.raises(r.Conflict):act("test",rev)
        assert act("enable",rev)["binding"]["enabled"]
        first=snapshot("vendor")
        assert act("snapshot",dict(rev,snapshot=first))["sources"]["vendor"]["fresh"]
        with pytest.raises(r.Conflict):act("snapshot",dict(rev,snapshot=first))
        data=act("snapshot",dict(rev,snapshot=snapshot("maps")))
        assert data["sources"]["maps"]["fresh"] and len(data["points"])==2 and "—" in data["preview"]
        assert act("preview",{}).startswith(b"\x89PNG")
        test_sender.assert_called_once()
        photo_sender.assert_not_called()
        # Separate isolated DB setup: schedule became eligible yesterday;
        # use current real UTC date because the worker rechecks real clock.
        with conn,conn.cursor() as c:
            c.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NOW()-INTERVAL '1 day'")
        r.tick(datetime.now(timezone.utc))
        assert photo_sender.call_count==1
        r.tick(datetime.now(timezone.utc))
        assert photo_sender.call_count==1
        assert act("read",{})["last_dispatch"]["state"]=="sent"
        assert not act("disable",rev)["binding"]["enabled"]
        new=save(prev=rev["revision"])["binding"]
        newrev={"revision":new["revision"]}
        assert act("test",newrev)["binding"]["test_state"]=="sent"
        act("enable",newrev)
        act("snapshot",dict(newrev,snapshot=snapshot("vendor")))
        act("snapshot",dict(newrev,snapshot=snapshot("maps")))
        with conn,conn.cursor() as c:
            c.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NOW()-INTERVAL '1 day'")
        r.tick(datetime.now(timezone.utc))
        assert photo_sender.call_count==1 # global day claim survives new revision
        with conn,conn.cursor() as c:
            c.execute("UPDATE public.users SET is_super_admin=false WHERE user_id=11")
        with pytest.raises(PermissionError):act("read",{})
    finally:
        conn.close()


def test_http_owner_only_and_preview(monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    async def scenario():
        monkeypatch.setenv("WOKKER_YANDEX_RATINGS_OWNER_ID","11")
        monkeypatch.delenv("WOKKER_YANDEX_RATINGS_ADMIN",raising=False)
        app=web.Application()
        app.add_routes(r.routes)
        fake_action=Mock(return_value={"allowed":True})
        monkeypatch.setattr(r,"action",fake_action)
        monkeypatch.setattr(r,"_request_db_key",lambda request:"synthetic" if request.headers.get("X-Test-Session")=="yes" else None)
        monkeypatch.setattr(r,"is_mobile_portal_session",lambda request:request.headers.get("X-Test-Mobile")=="yes")
        headers={"Host":"wokkeruser.ru","Origin":"https://wokkeruser.ru","X-Test-Session":"yes"}
        async with TestClient(TestServer(app)) as client:
            url=r.PREFIX+"/read"
            assert (await client.post(url,headers=headers,json={})).status==404
            monkeypatch.setenv("WOKKER_YANDEX_RATINGS_ADMIN","1")
            assert (await client.post(url,headers=dict(headers,Origin="https://other.invalid"),json={})).status==403
            assert (await client.post(url,headers={**headers,"X-Test-Mobile":"yes"},json={})).status==403
            assert (await client.post(url,headers={**headers,"X-Test-Session":"no"},json={})).status==403
            fake_action.assert_not_called()
            response=await client.post(url,headers=headers,json={})
            assert response.status==200 and response.headers["Cache-Control"]=="no-store"
            fake_action.return_value=b"\x89PNG"
            response=await client.post(r.PREFIX+"/preview",headers=headers,json={})
            assert response.status==200 and response.content_type=="image/png"
    asyncio.run(scenario())
