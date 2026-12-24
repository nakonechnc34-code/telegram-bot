from datetime import datetime,timezone,timedelta
from pathlib import Path
from contextlib import contextmanager
import asyncio
import copy
import os
from unittest.mock import Mock
from uuid import uuid4

import pytest
import psycopg2
from psycopg2.extras import Json,RealDictCursor
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from utils import yandex_collector_contract as c
from routes import yandex_collector as a
from routes import vendor_reviews as v,yandex_ratings as r

ROOT=Path(__file__).resolve().parents[1]
DSN=os.getenv("YANDEX_COLLECTOR_TEST_DSN")
KEY=b"k"*32
VENDOR={f"point{i}":f"Synthetic restaurant address {i}" for i in range(15)}
MAPS={k:str(1234567000+i) for i,k in enumerate(VENDOR)}
NOW=datetime.now(timezone.utc)


def observation(scope,now=NOW):
    source,kind=c.SCOPES[scope]
    today=now.astimezone(c.MOSCOW).date()
    lo=today if kind=="ratings" else today-timedelta(days=2 if kind=="reviews" else 3)
    hi=today if kind!="digest" else today-timedelta(days=1)
    mapping=VENDOR if source=="vendor" else MAPS
    points=[]
    for i,(k,source_key) in enumerate(mapping.items()):
        if kind=="ratings":
            row={"status":"visible","rating":"4.2"}
            if scope=="vendor_ratings":
                row.update(number_of_five_star_reviews=3,next_user_rating="4.3",current_user_rating="4.2",needed_confirmed=True)
        else:
            row={"stable_id":f"synthetic-review-{i}","stable_id_kind":"visible_review_id","stable_id_confirmed":True,
                "source_date":lo.isoformat(),"rating":5}
            if kind=="reviews":row["issue"]="tasty"
        days=[] if kind!="digest" else [
            {"source_date":(lo+timedelta(days=j)).isoformat(),"complete":True,"expected_count":int(j==0)} for j in range(3)]
        points.append({"restaurant_key":k,"source_key":source_key,"complete":True,"pagination_complete":True,
            "expected_count":1,"rows":[row],"days":days})
    return {"source":source,"interface":"authorized_visible_ui","complete":True,"observed_at":now.isoformat(),
        "from_date":lo.isoformat(),"through_date":hi.isoformat(),"all_ratings":True,
        "service":"yandex_eats" if source=="vendor" else "maps","service_filter_confirmed":True,"points":points}


def payload(scope,now=NOW):
    return c.build_payload(scope,VENDOR if scope.startswith("vendor") else MAPS,observation(scope,now),now,KEY)


def test_all_five_scope_fixtures_15_points_and_no_raw():
    for scope in c.SCOPES:
        p=payload(scope)
        assert len(p["coverage"])==15
        assert p["snapshot"]["expected_count"]==15
        assert "stable_id" not in repr(p) and "synthetic-review" not in repr(p)
    assert payload("vendor_reviews")==payload("vendor_reviews")
    assert payload("vendor_reviews")["snapshot"]["reviews"][0]["source_hash"]!=payload("maps_reviews")["snapshot"]["reviews"][0]["source_hash"]
    assert c.build_payload("vendor_reviews",VENDOR,observation("vendor_reviews"),NOW,b"z"*32)!=payload("vendor_reviews")
    assert payload("vendor_ratings")["snapshot"]["rows"][0]["number_of_five_star_reviews"]==3


def test_reject_incomplete_unknown_dates_and_ids_and_service():
    for edit in (
        lambda o:o["points"].pop(),
        lambda o:o["points"][0].update(pagination_complete=False),
        lambda o:o["points"][0].update(source_key="wrong address"),
        lambda o:o["points"][0].update(expected_count=2),
        lambda o:o["points"][0]["rows"][0].update(stable_id_confirmed=False),
        lambda o:o["points"][0]["rows"][0].update(stable_id_kind="profile_id"),
        lambda o:o["points"][0]["rows"][0].update(source_date="2020-01-01"),
        lambda o:o["points"][0]["rows"][0].update(customer="forbidden"),
        lambda o:o["points"][0]["rows"][0].update(rating=0),
    ):
        obs=observation("vendor_reviews");edit(obs)
        with pytest.raises(ValueError):c.build_payload("vendor_reviews",VENDOR,obs,NOW,KEY)
    d=observation("vendor_digest");d["service_filter_confirmed"]=False
    with pytest.raises(ValueError):c.build_payload("vendor_digest",VENDOR,d,NOW,KEY)
    d=observation("vendor_digest");d["points"][0]["days"].pop()
    with pytest.raises(ValueError):c.build_payload("vendor_digest",VENDOR,d,NOW,KEY)
    o=observation("vendor_ratings");o["points"][0]["rows"][0]["needed_confirmed"]=False
    with pytest.raises(ValueError):c.build_payload("vendor_ratings",VENDOR,o,NOW,KEY)
    o=observation("maps_ratings");o["points"][0]["rows"][0]["rating"]="0"
    with pytest.raises(ValueError):c.build_payload("maps_ratings",MAPS,o,NOW,KEY)


def test_secure_ingest_route_no_legacy_auth_or_cookies(monkeypatch):
    async def scenario():
        app=web.Application()
        app.add_routes(a.routes)
        fake=Mock(return_value=({"accepted":True,"count":15,"replayed":False},200))
        monkeypatch.setattr(a,"owner",lambda:11)
        monkeypatch.setattr(a,"ingest",fake)
        monkeypatch.setattr(a,"transport_secure",lambda req:req.headers.get("X-Test-TLS")=="yes")
        token=str(uuid4())+"."+"A"*43
        headers={"X-Test-TLS":"yes","Authorization":"WokkerCollector "+token}
        async with TestClient(TestServer(app)) as client:
            base=a.INGEST+"/vendor_ratings"
            assert (await client.post(base,json={},headers={"Authorization":"WokkerCollector "+token})).status==403
            assert (await client.post(base,json={},headers={"X-Test-TLS":"yes","Authorization":"Bearer "+token})).status==403
            assert (await client.post(base+"?token=x",json={},headers=headers)).status==403
            assert (await client.post(base,json={},headers={**headers,"Cookie":"x=y"})).status==403
            assert (await client.post(base,json={},headers={**headers,"Origin":"https://other.invalid"})).status==403
            assert (await client.post(a.INGEST+"/dispatch",json={},headers=headers)).status==404
            # Collector credential never grants owner management.
            assert (await client.post(a.PREFIX+"/mint",json={},headers=headers)).status==403
            fake.assert_not_called()
            res=await client.post(base,json={},headers=headers)
            assert res.status==200 and res.headers["Cache-Control"]=="no-store"
            assert await res.json()=={"accepted":True,"count":15,"replayed":False}
    asyncio.run(scenario())


@pytest.mark.skipif(not DSN,reason="dedicated isolated PostgreSQL")
def test_scoped_tokens_actual_snapshot_replay_revocation_and_owner(monkeypatch):
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="yandex_collector_test"
    now=datetime.now(timezone.utc)
    own=11;session="owner_synthetic_session"
    try:
        with conn,conn.cursor() as cur:
            cur.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES(11,true,false,'Админ'),(12,true,false,'Админ');
            INSERT INTO public.web_sessions VALUES('owner_synthetic_session',11,NOW()),('other_session',12,NOW());""")
            for key in VENDOR:cur.execute("INSERT INTO public.restaurants VALUES(%s,%s,'open')",(key,key))
            for file in ("wokker-vendor-reviews.sql","wokker-review-daily-digest.sql","wokker-yandex-ratings.sql","wokker-yandex-collector.sql"):
                cur.execute((ROOT/"docs/sql"/file).read_text())
            rev=str(uuid4());bind=str(uuid4())
            mapping={k:{"vendor":VENDOR[k],"maps":MAPS[k]} for k in VENDOR}
            cur.execute("INSERT INTO wokker_yandex_ratings.settings VALUES(true,%s,%s,%s)",(own,rev,Json(mapping)))
            cur.execute("""INSERT INTO wokker_vendor_reviews.binding(singleton,revision,owner_id,chat_id,topic_id,
              topic_link,interval_minutes,vendor_enabled,maps_enabled,test_state,test_receipt,tested_at,enabled_at)
              VALUES(true,%s,%s,-1001234567890,8,'synthetic',15,true,true,'sent',1,NOW(),NOW()-INTERVAL '1 hour')""",(bind,own))
            for source in ("vendor","maps"):
                cur.execute("INSERT INTO wokker_vendor_reviews.source_status(source,binding_revision,epoch,enabled_at) VALUES(%s,%s,%s,NOW()-INTERVAL '1 hour')",
                    (source,bind,str(uuid4())))
            for k,card in MAPS.items():
                cur.execute("INSERT INTO wokker_vendor_reviews.map_cards VALUES(%s,%s,%s)",(k,card,"https://yandex.com/maps/org/synthetic/"+card+"/reviews/"))
        @contextmanager
        def pool():
            db=psycopg2.connect(DSN)
            try:
                with db:yield db
            finally:db.close()
        monkeypatch.setattr(a,"get_conn",pool)
        for flag in ("WOKKER_YANDEX_COLLECTOR_ENABLED","WOKKER_VENDOR_REVIEW_ADMIN","WOKKER_VENDOR_REVIEW_SEND","WOKKER_VENDOR_REVIEW_AGGREGATE","WOKKER_YANDEX_RATINGS_ADMIN"):
            monkeypatch.setenv(flag,"1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","11")
        monkeypatch.setenv("WOKKER_YANDEX_RATINGS_OWNER_ID","11")
        never=Mock(side_effect=AssertionError("collector must never send"))
        monkeypatch.setattr(v,"api",never)
        monkeypatch.setattr(r,"api",never)
        with pytest.raises(PermissionError):a.manage("other_session",own,"mint",{"scope":"vendor_ratings","ttl_days":1})
        def mint(scope):
            item=a.manage(session,own,"mint",{"scope":scope,"ttl_days":1})
            assert item["restaurant_count"]==15
            prefix,token=item["authorization"].split(" ")
            assert prefix=="WokkerCollector"
            return token.split(".")
        minted={}
        for scope in c.SCOPES:
            ident,secret=mint(scope);minted[scope]=(ident,secret)
            p=payload(scope,datetime.now(timezone.utc))
            result,status=a.ingest(ident,secret,scope,p)
            assert status==200 and result=={"accepted":True,"count":15,"replayed":False}
            result,status=a.ingest(ident,secret,scope,p)
            assert status==200 and result["replayed"] is True
        listed=a.manage(session,own,"list",{})
        assert len(listed["credentials"])==5 and "token_digest" not in repr(listed) and "authorization" not in repr(listed)
        ident,secret=minted["vendor_ratings"]
        with pytest.raises(a.Reject):a.ingest(ident,"B"*43,"vendor_ratings",payload("vendor_ratings"))
        with pytest.raises(a.Reject):a.ingest(ident,secret,"maps_ratings",payload("maps_ratings"))
        with conn,conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM wokker_vendor_reviews.seen WHERE state='baseline'")
            assert cur.fetchone()[0]==30
            cur.execute("SELECT COUNT(*) FROM wokker_vendor_reviews.seen WHERE state='pending'")
            assert cur.fetchone()[0]==0
            cur.execute("SELECT COUNT(*) FROM wokker_yandex_ratings.snapshot")
            assert cur.fetchone()[0]==2
            cur.execute("SELECT COALESCE(SUM(all_count),0) FROM wokker_vendor_reviews.daily_counts")
            assert cur.fetchone()[0]==15
            cur.execute("UPDATE wokker_yandex_collector.credential SET last_attempted_at=NOW()-INTERVAL '30 seconds' WHERE credential_id=%s",(ident,))
            cur.execute("SELECT token_digest FROM wokker_yandex_collector.credential WHERE credential_id=%s",(ident,))
            assert cur.fetchone()[0]!=secret
        invalid=payload("vendor_ratings",datetime.now(timezone.utc))
        invalid["coverage"].pop()
        assert a.ingest(ident,secret,"vendor_ratings",invalid)[1]==409
        with pytest.raises(a.RateLimit):a.ingest(ident,secret,"vendor_ratings",invalid)
        with conn,conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM wokker_yandex_ratings.snapshot")
            assert cur.fetchone()[0]==2
        newer_id,newer_secret=mint("vendor_ratings")
        with pytest.raises(a.Reject):a.ingest(ident,secret,"vendor_ratings",payload("vendor_ratings"))
        assert a.manage(session,own,"revoke",{"credential_id":newer_id})=={"revoked":True}
        with pytest.raises(a.Reject):a.ingest(newer_id,newer_secret,"vendor_ratings",payload("vendor_ratings"))
        expired_id,expired_secret=mint("vendor_ratings")
        with conn,conn.cursor() as cur:
            cur.execute("UPDATE wokker_yandex_collector.credential SET issued_at=NOW()-INTERVAL '2 days',expires_at=NOW()-INTERVAL '1 day' WHERE credential_id=%s",(expired_id,))
        with pytest.raises(a.Reject):a.ingest(expired_id,expired_secret,"vendor_ratings",payload("vendor_ratings"))
        next_id,next_secret=mint("vendor_ratings")
        with conn,conn.cursor() as cur:cur.execute("INSERT INTO public.restaurants VALUES('new','new','open')")
        with pytest.raises(a.Reject):a.ingest(next_id,next_secret,"vendor_ratings",payload("vendor_ratings"))
        with conn,conn.cursor() as cur:
            cur.execute("DELETE FROM public.restaurants WHERE key='new'")
            cur.execute("UPDATE public.users SET is_fired=true WHERE user_id=11")
        with pytest.raises(PermissionError):a.ingest(next_id,next_secret,"vendor_ratings",payload("vendor_ratings"))
        never.assert_not_called()
    finally:
        conn.close()


def test_forwarded_tls_requires_exact_verified_peer(monkeypatch):
    from types import SimpleNamespace
    from multidict import CIMultiDict
    transport=Mock()
    transport.get_extra_info.return_value=("192.0.2.10",443)
    req=SimpleNamespace(host=a.PORTAL_HOST,secure=False,transport=transport,headers=CIMultiDict({"X-Forwarded-Proto":"https"}))
    monkeypatch.delenv("WOKKER_COLLECTOR_TLS_PROXY_IPS",raising=False)
    assert not a.transport_secure(req)
    monkeypatch.setenv("WOKKER_COLLECTOR_TLS_PROXY_IPS","192.0.2.10")
    assert a.transport_secure(req)
    req.headers.add("X-Forwarded-Proto","https")
    assert not a.transport_secure(req)
    req.secure=True
    assert a.transport_secure(req)
    req.host="other.invalid"
    assert not a.transport_secure(req)
