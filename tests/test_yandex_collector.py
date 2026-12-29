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


@pytest.mark.parametrize("current,legacy,v2,expected",[
    (None,None,"1",False),
    ("1",None,"1",True),
    (None,"1","1",True),
    ("1","1","1",True),
    ("0",None,"1",False),
    (None,"0","1",False),
    ("0","0","1",False),
    ("1","0","1",False),
    ("0","1","1",False),
    ("1","","1",False),
    ("","1","1",False),
    ("true",None,"1",False),
    (None,"true","1",False),
    ("1",None,None,False),
    (None,"1","0",False),
])
def test_territory_cutover_flag_alias(monkeypatch,current,legacy,v2,expected):
    from utils import vendor_observation_territories as territorial
    for name,value in ((territorial.CUTOVER_FLAG,current),
                       (territorial.LEGACY_CUTOVER_FLAG,legacy),
                       (territorial.FLAG,v2)):
        if value is None:monkeypatch.delenv(name,raising=False)
        else:monkeypatch.setenv(name,value)
    assert territorial.cutover_enabled() is expected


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
@pytest.mark.parametrize("quarantine_case",["dispose","starting_baseline","starting_baseline_growth","starting_baseline_group_shift","rollover","auto_rollover","stale_refresh","stale_refresh_late","missing_deferred","ordinary_quarantine","auto_terminal_unknown","checking_alignment","attempt_hold_stale","attempt_hold_late","presend_lock","postsend_lock",True,False])
def test_scoped_tokens_actual_snapshot_replay_revocation_and_owner(monkeypatch,tmp_path,quarantine_case):
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="yandex_collector_test"
    now=datetime.now(timezone.utc)
    own=11;session="owner_synthetic_session"
    try:
        with conn,conn.cursor() as cur:
            cur.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text,full_name text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES(11,true,false,'Админ'),(12,true,false,'Админ');
            INSERT INTO public.web_sessions VALUES('owner_synthetic_session',11,NOW()),('other_session',12,NOW());""")
            cur.execute("CREATE SCHEMA wokker_yandex_acl")
            cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/wokker-yandex-dedicated.sql").read_text().split("-- BEGIN GUARDS: disposable PostgreSQL tests execute these definitions only.\n",1)[1].split("-- END GUARDS",1)[0])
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
        monkeypatch.setattr(v,"get_conn",pool)
        for flag in ("WOKKER_YANDEX_COLLECTOR_ENABLED","WOKKER_VENDOR_REVIEW_ADMIN","WOKKER_VENDOR_REVIEW_SEND","WOKKER_VENDOR_REVIEW_AGGREGATE","WOKKER_YANDEX_RATINGS_ADMIN","WOKKER_VENDOR_REVIEW_IDS_VERIFIED","WOKKER_MAPS_REVIEW_SHARE_VERIFIED"):
            monkeypatch.setenv(flag,"1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","11")
        monkeypatch.setenv("WOKKER_YANDEX_RATINGS_OWNER_ID","11")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_PROOF_GENERATION",str(uuid4()))
        monkeypatch.setenv("WOKKER_MAPS_REVIEW_PROOF_GENERATION",str(uuid4()))
        # Real PostgreSQL: same shared topic's selected territory controls the
        # separate live order-observation transport, not its collection scope.
        from utils import vendor_observation_transport as obs
        from utils.vendor_visible_robot import pack_observation
        import hashlib
        with conn,conn.cursor() as cur:
            ddl=(ROOT/"docs/sql/wokker-vendor-observation-transport.sql").read_text()
            cur.execute(ddl[ddl.index("CREATE TABLE wokker_vendor_reviews.order_observation_feed"):ddl.index("ALTER TABLE wokker_vendor_reviews.order_observation_feed")])
            cur.execute("UPDATE public.restaurants SET territory_manager_id=11 WHERE key IN ('point0','point2')")
            cur.execute("UPDATE public.restaurants SET territory_manager_id=12 WHERE key='point1'")
        t=now.astimezone(v.MOSCOW).replace(hour=12,minute=0,second=0,microsecond=0).astimezone(timezone.utc)
        d=t.astimezone(v.MOSCOW).date()
        prefix=d.strftime("%y%m%d")
        def raw_observation(n,point,rating=5):
            return {"order":f"Заказ № {prefix}-{n:07d}","address":VENDOR[point],"day":"Сегодня","rating":rating}
        def full(rows,offset):
            stamp=t+timedelta(seconds=offset)
            return pack_observation(VENDOR,rows,len(rows),stamp,d-timedelta(days=1),d),stamp
        first=[raw_observation(1,"point0")]
        second=first+[raw_observation(2,"point0",2),raw_observation(3,"point1",5)]
        with monkeypatch.context() as m:
            m.setattr(obs,"get_conn",pool)
            m.delenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED")
            for flag in ("WOKKER_VENDOR_OBSERVATION_ENABLED","WOKKER_VENDOR_OBSERVATION_SOURCE_ALLOWED","WOKKER_VENDOR_OBSERVATION_SEND"):
                m.setenv(flag,"1")
            token="A"*43
            header="WokkerVendorObservation "+token
            for key,value in {"GENERATION":str(uuid4()),"BINDING":bind,"MAPPING":rev,
                "TOKEN_SHA256":hashlib.sha256(token.encode()).hexdigest(),"HMAC_KEY":"72"*32}.items():
                m.setenv("WOKKER_VENDOR_OBSERVATION_"+key,value)
            client=Mock()
            sender=Mock(return_value=101)
            m.setattr(v,"api",lambda:client)
            m.setattr(v,"verify_group",Mock())
            m.setattr(v,"send",sender)
            with pytest.raises(obs.Reject):obs.ingest(header,*full(first,0))
            with conn,conn.cursor() as cur:
                cur.execute("""INSERT INTO wokker_yandex_ratings.binding(schedule_id,revision,owner_id,territory_id,
                    chat_id,topic_id,topic_link,daily_time,weekdays,overview_periods,test_state)
                    VALUES(%s,%s,11,11,-1001234567890,8,'synthetic','15:00',ARRAY[0],'{}','sent')""",
                    (str(uuid4()),str(uuid4())))
            scope=v.action(session,own,"read",{})["observation_delivery_territory"]
            assert scope["ready"] and scope["territory_id"]=="11"
            assert {p["key"] for p in scope["points"]}=={"point0","point2"}
            def readiness():
                return v.action(session,own,"read",{"observation_readiness":True})["observation_readiness"]
            with pytest.raises(PermissionError):v.action("other_session",own,"read",{"observation_readiness":True})
            with pytest.raises(ValueError):v.action(session,own,"read",{"observation_readiness":1})
            m.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
            empty=readiness()
            assert empty["schema_ready"] and empty["context_ready"] and empty["runtime_flags_ready"]
            assert empty["feed_present"] is False and empty["seen"]==empty["pending"]==empty["uncertain"]==0
            assert empty["baseline_candidate"] and not empty["monotonic_candidate"]
            # Structural diagnostic works with source permission OFF without
            # altering any flags or pretending the worker may run.
            m.delenv("WOKKER_VENDOR_OBSERVATION_SOURCE_ALLOWED")
            off=readiness()
            assert off["baseline_candidate"] and not off["source_flags_enabled"] and not off["runtime_flags_ready"]
            m.setenv("WOKKER_VENDOR_OBSERVATION_SOURCE_ALLOWED","1")
            # Legacy observation identities are separate; historical claims
            # must be visible only as counts and never touched by diagnostics.
            with conn,conn.cursor() as cur:
                cur.execute("SELECT epoch FROM wokker_vendor_reviews.source_status WHERE source='vendor'")
                epoch=cur.fetchone()[0]
                cur.execute("""INSERT INTO wokker_vendor_reviews.seen(source,source_hash,revision,source_epoch,first_seen,
                    source_date,restaurant_key,rating,issue,state,receipt)
                    VALUES('vendor',%s,%s,%s,NOW(),%s,'point0',5,'tasty','sent',101)""",
                    ("f"*64,bind,epoch,d))
            historical=readiness()
            assert historical["legacy_seen"]==historical["legacy_sent"]==1 and historical["seen"]==0
            assert historical["baseline_candidate"]
            # The actual diagnostic output is a fixed set of scalar counts/
            # booleans; never render any owner ID, scope hash or order.
            assert all(value is None or type(value) in (bool,int) for value in historical.values())
            assert "f"*64 not in repr(historical) and bind not in repr(historical)
            # Loopback mTLS -> actual existing PostgreSQL ingest transaction
            # -> immutable transfer ACK. Test provider access stays mocked;
            # this path must not use the send flag or notification API.
            from tests.vendor_reverse_snapshot_fixture import certificates,client_context,serve,Source
            from utils import vendor_reverse_snapshot as wire
            pki=certificates(tmp_path/"reverse-pki")
            pins=obs.config()[:3]
            m.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")

            def state_counts():
                with pool() as db,db.cursor() as cur:
                    cur.execute("SELECT state,count(*) FROM wokker_vendor_reviews.order_observation_seen GROUP BY state")
                    return dict(cur.fetchall())

            def batch(label,rows,offset):
                observation,stamp=full(rows,offset)
                raw=wire.envelope(pins,observation)
                source=Source(tmp_path/(label+".sqlite"),raw)
                if label=="baseline":
                    return source,stamp,lambda data,p:obs.ingest_pull_baseline(header,data,p,lambda:True,stamp)
                return source,stamp,lambda data,p:obs.ingest_pull(header,data,p,stamp)

            @contextmanager
            def rollback_pool():
                # Real transaction writes are forced to roll back on context
                # exit, i.e. after ingest prepared an accepted result.
                db=psycopg2.connect(DSN)
                try:
                    with db:
                        yield db
                        raise RuntimeError("forced fixture commit failure")
                finally:db.close()

            base,stamp,accept=batch("baseline",first,0)
            with serve(pki,base) as server:
                client=wire.FixtureClient(server.server_port,client_context(pki))
                # A failed DB commit leaves neither feed/seen rows nor ACK.
                with m.context() as failed:
                    failed.setattr(obs,"get_conn",rollback_pool)
                    with pytest.raises(wire.PullError,match="ingest_unconfirmed"):
                        wire.pull_once(client,pins,accept)
                assert state_counts()=={} and not base.acknowledged()
                # Consent/config can drift during ingest. Even a prepared
                # baseline then rolls back before the receiver returns ACK.
                drift=Mock(side_effect=[True,False])
                with pytest.raises(wire.PullError,match="ingest_unconfirmed"):
                    wire.pull_once(client,pins,lambda data,p:obs.ingest_pull_baseline(header,data,p,drift,stamp))
                assert state_counts()=={} and not base.acknowledged()
                with pool() as db,db.cursor() as cur:
                    cur.execute("SELECT COUNT(*) FROM wokker_vendor_reviews.order_observation_feed")
                    assert cur.fetchone()[0]==0
                # A lost response AFTER the source's durable ACK must not
                # reopen the baseline after source/client restart.
                server.drop_after_ack=True
                with pytest.raises(wire.PullError):
                    wire.pull_once(client,pins,accept)
                assert base.acknowledged() and state_counts()=={"baseline":1}
            with serve(pki,Source(base.path,base.body)) as server:
                client=wire.FixtureClient(server.server_port,client_context(pki))
                assert wire.pull_once(client,pins,accept)=={"state":"empty"}
            # Existing ingress API must still reject equal timestamps.
            with pytest.raises(obs.Reject):obs.ingest(header,*full(first,0))
            same,stamp=full(first,0)
            assert obs.ingest_pull_baseline(header,same,pins,lambda:True,stamp)=={"state":"accepted"}
            with pool() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
                actual=obs.readiness_locked(cur,own,stamp)
            assert actual["feed_present"] and actual["pins_match"] and actual["seen"]==1
            assert actual["baseline_replay_candidate"] and actual["monotonic_candidate"] and not actual["baseline_candidate"]
            m.setenv("WOKKER_VENDOR_OBSERVATION_HMAC_KEY","73"*32)
            wrong=readiness()
            assert wrong["context_ready"] and wrong["pins_match"] is False and not wrong["monotonic_candidate"]
            m.setenv("WOKKER_VENDOR_OBSERVATION_HMAC_KEY","72"*32)
            with conn,conn.cursor() as cur:
                cur.execute("UPDATE wokker_vendor_reviews.order_observation_feed SET owner_id=12 WHERE singleton")
            mismatch=readiness()
            assert mismatch["feed_present"] and mismatch["pins_match"] is False and mismatch["seen"] is None
            with conn,conn.cursor() as cur:
                cur.execute("UPDATE wokker_vendor_reviews.order_observation_feed SET owner_id=11 WHERE singleton")
                cur.execute("SELECT receipt,state FROM wokker_vendor_reviews.seen WHERE source='vendor' AND source_hash=%s",("f"*64,))
                assert cur.fetchone()==(101,'sent')
                # Remove only this disposable test fixture row before the
                # existing legacy-receiver tests that assert exact counts.
                cur.execute("DELETE FROM wokker_vendor_reviews.seen WHERE source='vendor' AND source_hash=%s",("f"*64,))
            m.setenv("WOKKER_VENDOR_OBSERVATION_SEND","1")
            with pytest.raises(obs.Reject):obs.ingest_pull_baseline(header,same,pins,lambda:True,stamp)
            m.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")

            # An unseen yesterday-group row is history, not a notification.
            second=second+[dict(raw_observation(6,"point2",1),day="Вчера")]
            fresh,stamp,accept=batch("new",second,30)
            newer,stamp=full(second,30)
            # The shipped startup worker may only establish the first
            # baseline (or ACK its exact replay). It cannot arm a queue.
            with pytest.raises(obs.Reject):obs.ingest_pull_baseline(header,newer,pins,lambda:True,stamp)
            assert state_counts()=={"baseline":1}
            with serve(pki,fresh) as server:
                server.drop_before_ack=True
                client=wire.FixtureClient(server.server_port,client_context(pki))
                with pytest.raises(wire.PullError):
                    wire.pull_once(client,pins,accept)
                assert not fresh.acknowledged()
                # DB committed even though transport failed before ACK. Only
                # permitted current-day new-order observation is pending.
                assert state_counts()=={"baseline":3,"pending":1}
            with pool() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
                waiting=obs.readiness_locked(cur,own,stamp)
            assert waiting["pending"]==1 and not waiting["monotonic_candidate"] and not waiting["baseline_candidate"]
            # Both source and client objects restart; exact visible normalized
            # snapshot replays as accepted without another queue insert.
            restarted=Source(fresh.path,fresh.body)
            with serve(pki,restarted) as server:
                client=wire.FixtureClient(server.server_port,client_context(pki))
                assert wire.pull_once(client,pins,accept)=={"state":"accepted"}
                assert restarted.acknowledged() and state_counts()=={"baseline":3,"pending":1}
            with serve(pki,Source(fresh.path,fresh.body)) as server:
                client=wire.FixtureClient(server.server_port,client_context(pki))
                assert wire.pull_once(client,pins,accept)=={"state":"empty"}

            # Exact current replay requires same pins, complete scope and
            # normalized rows; old history or owner drift cannot ACK.
            current,stamp=full(second,30)
            changed=copy.deepcopy(current);changed["rows"][0]["rating"]=4
            with pytest.raises(obs.Reject):obs.ingest_pull(header,changed,pins,stamp)
            incomplete=copy.deepcopy(current);incomplete["complete"]=False
            with pytest.raises(ValueError):obs.ingest_pull(header,incomplete,pins,stamp)
            wrong_scope=copy.deepcopy(current);wrong_scope["point_scope"].pop("point0")
            with pytest.raises(ValueError):obs.ingest_pull(header,wrong_scope,pins,stamp)
            with pytest.raises(obs.Reject):obs.ingest_pull(header,current,(str(uuid4()),*pins[1:]),stamp)
            earlier,old_stamp=full(first,0)
            with pytest.raises(obs.Reject):obs.ingest_pull(header,earlier,pins,old_stamp)
            m.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","12")
            with pytest.raises(obs.Reject):obs.ingest_pull(header,current,pins,stamp)
            m.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","11")
            assert state_counts()=={"baseline":3,"pending":1} and sender.call_count==0
            m.setenv("WOKKER_VENDOR_OBSERVATION_SEND","1")
            pending=obs.next_pending(header,t+timedelta(seconds=31))
            assert pending["state"]=="ready" and pending["restaurant_key"]=="point0"
            send_body={k:v for k,v in pending.items() if k!="state"}|{"comment":"Том ям холодный <проверить>"}
            with pytest.raises(obs.Reject):obs.dispatch(header,dict(send_body,restaurant_key="point1"),t+timedelta(seconds=31))
            assert obs.dispatch(header,send_body,t+timedelta(seconds=31))=={"state":"sent"}
            assert obs.next_pending(header,t+timedelta(seconds=32))=={"state":"empty"}
            with pytest.raises(obs.Reject):obs.dispatch(header,send_body,t+timedelta(seconds=32))
            assert sender.call_count==1 and "point0" in sender.call_args.args[3]
            assert "point1" not in sender.call_args.args[3]
            assert "Том ям холодный &lt;проверить&gt;" in sender.call_args.args[3]
            third=second+[raw_observation(4,"point0")]
            assert obs.ingest(header,*full(third,60))["queued"]==1
            pending2=obs.next_pending(header,t+timedelta(seconds=60))
            body2={k:v for k,v in pending2.items() if k!="state"}|{"comment":None}
            with conn,conn.cursor() as cur:
                cur.execute("UPDATE public.restaurants SET territory_manager_id=12 WHERE key='point0'")
            assert obs.dispatch(header,body2,t+timedelta(seconds=61))=={"state":"suppressed"}
            assert sender.call_count==1
            fourth=third+[raw_observation(5,"point2",5)]
            assert obs.ingest(header,*full(fourth,90))["queued"]==1
            pending3=obs.next_pending(header,t+timedelta(seconds=91))
            body3={k:v for k,v in pending3.items() if k!="state"}|{"comment":None}
            assert obs.dispatch(header,body3,t+timedelta(seconds=91))=={"state":"sent"}
            assert sender.call_count==2 and "Комментарий гостя" not in sender.call_args.args[3]
            # Existing feed rollover: two durable pending orders, existing sent
            # claims, exactly verified visible old-day observations. Real PG,
            # same owner route, real mTLS GET, and mocked Telegram only.
            from utils import vendor_reverse_snapshot_review as review
            from utils import vendor_reverse_snapshot_worker as worker
            fifth=fourth+[raw_observation(10,"point2",2),raw_observation(11,"point2")]
            assert obs.ingest(header,*full(fifth,120))["queued"]==2
            old_counts=state_counts()
            assert old_counts["pending"]==2 and old_counts["sent"]==2
            roll_at=t.astimezone(v.MOSCOW).replace(hour=0,minute=1)+timedelta(days=1)
            roll_at=roll_at.astimezone(timezone.utc)
            new_day=roll_at.astimezone(v.MOSCOW).date()
            rolled=[dict(x,day="Вчера") for x in fifth if x["day"]=="Сегодня"]+[
                {"order":f"Заказ № {new_day.strftime('%y%m%d')}-0000008","address":VENDOR["point2"],"day":"Сегодня","rating":5},
                dict(raw_observation(9,"point2"),day="Вчера")]
            proof=pack_observation(VENDOR,rolled,len(rolled),roll_at,d,new_day)
            batch=wire.parse(wire.envelope(pins,proof),pins)
            with m.context() as cut:
                cut.setenv(worker.PREFIX+"REVIEW_ENABLED","1")
                cut.setenv(worker.PREFIX+"RECOVERY_ALLOWED","1")
                authorize=lambda:True
                def before():
                    return review.preview(header,session,own,batch,authorize,roll_at)
                def attestation(decision,state="absent",comment=None):
                    return {"decision_digest":decision["decision_digest"],"candidate":decision["candidate"],"state":state,"comment":comment}
                on=before()
                assert on["pending_recoverable"]==2 and not on["recover_ready"] and not on["rollover_ready"]
                assert on["unseen_current_potentially_eligible"]==1 and on["unseen_previous"]==1 and on["new_to_send"]==0
                assert state_counts()==old_counts and sender.call_count==2
                cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
                decision=before()
                assert decision["recover_ready"] and decision["pending_recoverable"]==2 and not decision["rollover_ready"]
                assert decision["pending_age_expired"]==0 and not decision["disposition_ready"]
                cut.setenv(worker.PREFIX+"DISPOSITION_ALLOWED","1")
                too_young=before()
                assert not too_young["disposition_ready"]
                with pytest.raises(obs.Reject):review.dispose_expired(header,session,own,batch,too_young["decision_digest"],authorize,roll_at)
                cut.delenv(worker.PREFIX+"DISPOSITION_ALLOWED")
                assert set(decision["candidate"])=={"restaurant_key","order_number","rating","display_day"}
                for invalid in (None,attestation(decision,"unknown"),attestation(decision,"visible",""),attestation(decision,"absent","unexpected"),dict(attestation(decision),candidate=dict(decision["candidate"],rating=1)),dict(attestation(decision),decision_digest="0"*64)):
                    with pytest.raises(obs.Reject):review.recover_one(header,session,own,batch,decision["decision_digest"],authorize,roll_at,comment_proof=invalid)
                assert state_counts()==old_counts and sender.call_count==2
                assert on["decision_digest"]!=decision["decision_digest"]
                with pytest.raises(obs.Reject):review.commit(header,session,own,batch,decision["decision_digest"],authorize,roll_at)
                with pytest.raises(obs.Reject):obs.ingest(header,proof,roll_at)
                with pytest.raises(PermissionError):review.preview(header,"other_session",own,batch,authorize,roll_at)
                with pytest.raises(obs.Reject):review.recover_one(header,session,own,batch,"0"*64,authorize,roll_at)
                with pytest.raises(ValueError):review.preview(header,session,own,batch,authorize,roll_at+timedelta(minutes=11))
                changed=copy.deepcopy(proof);changed["rows"][5]["rating"]=4
                missing=copy.deepcopy(proof);missing["rows"].pop(5);missing["visible_total"]-=1
                for changed_proof,field in ((changed,"pending_changed"),(missing,"pending_missing")):
                    other=wire.parse(wire.envelope(pins,changed_proof),pins)
                    blocked=review.preview(header,session,own,other,authorize,roll_at)
                    assert blocked[field]==1 and blocked["pending_recoverable"]==1
                    with pytest.raises(obs.Reject):review.recover_one(header,session,own,other,decision["decision_digest"],authorize,roll_at)
                assert state_counts()==old_counts and sender.call_count==2
                # Actual owner action dispatch and read entry points, not a
                # test-only ingress. Exact receiver config preserved except
                # loopback fixture endpoint/certs and deterministic clock.
                source=Source(tmp_path/"rollover.sqlite",wire.envelope(pins,proof))
                for name,file in {"SERVER_CA_PEM":"server-ca.crt","CLIENT_CERT_PEM":"client.crt","CLIENT_KEY_PEM":"client.key"}.items():
                    cut.setenv(worker.PREFIX+name,(pki/file).read_text())
                cut.setenv(worker.PREFIX+"TOKEN",token)
                cut.setattr(review,"_now",lambda:roll_at)
                wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",roll_at+timedelta(minutes=5),pins,b"test")
                cut.setattr(worker,"config",lambda *a,**kw:wire_cfg)
                with serve(pki,source) as server:
                    cut.setattr(worker,"PORT",server.server_port)
                    response=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                    assert response==decision and server.acks==0
                    with pytest.raises(PermissionError):v.action("other_session",own,"read",{"rollover_preview":True})
                    for count in (1,0):
                        with pytest.raises(v.Conflict):v.action(session,own,"dispatch",{"rollover_decision":response["decision_digest"],"confirm":"recover_one_pending"})
                        body={"rollover_decision":response["decision_digest"],"confirm":"recover_one_pending_visible_comment",
                              "comment_proof":attestation(response,"visible","Синтетический комментарий <тест>") if count==1 else attestation(response)}
                        assert v.action(session,own,"dispatch",body)=={"state":"sent"}
                        if count==1:assert "Синтетический комментарий &lt;тест&gt;" in repr(sender.call_args)
                        else:assert "Комментарий гостя" not in repr(sender.call_args)
                        assert state_counts().get("pending",0)==count
                        with pytest.raises(v.Conflict):v.action(session,own,"dispatch",body)
                        response=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                    assert sender.call_count==4 and response["rollover_ready"] and server.acks==0
                    assert response["sent_preserved"]==4 and response["new_silent_baseline"]==2
                    server.drop_before_ack=True
                    with pytest.raises(v.Conflict):v.action(session,own,"snapshot",{"rollover_decision":response["decision_digest"],"confirm":"transfer_silent_baseline"})
                    assert state_counts().get("sent")==4 and state_counts().get("pending",0)==0 and not source.acknowledged()
                with serve(pki,Source(source.path,source.body)) as restarted:
                    cut.setattr(worker,"PORT",restarted.server_port)
                    replay=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                    assert replay["exact_replay"] and replay["rollover_ready"]
                    assert v.action(session,own,"snapshot",{"rollover_decision":replay["decision_digest"],"confirm":"transfer_silent_baseline"})=={"state":"baseline_acknowledged"}
                    assert source.acknowledged()
                assert sender.call_count==4 and state_counts().get("sent")==4
            # No additional sender call after cutover, old feed identity is
            # preserved and old snapshot remains stale.
            with pytest.raises(obs.Reject):obs.ingest(header,*full(fifth,120))
            # Explicit owner disposition uses a genuinely newer rolling window.
            # Two expired, no longer visible orders are NOT recovered or sent.
            stamp=roll_at+timedelta(seconds=30)
            late=rolled+[
                {"order":f"Заказ № {new_day.strftime('%y%m%d')}-0000020","address":VENDOR["point2"],"day":"Сегодня","rating":5},
                {"order":f"Заказ № {new_day.strftime('%y%m%d')}-0000021","address":VENDOR["point2"],"day":"Сегодня","rating":2}]
            assert obs.ingest(header,pack_observation(VENDOR,late,len(late),stamp,d,new_day),stamp)["queued"]==2
            def history():
                with pool() as db,db.cursor() as cur:
                    cur.execute("""SELECT observation_hash,restaurant_key,display_day,rating,first_seen,state,receipt,order_number
                        FROM wokker_vendor_reviews.order_observation_seen ORDER BY observation_hash""")
                    return {x[0]:x[1:] for x in cur.fetchall()}
            history_before=history()
            roll_at=roll_at+timedelta(days=2)
            new_day=roll_at.astimezone(v.MOSCOW).date()
            rolled=[{"order":f"Заказ № {new_day.strftime('%y%m%d')}-0000008",
                     "address":VENDOR["point2"],"day":"Сегодня","rating":5}]
            after_gap=pack_observation(VENDOR,rolled,len(rolled),roll_at,new_day-timedelta(days=1),new_day)
            expired_batch=wire.parse(wire.envelope(pins,after_gap),pins)
            with m.context() as cut:
                cut.setenv(worker.PREFIX+"REVIEW_ENABLED","1")
                cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
                cut.delenv(worker.PREFIX+"DISPOSITION_ALLOWED",raising=False)
                authorize=lambda:True
                off=review.preview(header,session,own,expired_batch,authorize,roll_at)
                assert off["pending_age_expired"]==2 and off["pending_missing"]==2
                assert not off["disposition_ready"] and not off["rollover_ready"]
                with pytest.raises(obs.Reject):review.dispose_expired(header,session,own,expired_batch,off["decision_digest"],authorize,roll_at)
                cut.setenv(worker.PREFIX+"DISPOSITION_ALLOWED","1")
                source=Source(tmp_path/"disposition.sqlite",wire.envelope(pins,after_gap))
                for name,file in {"SERVER_CA_PEM":"server-ca.crt","CLIENT_CERT_PEM":"client.crt","CLIENT_KEY_PEM":"client.key"}.items():
                    cut.setenv(worker.PREFIX+name,(pki/file).read_text())
                cut.setenv(worker.PREFIX+"TOKEN",token)
                cut.setattr(review,"_now",lambda:roll_at)
                wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",roll_at+timedelta(minutes=5),pins,b"test")
                cut.setattr(worker,"config",lambda *a,**kw:wire_cfg)
                with serve(pki,source) as server:
                    cut.setattr(worker,"PORT",server.server_port)
                    response=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                    assert response["disposition_ready"] and response["disposition_count"]==2
                    assert not response["recover_ready"] and not response["rollover_ready"]
                    body={"rollover_decision":response["decision_digest"],"confirm":"close_expired_without_send"}
                    with pytest.raises(PermissionError):v.action("other_session",own,"snapshot",body)
                    with pytest.raises(v.Conflict):v.action(session,own,"snapshot",dict(body,rollover_decision=off["decision_digest"]))
                    cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","1")
                    with pytest.raises(v.Conflict):v.action(session,own,"snapshot",body)
                    cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
                    assert history()==history_before
                    assert v.action(session,own,"snapshot",body)=={"state":"expired_closed_without_send","closed":2}
                    after=history()
                    assert after.keys()==history_before.keys()
                    for ident,record in history_before.items():
                        assert after[ident]==(record[:4]+("suppressed",None,None) if record[4]=="pending" else record)
                    assert sender.call_count==4 and not source.acknowledged() and server.acks==0
                    with pytest.raises(v.Conflict):v.action(session,own,"snapshot",body)
                    refreshed=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                    assert refreshed["rollover_ready"] and not refreshed["disposition_ready"] and refreshed["pending_total"]==0
                    assert v.action(session,own,"snapshot",{"rollover_decision":refreshed["decision_digest"],"confirm":"transfer_silent_baseline"})=={"state":"baseline_acknowledged"}
                    assert sender.call_count==4 and source.acknowledged()
                    finalized=history()
                    assert all(finalized[ident]==record for ident,record in after.items())
            d=new_day-timedelta(days=1)
            # Current-day owner-only continuation of the accepted silent base.
            # Two new territory orders, an excluded territory order and an
            # unseen yesterday-group order. No real source/provider access.
            stamp=roll_at+timedelta(seconds=30)
            def today_order(n,point,rating):
                return {"order":f"Заказ № {new_day.strftime('%y%m%d')}-{n:07d}",
                        "address":VENDOR[point],"day":"Сегодня","rating":rating}
            rolled=rolled+[today_order(13,"point2",2),today_order(14,"point2",5),
                           today_order(15,"point1",3),
                           {"order":f"Заказ № {d.strftime('%y%m%d')}-0000016",
                            "address":VENDOR["point2"],"day":"Вчера","rating":1}]
            current_obs=pack_observation(VENDOR,rolled,len(rolled),stamp,d,new_day)
            current_batch=wire.parse(wire.envelope(pins,current_obs),pins)
            with m.context() as cut:
                cut.setenv(worker.PREFIX+"REVIEW_ENABLED","1")
                cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
                cut.delenv(worker.PREFIX+"CURRENT_ALLOWED",raising=False)
                with pytest.raises(obs.Reject):review.preview(header,session,own,current_batch,lambda:True,stamp)
                cut.setenv(worker.PREFIX+"CURRENT_ALLOWED","1")
                source=Source(tmp_path/"current-day.sqlite",wire.envelope(pins,current_obs))
                for name,file in {"SERVER_CA_PEM":"server-ca.crt","CLIENT_CERT_PEM":"client.crt","CLIENT_KEY_PEM":"client.key"}.items():
                    cut.setenv(worker.PREFIX+name,(pki/file).read_text())
                cut.setenv(worker.PREFIX+"TOKEN",token)
                cut.setattr(review,"_now",lambda:stamp)
                wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",stamp+timedelta(minutes=5),pins,b"test")
                cut.setattr(worker,"config",lambda *a,**kw:wire_cfg)
                with serve(pki,source) as server:
                    cut.setattr(worker,"PORT",server.server_port)
                    response=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                    assert response["current_intake_ready"] and response["new_to_send"]==2
                    assert response["unseen_previous"]==1 and response["unseen_current"]==3
                    assert not response["rollover_ready"] and not response["current_send_ready"]
                    assert "candidate" not in response
                    stage={"rollover_decision":response["decision_digest"],"confirm":"stage_current_without_send"}
                    counts_before=state_counts()
                    with pytest.raises(PermissionError):v.action("other_session",own,"snapshot",stage)
                    with pytest.raises(v.Conflict):v.action(session,own,"snapshot",dict(stage,rollover_decision="0"*64))
                    cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","1")
                    with pytest.raises(v.Conflict):v.action(session,own,"snapshot",stage)
                    cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
                    assert state_counts()==counts_before and sender.call_count==4
                    assert v.action(session,own,"snapshot",stage)=={"state":"current_snapshot_staged"}
                    assert not source.acknowledged() and sender.call_count==4
                    assert state_counts()["pending"]==2
                    with pytest.raises(v.Conflict):v.action(session,own,"snapshot",stage)
                    response=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                    assert response["exact_replay"] and response["current_send_ready"]
                    assert response["pending_current_recoverable"]==2 and not response["recover_ready"]
                    assert not response["rollover_ready"]
                    with pytest.raises(v.Conflict):v.action(session,own,"snapshot",{"rollover_decision":response["decision_digest"],"confirm":"transfer_silent_baseline"})
                    seen_orders=set()
                    for remaining in (1,0):
                        assert response["candidate"]["restaurant_key"]=="point2"
                        seen_orders.add(response["candidate"]["order_number"])
                        body={"rollover_decision":response["decision_digest"],"confirm":"send_current_one_visible_comment",
                              "comment_proof":attestation(response,"visible","Новый <гость>") if remaining else attestation(response)}
                        with pytest.raises(v.Conflict):v.action(session,own,"dispatch",dict(body,comment_proof=attestation(response,"unknown")))
                        with pytest.raises(v.Conflict):v.action(session,own,"dispatch",dict(body,confirm="recover_one_pending_visible_comment"))
                        assert v.action(session,own,"dispatch",body)=={"state":"sent"}
                        if remaining:assert "Новый &lt;гость&gt;" in repr(sender.call_args)
                        else:assert "Комментарий гостя" not in repr(sender.call_args)
                        assert state_counts().get("pending",0)==remaining
                        with pytest.raises(v.Conflict):v.action(session,own,"dispatch",body)
                        assert server.acks==0
                        response=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                    assert seen_orders=={today_order(n,"point2",5)["order"].removeprefix("Заказ № ") for n in (13,14)}
                    assert sender.call_count==6 and response["rollover_ready"] and not response["current_send_ready"]
                    assert response["sent_preserved"]==6
                    assert v.action(session,own,"snapshot",{"rollover_decision":response["decision_digest"],"confirm":"transfer_silent_baseline"})=={"state":"baseline_acknowledged"}
                    assert source.acknowledged() and sender.call_count==6
            # V2: additive secondary territory; first binding/revision/history unchanged.
            from utils import vendor_observation_territories as territorial
            with conn,conn.cursor() as cur:
                ddl=(ROOT/"docs/sql/wokker-vendor-observation-territories.sql").read_text()
                cur.execute(ddl[ddl.index("CREATE TABLE wokker_vendor_reviews.order_observation_second_binding"):ddl.index("ALTER TABLE wokker_vendor_reviews.order_observation_second_binding")])
                cur.execute("SELECT revision,chat_id,topic_id FROM wokker_vendor_reviews.binding")
                old_binding=cur.fetchone()
                # Both test territories now partition the complete active registry.
                cur.execute("UPDATE public.restaurants SET territory_manager_id=11 WHERE key NOT IN ('point0','point1','point2')")
                ddl=(ROOT/"docs/sql/wokker-vendor-periodic-intake.sql").read_text()
                cur.execute(ddl[ddl.index("CREATE TABLE wokker_vendor_reviews.order_observation_auto_receipt"):ddl.index("ALTER TABLE wokker_vendor_reviews.order_observation_auto_receipt")])
            prior=history()
            with m.context() as cut:
                assert v.action(session,own,"territories",{"operation":"read"})=={"available":False}
                cut.setenv(territorial.FLAG,"1")
                cut.setenv("WOKKER_VENDOR_REVIEW_TEST","1")
                cut.setenv(worker.PREFIX+"REVIEW_ENABLED","1")
                cut.setenv(worker.PREFIX+"CURRENT_ALLOWED","1")
                cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
                cut.setattr(territorial,"_now",lambda:stamp+timedelta(seconds=1))
                state=v.action(session,own,"territories",{"operation":"read"})
                assert state["available"] and state["binding"] is None
                config2={"operation":"save","revision":None,"territory_id":"12","topic_link":"https://t.me/c/9876543210/9/10",
                         "complaint_enabled":True,"neutral_enabled":True,"praise_enabled":True,"confirm":True}
                with pytest.raises(PermissionError):v.action("other_session",own,"territories",config2)
                with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(config2,territory_id="11"))
                with pytest.raises(ValueError):v.action(session,own,"territories",dict(config2,topic_link="https://t.me/c/1234567890/8/10"))
                state=v.action(session,own,"territories",config2)
                b2=state["binding"]
                assert not b2["active"] and b2["valid"] and [x["key"] for x in b2["points"]]==["point0","point1"]
                op2=lambda op:{"operation":op,"revision":b2["revision"],"confirm":True}
                with pytest.raises(v.Conflict):v.action(session,own,"territories",op2("activate"))
                before_calls=sender.call_count
                assert v.action(session,own,"territories",op2("test"))["binding"]["test_state"]=="sent"
                assert sender.call_count==before_calls+1 and sender.call_args.args[1:3]==(-1009876543210,9)
                with pytest.raises(v.Conflict):v.action(session,own,"territories",op2("test"))
                assert v.action(session,own,"territories",op2("activate"))["binding"]["active"]
                assert history()==prior
                with cut.context() as off:
                    off.delenv(territorial.FLAG)
                    with pytest.raises(v.Conflict):
                        # Activated second route must not silently fall back.
                        with conn.cursor(cursor_factory=RealDictCursor) as cur:
                            _,primary,_,_,points=obs.locked_context(cur,obs.config())
                            territorial.routing(cur,primary,points)
                    conn.rollback()
                with conn,conn.cursor() as cur:
                    cur.execute("SELECT revision,chat_id,topic_id FROM wokker_vendor_reviews.binding")
                    assert cur.fetchone()==old_binding
                v2stamp=stamp+timedelta(seconds=20)
                v2rows=rolled+[today_order(21,"point2",2),today_order(22,"point1",5)]
                snap=pack_observation(VENDOR,v2rows,len(v2rows),v2stamp,d,new_day)
                # Actual periodic listener over mTLS, existing #649 owner controls.
                from utils import vendor_periodic_receiver as periodic,vendor_periodic_intake as auto
                from scripts import vendor_periodic_listener as periodic_listener
                from tests.test_vendor_periodic import directories as periodic_dirs,publish as periodic_publish,server as periodic_server
                periodic_root=tmp_path/"v2-periodic";periodic_root.mkdir()
                for name,file in {"SERVER_CA_PEM":"server-ca.crt","CLIENT_CERT_PEM":"client.crt","CLIENT_KEY_PEM":"client.key"}.items():
                    cut.setenv(periodic.PREFIX+name,(pki/file).read_text())
                cut.setenv(periodic.PREFIX+"TOKEN",token)
                cut.setenv(periodic.PREFIX+"TRANSPORT_ALLOWED","1")
                clock_ref=[v2stamp]
                cut.setattr(review,"_now",lambda:clock_ref[0])
                wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",v2stamp+timedelta(minutes=5),pins,b"test")
                cut.setattr(worker,"config",lambda *a,**kw:None)
                cut.setattr(periodic,"config",lambda *a,**kw:wire_cfg)
                cut.setattr(periodic.stage,"now",lambda:clock_ref[0])
                with periodic_dirs(periodic_root) as (source_fd,receipt_fd):
                    raw=periodic_publish(source_fd,pins,snap,v2stamp)
                    slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                            lambda stamp:(VENDOR,(pins,v2stamp+timedelta(hours=1),False,b"fixture")),lambda:clock_ref[0])
                    with periodic_server(pki,slot) as server:
                        cut.setattr(worker,"PORT",server.server_port)
                        health=v.action(session,own,"read",{"periodic_health":True})["periodic_health"]
                        assert health["state"]=="healthy" and health["last_success"]==v2stamp.isoformat()
                        assert "snapshot_sha256" not in health
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="disabled"
                        cut.setenv(auto.PREFIX+"AUTO_PREPARE","1")
                        with pytest.raises(auto.Blocked,match="source_permission_required"):
                            asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        cut.setenv(auto.PREFIX+"AUTO_PREPARE_SOURCE_ALLOWED","1")
                        cut.setenv(auto.PREFIX+"AUTO_PREPARE_BINDING",bind)
                        cut.setenv(auto.PREFIX+"AUTO_PREPARE_OWNER_ID",str(own))
                        with cut.context() as unsafe:
                            unsafe.setenv(auto.PREFIX+"AUTO_DISPATCH","1")
                            with pytest.raises(auto.Blocked,match="identity_and_comment"):
                                asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="prepared_waiting_comment"
                        assert state_counts()["pending"]==2 and sender.call_count==before_calls+1 and slot.acknowledged() is None
                        with pytest.raises(auto.Blocked,match="comment_attestation_pending"):
                            asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        status=v.action(session,own,"read",{"auto_intake_status":True})["auto_intake_status"]
                        assert status["pending"]==2 and status["state"]=="comment_attestation_pending" and status["automatic_review_dispatch"] is False
                        with pytest.raises(PermissionError):v.action("other_session",own,"read",{"auto_intake_status":True})
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT state,queued FROM wokker_vendor_reviews.order_observation_auto_receipt")
                            assert cur.fetchall()==[("prepared",2)]
                        # A newer staged snapshot doesn't overwrite the exact review lease.
                        clock_ref[0]=v2stamp+timedelta(seconds=15)
                        next_snap=pack_observation(VENDOR,v2rows,len(v2rows),clock_ref[0],d,new_day)
                        next_raw=periodic_publish(source_fd,pins,next_snap,clock_ref[0])
                        assert slot.get()==raw
                        with pytest.raises(auto.Blocked,match="comment_attestation_pending"):
                            asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        assert state_counts()["pending"]==2 and slot.acknowledged() is None
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",op2("disable"))
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE public.restaurants SET territory_manager_id=11 WHERE key='point1'")
                        with pytest.raises(v.Conflict):v.action(session,own,"read",{"rollover_preview":True})
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE public.restaurants SET territory_manager_id=12 WHERE key='point1'")
                        response=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                        found={}
                        for _ in range(2):
                            point=response["candidate"]["restaurant_key"]
                            expected=(-1001234567890,8) if point=="point2" else (-1009876543210,9)
                            assert (response["candidate_destination"]["chat_id"],response["candidate_destination"]["topic_id"])==expected
                            body={"rollover_decision":response["decision_digest"],"confirm":"send_current_one_visible_comment",
                                  "comment_proof":attestation(response,"visible","Отзыв 2 территории")}
                            assert v.action(session,own,"dispatch",body)=={"state":"sent"}
                            assert sender.call_args.args[1:3]==expected
                            found[point]=expected
                            with pytest.raises(v.Conflict):v.action(session,own,"dispatch",body)
                            response=v.action(session,own,"read",{"rollover_preview":True})["rollover_preview"]
                        assert set(found)=={"point2","point1"} and response["pending_total"]==0
                        # Lose the first ACK response after the real peer commits it.
                        original_exchange=worker._exchange
                        async def lose_ack(*args,**kwargs):
                            reply=await original_exchange(*args,**kwargs)
                            if args[3:5]==("POST",wire.ACK_PATH):raise wire.PullError("fixture_lost_ack")
                            return reply
                        with cut.context() as lost:
                            lost.setattr(worker,"_exchange",lose_ack)
                            with pytest.raises(wire.PullError,match="fixture_lost_ack"):
                                asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        assert slot.acknowledged()==hashlib.sha256(raw).hexdigest()
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT state FROM wokker_vendor_reviews.order_observation_auto_receipt")
                            assert cur.fetchone()[0]=="prepared"
                        # Peer now serves a newer snapshot; recover the exact older ACK,
                        # accept unchanged data silently, and ACK the new digest too.
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                        assert slot.acknowledged()==hashlib.sha256(next_raw).hexdigest()
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                        assert sender.call_count==before_calls+3
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT state,queued FROM wokker_vendor_reviews.order_observation_auto_receipt ORDER BY observed_at")
                            assert cur.fetchall()==[("acknowledged",2),("acknowledged",0)]
                        status=v.action(session,own,"read",{"auto_intake_status":True})["auto_intake_status"]
                        assert status["pending"]==status["uncertain"]==0 and status["last_acknowledged"] is not None
                        # Complete verified disappearance of one terminal sent row.
                        # The default stays strict; only the separate gate permits it.
                        from utils import vendor_visibility_tombstones as missing,vendor_order_standing_grant as standing
                        durable_before=history()
                        clock_ref[0]+=timedelta(seconds=15)
                        removed_rows=v2rows[:-1]
                        removed=pack_observation(VENDOR,removed_rows,len(removed_rows),clock_ref[0],d,new_day)
                        removed_raw=periodic_publish(source_fd,pins,removed,clock_ref[0])
                        with pytest.raises(auto.Blocked,match="observation_changed"):
                            asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        assert history()==durable_before
                        with conn.cursor(cursor_factory=RealDictCursor) as cur:
                            cfg=obs.config();_,binding,_,names,points=obs.locked_context(cur,cfg)
                            route_sha=auto.route_digest(cur,cfg,binding,names,points)
                        conn.rollback()
                        # Standing partial mode uses the independent deferred table.
                        # This isolated fixture normally creates it later; supply the
                        # same schema here, then remove the empty test table again.
                        from utils import vendor_deferred_comment as lifecycle_deferred
                        with conn,conn.cursor() as cur:
                            ddl=(ROOT/"docs/sql/wokker-vendor-order-alert-claims.sql").read_text()
                            cur.execute(ddl[ddl.index("CREATE TABLE wokker_vendor_reviews.order_observation_alert_claim"):ddl.index("ALTER TABLE wokker_vendor_reviews.order_observation_alert_claim")])
                            ddl=(ROOT/"docs/sql/wokker-vendor-cutover-recovery.sql").read_text()
                            cur.execute(ddl[ddl.index("CREATE TABLE wokker_vendor_reviews.order_observation_cutover_recovery"):ddl.index("ALTER TABLE wokker_vendor_reviews.order_observation_cutover_recovery")])
                            ddl=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
                            cur.execute(ddl[ddl.index("CREATE TABLE "+lifecycle_deferred.TABLE):ddl.index("ALTER TABLE "+lifecycle_deferred.TABLE)])
                        standing_previous={n:os.environ.get(n) for n in (*standing.INCOMPATIBLE,standing.FLAG,standing.PREFIX+"PARTIAL_PROOF",standing.ROUTE_SHA,missing.FLAG)}
                        for n in standing.INCOMPATIBLE:cut.setenv(n,"0")
                        cut.setenv(standing.PREFIX+"PARTIAL_PROOF","1")
                        cut.setenv(standing.ROUTE_SHA,route_sha)
                        cut.setenv(standing.FLAG,"1")
                        cut.setenv(missing.FLAG,"1")
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                        assert slot.acknowledged()==hashlib.sha256(removed_raw).hexdigest()
                        assert history()==durable_before and sender.call_count==before_calls+3
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_seen WHERE visible")
                            assert cur.fetchone()[0]==len(removed_rows)
                        # Exact reappearance restores visibility but never queues a repeat.
                        clock_ref[0]+=timedelta(seconds=15)
                        restored=pack_observation(VENDOR,v2rows,len(v2rows),clock_ref[0],d,new_day)
                        restored_raw=periodic_publish(source_fd,pins,restored,clock_ref[0])
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                        assert slot.acknowledged()==hashlib.sha256(restored_raw).hexdigest()
                        assert history()==durable_before and sender.call_count==before_calls+3
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_seen WHERE visible")
                            assert cur.fetchone()[0]==len(v2rows)
                        for n,value in standing_previous.items():
                            if value is None:cut.delenv(n,raising=False)
                            else:cut.setenv(n,value)
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT count(*) FROM "+lifecycle_deferred.TABLE)
                            assert cur.fetchone()[0]==0
                            cur.execute("DROP TABLE "+lifecycle_deferred.TABLE)
                            for table in ("order_observation_cutover_claim","order_observation_cutover_recovery","order_observation_alert_claim"):
                                cur.execute("SELECT count(*) FROM wokker_vendor_reviews."+table)
                                assert cur.fetchone()[0]==0
                                cur.execute("DROP TABLE wokker_vendor_reviews."+table)
                        # A safe quiet rollover is automatically accepted only if no
                        # unseen current-day eligible order appears.
                        quiet_stamp=clock_ref[0]+timedelta(days=1)
                        quiet_day=quiet_stamp.astimezone(v.MOSCOW).date()
                        clock_ref[0]=quiet_stamp
                        rollover_rows=[dict(x,day="Вчера") for x in v2rows if x["day"]=="Сегодня"]
                        quiet=pack_observation(VENDOR,rollover_rows,len(rollover_rows),quiet_stamp,quiet_day-timedelta(days=1),quiet_day)
                        quiet_raw=periodic_publish(source_fd,pins,quiet,quiet_stamp)
                        # Synthetic config lease is explicitly renewed in the same scope.
                        slot.config=lambda stamp:(VENDOR,(pins,quiet_stamp+timedelta(days=2),False,b"fixture"))
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                        assert slot.acknowledged()==hashlib.sha256(quiet_raw).hexdigest()
                        assert sender.call_count==before_calls+3
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT kind,queued,state FROM wokker_vendor_reviews.order_observation_auto_receipt ORDER BY observed_at")
                            assert cur.fetchall()==[("current",2,"acknowledged"),("current",0,"acknowledged"),("current",0,"acknowledged"),("current",0,"acknowledged"),("rollover",0,"acknowledged")]
                        # If the next day contains an unseen eligible order, never
                        # hide it in an automatic quiet base or claim to know its publication.
                        ambig_stamp=quiet_stamp+timedelta(days=1);clock_ref[0]=ambig_stamp
                        ambig_day=ambig_stamp.astimezone(v.MOSCOW).date()
                        ambiguous=[{"order":f"Заказ № {ambig_day.strftime('%y%m%d')}-0000055","address":VENDOR["point2"],"day":"Сегодня","rating":5}]
                        ambig=pack_observation(VENDOR,ambiguous,1,ambig_stamp,ambig_day-timedelta(days=1),ambig_day)
                        periodic_publish(source_fd,pins,ambig,ambig_stamp)
                        with pytest.raises(auto.Blocked,match="rollover_requires_owner_review"):
                            asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        assert slot.acknowledged()==hashlib.sha256(quiet_raw).hexdigest()
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_auto_receipt")
                            assert cur.fetchone()[0]==5
                        clock_ref[0]=quiet_stamp
                        # Atomic second-territory activation from one real mTLS
                        # snapshot, independent from the prior auto intake.
                        assert not v.action(session,own,"territories",op2("disable"))["binding"]["active"]
                        cut.delenv(auto.PREFIX+"AUTO_PREPARE")
                        cut_stamp=quiet_stamp+timedelta(seconds=20)
                        clock_ref[0]=cut_stamp
                        def cut_order(n,point,rating,day=quiet_day):
                            return {"order":f"Заказ № {day.strftime('%y%m%d')}-{n:07d}",
                                    "address":VENDOR[point],"rating":rating,
                                    "day":"Сегодня" if day==quiet_day else "Вчера"}
                        extra=[cut_order(61,"point2",2),cut_order(62,"point1",5),
                               cut_order(63,"point1",3,quiet_day-timedelta(days=1))]
                        cut_rows=rollover_rows+extra
                        capture=pack_observation(VENDOR,cut_rows,len(cut_rows),cut_stamp,quiet_day-timedelta(days=1),quiet_day)
                        cut_raw=periodic_publish(source_fd,pins,capture,cut_stamp)
                        before_activation=history()
                        prior_receipt=slot.acknowledged()
                        preview_op={"operation":"preview_activation"}
                        cut.delenv(territorial.CUTOVER_FLAG,raising=False)
                        cut.delenv(territorial.LEGACY_CUTOVER_FLAG,raising=False)
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",preview_op)
                        cut.setenv(territorial.CUTOVER_FLAG,"1")
                        cut.setenv(territorial.LEGACY_CUTOVER_FLAG,"0")
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",preview_op)
                        cut.delenv(territorial.LEGACY_CUTOVER_FLAG)
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",op2("activate"))
                        with pytest.raises(PermissionError):v.action("other_session",own,"territories",preview_op)
                        activation=v.action(session,own,"territories",preview_op)
                        assert activation["activation_ready"] and activation["primary"]==activation["secondary"]==1
                        assert activation["previous_day_baseline"]==1 and activation["unseen_current"]==2
                        assert activation["pending_total"]==activation["uncertain"]==0 and history()==before_activation
                        assert sender.call_count==before_calls+3 and slot.acknowledged()==prior_receipt
                        commit_op={"operation":"activate_current","decision_digest":activation["decision_digest"],"confirm":True}
                        cut.setenv(territorial.LEGACY_CUTOVER_FLAG,"0")
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                        cut.delenv(territorial.LEGACY_CUTOVER_FLAG)
                        with pytest.raises(PermissionError):v.action("other_session",own,"territories",commit_op)
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit_op,decision_digest="0"*64))
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE "+territorial.TABLE+" SET praise_enabled=false WHERE singleton")
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE "+territorial.TABLE+" SET praise_enabled=true WHERE singleton")
                        original_bind=territorial.bind_claim
                        def fail_after_pin(cur,ident,route):
                            original_bind(cur,ident,route)
                            raise obs.Reject
                        with cut.context() as failed:
                            failed.setattr(territorial,"bind_claim",fail_after_pin)
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                        with cut.context() as missing_pin:
                            missing_pin.setattr(territorial,"bind_claim",lambda *a:None)
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                        assert history()==before_activation
                        assert not v.action(session,own,"territories",{"operation":"read"})["binding"]["active"]
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT count(*) FROM "+territorial.ROUTES)
                            assert cur.fetchone()[0]==2
                        outcome=v.action(session,own,"territories",commit_op)
                        assert outcome=={"state":"territory_activated_current_staged","primary":1,"secondary":1}
                        assert v.action(session,own,"territories",{"operation":"read"})["binding"]["active"]
                        assert state_counts()["pending"]==2 and all(history()[i]==old for i,old in before_activation.items())
                        assert sender.call_count==before_calls+3 and slot.acknowledged()==prior_receipt
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT activated_at,baseline_observed_at FROM "+territorial.TABLE)
                            assert cur.fetchone()==(cut_stamp,quiet_stamp)
                            cur.execute("SELECT count(*) FROM "+territorial.ROUTES)
                            assert cur.fetchone()[0]==4
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                        # Explicit one-time recovery of #654 pending; no owner
                        # self-attestation or manufactured #653 auto receipt.
                        from utils import vendor_order_alert_sender as alert_sender,vendor_order_alert_proof as alert_proof
                        from utils import vendor_cutover_recovery as drain,vendor_cutover_recovery_wire as drain_wire
                        with conn,conn.cursor() as cur:
                            ddl=(ROOT/"docs/sql/wokker-vendor-order-alert-claims.sql").read_text()
                            cur.execute(ddl[ddl.index("CREATE TABLE wokker_vendor_reviews.order_observation_alert_claim"):ddl.index("ALTER TABLE wokker_vendor_reviews.order_observation_alert_claim")])
                            ddl=(ROOT/"docs/sql/wokker-vendor-cutover-recovery.sql").read_text()
                            cur.execute(ddl[ddl.index("CREATE TABLE wokker_vendor_reviews.order_observation_cutover_recovery"):ddl.index("ALTER TABLE wokker_vendor_reviews.order_observation_cutover_recovery")])
                        epoch=str(uuid4());permit_end=cut_stamp+timedelta(hours=1)
                        wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",permit_end,pins,b"test-drain")
                        cut.setenv(alert_sender.PREFIX+"ORDER_SOURCE_OK","1")
                        cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch)
                        cut.setenv(alert_sender.PREFIX+"ORDER_FROM",(cut_stamp-timedelta(seconds=30)).isoformat())
                        cut.setenv(alert_sender.PREFIX+"ORDER_UNTIL",permit_end.isoformat())
                        op={"operation":"recovery_preview"}
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                        cut.setenv(drain.READ,"1")
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE "+territorial.TABLE+" SET baseline_observed_at=%s WHERE singleton",(cut_stamp,))
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE "+territorial.TABLE+" SET baseline_observed_at=%s WHERE singleton",(quiet_stamp,))
                        with pytest.raises(PermissionError):v.action("other_session",own,"territories",op)
                        reviewed=v.action(session,own,"territories",op)
                        assert reviewed["pending"]==2 and reviewed["primary"]==reviewed["secondary"]==1
                        read_op={"operation":"recovery_authorize","decision_digest":reviewed["decision_digest"],"confirm":True}
                        with pytest.raises(v.RecoveryReadConflict,match="recovery_decision_changed"):v.action(session,own,"territories",dict(read_op,decision_digest="0"*64))
                        authorized_read=v.action(session,own,"territories",read_op)
                        manifest=authorized_read["manifest"];rec_id=authorized_read["receipt"]
                        assert len(manifest["items"])==2 and hashlib.sha256(wire.encode(manifest)).hexdigest()==authorized_read["manifest_sha256"]
                        assert authorized_read["manifest_json"].encode("ascii")==wire.encode(manifest)
                        assert sender.call_count==before_calls+3 and slot.acknowledged()==prior_receipt
                        with pytest.raises(v.RecoveryReadConflict,match="recovery_decision_not_ready"):v.action(session,own,"territories",read_op)
                        if quarantine_case=="dispose":
                            from utils import vendor_cutover_disposition as disposition
                            preview_op={"operation":"recovery_dispose_preview","receipt":rec_id}
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",preview_op)
                            cut.setenv(disposition.FLAG,"1")
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",preview_op)
                            clock_ref[0]=datetime.combine(quiet_day+timedelta(days=1),datetime.min.time(),v.MOSCOW).astimezone(timezone.utc)+timedelta(seconds=1)
                            cut.setenv(drain.SEND,"1")
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",preview_op)
                            cut.setenv(drain.SEND,"0")
                            with pytest.raises(PermissionError):v.action("other_session",own,"territories",preview_op)
                            before=history()
                            calls=sender.call_count
                            with cut.context() as no_network:
                                no_network.setattr(worker,"_exchange",Mock(side_effect=AssertionError("no source network")))
                                preview=v.action(session,own,"territories",preview_op)
                                assert preview["pending"]==2 and preview["primary"]==preview["secondary"]==1
                                commit={"operation":"recovery_dispose_commit","receipt":rec_id,"decision_digest":preview["decision_digest"],"confirm":True}
                                with pytest.raises(ValueError):v.action(session,own,"territories",dict(commit,confirm=False))
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit,decision_digest="0"*64))
                                assert history()==before
                                with conn,conn.cursor() as cur:
                                    cur.execute("UPDATE "+disposition.SEEN+" SET visible=false WHERE state='pending'")
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit)
                                with conn,conn.cursor() as cur:
                                    cur.execute("UPDATE "+disposition.SEEN+" SET visible=true WHERE state='pending'")
                                assert v.action(session,own,"territories",commit)=={"state":"closed_without_send","closed":2}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit)
                                worker._exchange.assert_not_called()
                            after=history()
                            assert after.keys()==before.keys()
                            for ident,old in before.items():
                                assert after[ident]==(old[:4]+("suppressed",old[5],None) if old[4]=="pending" else old)
                            assert sender.call_count==calls
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT send_started_at,manifest_sha256 FROM "+disposition.RECEIPTS+" WHERE receipt_id=%s",(rec_id,))
                                assert cur.fetchone()==(None,authorized_read["manifest_sha256"])
                                cur.execute("SELECT count(*) FROM "+disposition.CLAIMS)
                                assert cur.fetchone()[0]==0
                            return
                        # Authorized source fixture re-reads both exact current
                        # rendered order cards on a fresh full snapshot.
                        reread_stamp=cut_stamp+timedelta(seconds=10);clock_ref[0]=reread_stamp
                        fresh_obs=pack_observation(VENDOR,cut_rows,len(cut_rows),reread_stamp,quiet_day-timedelta(days=1),quiet_day)
                        reread_raw=wire.envelope(pins,fresh_obs)
                        grant_proof=(epoch,cut_stamp-timedelta(seconds=30),permit_end,b"fixture-alert")
                        manifest_config=drain_wire.manifest(wire.encode(manifest),(pins,),grant_proof,reread_stamp)
                        reread=[]
                        for card,revision in drain_wire.exact_rows(fresh_obs,manifest_config):
                            item=alert_proof.evidence(card,"Гость: test@example.net" if card["rating"]==2 else None,reread_stamp)
                            item["verified_at"]=item.pop("first_seen");item["binding_revision"]=revision;reread.append(item)
                        recovery_raw=drain_wire.build(reread_raw,manifest_config,reread)
                        periodic.stage.publish(source_fd,drain_wire.FILE,recovery_raw)
                        periodic_publish(source_fd,pins,fresh_obs,reread_stamp)
                        # A restarted proof listener has a new lease; durable old
                        # ACK is untouched. Recovery never ACKs an un-ingested snapshot.
                        slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],lambda base,stamp:grant_proof,
                                lambda base,grant,stamp:manifest_config,serve_alerts=False)
                        server.slot=slot
                        check={"operation":"recovery_check","receipt":rec_id}
                        original_exchange=worker._exchange
                        async def invalid_recovery(*args,**kwargs):
                            reply=await original_exchange(*args,**kwargs)
                            if args[3:5]==("GET",drain_wire.PATH):
                                bad=wire.decode(reply);bad["proofs"]=bad["proofs"][:1];return wire.encode(bad)
                            return reply
                        with cut.context() as malformed:
                            malformed.setattr(worker,"_exchange",invalid_recovery)
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",check)
                        assert sender.call_count==before_calls+3 and state_counts()["pending"]==2
                        approved=v.action(session,own,"territories",check)
                        assert approved["pending"]==2 and approved["visible"]==approved["absent"]==1
                        send_op={"operation":"recovery_send","receipt":rec_id,"decision_digest":approved["decision_digest"],"confirm":True}
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",send_op)
                        cut.setenv(drain.SEND,"1")
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(send_op,decision_digest="f"*64))
                        with pytest.raises(PermissionError):v.action("other_session",own,"territories",send_op)
                        assert state_counts()["pending"]==2 and sender.call_count==before_calls+3
                        if quarantine_case:
                            from utils import vendor_cutover_quarantine as quarantine
                            with conn,conn.cursor() as cur:
                                ddl=(ROOT/"docs/sql/wokker-vendor-cutover-quarantine.sql").read_text()
                                cur.execute(ddl[ddl.index("CREATE TABLE "+quarantine.TABLE):ddl.index("ALTER TABLE "+quarantine.TABLE)])
                            cut.setenv(quarantine.FLAG,"1")
                            clock_ref[0]=reread_stamp+timedelta(minutes=4)
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",send_op)
                            assert state_counts()["pending"]==2 and sender.call_count==before_calls+3
                            clock_ref[0]=reread_stamp
                            # A real mTLS response is lost after the durable claim,
                            # before a provider invocation. Never infer that from
                            # the production database alone; test it as one case.
                            gets=0
                            async def lost_after_claim(*args,**kwargs):
                                nonlocal gets
                                reply=await original_exchange(*args,**kwargs)
                                if args[3:5]==("GET",drain_wire.PATH):
                                    gets+=1
                                    if gets==2:raise wire.PullError("fixture_lost_after_claim")
                                return reply
                            with cut.context() as lost:
                                lost.setattr(worker,"_exchange",lost_after_claim)
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",send_op)
                            assert state_counts()["attempted"]==state_counts()["pending"]==1
                            assert sender.call_count==before_calls+3
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT observation_hash FROM "+drain.CLAIMS)
                                unknown=cur.fetchone()[0]
                                cur.execute("SELECT count(*) FROM "+drain.CLAIMS)
                                assert cur.fetchone()[0]==1
                            quarantine_op={"operation":"recovery_quarantine_preview"}
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",quarantine_op)
                            cut.setenv(drain.SEND,"0")
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",quarantine_op)
                            clock_ref[0]=periodic.stage.timestamp(manifest["until"])+timedelta(seconds=1)
                            with pytest.raises(PermissionError):v.action("other_session",own,"territories",quarantine_op)
                            q=v.action(session,own,"territories",quarantine_op)
                            assert q["uncertain"]==1
                            qcommit={"operation":"recovery_quarantine_commit","decision_digest":q["decision_digest"],"confirm":True}
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(qcommit,decision_digest="0"*64))
                            assert v.action(session,own,"territories",qcommit)=={"state":"quarantined_no_retry","uncertain":1}
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",qcommit)
                            assert state_counts()["attempted"]==state_counts()["pending"]==1
                            # New exact manifest contains only the untouched order;
                            # no raw uncertain order is reauthorized or delivered.
                            stamp2=clock_ref[0]
                            fresh2=pack_observation(VENDOR,cut_rows,len(cut_rows),stamp2,quiet_day-timedelta(days=1),quiet_day)
                            raw2=periodic_publish(source_fd,pins,fresh2,stamp2)
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],lambda base,stamp:grant_proof,serve_alerts=False)
                            server.slot=slot
                            preview2=v.action(session,own,"territories",op)
                            assert preview2["pending"]==1
                            auth2=v.action(session,own,"territories",dict(read_op,decision_digest=preview2["decision_digest"]))
                            rec2=auth2["receipt"]
                            manifest2=drain_wire.manifest(auth2["manifest_json"].encode("ascii"),(pins,),grant_proof,stamp2)
                            proofs2=[]
                            for card,revision in drain_wire.exact_rows(fresh2,manifest2):
                                item=alert_proof.evidence(card,None,stamp2)
                                item["verified_at"]=item.pop("first_seen");item["binding_revision"]=revision;proofs2.append(item)
                            assert len(proofs2)==1
                            periodic.stage.publish(source_fd,drain_wire.FILE,drain_wire.build(raw2,manifest2,proofs2))
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],lambda base,stamp:grant_proof,lambda base,grant,stamp:manifest2,serve_alerts=False)
                            server.slot=slot
                            checked2=v.action(session,own,"territories",dict(check,receipt=rec2))
                            cut.setenv(drain.SEND,"1")
                            send2=dict(send_op,receipt=rec2,decision_digest=checked2["decision_digest"])
                            assert v.action(session,own,"territories",send2)=={"state":"continue","sent":1}
                            continuation=dict(send2,operation="recovery_continue")
                            assert v.action(session,own,"territories",continuation)=={"state":"sent","sent":0}
                            assert sender.call_count==before_calls+4 and state_counts()["attempted"]==1 and not state_counts().get("pending")
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT s.state,q.original_state FROM "+drain.CLAIMS+" c JOIN "+quarantine.TABLE+" q USING(observation_hash) JOIN wokker_vendor_reviews.order_observation_seen s USING(observation_hash) WHERE s.observation_hash=%s",(unknown,))
                                assert cur.fetchone()==("attempted","attempted")
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",send_op)
                            cut.setenv(drain.SEND,"0");cut.delenv(drain.READ)
                            # New autonomous order, not one of the cutover batch.
                            # Only the exact quarantined old claim is nonblocking.
                            alert_stamp=stamp2+timedelta(seconds=20);clock_ref[0]=alert_stamp
                            alert_rows=cut_rows+[cut_order(71,"point2",1)]
                            alert_obs=pack_observation(VENDOR,alert_rows,len(alert_rows),alert_stamp,quiet_day-timedelta(days=1),quiet_day)
                            alert_raw=wire.envelope(pins,alert_obs)
                            epoch2=str(uuid4());permit_end2=alert_stamp+timedelta(hours=1)
                            wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",permit_end2,pins,b"test-alert")
                            grant_proof=(epoch2,stamp2,permit_end2,b"fixture-alert")
                            stage=periodic.stage
                            proof_rows=[alert_proof.evidence(x,None,alert_stamp) for x in alert_obs["rows"] if x["visible_order_number"].endswith("0000071")]
                            stage.publish(source_fd,alert_proof.FILE,alert_proof.build(alert_raw,epoch2,proof_rows))
                            periodic_publish(source_fd,pins,alert_obs,alert_stamp)
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],lambda base,stamp:grant_proof)
                            server.slot=slot
                            cut.setenv(auto.PREFIX+"AUTO_PREPARE","1")
                            for old,new in auto._SHORT.items():cut.delenv(auto.PREFIX+old,raising=False)
                            cut.setenv(auto.PREFIX+"PREP_SOURCE_OK","1")
                            cut.setenv(auto.PREFIX+"PREP_OWNER_ID",str(own))
                            cut.setenv(auto.PREFIX+"PREP_BINDING",bind)
                            cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","1")
                            cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch2)
                            cut.setenv(alert_sender.PREFIX+"ORDER_FROM",stamp2.isoformat())
                            cut.setenv(alert_sender.PREFIX+"ORDER_UNTIL",permit_end2.isoformat())
                            cut.setenv(quarantine.FLAG,"0")
                            with pytest.raises(auto.Blocked,match="delivery_uncertain"):
                                asyncio.run(auto.cycle(lambda:clock_ref[0]))
                            cut.setenv(quarantine.FLAG,"1")
                            if quarantine_case in ("presend_lock","postsend_lock"):
                                # Actual PostgreSQL guard locks, not a fabricated SQLSTATE.
                                # The holder is a separate DB transaction; the claim is
                                # already durable before the conflicting pre-send SELECT.
                                holder=psycopg2.connect(DSN)
                                try:
                                    calls_before=sender.call_count
                                    claims=[];deliveries=[]
                                    original_claim=alert_sender.claim_one
                                    original_deliver=alert_sender.deliver
                                    original_provider=obs.deliver_claimed
                                    def claim_with_holder(*args,**kwargs):
                                        token=original_claim(*args,**kwargs)
                                        if token is not None:
                                            claims.append(token)
                                            if quarantine_case=="presend_lock":
                                                with holder.cursor() as held:
                                                    held.execute("UPDATE public.restaurants SET name=name WHERE key='point0'")
                                                    assert held.rowcount==1
                                        return token
                                    def deliver_with_holder(*args,**kwargs):
                                        assert args[4] is claims[0]
                                        deliveries.append(args[4])
                                        outcome=original_deliver(*args,**kwargs)
                                        if outcome is alert_sender._PRE_SEND_LOCK_RETRY:
                                            assert quarantine_case=="presend_lock" and sender.call_count==calls_before
                                            # The SELECT at the real active_points FOR SHARE
                                            # timed out. Roll back the writer, then allow an
                                            # independently re-fetched proof/revalidation.
                                            assert state_counts()["attempted"]==2
                                            holder.rollback()
                                        return outcome
                                    def provider_then_lock(*args,**kwargs):
                                        result=original_provider(*args,**kwargs)
                                        # Synthetic post-provider lock failure on a row
                                        # outside the normal sender: positive mock receipt
                                        # was obtained, but final transaction must roll back.
                                        args[0].execute("SELECT 1 FROM public.web_sessions WHERE token=%s FOR SHARE",(session,))
                                        return result
                                    with cut.context() as contention:
                                        contention.setattr(alert_sender,"claim_one",claim_with_holder)
                                        contention.setattr(alert_sender,"deliver",deliver_with_holder)
                                        if quarantine_case=="postsend_lock":
                                            from utils import vendor_worker_runtime as runtime
                                            epoch_worker=str(uuid4())
                                            with conn,conn.cursor() as cur:
                                                cur.execute("""CREATE TABLE wokker_vendor_reviews.worker_control(
                                                  singleton boolean PRIMARY KEY CHECK(singleton),contract_version integer NOT NULL,
                                                  owner_id bigint NOT NULL,mode text NOT NULL,epoch uuid NOT NULL,
                                                  last_result text,last_attempt timestamptz);
                                                  INSERT INTO wokker_vendor_reviews.worker_control VALUES(true,1,%s,'external',%s,NULL,NULL)""",(own,epoch_worker))
                                            try:
                                                contention.setenv(runtime.MODE,"external")
                                                contention.setenv(runtime.EPOCH,epoch_worker)
                                                with holder.cursor() as held:
                                                    held.execute("UPDATE public.web_sessions SET last_used_at=last_used_at WHERE token=%s",(session,))
                                                    assert held.rowcount==1
                                                def provider_then_lose_lease(*args,**kwargs):
                                                    result=original_provider(*args,**kwargs)
                                                    lease=runtime.ACTIVE.get()
                                                    assert lease is not None
                                                    # After a mocked external delivery result, the
                                                    # admission session dies and a second PG lock
                                                    # prevents the receipt transaction committing.
                                                    with pool() as killer,killer.cursor() as cur:
                                                        cur.execute("SELECT pg_terminate_backend(%s)",(lease[2],))
                                                        assert cur.fetchone()==(True,)
                                                    args[0].execute("SELECT 1 FROM public.web_sessions WHERE token=%s FOR SHARE",(session,))
                                                    return result
                                                contention.setattr(obs,"deliver_claimed",provider_then_lose_lease)
                                                with pytest.raises((psycopg2.Error,runtime.Denied)):
                                                    asyncio.run(runtime.guarded_cycle("external",lambda:auto.cycle(lambda:clock_ref[0])))
                                                assert sender.call_count==calls_before+1 and len(claims)==len(deliveries)==1
                                                holder.rollback()
                                                assert state_counts()["attempted"]==2
                                                assert slot.acknowledged()!=hashlib.sha256(alert_raw).hexdigest()
                                                with pytest.raises(auto.Blocked,match="delivery_uncertain"):
                                                    asyncio.run(runtime.guarded_cycle("external",lambda:auto.cycle(lambda:clock_ref[0])))
                                                assert sender.call_count==calls_before+1 and len(claims)==len(deliveries)==1
                                                return
                                            finally:
                                                with conn,conn.cursor() as cur:
                                                    cur.execute("DROP TABLE wokker_vendor_reviews.worker_control")
                                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                        assert sender.call_count==calls_before+1 and len(claims)==1 and len(deliveries)==2
                                        assert deliveries[0] is deliveries[1]
                                        with conn,conn.cursor() as cur:
                                            cur.execute("SELECT count(*) FROM "+alert_sender.TABLE+" WHERE snapshot_sha256=%s",(hashlib.sha256(alert_raw).hexdigest(),))
                                            assert cur.fetchone()[0]==1
                                finally:
                                    holder.rollback();holder.close()
                            elif quarantine_case is True:
                                # Actual existing PostgreSQL claim + mTLS fixture
                                # under independent worker admission, while an
                                # independent read-only core process is stopped.
                                from utils import vendor_worker_runtime as runtime
                                import subprocess,sys
                                epoch_worker=str(uuid4())
                                with conn,conn.cursor() as cur:
                                    cur.execute("""CREATE TABLE wokker_vendor_reviews.worker_control(
                                      singleton boolean PRIMARY KEY CHECK(singleton),contract_version integer NOT NULL,
                                      owner_id bigint NOT NULL,mode text NOT NULL,epoch uuid NOT NULL,
                                      last_result text,last_attempt timestamptz);
                                      INSERT INTO wokker_vendor_reviews.worker_control VALUES(true,1,%s,'external',%s,NULL,NULL)""",(own,epoch_worker))
                                core_code="""import os,psycopg2,time
with psycopg2.connect(os.environ['YANDEX_COLLECTOR_TEST_DSN']) as db,db.cursor() as cur:
 cur.execute('SET TRANSACTION READ ONLY')
 cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_seen WHERE state='sent'")
 print(cur.fetchone()[0],flush=True)
time.sleep(60)
"""
                                def core_count():
                                    process=subprocess.Popen([sys.executable,"-c",core_code],stdout=subprocess.PIPE,text=True)
                                    try: return int(process.stdout.readline())
                                    finally:process.terminate();process.wait(timeout=5);process.stdout.close()
                                try:
                                    old_count=core_count()
                                    with cut.context() as external:
                                        external.setenv(runtime.MODE,"external")
                                        external.setenv(runtime.EPOCH,epoch_worker)
                                        assert not runtime.inline_enabled()
                                        with runtime.admission("external"):
                                            with pytest.raises(runtime.Denied,match="worker_busy"):
                                                with runtime.admission("external"): pass
                                        with external.context() as inline:
                                            inline.setenv(runtime.MODE,"inline")
                                            with pytest.raises(runtime.Denied,match="worker_fence_lost"):
                                                with runtime.admission("inline"):pass
                                        with external.context() as wrong:
                                            wrong.setenv(runtime.EPOCH,str(uuid4()))
                                            with pytest.raises(runtime.Denied,match="worker_fence_lost"):
                                                with runtime.admission("external"):pass
                                        assert asyncio.run(runtime.guarded_cycle("external",lambda:auto.cycle(lambda:clock_ref[0])))=="snapshot_acknowledged"
                                        assert core_count()==old_count+1
                                        status=v.action(session,own,"read",{"auto_intake_status":True})["auto_intake_status"]
                                        assert status["external_worker"]["last_result"]=="snapshot_acknowledged"
                                        assert status["external_worker"]["contract_version"]==1
                                        with pytest.raises(PermissionError):v.action("other_session",own,"read",{"auto_intake_status":True})
                                        assert asyncio.run(runtime.guarded_cycle("external",lambda:auto.cycle(lambda:clock_ref[0])))=="empty"
                                finally:
                                    with conn,conn.cursor() as cur:
                                        cur.execute("DROP TABLE wokker_vendor_reviews.worker_control")
                            else:
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                            assert sender.call_count==before_calls+5
                            assert state_counts()["attempted"]==1 and not state_counts().get("pending")
                            assert slot.acknowledged()==hashlib.sha256(alert_raw).hexdigest()
                            status=v.action(session,own,"read",{"auto_intake_status":True})["auto_intake_status"]
                            assert status["uncertain"]==status["quarantined"]==1
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                            assert sender.call_count==before_calls+5
                            if quarantine_case=="presend_lock":return
                            if quarantine_case in ("attempt_hold_stale","attempt_hold_late"):
                                from utils import vendor_attempted_hold as hold,vendor_ordinary_quarantine as ordinary
                                # Old V1 committed one claim and paused before its only provider invocation.
                                unknown_stamp=alert_stamp+timedelta(seconds=20);clock_ref[0]=unknown_stamp
                                unknown_rows=alert_rows+[cut_order(81,"point1",5),cut_order(83,"point2",5)]
                                unknown_obs=pack_observation(VENDOR,unknown_rows,len(unknown_rows),unknown_stamp,quiet_day-timedelta(days=1),quiet_day)
                                unknown_raw=periodic_publish(source_fd,pins,unknown_obs,unknown_stamp)
                                items=[x for x in unknown_obs["rows"] if x["visible_order_number"].endswith(("0000081","0000083"))]
                                stage.publish(source_fd,alert_proof.FILE,alert_proof.build(unknown_raw,epoch2,[alert_proof.evidence(item,None,unknown_stamp) for item in items]))
                                paused=[];old_delivery=alert_sender.deliver
                                def pause_old(*args,**kwargs):
                                    paused.append((args,kwargs))
                                    raise RuntimeError("fixture paused old committed token")
                                with cut.context() as old:
                                    old.setattr(alert_sender,"deliver",pause_old)
                                    with pytest.raises(RuntimeError,match="fixture paused old committed token"):
                                        asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert len(paused)==1 and sender.call_count==before_calls+5
                                assert state_counts()["attempted"]==2 and state_counts()["pending"]==1
                                old_args,old_kwargs=paused[0];held_ident=old_args[4][0]["observation_hash"]
                                with conn,conn.cursor() as cur:
                                    for filename,table in (("wokker-vendor-ordinary-quarantine.sql",ordinary.TABLE),("wokker-vendor-attempt-hold.sql",hold.TABLE)):
                                        ddl=(ROOT/"docs/sql"/filename).read_text()
                                        cur.execute(ddl[ddl.index("CREATE TABLE "+table):ddl.index("ALTER TABLE "+table)])
                                cut.setenv(hold.FLAG,"1")
                                op={"operation":"attempt_hold_preview"}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                cut.setenv(auto.PREFIX+"AUTO_PREPARE","0");cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","0")
                                with pytest.raises(PermissionError):v.action("other_session",own,"territories",op)
                                before=history()
                                q=v.action(session,own,"territories",op)
                                assert q["ready"] and q["original_state"]=="attempted" and q["rating"]==5
                                commit={"operation":"attempt_hold_commit","decision_digest":q["decision_digest"],"checked_at":q["checked_at"],"confirm":True}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit,decision_digest="0"*64))
                                assert v.action(session,own,"territories",commit)=={"state":"attempt_isolated_unknown","uncertain":1}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit)
                                assert history()==before
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT q.observation_hash,s.state,s.receipt,s.order_number,q.original_state FROM "+hold.TABLE+" q JOIN wokker_vendor_reviews.order_observation_seen s USING(observation_hash)")
                                    assert cur.fetchall()==[(held_ident,"attempted",None,None,"attempted")]
                                # Actual owner exception projection sees HOLD without replay
                                # or claiming remaining independent pending rows.
                                from routes import vendor_exceptions_v1 as exception_view
                                cut.setenv(exception_view.FLAG,"1")
                                # This older HOLD fixture did not provision deferred schema.
                                # Install exact synthetic DDL and one old deferred witness solely
                                # for the projection, then restore this fixture's original shape.
                                deferred_table="wokker_vendor_reviews.order_observation_deferred_comment"
                                with conn,conn.cursor() as cur:
                                    ddl=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
                                    cur.execute(ddl[ddl.index("CREATE TABLE "+deferred_table):ddl.index("ALTER TABLE "+deferred_table)])
                                    cur.execute("""INSERT INTO """+deferred_table+"""(observation_hash,origin_snapshot_sha256,proof_epoch,source_first_seen,route_sha256,binding_revision,proof_sha256,proof_state,reason,checked_at,deferred_at)
                                        SELECT s.observation_hash,a.snapshot_sha256,%s,s.first_seen,a.route_sha256,r.binding_revision,%s,'unverified','scan_budget',%s,%s
                                        FROM wokker_vendor_reviews.order_observation_seen s
                                        JOIN wokker_vendor_reviews.order_observation_route r USING(observation_hash)
                                        JOIN wokker_vendor_reviews.order_observation_auto_receipt a ON a.snapshot_sha256=%s
                                        WHERE s.state='pending'""",(str(epoch2),"a"*64,unknown_stamp,unknown_stamp,hashlib.sha256(unknown_raw).hexdigest()))
                                    assert cur.rowcount==1
                                counts_before=state_counts();history_before=history()
                                request={"route":None,"state":None,"limit":100}
                                result=exception_view.read(session,own,request,unknown_stamp)
                                held=[row for row in result["rows"] if row["reason"]=="owner_hold_unknown"]
                                assert len(held)==1 and held[0]["state"]=="attempted" and held[0]["never_retry"]
                                assert any(row["state"]=="pending_unclaimed" for row in result["rows"])
                                assert any(row["state"]=="pending_unclaimed" and row["reason"]=="comment_proof_unverified" for row in result["rows"])
                                historical=exception_view.read(session,own,request,unknown_stamp+timedelta(days=1))
                                assert any(row["state"]=="pending_unclaimed" and row["reason"]=="date_not_current" for row in historical["rows"])
                                assert "observation_hash" not in repr(result) and "order_number" not in repr(result) and held_ident not in repr(result)
                                assert not result["manual_claim_allowed"] and state_counts()==counts_before and history()==history_before
                                assert sender.call_count==before_calls+5
                                with pytest.raises(PermissionError):exception_view.read("other_session",own,request,unknown_stamp)
                                cut.setenv(exception_view.FLAG,"0")
                                with conn,conn.cursor() as cur:cur.execute("DROP TABLE "+deferred_table)
                                cut.setenv(auto.PREFIX+"AUTO_PREPARE","1");cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","1")
                                # The current sender rejects its own paused token before I/O, even
                                # if the isolation feature is OFF. Older V1 omitted this guard.
                                with pytest.raises(obs.Reject):old_delivery(*old_args,**old_kwargs)
                                with cut.context() as disabled:
                                    disabled.setenv(hold.FLAG,"0")
                                    with pytest.raises(obs.Reject):old_delivery(*old_args,**old_kwargs)
                                    # All observation provider paths ultimately call this
                                    # common entry; its ledger check also stays on while OFF.
                                    with pool() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
                                        obs.locked_context(cur,obs.config())
                                        with pytest.raises(obs.Reject):obs.deliver_claimed(cur,{}, {},{"observation_hash":held_ident},None)
                                assert sender.call_count==before_calls+5
                                if quarantine_case=="attempt_hold_late":
                                    # Reproduce the old V1 provider authorization exactly, except
                                    # the new-only hold.guard is absent. The old original single
                                    # invocation may finish; it is not replayed by the receiver.
                                    with cut.context() as old:
                                        old.setattr(hold,"guard",lambda *a:None)
                                        assert old_delivery(*old_args,**old_kwargs)=="sent"
                                        with pytest.raises(auto.Blocked,match="delivery_uncertain"):
                                            old_delivery(*old_args,**old_kwargs)
                                    assert sender.call_count==before_calls+6
                                else:
                                    # Before supersession the old V1 claim path still sees
                                    # the unresolved old attempted row and will not claim others.
                                    with cut.context() as old:
                                        old.setattr(hold,"hashes",lambda *a:[])
                                        with pytest.raises(auto.Blocked,match="delivery_uncertain"):
                                            alert_sender.claim_one(*old_args[:4],old_args[5])
                                    assert sender.call_count==before_calls+5
                                later_stamp=unknown_stamp+timedelta(seconds=20);clock_ref[0]=later_stamp
                                later_rows=unknown_rows+[cut_order(82,"point2",1)]
                                later_obs=pack_observation(VENDOR,later_rows,len(later_rows),later_stamp,quiet_day-timedelta(days=1),quiet_day)
                                later_raw=periodic_publish(source_fd,pins,later_obs,later_stamp)
                                item=next(x for x in later_obs["rows"] if x["visible_order_number"].endswith("0000082"))
                                stage.publish(source_fd,alert_proof.FILE,alert_proof.build(later_raw,epoch2,[alert_proof.evidence(item,None,later_stamp)]))
                                expected_before=before_calls+(6 if quarantine_case=="attempt_hold_late" else 5)
                                # Genuine competing DB connections try the next same claim.
                                # Both run the unchanged shared advisory and immutable claim logic.
                                from concurrent.futures import ThreadPoolExecutor
                                original_claim=alert_sender.claim_one
                                raced=[]
                                def race_claim(*args,**kwargs):
                                    if raced:return original_claim(*args,**kwargs)
                                    def attempt():
                                        try:return original_claim(*args,**kwargs)
                                        except auto.Blocked as exc:return exc
                                    with ThreadPoolExecutor(max_workers=2) as pool2:
                                        x,y=[f.result() for f in [pool2.submit(attempt),pool2.submit(attempt)]]
                                    tokens=[x for x in (x,y) if x is not None and not isinstance(x,auto.Blocked)]
                                    if not tokens:
                                        assert x is None and y is None
                                        return None
                                    assert len(tokens)==1 and any(isinstance(vv,auto.Blocked) and str(vv)=="delivery_uncertain" for vv in (x,y))
                                    raced.append(tokens[0]);return tokens[0]
                                with cut.context() as race:
                                    race.setattr(alert_sender,"claim_one",race_claim)
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                    if sender.call_count<expected_before+2:
                                        assert slot.acknowledged()==hashlib.sha256(unknown_raw).hexdigest()
                                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert slot.acknowledged()==hashlib.sha256(later_raw).hexdigest()
                                assert sender.call_count==expected_before+2 and len(raced)==1
                                # Old V1 delayed token with new guard removed fails exact old
                                # feed/receipt authorization after the fresh lease advances.
                                with cut.context() as old:
                                    old.setattr(hold,"guard",lambda *a:None)
                                    with pytest.raises((obs.Reject,auto.Blocked)):
                                        old_delivery(*old_args,**old_kwargs)
                                assert sender.call_count==expected_before+2
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT s.state,s.receipt,s.order_number,q.original_state FROM "+hold.TABLE+" q JOIN wokker_vendor_reviews.order_observation_seen s USING(observation_hash)")
                                    state,receipt,order,original=cur.fetchone()
                                    assert original=="attempted" and order is None
                                    if quarantine_case=="attempt_hold_late":assert state=="sent" and receipt
                                    else:assert state=="attempted" and receipt is None
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                                assert sender.call_count==expected_before+2
                                if quarantine_case=="attempt_hold_stale":
                                    # A separate old-day pending comment is durably deferred.
                                    # The next local midnight is >15 minutes from this feed;
                                    # only an exact owner-reviewed adjacent-day snapshot stages
                                    # new orders, without dropping or sending the old rows.
                                    from utils import vendor_partial_order_proof as partial,vendor_deferred_comment as deferred,vendor_rollover_queue as rollover_queue
                                    with conn,conn.cursor() as cur:
                                        ddl=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
                                        cur.execute(ddl[ddl.index("CREATE TABLE "+deferred.TABLE):ddl.index("ALTER TABLE "+deferred.TABLE)])
                                    cut.setenv(partial.FLAG,"1")
                                    deferred_stamp=later_stamp+timedelta(seconds=20);clock_ref[0]=deferred_stamp
                                    deferred_rows=later_rows+[cut_order(85,"point1",4)]
                                    deferred_obs=pack_observation(VENDOR,deferred_rows,len(deferred_rows),deferred_stamp,quiet_day-timedelta(days=1),quiet_day)
                                    deferred_raw=periodic_publish(source_fd,pins,deferred_obs,deferred_stamp)
                                    dcard=next(x for x in deferred_obs["rows"] if x["visible_order_number"].endswith("0000085"))
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(deferred_raw,epoch2,[partial.evidence(dcard,deferred_stamp,deferred_stamp,reason="layout_unverified")]))
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                        lambda:clock_ref[0],lambda base,stamp:grant_proof)
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                    calls=sender.call_count
                                    assert calls==expected_before+2 and state_counts()["pending"]==1 and state_counts()["attempted"]==2
                                    with conn,conn.cursor() as cur:
                                        cur.execute("SELECT d.observation_hash FROM "+deferred.TABLE+" d JOIN "+hold.SEEN+" s USING(observation_hash) WHERE s.state='pending'")
                                        deferred_ident=cur.fetchone()[0]
                                    before=history()
                                    newday=quiet_day+timedelta(days=1)
                                    boundary=datetime.combine(newday,datetime.min.time(),v.MOSCOW).astimezone(timezone.utc)
                                    newstamp=boundary+timedelta(seconds=1);clock_ref[0]=newstamp
                                    assert timedelta(minutes=15)<newstamp-deferred_stamp<timedelta(hours=24)
                                    end=min(deferred_stamp+timedelta(hours=24),newstamp+timedelta(minutes=4))
                                    epoch3=str(uuid4());grant3=(epoch3,deferred_stamp,end,b"fixture")
                                    wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",end,pins,b"test-hold-rollover")
                                    cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch3)
                                    cut.setenv(alert_sender.PREFIX+"ORDER_FROM",deferred_stamp.isoformat())
                                    cut.setenv(alert_sender.PREFIX+"ORDER_UNTIL",end.isoformat())
                                    cut.setenv(auto.PREFIX+"AUTO_PREPARE","0");cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","0")
                                    cut.setenv(drain.READ,"1");cut.setenv(drain.GAP,"1");cut.setenv(drain.SEND,"0")
                                    cut.setenv(rollover_queue.FLAG,"1")
                                    new_rows=[dict(x,day="Вчера") for x in deferred_rows if x["day"]=="Сегодня"]+[dict(cut_order(303,"point2",1,newday),day="Сегодня")]
                                    new_obs=pack_observation(VENDOR,new_rows,len(new_rows),newstamp,quiet_day,newday)
                                    new_raw=periodic_publish(source_fd,pins,new_obs,newstamp)
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                        lambda stamp:(VENDOR,(pins,end,False,b"fixture")),lambda:clock_ref[0])
                                    # A prior deferred secondary row with old proof
                                    # epoch is not accepted as an absent witness under
                                    # the new epoch, despite being in the route union.
                                    cut.setenv(rollover_queue.MISSING_PRIOR_FLAG,"1")
                                    absent_rows=[x for x in new_rows if not x["order"].endswith("-0000085")]
                                    assert len(absent_rows)==len(new_rows)-1
                                    absence=pack_observation(VENDOR,absent_rows,len(absent_rows),newstamp,quiet_day,newday)
                                    periodic_publish(source_fd,pins,absence,newstamp)
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                        lambda stamp:(VENDOR,(pins,end,False,b"fixture")),lambda:clock_ref[0])
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",{"operation":"preview_rollover_queue"})
                                    assert history()==before and sender.call_count==calls
                                    newstamp+=timedelta(seconds=30);clock_ref[0]=newstamp
                                    new_obs=pack_observation(VENDOR,new_rows,len(new_rows),newstamp,quiet_day,newday)
                                    new_raw=periodic_publish(source_fd,pins,new_obs,newstamp)
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                        lambda stamp:(VENDOR,(pins,end,False,b"fixture")),lambda:clock_ref[0])
                                    preview=v.action(session,own,"territories",{"operation":"preview_rollover_queue"})
                                    assert preview["ready"] and preview["pending"]==1
                                    commit_roll={"operation":"commit_rollover_queue","decision_digest":preview["decision_digest"],"confirm":True}
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit_roll,decision_digest="0"*64))
                                    result=v.action(session,own,"territories",commit_roll)
                                    assert result["state"]=="new_day_staged_without_send" and result["pending"]==1
                                    assert sender.call_count==calls and state_counts()["pending"]==2 and state_counts()["attempted"]==2
                                    assert all(history()[i]==old for i,old in before.items())
                                    with conn,conn.cursor() as cur:
                                        cur.execute("SELECT state FROM "+hold.SEEN+" WHERE observation_hash=%s",(deferred_ident,))
                                        assert cur.fetchone()==("pending",)
                                        cur.execute("SELECT state,receipt FROM "+hold.SEEN+" WHERE observation_hash=%s",(held_ident,))
                                        assert cur.fetchone()==("attempted",None)
                                    card=next(x for x in new_obs["rows"] if x["visible_order_number"].endswith("0000303"))
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(new_raw,epoch3,[partial.evidence(card,newstamp,newstamp,None)]))
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                        lambda stamp:(VENDOR,(pins,end,False,b"fixture")),lambda:clock_ref[0],lambda base,stamp:grant3)
                                    cut.setenv(drain.READ,"0");cut.setenv(auto.PREFIX+"AUTO_PREPARE","1");cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","1")
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                    assert sender.call_count==calls+1 and state_counts()["pending"]==1 and state_counts()["attempted"]==2
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                                    assert sender.call_count==calls+1
                                    # Regression: retain the exact older attempted hold, previous
                                    # cutover quarantine and deferred witness, while isolating a
                                    # new ordinary unconfirmed claim amid eight current pending.
                                    # All source/DB/provider interactions are the synthetic fixture.
                                    next_stamp=newstamp+timedelta(seconds=20);clock_ref[0]=next_stamp
                                    later_current=[dict(cut_order(n,"point2",5,newday),day="Сегодня") for n in range(304,313)]
                                    next_rows=new_rows+later_current
                                    next_obs=pack_observation(VENDOR,next_rows,len(next_rows),next_stamp,quiet_day,newday)
                                    next_raw=periodic_publish(source_fd,pins,next_obs,next_stamp)
                                    current_cards=[x for x in next_obs["rows"] if x["visible_order_number"] in {row["order"].removeprefix("Заказ № ") for row in later_current}]
                                    assert len(current_cards)==9
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(next_raw,epoch3,[partial.evidence(x,next_stamp,next_stamp,None) for x in current_cards]))
                                    with cut.context() as failed:
                                        failed.setattr(sender,"return_value",None)
                                        with pytest.raises(auto.Blocked,match="delivery_uncertain"):
                                            asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                    assert sender.call_count==calls+2 and state_counts()["pending"]==9 and state_counts()["unconfirmed"]==1
                                    cut.setenv(auto.PREFIX+"AUTO_PREPARE","0");cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","0")
                                    cut.setenv(ordinary.FLAG,"1")
                                    def immutable_rows():
                                        with conn,conn.cursor() as cur:
                                            out={}
                                            for table in (hold.SEEN,hold.TABLE,hold.CLAIMS,hold.RECEIPTS,hold.ROUTES,quarantine.TABLE,deferred.TABLE):
                                                cur.execute("SELECT row_to_json(t)::text FROM "+table+" t ORDER BY 1")
                                                out[table]=cur.fetchall()
                                            return out
                                    immutable=immutable_rows()
                                    op={"operation":"ordinary_quarantine_preview"}
                                    # A damaged hold must not silently exclude an unresolved claim.
                                    with conn,conn.cursor() as cur:
                                        cur.execute("UPDATE "+hold.TABLE+" SET proof_sha256=%s WHERE observation_hash=%s RETURNING observation_hash",("f"*64,held_ident))
                                        assert cur.fetchone()==(held_ident,)
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                    with conn,conn.cursor() as cur:
                                        cur.execute("UPDATE "+hold.TABLE+" h SET proof_sha256=c.proof_sha256 FROM "+hold.CLAIMS+" c WHERE h.observation_hash=c.observation_hash AND h.observation_hash=%s",(held_ident,))
                                    assert immutable_rows()==immutable
                                    q=v.action(session,own,"territories",op)
                                    assert q["ready"] and q["uncertain"]==1 and q["proof_state"]=="absent"
                                    commit_q={"operation":"ordinary_quarantine_commit","decision_digest":q["decision_digest"],"checked_at":q["checked_at"],"confirm":True}
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit_q,decision_digest="0"*64))
                                    assert immutable_rows()==immutable and sender.call_count==calls+2
                                    assert v.action(session,own,"territories",commit_q)=={"state":"ordinary_quarantined_no_retry","uncertain":1}
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_q)
                                    assert immutable_rows()==immutable and sender.call_count==calls+2
                                    with conn,conn.cursor() as cur:
                                        cur.execute("SELECT s.display_day,s.state,s.receipt,s.order_number FROM "+ordinary.TABLE+" q JOIN "+hold.SEEN+" s USING(observation_hash)")
                                        assert cur.fetchall()==[(newday,"unconfirmed",None,None)]
                                        cur.execute("SELECT count(*) FROM "+hold.SEEN+" WHERE state='pending' AND display_day=%s",(newday,))
                                        assert cur.fetchone()==(8,)
                                return
                            if quarantine_case=="checking_alignment":
                                from utils import vendor_order_standing_grant as standing,vendor_partial_order_proof as partial,vendor_deferred_comment as deferred
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT route_sha256 FROM "+auto.TABLE+" WHERE observed_at=%s",(alert_stamp,))
                                    route_pin=cur.fetchone()[0]
                                    ddl=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
                                    cur.execute(ddl[ddl.index("CREATE TABLE "+deferred.TABLE):ddl.index("ALTER TABLE "+deferred.TABLE)])
                                for flag in standing.INCOMPATIBLE:cut.setenv(flag,"0")
                                source_sha="c"*64;epoch=standing.effective_epoch(source_sha,route_pin)
                                cut.setenv(standing.FLAG,"1")
                                cut.setenv(standing.SCOPE_SHA,source_sha);cut.setenv(standing.ROUTE_SHA,route_pin)
                                cut.setenv(partial.FLAG,"1");cut.setenv(auto.PREFIX+"FAST_PULL","1")
                                cut.setenv(auto.CHECKING_ALIGNMENT_FLAG,"1")
                                cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch)
                                grant=(epoch,stamp2,permit_end2,b"fixture-align")
                                source_config=slot.config
                                auth=lambda base,stamp:grant
                                paths=[];exchange=auto.peer._exchange
                                async def recorded(*args,**kwargs):
                                    paths.append(args[4])
                                    return await exchange(*args,**kwargs)
                                def staged(rows,stamp,number):
                                    obs=pack_observation(VENDOR,rows,len(rows),stamp,quiet_day-timedelta(days=1),quiet_day)
                                    raw=periodic_publish(source_fd,pins,obs,stamp)
                                    item=next(x for x in obs["rows"] if x["visible_order_number"].endswith(number))
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(raw,epoch,[partial.evidence(item,stamp,stamp,None)]))
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),source_config,lambda:clock_ref[0],auth)
                                    return obs,raw,server.slot
                                def checking(stamp):
                                    stage.publish(source_fd,"health.json",wire.encode(stage.health("checking","checking",clock_ref[0],stamp)))
                                def healthy(obs,stamp):periodic_publish(source_fd,pins,obs,stamp)
                                stamp=alert_stamp+timedelta(seconds=20);clock_ref[0]=stamp
                                rows=alert_rows+[cut_order(91,"point2",5)]
                                snap,raw,slot=staged(rows,stamp,"0000091")
                                original_get=slot.get;before=history();calls=sender.call_count
                                def race_get():
                                    checking(stamp)
                                    return original_get()
                                with cut.context() as checks:
                                    checks.setattr(auto.peer,"_exchange",recorded)
                                    # Real private HTTP409 while source still healthy: no
                                    # alignment, no retry, no provider or DB mutation.
                                    def healthy_conflict():raise stage.Stop("stage_unavailable")
                                    with checks.context() as fault:
                                        fault.setattr(slot,"get",healthy_conflict)
                                        with pytest.raises(wire.PeerConflict):asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                    assert paths==[stage.HEALTH_PATH,wire.GET_PATH,stage.HEALTH_PATH]
                                    assert sender.call_count==calls and history()==before
                                    paths.clear()
                                    # Malformed conflict body is never upgraded, even if the
                                    # same private source subsequently becomes checking.
                                    original_respond=periodic_listener.Handler.respond
                                    def other_body(handler,status,body):
                                        return original_respond(handler,status,b'{"unexpected":1}' if status==409 else body)
                                    with checks.context() as malformed:
                                        malformed.setattr(periodic_listener.Handler,"respond",other_body)
                                        malformed.setattr(slot,"get",race_get)
                                        with pytest.raises(wire.PullError) as error:asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                        assert not isinstance(error.value,wire.PeerConflict)
                                    assert paths==[stage.HEALTH_PATH,wire.GET_PATH] and history()==before
                                    healthy(snap,stamp);paths.clear()
                                    with checks.context() as disabled:
                                        disabled.setenv(auto.CHECKING_ALIGNMENT_FLAG,"0")
                                        disabled.setattr(slot,"get",race_get)
                                        with pytest.raises(wire.PeerConflict):asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                    assert paths==[stage.HEALTH_PATH,wire.GET_PATH] and sender.call_count==calls
                                    healthy(snap,stamp);paths.clear()
                                    with checks.context() as race:
                                        race.setattr(slot,"get",race_get)
                                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="source_checking"
                                    assert paths==[stage.HEALTH_PATH,wire.GET_PATH,stage.HEALTH_PATH]
                                    assert auto.poll_interval("source_checking")==30 and history()==before and sender.call_count==calls
                                    healthy(snap,stamp);paths.clear()
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                    assert sender.call_count==calls+1 and slot.acknowledged()==hashlib.sha256(raw).hexdigest()
                                    # Exact drained ACK can lose a source lease without
                                    # re-sending a confirmed provider message.
                                    stamp2a=stamp+timedelta(seconds=20);clock_ref[0]=stamp2a
                                    rows2=rows+[cut_order(92,"point1",4)]
                                    snap2,raw2,slot2=staged(rows2,stamp2a,"0000092")
                                    original_ack=slot2.ack
                                    def race_ack(digest):
                                        checking(stamp2a)
                                        return original_ack(digest)
                                    paths.clear()
                                    with checks.context() as race:
                                        race.setattr(slot2,"ack",race_ack)
                                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="source_checking"
                                    assert paths[-2:]==[wire.ACK_PATH,stage.HEALTH_PATH]
                                    assert sender.call_count==calls+2 and slot2.acknowledged()!=hashlib.sha256(raw2).hexdigest()
                                    healthy(snap2,stamp2a);paths.clear()
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                    assert sender.call_count==calls+2 and slot2.acknowledged()==hashlib.sha256(raw2).hexdigest()
                                    # After the durable claim the identical conflict
                                    # is not eligible for accelerated alignment.
                                    stamp3=stamp2a+timedelta(seconds=20);clock_ref[0]=stamp3
                                    rows3=rows2+[cut_order(93,"point2",5)]
                                    snap3,raw3,slot3=staged(rows3,stamp3,"0000093")
                                    original_proof=slot3.get_alerts;proof_calls=[]
                                    def postclaim_conflict():
                                        proof_calls.append(1)
                                        if len(proof_calls)==2:checking(stamp3)
                                        return original_proof()
                                    paths.clear()
                                    with checks.context() as race:
                                        race.setattr(slot3,"get_alerts",postclaim_conflict)
                                        with pytest.raises(wire.PeerConflict):asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                    assert paths[-2:]==[alert_proof.PATH,alert_proof.PATH]
                                    assert sender.call_count==calls+2 and state_counts()["attempted"]==2
                                    healthy(snap3,stamp3)
                                    with pytest.raises(auto.Blocked,match="delivery_uncertain"):
                                        asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                    assert sender.call_count==calls+2
                                return
                            if quarantine_case=="auto_terminal_unknown":
                                from utils import vendor_terminal_unknown as terminal,vendor_partial_order_proof as partial
                                from utils import vendor_attempted_hold as hold,vendor_ordinary_quarantine as ordinary,vendor_deferred_comment as deferred
                                cut.setenv(partial.FLAG,"1")
                                # The source and receiver remain real local mTLS and
                                # PG; only the provider is mocked. Nine fresh exact
                                # proof rows, one terminal missing provider receipt.
                                stamp=alert_stamp+timedelta(seconds=20);clock_ref[0]=stamp
                                rows=alert_rows+[cut_order(n,"point2",5) for n in range(91,100)]
                                snapshot=pack_observation(VENDOR,rows,len(rows),stamp,quiet_day-timedelta(days=1),quiet_day)
                                raw=periodic_publish(source_fd,pins,snapshot,stamp)
                                markers=[x for x in snapshot["rows"] if x["visible_order_number"] in {row["order"].removeprefix("Заказ № ") for row in rows[-9:]}]
                                assert len(markers)==9
                                stage.publish(source_fd,alert_proof.FILE,partial.build(raw,epoch2,[partial.evidence(x,stamp,stamp,None) for x in markers]))
                                server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                    lambda:clock_ref[0],lambda base,stamp:grant_proof)
                                with conn,conn.cursor() as cur:
                                    for filename,table in (("wokker-vendor-ordinary-quarantine.sql",ordinary.TABLE),("wokker-vendor-attempt-hold.sql",hold.TABLE),("wokker-vendor-deferred-comment.sql",deferred.TABLE)):
                                        ddl=(ROOT/"docs/sql"/filename).read_text()
                                        cur.execute(ddl[ddl.index("CREATE TABLE "+table):ddl.index("ALTER TABLE "+table)])
                                cut.setenv(terminal.FLAG,"1")
                                before=history()
                                with pytest.raises(obs.Reject):asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert history()==before and sender.call_count==before_calls+5
                                with conn,conn.cursor() as cur:
                                    ddl=(ROOT/"docs/sql/wokker-vendor-terminal-unknown.sql").read_text()
                                    cur.execute(ddl[ddl.index("CREATE TABLE "+terminal.TABLE):ddl.index("ALTER TABLE "+terminal.TABLE)])
                                with cut.context() as failed:
                                    failed.setattr(sender,"side_effect",[None]+[101]*8)
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert sender.call_count==before_calls+14 and state_counts()["unconfirmed"]==1 and not state_counts().get("pending")
                                assert all(history()[i]==old for i,old in before.items())
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT q.observation_hash,q.decision_digest,s.state,s.receipt,s.order_number FROM "+terminal.TABLE+" q JOIN "+hold.SEEN+" s USING(observation_hash)")
                                    ident,digest,state,receipt,number=cur.fetchone()
                                    assert (state,receipt,number)==("unconfirmed",None,None)
                                    cur.execute("SELECT count(*) FROM "+ordinary.TABLE)
                                    assert cur.fetchone()==(0,)
                                # Admin review is read-only and discloses no order
                                # number, source ID, provider destination or hash.
                                from routes import vendor_exceptions_v1 as exception_view
                                cut.setenv(exception_view.FLAG,"1")
                                view=exception_view.read(session,own,{"route":None,"state":None,"limit":100},stamp)
                                shown=[x for x in view["rows"] if x["reason"]=="auto_terminal_unknown"]
                                assert len(shown)==1 and shown[0]["state"]=="unconfirmed" and shown[0]["never_retry"]
                                assert not shown[0]["manual_claim_allowed"] and ident not in repr(view)
                                # New source card; changing an immutable auto digest
                                # or disabling the policy cannot authorize the next
                                # claim and never turns the unknown into delivered.
                                stamp2=stamp+timedelta(seconds=20);clock_ref[0]=stamp2
                                rows2=rows+[cut_order(100,"point2",4)]
                                snapshot2=pack_observation(VENDOR,rows2,len(rows2),stamp2,quiet_day-timedelta(days=1),quiet_day)
                                raw2=periodic_publish(source_fd,pins,snapshot2,stamp2)
                                item=next(x for x in snapshot2["rows"] if x["visible_order_number"].endswith("0000100"))
                                stage.publish(source_fd,alert_proof.FILE,partial.build(raw2,epoch2,[partial.evidence(item,stamp2,stamp2,None)]))
                                with conn,conn.cursor() as cur:
                                    cur.execute("UPDATE "+terminal.TABLE+" SET decision_digest=%s WHERE observation_hash=%s",("0"*64,ident))
                                with pytest.raises(auto.Blocked,match="delivery_uncertain"):asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                with conn,conn.cursor() as cur:
                                    cur.execute("UPDATE "+terminal.TABLE+" SET decision_digest=%s WHERE observation_hash=%s",(digest,ident))
                                cut.setenv(terminal.FLAG,"0")
                                with pytest.raises(auto.Blocked,match="delivery_uncertain"):asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert sender.call_count==before_calls+14
                                cut.setenv(terminal.FLAG,"1")
                                def interrupted(*args,**kwargs):raise RuntimeError("fixture interrupted before provider")
                                with cut.context() as paused:
                                    paused.setattr(alert_sender,"deliver",interrupted)
                                    with pytest.raises(RuntimeError,match="fixture interrupted before provider"):
                                        asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                with pytest.raises(auto.Blocked,match="delivery_uncertain"):asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert sender.call_count==before_calls+14 and state_counts()["unconfirmed"]==1
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT state,receipt FROM "+hold.SEEN+" WHERE state='attempted'")
                                    assert all(x==("attempted",None) for x in cur.fetchall())
                                    cur.execute("SELECT count(*) FROM "+terminal.TABLE)
                                    assert cur.fetchone()==(1,)
                                return
                            if quarantine_case=="ordinary_quarantine":
                                from utils import vendor_ordinary_quarantine as ordinary
                                # Actual ordinary alert attempt receives an uncertain provider outcome.
                                uncertain_stamp=alert_stamp+timedelta(seconds=20);clock_ref[0]=uncertain_stamp
                                uncertain_rows=alert_rows+[cut_order(81,"point1",5)]
                                uncertain_obs=pack_observation(VENDOR,uncertain_rows,len(uncertain_rows),uncertain_stamp,quiet_day-timedelta(days=1),quiet_day)
                                uncertain_raw=periodic_publish(source_fd,pins,uncertain_obs,uncertain_stamp)
                                item=next(x for x in uncertain_obs["rows"] if x["visible_order_number"].endswith("0000081"))
                                stage.publish(source_fd,alert_proof.FILE,alert_proof.build(uncertain_raw,epoch2,[alert_proof.evidence(item,None,uncertain_stamp)]))
                                with cut.context() as failed:
                                    failed.setattr(sender,"return_value",None)
                                    with pytest.raises(auto.Blocked,match="delivery_uncertain"):
                                        asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert state_counts()["unconfirmed"]==1 and sender.call_count==before_calls+6
                                with pytest.raises(auto.Blocked,match="delivery_uncertain"):
                                    asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert sender.call_count==before_calls+6
                                op={"operation":"ordinary_quarantine_preview"}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                with conn,conn.cursor() as cur:
                                    ddl=(ROOT/"docs/sql/wokker-vendor-ordinary-quarantine.sql").read_text()
                                    cur.execute(ddl[ddl.index("CREATE TABLE "+ordinary.TABLE):ddl.index("ALTER TABLE "+ordinary.TABLE)])
                                cut.setenv(ordinary.FLAG,"1")
                                assert v.action(session,own,"read",{})["ordinary_quarantine_available"] is True
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                cut.setenv(auto.PREFIX+"AUTO_PREPARE","0")
                                cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","0")
                                with pytest.raises(PermissionError):v.action("other_session",own,"territories",op)
                                review_before=history()
                                q=v.action(session,own,"territories",op)
                                assert q["ready"] and q["uncertain"]==1 and q["rating"]==5 and q["proof_state"]=="absent"
                                commit={"operation":"ordinary_quarantine_commit","decision_digest":q["decision_digest"],"checked_at":q["checked_at"],"confirm":True}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit,decision_digest="0"*64))
                                assert history()==review_before
                                assert v.action(session,own,"territories",commit)=={"state":"ordinary_quarantined_no_retry","uncertain":1}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit)
                                assert history()==review_before and sender.call_count==before_calls+6
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT s.state,s.receipt,s.order_number FROM "+ordinary.TABLE+" q JOIN wokker_vendor_reviews.order_observation_seen s USING(observation_hash)")
                                    assert cur.fetchall()==[("unconfirmed",None,None)]
                                # Later exact eligible source snapshot continues, no replay of unknown.
                                next_stamp=uncertain_stamp+timedelta(seconds=20);clock_ref[0]=next_stamp
                                later_rows=uncertain_rows+[cut_order(82,"point2",1)]
                                later_obs=pack_observation(VENDOR,later_rows,len(later_rows),next_stamp,quiet_day-timedelta(days=1),quiet_day)
                                later_raw=periodic_publish(source_fd,pins,later_obs,next_stamp)
                                item=next(x for x in later_obs["rows"] if x["visible_order_number"].endswith("0000082"))
                                stage.publish(source_fd,alert_proof.FILE,alert_proof.build(later_raw,epoch2,[alert_proof.evidence(item,None,next_stamp)]))
                                cut.setenv(auto.PREFIX+"AUTO_PREPARE","1")
                                cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","1")
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                # The listener may still freeze the prior unacknowledged lease. Its
                                # exact drain ACK is not an alert replay and permits the next normal poll.
                                if sender.call_count==before_calls+6:
                                    assert slot.acknowledged()==hashlib.sha256(uncertain_raw).hexdigest()
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert slot.acknowledged()==hashlib.sha256(later_raw).hexdigest()
                                assert sender.call_count==before_calls+7 and state_counts()["unconfirmed"]==1
                                assert all(history()[i]==old for i,old in review_before.items())
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                                assert sender.call_count==before_calls+7
                                return
                            # The next source snapshot contains two current orders
                            # observed before a transfer epoch, so no ordinary
                            # first-seen proof is available. Prepare only, no send.
                            cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","0")
                            gap_stamp=alert_stamp+timedelta(seconds=20);clock_ref[0]=gap_stamp
                            gap_rows=alert_rows+[cut_order(81,"point2",2),cut_order(82,"point1",5)]
                            gap_obs=pack_observation(VENDOR,gap_rows,len(gap_rows),gap_stamp,quiet_day-timedelta(days=1),quiet_day)
                            gap_raw=periodic_publish(source_fd,pins,gap_obs,gap_stamp)
                            gap_sha=hashlib.sha256(gap_raw).hexdigest()
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],serve_alerts=False)
                            server.slot=slot
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="prepared_waiting_comment"
                            assert state_counts()["pending"]==2 and sender.call_count==before_calls+5
                            cut.setenv(auto.PREFIX+"AUTO_PREPARE","0")
                            cut.setenv(drain.READ,"1")
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                            cut.setenv(drain.GAP,"1")
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT receipt_id,feed_observed_at,activation_at,manifest_sha256,send_started_at FROM "+drain.TABLE+" ORDER BY receipt_id")
                                before_origin=cur.fetchall()
                                cur.execute("SELECT observation_hash,original_state FROM "+quarantine.TABLE)
                                before_unknown=cur.fetchall()
                                ddl=(ROOT/"docs/sql/wokker-vendor-current-gap-recovery.sql").read_text()
                                cur.execute(ddl[ddl.index("-- Legacy #654"):ddl.index("RESET ROLE;")])
                                cur.execute("SELECT receipt_id,feed_observed_at,activation_at,manifest_sha256,send_started_at,auto_snapshot_sha256 FROM "+drain.TABLE+" ORDER BY receipt_id")
                                assert cur.fetchall()==[x+(None,) for x in before_origin]
                                cur.execute("SELECT observation_hash,original_state FROM "+quarantine.TABLE)
                                assert cur.fetchall()==before_unknown
                            gp=v.action(session,own,"territories",op)
                            assert gp["origin"]=="auto_current" and gp["pending"]==2 and gp["primary"]==gp["secondary"]==1
                            # Wrong digest and route/receipt drift never authorize.
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(read_op,decision_digest="0"*64))
                            ga=v.action(session,own,"territories",dict(read_op,decision_digest=gp["decision_digest"]))
                            gap_id=ga["receipt"]
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT feed_observed_at,activation_at,auto_snapshot_sha256 FROM "+drain.TABLE+" WHERE receipt_id=%s",(gap_id,))
                                assert cur.fetchone()==(gap_stamp,cut_stamp,gap_sha)
                            gap_reread=gap_stamp+timedelta(seconds=10);clock_ref[0]=gap_reread
                            gap_fresh=pack_observation(VENDOR,gap_rows,len(gap_rows),gap_reread,quiet_day-timedelta(days=1),quiet_day)
                            gap_fresh_raw=periodic_publish(source_fd,pins,gap_fresh,gap_reread)
                            gap_manifest=drain_wire.manifest(ga["manifest_json"].encode("ascii"),(pins,),grant_proof,gap_reread)
                            gap_proofs=[]
                            for card,revision in drain_wire.exact_rows(gap_fresh,gap_manifest):
                                item=alert_proof.evidence(card,"Гость: test@example.net" if card["rating"]==2 else None,gap_reread)
                                item["verified_at"]=item.pop("first_seen");item["binding_revision"]=revision;gap_proofs.append(item)
                            assert len(gap_proofs)==2
                            stage.publish(source_fd,drain_wire.FILE,drain_wire.build(gap_fresh_raw,gap_manifest,gap_proofs))
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],lambda base,stamp:grant_proof,lambda base,grant,stamp:gap_manifest,serve_alerts=False)
                            server.slot=slot
                            gc=v.action(session,own,"territories",dict(check,receipt=gap_id))
                            assert gc["origin"]=="auto_current" and gc["visible"]==gc["absent"]==1
                            gap_send=dict(send_op,receipt=gap_id,decision_digest=gc["decision_digest"])
                            with pytest.raises(v.Conflict):v.action(session,own,"territories",gap_send)
                            cut.setenv(drain.SEND,"1")
                            assert v.action(session,own,"territories",gap_send)=={"state":"continue","sent":1}
                            assert v.action(session,own,"territories",dict(gap_send,operation="recovery_continue"))=={"state":"continue","sent":1}
                            assert v.action(session,own,"territories",dict(gap_send,operation="recovery_continue"))=={"state":"sent","sent":0}
                            assert sender.call_count==before_calls+7 and state_counts()["attempted"]==1 and not state_counts().get("pending")
                            assert {call.args[1:3] for call in sender.call_args_list[-2:]}=={(-1001234567890,8),(-1009876543210,9)}
                            assert all("test@example.net" not in repr(call) for call in sender.call_args_list[-2:])
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT state FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(gap_sha,))
                                assert cur.fetchone()==("prepared",) # no false ACK transfer
                                cur.execute("SELECT observation_hash,original_state FROM "+quarantine.TABLE)
                                assert cur.fetchall()==before_unknown
                            # Independent newer ordinary proof remains eligible.
                            # Exact old unacknowledged transport may be superseded,
                            # but never claimed acknowledged or sent by inference.
                            cut.setenv(drain.SEND,"0");cut.delenv(drain.READ);cut.delenv(drain.GAP)
                            next_stamp=gap_reread+timedelta(seconds=20);clock_ref[0]=next_stamp
                            next_rows=gap_rows+[cut_order(91,"point2",1)]
                            next_obs=pack_observation(VENDOR,next_rows,len(next_rows),next_stamp,quiet_day-timedelta(days=1),quiet_day)
                            next_raw=wire.envelope(pins,next_obs)
                            next_proofs=[alert_proof.evidence(x,None,next_stamp) for x in next_obs["rows"] if x["visible_order_number"].endswith("0000091")]
                            stage.publish(source_fd,alert_proof.FILE,alert_proof.build(next_raw,epoch2,next_proofs))
                            periodic_publish(source_fd,pins,next_obs,next_stamp)
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],lambda base,stamp:grant_proof)
                            server.slot=slot
                            cut.setenv(auto.PREFIX+"AUTO_PREPARE","1")
                            cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","1")
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                            assert sender.call_count==before_calls+8 and state_counts()["attempted"]==1
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT state FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(gap_sha,))
                                assert cur.fetchone()==("superseded_unconfirmed",)
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                            assert sender.call_count==before_calls+8
                            if quarantine_case in ("starting_baseline","starting_baseline_growth","starting_baseline_group_shift"):
                                from utils import vendor_start_baseline as starting,vendor_partial_order_proof as partial,vendor_deferred_comment as deferred
                                cut.setenv(auto.PREFIX+"AUTO_PREPARE","0");cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","0")
                                cut.setenv(drain.READ,"1");cut.setenv(drain.SEND,"0")
                                newday=quiet_day+timedelta(days=1)
                                boundary=datetime.combine(newday,datetime.min.time(),v.MOSCOW).astimezone(timezone.utc)
                                firststamp=boundary+timedelta(seconds=1)
                                end=min(next_stamp+timedelta(hours=24),firststamp+timedelta(minutes=8))
                                assert firststamp+timedelta(seconds=195)<end
                                # Production renewal starts after the previous durable feed.
                                # The current capture still lies strictly inside the grant.
                                grant_start=next_stamp+timedelta(seconds=1) if quarantine_case=="starting_baseline_group_shift" else next_stamp
                                epoch4=str(uuid4());grant4=(epoch4,grant_start,end,b"fixture")
                                wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",end,pins,b"test-starting")
                                cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch4)
                                cut.setenv(alert_sender.PREFIX+"ORDER_FROM",grant_start.isoformat())
                                cut.setenv(alert_sender.PREFIX+"ORDER_UNTIL",end.isoformat())
                                with conn,conn.cursor() as cur:
                                    ddl=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
                                    cur.execute(ddl[ddl.index("CREATE TABLE "+deferred.TABLE):ddl.index("ALTER TABLE "+deferred.TABLE)])
                                cut.setenv(partial.FLAG,"1")
                                old=[dict(x,day="Сегодня") for x in next_rows if x["day"]=="Сегодня"][:2]
                                assert len(old)==2
                                new_rows=old+[dict(cut_order(901,"point2",1,quiet_day),day="Сегодня"),dict(cut_order(902,"point1",5,quiet_day),day="Сегодня")]
                                def source(rows,stamp,items=()):
                                    current=pack_observation(VENDOR,rows,len(rows),stamp,quiet_day,newday)
                                    raw=periodic_publish(source_fd,pins,current,stamp)
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(raw,epoch4,list(items)))
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                         lambda stamp:(VENDOR,(pins,end,False,b"fixture")),lambda:clock_ref[0],lambda base,stamp:grant4)
                                    return raw
                                clock_ref[0]=firststamp
                                raw=source(new_rows,firststamp);anchor=starting.set_sha(wire.parse(raw,pins))
                                op={"operation":"preview_start_baseline","expected_count":4,"set_sha256":anchor}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                cut.setenv(starting.FLAG,"1")
                                with pytest.raises(PermissionError):v.action("other_session",own,"territories",op)
                                if quarantine_case=="starting_baseline_group_shift":
                                    snap=wire.parse(raw,pins)
                                    appr=starting.set_sha(snap,[x for x in snap.observation["rows"] if not x["visible_order_number"].endswith(("0000901","0000902"))])
                                    split=dict(op,expected_count=2,set_sha256=appr)
                                    before_renewal=history()
                                    with conn,conn.cursor() as cur:
                                        cur.execute("SELECT observed_at FROM wokker_vendor_reviews.order_observation_feed WHERE singleton")
                                        assert cur.fetchone()[0]==next_stamp<grant_start<firststamp
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                    cut.setenv(starting.GROWTH_FLAG,"1")
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",split)
                                    cut.setenv(starting.GROUP_SHIFT_FLAG,"1")
                                    cut.setenv(starting.PRIOR_COUNT,"4");cut.setenv(starting.PRIOR_SET,anchor)
                                    shifted=[dict(x,day="Вчера") for x in new_rows]+[dict(cut_order(903,"point2",2,newday),day="Сегодня")]
                                    clock_ref[0]=firststamp+timedelta(seconds=30)
                                    source(shifted,clock_ref[0])
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(split,set_sha256="0"*64))
                                    cut.setenv(starting.PRIOR_SET,"0"*64)
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",split)
                                    cut.setenv(starting.PRIOR_SET,anchor)
                                    # A capture before the current grant is never accepted even
                                    # with exact anchor; no reading permission backdating.
                                    clock_ref[0]=firststamp+timedelta(seconds=31)
                                    cut.setenv(alert_sender.PREFIX+"ORDER_FROM",clock_ref[0].isoformat())
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",split)
                                    cut.setenv(alert_sender.PREFIX+"ORDER_FROM",grant_start.isoformat())
                                    assert history()==before_renewal
                                    proof=v.action(session,own,"territories",split)
                                    assert proof["ready"] and proof["pending_new"]==1 and proof["closed_without_send"]==2
                                    assert proof["prior_set_sha256"]==anchor
                                    split_commit=dict(split,operation="commit_start_baseline",decision_digest=proof["decision_digest"],
                                        first_observed_at=proof["first_observed_at"],first_snapshot_sha256=proof["first_snapshot_sha256"],confirm=True)
                                    before=history();calls=sender.call_count
                                    clock_ref[0]=firststamp+timedelta(seconds=45)
                                    source(shifted+[dict(cut_order(904,"point1",3,newday),day="Сегодня")],clock_ref[0])
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",split_commit)
                                    assert history()==before
                                    clock_ref[0]=firststamp+timedelta(seconds=60)
                                    approved=source(shifted,clock_ref[0])
                                    result=v.action(session,own,"territories",split_commit)
                                    assert result["pending_new"]==1 and result["closed_without_send"]==2
                                    assert sender.call_count==calls
                                    after=history()
                                    assert all(k in after and after[k][4:]==row[4:] for k,row in before.items())
                                    assert sorted(x[4] for k,x in after.items() if k not in before)==["pending","suppressed","suppressed"]
                                    with conn,conn.cursor() as cur:
                                        cur.execute("SELECT kind,queued,state FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(hashlib.sha256(approved).hexdigest(),))
                                        assert cur.fetchone()==("current",1,"prepared")
                                    return
                                if quarantine_case=="starting_baseline_growth":
                                    # A prior approved exact two-card anchor, then two new cards.
                                    snap=wire.parse(raw,pins)
                                    appr=starting.set_sha(snap,[x for x in snap.observation["rows"] if not x["visible_order_number"].endswith(("0000901","0000902"))])
                                    split=dict(op,expected_count=2,set_sha256=appr)
                                    assert not v.action(session,own,"territories",split)["ready"]
                                    cut.setenv(starting.GROWTH_FLAG,"1")
                                    proof=v.action(session,own,"territories",split)
                                    assert proof["ready"] and proof["anchor_matches"] and proof["pending_new"]==2
                                    assert proof["approved_count"]==2 and proof["set_sha256"]==anchor
                                    split_commit=dict(split,operation="commit_start_baseline",decision_digest=proof["decision_digest"],
                                        first_observed_at=proof["first_observed_at"],first_snapshot_sha256=proof["first_snapshot_sha256"],confirm=True)
                                    before=history();calls=sender.call_count
                                    clock_ref[0]=firststamp+timedelta(seconds=30)
                                    source(new_rows+[dict(cut_order(903,"point2",2,newday),day="Сегодня")],clock_ref[0])
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",split_commit)
                                    assert history()==before
                                    clock_ref[0]=firststamp+timedelta(seconds=45)
                                    approved=source(new_rows,clock_ref[0])
                                    result=v.action(session,own,"territories",split_commit)
                                    assert result["pending_new"]==2 and result["state"]=="starting_baseline_without_send"
                                    assert sender.call_count==calls
                                    after=history()
                                    assert all(k in after and after[k][4:]==row[4:] for k,row in before.items())
                                    assert all(x[4]=="pending" for k,x in after.items() if k not in before)
                                    with conn,conn.cursor() as cur:
                                        cur.execute("SELECT kind,queued,state FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(hashlib.sha256(approved).hexdigest(),))
                                        assert cur.fetchone()==("current",2,"prepared")
                                    return
                                wrong=v.action(session,own,"territories",dict(op,set_sha256="0"*64))
                                assert wrong["ready"] is False and wrong["anchor_matches"] is False and wrong["visible"]==4
                                before=history();calls=sender.call_count;prior_ack=server.slot.acknowledged()
                                def commit_body(preview):
                                    return {"operation":"commit_start_baseline","expected_count":4,"set_sha256":preview["set_sha256"],
                                            "decision_digest":preview["decision_digest"],"first_observed_at":preview["first_observed_at"],
                                            "first_snapshot_sha256":preview["first_snapshot_sha256"],"confirm":True}
                                preview=v.action(session,own,"territories",op)
                                assert preview["ready"] and preview["anchor_matches"] and preview["visible"]==4
                                assert preview["unseen"]==2 and preview["group_only_changed"]==2 and preview["rating_or_restaurant_changed"]==0 and preview["quarantined_preserved"]==1
                                commit_op=commit_body(preview)
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                                clock_ref[0]=firststamp+timedelta(seconds=30)
                                grown=new_rows+[dict(cut_order(903,"point2",2,newday),day="Сегодня")]
                                source(grown,clock_ref[0])
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                                assert history()==before and sender.call_count==calls
                                grown_preview=v.action(session,own,"territories",op)
                                assert grown_preview["ready"] is False and grown_preview["visible"]==5 and not grown_preview["anchor_matches"]
                                clock_ref[0]=firststamp+timedelta(seconds=45)
                                changed=[dict(new_rows[0],rating=1 if new_rows[0]["rating"]!=1 else 2),*new_rows[1:]]
                                badraw=source(changed,clock_ref[0]);badanchor=starting.set_sha(wire.parse(badraw,pins))
                                bad=v.action(session,own,"territories",dict(op,set_sha256=badanchor))
                                assert not bad["ready"] and bad["anchor_matches"] and bad["rating_or_restaurant_changed"]==1
                                # Fresh independent exact approval after synthetic mismatch: two actual
                                # distinct stable captures. An unresolved real growth must not be hidden.
                                clock_ref[0]=firststamp+timedelta(seconds=60)
                                source(new_rows,clock_ref[0]);preview=v.action(session,own,"territories",op);assert preview["ready"]
                                commit_op=commit_body(preview)
                                clock_ref[0]=firststamp+timedelta(seconds=90)
                                approved_raw=source(new_rows,clock_ref[0]);cutoff=clock_ref[0]
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit_op,decision_digest="0"*64))
                                result=v.action(session,own,"territories",commit_op)
                                assert result=={"state":"starting_baseline_without_send","visible":4,"unseen":2,"group_only_changed":2,"cutoff_at":cutoff.isoformat()}
                                after=history();assert len(after)==len(before)+2
                                for ident,row in before.items():
                                    new=after[ident]
                                    assert new[:1]+new[2:]==row[:1]+row[2:]
                                assert sum(after[k][1]!=before[k][1] for k in before)==2
                                assert all(x[4]=="baseline" and x[6] is None for k,x in after.items() if k not in before)
                                assert sender.call_count==calls and not state_counts().get("pending")
                                assert server.slot.acknowledged()==prior_ack!=hashlib.sha256(approved_raw).hexdigest()
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT kind,queued,state FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(hashlib.sha256(approved_raw).hexdigest(),))
                                    assert cur.fetchone()==("rollover",0,"prepared")
                                    cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_seen WHERE visible")
                                    assert cur.fetchone()[0]==4
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                                # Subsequent verified net-new current order dispatches through the existing
                                # auto pipeline, not the approved 4 starting-baseline observations.
                                cut.setenv(starting.FLAG,"0");cut.setenv(auto.PREFIX+"AUTO_PREPARE","1");cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","1")
                                newer=cutoff+timedelta(seconds=30);clock_ref[0]=newer
                                newer_rows=new_rows+[dict(cut_order(904,"point2",2,newday),day="Сегодня")]
                                newer_obs=pack_observation(VENDOR,newer_rows,len(newer_rows),newer,quiet_day,newday)
                                card=next(x for x in newer_obs["rows"] if x["visible_order_number"].endswith("0000904"))
                                source(newer_rows,newer,[partial.evidence(card,newer,newer,"Только новый отзыв")])
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert sender.call_count==calls+1 and "Только новый отзыв" in sender.call_args.args[3]
                                assert sender.call_args.args[1:3]==(-1001234567890,8)
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty" and sender.call_count==calls+1
                                return
                            if quarantine_case=="rollover":
                                from utils import vendor_rollover_queue as rollover_queue
                                cut.setenv(auto.PREFIX+"AUTO_PREPARE","0");cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","0")
                                cut.setenv(drain.READ,"1");cut.setenv(drain.GAP,"1");cut.setenv(drain.SEND,"0")
                                prior_ack=server.slot.acknowledged()
                                newday=quiet_day+timedelta(days=1)
                                boundary=datetime.combine(newday,datetime.min.time(),v.MOSCOW).astimezone(timezone.utc)
                                newstamp=boundary+timedelta(seconds=1)
                                end=min(next_stamp+timedelta(hours=24),newstamp+timedelta(minutes=4))
                                assert newstamp+timedelta(seconds=30)<end
                                wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",end,pins,b"test-rollover")
                                cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",str(uuid4()))
                                cut.setenv(alert_sender.PREFIX+"ORDER_FROM",next_stamp.isoformat())
                                cut.setenv(alert_sender.PREFIX+"ORDER_UNTIL",end.isoformat())
                                old=[dict(x,day="Вчера") for x in next_rows if x["day"]=="Сегодня"]
                                def new_source(rows,stamp):
                                    current=pack_observation(VENDOR,rows,len(rows),stamp,quiet_day,newday)
                                    raw=periodic_publish(source_fd,pins,current,stamp)
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                         lambda stamp:(VENDOR,(pins,end,False,b"fixture")),lambda:clock_ref[0])
                                    return raw
                                clock_ref[0]=newstamp
                                new_source(old,newstamp)
                                op={"operation":"preview_rollover_queue"}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                cut.setenv(rollover_queue.FLAG,"1")
                                zero=v.action(session,own,"territories",op)
                                assert zero["ready"] is False and zero["pending"]==0
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",{"operation":"commit_rollover_queue","decision_digest":zero["decision_digest"],"confirm":True})
                                before=history();calls=sender.call_count
                                clock_ref[0]=newstamp+timedelta(seconds=30)
                                new_rows=old+[dict(cut_order(303,"point2",1,newday),day="Сегодня"),dict(cut_order(304,"point1",5,newday),day="Сегодня")]
                                next_raw=new_source(new_rows,clock_ref[0])
                                with pytest.raises(PermissionError):v.action("other_session",own,"territories",op)
                                preview=v.action(session,own,"territories",op)
                                assert preview["ready"] and preview["pending"]==2 and preview["primary"]==preview["secondary"]==1
                                commit_op={"operation":"commit_rollover_queue","decision_digest":preview["decision_digest"],"confirm":True}
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit_op,decision_digest="0"*64))
                                assert history()==before
                                # Last old row was the later automatically delivered order.
                                # Its disappearance is not proof of dispute; only its
                                # stored receipt/pin makes the reviewed absence safe.
                                assert len(old)>1
                                missing_rows=[*old[:-1],*new_rows[len(old):]]
                                clock_ref[0]+=timedelta(seconds=30)
                                next_raw=new_source(missing_rows,clock_ref[0])
                                diagnostic_log=Mock()
                                cut.setattr(rollover_queue._LOG,"warning",diagnostic_log)
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                diagnostic_log.assert_called_once_with("Vendor rollover diagnostic: reason=%s counters=%s",
                                     "missing_prior_disabled",{"missing_prior":1,"prior_visible":len(old),"unseen_previous":0})
                                cut.setenv(rollover_queue.MISSING_PRIOR_FLAG,"1")
                                missed=v.action(session,own,"territories",op)
                                assert missed["ready"] and missed["pending"]==2
                                assert missed["missing_prior"]==1 and missed["missing_prior_counts"]["sent"]==1
                                assert missed["decision_digest"]!=preview["decision_digest"]
                                # A missing sent secondary row is also in the already
                                # validated disjoint route union. No route widening.
                                secondary_missing=[x for x in new_rows if not x["order"].endswith("-0000082")]
                                assert len(secondary_missing)==len(new_rows)-1
                                clock_ref[0]+=timedelta(seconds=30)
                                new_source(secondary_missing,clock_ref[0])
                                sec=v.action(session,own,"territories",op)
                                assert sec["missing_prior_counts"]["sent"]==1 and sec["missing_prior"]==1
                                assert sec["pending"]==2
                                # Tamper the fixture's secondary sent route pin; exact
                                # destination qualification must still reject.
                                route_table="wokker_vendor_reviews.order_observation_route"
                                seen_table="wokker_vendor_reviews.order_observation_seen"
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT observation_hash,topic_id FROM "+route_table+
                                        " WHERE observation_hash IN(SELECT observation_hash FROM "+seen_table+
                                        " WHERE restaurant_key='point1' AND display_day=%s AND rating=5 AND state='sent')",(quiet_day,))
                                    prior_pins=cur.fetchall();assert prior_pins
                                    for ident,topic in prior_pins:
                                        cur.execute("UPDATE "+route_table+" SET topic_id=%s WHERE observation_hash=%s",(topic+1,ident))
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                with conn,conn.cursor() as cur:
                                    for ident,topic in prior_pins:
                                        cur.execute("UPDATE "+route_table+" SET topic_id=%s WHERE observation_hash=%s",(topic,ident))
                                    cur.execute("SELECT observation_hash,receipt FROM "+seen_table+
                                        " WHERE restaurant_key='point1' AND display_day=%s AND rating=5 AND state='sent'",(quiet_day,))
                                    sent_receipts=cur.fetchall();assert sent_receipts and all(x[1]>0 for x in sent_receipts)
                                    for ident,receipt in sent_receipts:
                                        cur.execute("UPDATE "+seen_table+" SET state='unconfirmed',receipt=NULL WHERE observation_hash=%s",(ident,))
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                with conn,conn.cursor() as cur:
                                    for ident,receipt in sent_receipts:
                                        cur.execute("UPDATE "+seen_table+" SET state='sent',receipt=%s WHERE observation_hash=%s",(receipt,ident))
                                # Actual isolated DB witnesses outside both territories
                                # or beyond the reviewed ten-row bound remain refused.
                                with conn,conn.cursor() as cur:
                                    cur.execute("INSERT INTO "+seen_table+
                                        "(observation_hash,restaurant_key,display_day,rating,first_seen,visible,state) VALUES(%s,'fixture-outside',%s,3,%s,true,'baseline')",
                                        ("f"*64,quiet_day,next_stamp))
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                with conn,conn.cursor() as cur:
                                    cur.execute("DELETE FROM "+seen_table+" WHERE observation_hash=%s",("f"*64,))
                                    artificial=[("%064x"%i) for i in range(1,12)]
                                    for ident in artificial:
                                        cur.execute("INSERT INTO "+seen_table+
                                            "(observation_hash,restaurant_key,display_day,rating,first_seen,visible,state) VALUES(%s,'point2',%s,3,%s,true,'baseline')",
                                            (ident,quiet_day,next_stamp))
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                with conn,conn.cursor() as cur:
                                    cur.execute("DELETE FROM "+seen_table+" WHERE observation_hash=ANY(%s::text[])",(artificial,))
                                # Restore the original primary-missing snapshot with a
                                # new timestamp; previous approval digest is invalid.
                                clock_ref[0]+=timedelta(seconds=30)
                                next_raw=new_source(missing_rows,clock_ref[0])
                                missed=v.action(session,own,"territories",op)
                                assert missed["ready"] and missed["missing_prior_counts"]["sent"]==1
                                assert history()==before and sender.call_count==calls
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                                commit_op=dict(commit_op,decision_digest=missed["decision_digest"])
                                cut.setenv(rollover_queue.MISSING_PRIOR_FLAG,"0")
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                                cut.setenv(rollover_queue.MISSING_PRIOR_FLAG,"1")
                                # Separate owner proof preflight is OFF by default. When armed,
                                # a valid partial payload missing one current identity is never
                                # mistaken for comment absence, nor allowed to stage. The real
                                # pinned listener leases the same exact snapshot and proof.
                                from utils import vendor_partial_order_proof as partial,vendor_deferred_comment as deferred
                                with conn,conn.cursor() as cur:
                                    ddl=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
                                    cur.execute(ddl[ddl.index("CREATE TABLE "+deferred.TABLE):ddl.index("ALTER TABLE "+deferred.TABLE)])
                                cut.setenv(partial.FLAG,"1")
                                from utils import vendor_order_standing_grant as standing
                                # Standing route is the exact previous durable own receipt.
                                # The reviewed receiver must NOT disable it just to permit
                                # paused READ; the source has its separate standing environment.
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT route_sha256 FROM "+auto.TABLE+" WHERE observed_at=%s AND kind='current'",(next_stamp,))
                                    route_pin=cur.fetchone()[0]
                                scope_sha="d"*64
                                cut.setenv(standing.FLAG,"1")
                                cut.setenv(standing.SCOPE_SHA,scope_sha)
                                cut.setenv(standing.ROUTE_SHA,route_pin)
                                epoch=standing.effective_epoch(scope_sha,route_pin)
                                cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch)
                                # Ordinary validation is unchanged: standing+READ remains
                                # incompatible outside the specifically guarded review.
                                with pytest.raises(ValueError):standing.enabled()
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                cut.setenv(rollover_queue.PROOF_PREFLIGHT_FLAG,"1")
                                grant=(epoch,next_stamp,end,b"fixture")
                                snap=wire.parse(next_raw,pins)
                                items=[x for x in snap.observation["rows"] if x["visible_order_number"].endswith(("0000303","0000304"))]
                                assert len(items)==2
                                def lease_proof(proofs):
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(next_raw,epoch,proofs))
                                    # Two process environments: source standing never has receiver
                                    # CUTOVER_RECOVERY_READ. Construct source with ordinary strict
                                    # standing validation, restore receiver's READ before action.
                                    cut.setenv(drain.READ,"0")
                                    try:
                                        server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                             lambda stamp:(VENDOR,(pins,end,False,b"fixture")),lambda:clock_ref[0],lambda base,stamp:grant)
                                    finally:cut.setenv(drain.READ,"1")
                                visible=partial.evidence(items[0],clock_ref[0],clock_ref[0],"synthetic-private-comment")
                                absent=partial.evidence(items[1],clock_ref[0],clock_ref[0],None)
                                lease_proof([visible,absent])
                                # Exact route compare: a syntactically valid wrong pin plus
                                # matching wrong epoch is still refused under locked DB route.
                                wrong_route="0"*64
                                assert route_pin!=wrong_route
                                cut.setenv(standing.ROUTE_SHA,wrong_route)
                                epoch=standing.effective_epoch(scope_sha,wrong_route)
                                grant=(epoch,next_stamp,end,b"fixture")
                                cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch)
                                lease_proof([visible,absent])
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                cut.setenv(standing.ROUTE_SHA,route_pin)
                                epoch=standing.effective_epoch(scope_sha,route_pin)
                                grant=(epoch,next_stamp,end,b"fixture")
                                cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch)
                                lease_proof([visible,absent])
                                for flag in (standing.PREFIX+"GROUP_RECOVERY",auto.PREFIX+"ORDER_ALERTS",drain.SEND):
                                    cut.setenv(flag,"1")
                                    with pytest.raises(v.Conflict):v.action(session,own,"territories",op)
                                    cut.setenv(flag,"0")
                                assert history()==before and sender.call_count==calls
                                lease_proof([visible])
                                pre=v.action(session,own,"territories",op)
                                assert pre["ordinary_proof"]=={"eligible":2,"visible":1,"absent":0,"unverified":0,"missing":1}
                                assert pre["ready"] is False and pre["pending"]==2
                                assert "synthetic-private-comment" not in repr(pre)
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit_op,decision_digest=pre["decision_digest"]))
                                assert history()==before and sender.call_count==calls
                                assert server.slot.acknowledged()==prior_ack
                                lease_proof([visible,absent])
                                guarded=v.action(session,own,"territories",op)
                                assert guarded["ready"] and guarded["ordinary_proof"]=={"eligible":2,"visible":1,"absent":1,"unverified":0,"missing":0}
                                # The old unguarded approval and changed same-snapshot proof cannot
                                # authorize the protected staging transaction.
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                                lease_proof([visible,partial.evidence(items[1],clock_ref[0],clock_ref[0],reason="layout_unverified")])
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",dict(commit_op,decision_digest=guarded["decision_digest"]))
                                unverified=v.action(session,own,"territories",op)
                                assert unverified["ready"] and unverified["ordinary_proof"]=={"eligible":2,"visible":1,"absent":0,"unverified":1,"missing":0}
                                assert history()==before and sender.call_count==calls
                                commit_op=dict(commit_op,decision_digest=unverified["decision_digest"])
                                assert v.action(session,own,"territories",commit_op)=={"state":"new_day_staged_without_send","pending":2,"primary":1,"secondary":1}
                                after=history()
                                assert set(before)<=set(after) and all(after[k]==x for k,x in before.items())
                                assert state_counts()["pending"]==2 and sender.call_count==calls
                                assert server.slot.acknowledged()==prior_ack!=hashlib.sha256(next_raw).hexdigest()
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT kind,queued,state FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(hashlib.sha256(next_raw).hexdigest(),))
                                    assert cur.fetchone()==("current",2,"prepared")
                                with pytest.raises(v.Conflict):v.action(session,own,"territories",commit_op)
                                return
                            if quarantine_case=="auto_rollover":
                                from utils import vendor_auto_rollover as rollover_auto,vendor_partial_order_proof as partial,vendor_deferred_comment as deferred
                                with conn,conn.cursor() as cur:
                                    ddl=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
                                    cur.execute(ddl[ddl.index("CREATE TABLE "+deferred.TABLE):ddl.index("ALTER TABLE "+deferred.TABLE)])
                                cut.setenv(partial.FLAG,"1")
                                cut.setenv(partial.ROLLOVER_FLAG,"1")
                                newday=quiet_day+timedelta(days=1)
                                boundary=datetime.combine(newday,datetime.min.time(),v.MOSCOW).astimezone(timezone.utc)
                                recent=max(next_stamp+timedelta(seconds=15),boundary-timedelta(minutes=5))
                                if recent>=boundary:recent=next_stamp
                                end=boundary+timedelta(minutes=10)
                                epoch3=str(uuid4());grant3=(epoch3,recent,end,b"fixture")
                                wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",end,pins,b"test-auto-rollover")
                                cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch3)
                                cut.setenv(alert_sender.PREFIX+"ORDER_FROM",recent.isoformat())
                                cut.setenv(alert_sender.PREFIX+"ORDER_UNTIL",end.isoformat())
                                def publish_current(rows,fromday,today,stamp,items):
                                    current=pack_observation(VENDOR,rows,len(rows),stamp,fromday,today)
                                    raw=periodic_publish(source_fd,pins,current,stamp)
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(raw,epoch3,items))
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                         lambda stamp:(VENDOR,(pins,end,False,b"fixture")),lambda:clock_ref[0],lambda base,stamp:grant3)
                                    return current,raw
                                clock_ref[0]=recent
                                before=history();calls=sender.call_count
                                if recent>next_stamp:
                                    prev,_=publish_current(next_rows,quiet_day-timedelta(days=1),quiet_day,recent,[])
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                else:
                                    prev=next_obs
                                assert history()==before and sender.call_count==calls
                                newstamp=boundary+timedelta(seconds=10);clock_ref[0]=newstamp
                                old=[dict(x,day="Вчера") for x in next_rows if x["day"]=="Сегодня"]
                                new_rows=old+[dict(cut_order(303,"point2",1,newday),day="Сегодня"),dict(cut_order(304,"point1",5,newday),day="Сегодня")]
                                current=pack_observation(VENDOR,new_rows,len(new_rows),newstamp,quiet_day,newday)
                                markers=partial.rollover(prev,current,VENDOR,grant3,newstamp)
                                assert len(markers)==2
                                new_cards={x["visible_order_number"][-7:]:x for x in current["rows"] if alert_proof.key(x) in markers}
                                verified=partial.evidence(new_cards["0000303"],newstamp,newstamp,"Синтетический комментарий")
                                unknown=partial.evidence(new_cards["0000304"],newstamp,newstamp,reason="layout_unverified")
                                _,newraw=publish_current(new_rows,quiet_day,newday,newstamp,[verified])
                                with pytest.raises(auto.Blocked,match="rollover_requires_owner_review"):
                                    asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert history()==before and sender.call_count==calls
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT count(*) FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(hashlib.sha256(newraw).hexdigest(),))
                                    assert cur.fetchone()[0]==0
                                _,newraw=publish_current(new_rows,quiet_day,newday,newstamp,[verified,unknown])
                                cut.setenv(partial.ROLLOVER_FLAG,"0")
                                with pytest.raises(auto.Blocked,match="rollover_requires_owner_review"):
                                    asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert history()==before and sender.call_count==calls
                                cut.setenv(partial.ROLLOVER_FLAG,"1")
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert sender.call_count==calls+1 and state_counts()["pending"]==1
                                assert sender.call_args.args[1:3]==(-1001234567890,8)
                                assert "Синтетический комментарий" in sender.call_args.args[3]
                                after=history();assert all(after[k]==x for k,x in before.items())
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT kind,queued,state FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(hashlib.sha256(newraw).hexdigest(),))
                                    assert cur.fetchone()==("current",2,"acknowledged")
                                    cur.execute("SELECT d.reason,s.state FROM "+deferred.TABLE+" d JOIN "+obs.SCHEMA+".order_observation_seen s USING(observation_hash)")
                                    assert cur.fetchone()==("layout_unverified","pending")
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                                assert sender.call_count==calls+1
                                newer=newstamp+timedelta(seconds=30);clock_ref[0]=newer
                                third=dict(cut_order(305,"point2",2,newday),day="Сегодня")
                                newer_rows=new_rows+[third]
                                newer_obs=pack_observation(VENDOR,newer_rows,len(newer_rows),newer,quiet_day,newday)
                                third_card=next(x for x in newer_obs["rows"] if x["visible_order_number"].endswith("0000305"))
                                resolved=partial.evidence(new_cards["0000304"],newstamp,newer,None)
                                third_proof=partial.evidence(third_card,newer,newer,None)
                                publish_current(newer_rows,quiet_day,newday,newer,[resolved,third_proof])
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert sender.call_count==calls+3 and not state_counts().get("pending")
                                assert {x.args[1:3] for x in sender.call_args_list[-2:]}=={(-1001234567890,8),(-1009876543210,9)}
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                                assert sender.call_count==calls+3
                                return
                            # Partial ordinary proof: a current exact card may
                            # lack safe comment evidence, without poisoning a
                            # different independently verified order or receipt.
                            from utils import vendor_partial_order_proof as partial,vendor_deferred_comment as deferred
                            with conn,conn.cursor() as cur:
                                ddl=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
                                cur.execute(ddl[ddl.index("CREATE TABLE "+deferred.TABLE):ddl.index("ALTER TABLE "+deferred.TABLE)])
                            cut.setenv(partial.FLAG,"1")
                            if quarantine_case=="missing_deferred":
                                from utils import vendor_order_standing_grant as standing
                                from utils import vendor_visibility_tombstones as tombstone
                                # The original deferred record itself must be
                                # created under this exact standing epoch/route.
                                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                                    cfg=obs.config();_,binding,_,names,points=obs.locked_context(cur,cfg)
                                    route_sha=auto.route_digest(cur,cfg,binding,names,points)
                                conn.rollback()
                                for flag in standing.INCOMPATIBLE:cut.setenv(flag,"0")
                                source_sha="b"*64
                                epoch2=standing.effective_epoch(source_sha,route_sha)
                                permit_end2=next_stamp+timedelta(days=2)
                                grant_proof=(epoch2,stamp2,permit_end2,b"fixture-alert")
                                wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",permit_end2,pins,b"test-alert")
                                cut.setenv(standing.FLAG,"1")
                                cut.setenv(standing.SCOPE_SHA,source_sha)
                                cut.setenv(standing.ROUTE_SHA,route_sha)
                                cut.setenv(tombstone.FLAG,"1")
                                cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch2)
                                cut.setenv(alert_sender.PREFIX+"ORDER_UNTIL",permit_end2.isoformat())
                            part_stamp=next_stamp+timedelta(seconds=20);clock_ref[0]=part_stamp
                            part_rows=next_rows+[cut_order(101,"point2",1),cut_order(102,"point1",5)]
                            part_obs=pack_observation(VENDOR,part_rows,len(part_rows),part_stamp,quiet_day-timedelta(days=1),quiet_day)
                            part_raw=wire.envelope(pins,part_obs)
                            selected={x["visible_order_number"][-7:]:x for x in part_obs["rows"] if x["visible_order_number"].endswith(("0000101","0000102"))}
                            missing=partial.evidence(selected["0000101"],part_stamp,part_stamp,reason="layout_unverified")
                            sibling=partial.evidence(selected["0000102"],part_stamp,part_stamp,None)
                            stage.publish(source_fd,alert_proof.FILE,partial.build(part_raw,epoch2,[missing]))
                            periodic_publish(source_fd,pins,part_obs,part_stamp)
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],lambda base,stamp:grant_proof)
                            server.slot=slot
                            with pytest.raises(auto.Blocked,match="order_alert_proof_unverified"):
                                asyncio.run(auto.cycle(lambda:clock_ref[0]))
                            assert state_counts()["pending"]==2 and sender.call_count==before_calls+8
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT count(*) FROM "+deferred.TABLE)
                                assert cur.fetchone()[0]==0
                            if quarantine_case in ("stale_refresh","stale_refresh_late"):
                                # Prepared receipt lost its proof before any claim.
                                # A new source lease arrives after the original feed
                                # is >10 minutes old; the old code deadlocks on freshness.
                                old_digest=hashlib.sha256(part_raw).hexdigest()
                                fresh_stamp=part_stamp+timedelta(minutes=11);clock_ref[0]=fresh_stamp
                                if quarantine_case=="stale_refresh_late":clock_ref[0]+=timedelta(minutes=4)
                                fresh_rows=part_rows+[cut_order(103,"point2",2)]
                                fresh_obs=pack_observation(VENDOR,fresh_rows,len(fresh_rows),fresh_stamp,quiet_day-timedelta(days=1),quiet_day)
                                fresh_raw=wire.envelope(pins,fresh_obs)
                                fresh_card=next(x for x in fresh_obs["rows"] if x["visible_order_number"].endswith("0000103"))
                                one=partial.evidence(selected["0000101"],part_stamp,fresh_stamp,"Повторно проверен")
                                two=partial.evidence(selected["0000102"],part_stamp,fresh_stamp,None)
                                three=partial.evidence(fresh_card,fresh_stamp,fresh_stamp,None)
                                def stage_new(items):
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(fresh_raw,epoch2,items))
                                    periodic_publish(source_fd,pins,fresh_obs,fresh_stamp)
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                        lambda:clock_ref[0],lambda base,stamp:grant_proof)
                                before=history();calls=sender.call_count
                                stage_new([one,three])
                                with pytest.raises(auto.Blocked,match="order_alert_proof_unverified"):
                                    asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                # No missing proof is inferred; no partial deferral or send.
                                assert history()==before and sender.call_count==calls
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT count(*) FROM "+deferred.TABLE);assert cur.fetchone()[0]==0
                                    cur.execute("SELECT observed_at FROM wokker_vendor_reviews.order_observation_feed WHERE singleton");assert cur.fetchone()[0]==part_stamp
                                stage_new([one,two,three])
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                if quarantine_case=="stale_refresh_late":
                                    assert state_counts()["pending"]==3 and sender.call_count==calls
                                    with conn,conn.cursor() as cur:
                                        cur.execute("SELECT count(*) FROM "+deferred.TABLE);assert cur.fetchone()[0]==3
                                        cur.execute("SELECT observed_at FROM wokker_vendor_reviews.order_observation_feed WHERE singleton");assert cur.fetchone()[0]==fresh_stamp
                                    later=fresh_stamp+timedelta(minutes=5);clock_ref[0]=later
                                    later_obs=pack_observation(VENDOR,fresh_rows,len(fresh_rows),later,quiet_day-timedelta(days=1),quiet_day)
                                    later_raw=wire.envelope(pins,later_obs)
                                    later_proofs=[partial.evidence(selected["0000101"],part_stamp,later,"Повторно проверен"),partial.evidence(selected["0000102"],part_stamp,later,None),partial.evidence(fresh_card,fresh_stamp,later,None)]
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(later_raw,epoch2,later_proofs))
                                    periodic_publish(source_fd,pins,later_obs,later)
                                    assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert not state_counts().get("pending") and sender.call_count==calls+3
                                assert {call.args[1:3] for call in sender.call_args_list[-3:]}=={(-1001234567890,8),(-1009876543210,9)}
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT state FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(old_digest,))
                                    assert cur.fetchone()==("superseded_unconfirmed",)
                                    cur.execute("SELECT d.origin_snapshot_sha256,d.source_first_seen,d.checked_at,d.reason,s.state,count(c.observation_hash) FROM "+deferred.TABLE+" d JOIN "+deferred.SEEN+" s USING(observation_hash) LEFT JOIN "+alert_sender.TABLE+" c USING(observation_hash) WHERE d.origin_snapshot_sha256=%s GROUP BY d.origin_snapshot_sha256,d.source_first_seen,d.checked_at,d.reason,s.state",(old_digest,))
                                    assert cur.fetchone()==(old_digest,part_stamp,fresh_stamp,"lease_margin","sent",2)
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty" and sender.call_count==calls+3
                                return
                            # Fresh same raw snapshot, complete explicit v2
                            # evidence set; no unknown text is converted to null.
                            stage.publish(source_fd,alert_proof.FILE,partial.build(part_raw,epoch2,[missing,sibling]))
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],lambda base,stamp:grant_proof)
                            server.slot=slot
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                            assert state_counts()["pending"]==1 and sender.call_count==before_calls+9
                            assert sender.call_args.args[1:3]==(-1009876543210,9)
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT d.observation_hash,d.proof_state,d.reason,s.state,a.state FROM "+deferred.TABLE+" d JOIN wokker_vendor_reviews.order_observation_seen s USING(observation_hash) JOIN "+auto.TABLE+" a ON a.snapshot_sha256=d.origin_snapshot_sha256")
                                deferred_id,proof_state,reason,seen_state,receipt_state=cur.fetchone()
                                assert (proof_state,reason,seen_state,receipt_state)==("unverified","layout_unverified","pending","acknowledged")
                                cur.execute("SELECT count(*) FROM "+alert_sender.TABLE+" WHERE observation_hash=%s",(deferred_id,))
                                assert cur.fetchone()[0]==0
                            status=v.action(session,own,"read",{"auto_intake_status":True})["auto_intake_status"]
                            assert status["pending"]==status["deferred"]==1 and status["state"]=="comment_deferred"
                            if quarantine_case=="missing_deferred":
                                # Actual original durable deferred receipt, no claim.
                                # Five independent new orders and one missing exact
                                # pending must not poison the normal full snapshot.
                                stamp3=part_stamp+timedelta(seconds=20);clock_ref[0]=stamp3
                                added=[cut_order(n,"point2" if n%2 else "point1",1 if n%2 else 5) for n in range(110,115)]
                                absent_rows=[x for x in part_rows if not x["order"].endswith("0000101")]+added
                                def publish_missing(rows,stamp,items=None):
                                    captured=pack_observation(VENDOR,rows,len(rows),stamp,quiet_day-timedelta(days=1),quiet_day)
                                    raw_packet=wire.envelope(pins,captured)
                                    if items is None:
                                        items=[partial.evidence(x,stamp,stamp,None) for x in captured["rows"] if x["visible_order_number"].endswith(tuple(f"{n:07d}" for n in range(110,115)))]
                                    stage.publish(source_fd,alert_proof.FILE,partial.build(raw_packet,epoch2,items))
                                    periodic_publish(source_fd,pins,captured,stamp)
                                    server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                        lambda:clock_ref[0],lambda base,stamp:grant_proof)
                                    return raw_packet
                                absent_raw=publish_missing(absent_rows,stamp3)
                                packet=wire.parse(absent_raw,pins);initial=auto.config()
                                before=history();calls=sender.call_count
                                with pytest.raises(auto.Blocked,match="observation_changed"):
                                    asyncio.run(auto.cycle(lambda:clock_ref[0]))
                                assert history()==before and sender.call_count==calls
                                cut.setenv(auto.DEFERRED_MISSING_FLAG,"1")
                                # A missing original proof is not an allowed hold.
                                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                                    cur.execute("SELECT * FROM "+deferred.TABLE+" WHERE observation_hash=%s",(deferred_id,))
                                    d=dict(cur.fetchone())
                                conn.rollback()
                                with conn,conn.cursor() as cur:
                                    cur.execute("DELETE FROM "+deferred.TABLE+" WHERE observation_hash=%s",(deferred_id,))
                                with pytest.raises(auto.Blocked,match="comment_attestation_pending"):
                                    auto.inspect(initial,packet,stamp3)
                                with conn,conn.cursor() as cur:
                                    cols=list(d)
                                    cur.execute("INSERT INTO "+deferred.TABLE+" ("+",".join(cols)+") VALUES ("+",".join(["%s"]*len(cols))+")",tuple(d[k] for k in cols))
                                    # A claim is an independent irreversible fence
                                    # even if a corrupted fixture still says pending.
                                    cur.execute("INSERT INTO "+alert_sender.TABLE+" (observation_hash,snapshot_sha256,proof_epoch,proof_sha256,proof_state,source_observed_at,route_sha256,binding_revision,claimed_at) VALUES(%s,%s,%s,%s,'absent',%s,%s,%s,%s)",
                                        (deferred_id,d["origin_snapshot_sha256"],d["proof_epoch"],d["proof_sha256"],part_stamp,d["route_sha256"],d["binding_revision"],part_stamp))
                                with pytest.raises(auto.Blocked,match="comment_attestation_pending"):
                                    auto.inspect(initial,packet,stamp3)
                                with conn,conn.cursor() as cur:
                                    cur.execute("DELETE FROM "+alert_sender.TABLE+" WHERE observation_hash=%s",(deferred_id,))
                                changed=copy.deepcopy(absent_rows);changed[0]["rating"]=1 if changed[0]["rating"]!=1 else 5
                                changed_obs=pack_observation(VENDOR,changed,len(changed),stamp3,quiet_day-timedelta(days=1),quiet_day)
                                with pytest.raises(auto.Blocked,match="observation_changed"):
                                    auto.inspect(initial,wire.parse(wire.envelope(pins,changed_obs),pins),stamp3)
                                kind,decision_sha=auto.inspect(initial,packet,stamp3)
                                assert kind=="current"
                                with conn,conn.cursor() as cur:
                                    cur.execute("UPDATE "+deferred.TABLE+" SET proof_sha256=%s WHERE observation_hash=%s",("f"*64,deferred_id))
                                with pytest.raises(obs.Reject):auto.prepare(initial,packet,kind,decision_sha,stamp3)
                                with conn,conn.cursor() as cur:
                                    cur.execute("UPDATE "+deferred.TABLE+" SET proof_sha256=%s WHERE observation_hash=%s",(d["proof_sha256"],deferred_id))
                                assert history()==before and sender.call_count==calls
                                # Exact original decision now commits through
                                # the existing production ingest transaction.
                                auto.prepare(initial,packet,kind,decision_sha,stamp3)
                                assert state_counts()["pending"]==6
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT state,visible,receipt,order_number IS NOT NULL FROM "+deferred.SEEN+" WHERE observation_hash=%s",(deferred_id,))
                                    assert cur.fetchone()==("pending",False,None,True)
                                with pytest.raises(auto.Blocked,match="comment_attestation_pending"):
                                    auto.ack_ready(initial,packet.digest,stamp3)
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert sender.call_count==calls+5 and state_counts()["pending"]==1
                                assert set(before)<=set(history()) and all(history()[k]==x for k,x in before.items())
                                assert {call.args[1:3] for call in sender.call_args_list[-5:]}=={(-1001234567890,8),(-1009876543210,9)}
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT state,queued FROM "+auto.TABLE+" WHERE snapshot_sha256=%s",(packet.digest,))
                                    assert cur.fetchone()==("acknowledged",5)
                                    cur.execute("SELECT count(*) FROM "+alert_sender.TABLE+" WHERE observation_hash=%s",(deferred_id,))
                                    assert cur.fetchone()[0]==0
                                status=v.action(session,own,"read",{"auto_intake_status":True})["auto_intake_status"]
                                assert status["pending"]==status["deferred"]==status["deferred_not_visible"]==1
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty" and sender.call_count==calls+5
                                # Reappearing exact witness with an old proof is
                                # not independently rechecked in this snapshot.
                                restored_rows=part_rows+added
                                reappear=stamp3+timedelta(seconds=20);clock_ref[0]=reappear
                                stale_item=partial.evidence(selected["0000101"],part_stamp,part_stamp,None)
                                publish_missing(restored_rows,reappear,[stale_item])
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                assert sender.call_count==calls+5 and state_counts()["pending"]==1
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT visible,state,receipt FROM "+deferred.SEEN+" WHERE observation_hash=%s",(deferred_id,))
                                    assert cur.fetchone()==(True,"pending",None)
                                # Withdraw again with no proof; already-known
                                # identities never become new queued observations.
                                withdrawn_stamp=reappear+timedelta(seconds=20);clock_ref[0]=withdrawn_stamp
                                publish_missing(absent_rows,withdrawn_stamp,[])
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                # Quiet next-day baseline retains prior missing
                                # pending and does not send/replay it.
                                rollover_stamp=withdrawn_stamp+timedelta(days=1);clock_ref[0]=rollover_stamp
                                rollover_day=rollover_stamp.astimezone(v.MOSCOW).date()
                                old_rows=[dict(x,day="Вчера") for x in absent_rows if x["day"]=="Сегодня"]
                                rollover_obs=pack_observation(VENDOR,old_rows,len(old_rows),rollover_stamp,quiet_day,rollover_day)
                                rollover_raw=wire.envelope(pins,rollover_obs)
                                stage.publish(source_fd,alert_proof.FILE,partial.build(rollover_raw,epoch2,[]))
                                periodic_publish(source_fd,pins,rollover_obs,rollover_stamp)
                                server.slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),
                                    lambda stamp:(VENDOR,(pins,permit_end2,False,b"fixture")),lambda:clock_ref[0],lambda base,stamp:grant_proof)
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                                with conn,conn.cursor() as cur:
                                    cur.execute("SELECT state,visible,receipt,order_number IS NOT NULL FROM "+deferred.SEEN+" WHERE observation_hash=%s",(deferred_id,))
                                    assert cur.fetchone()==("pending",False,None,True)
                                    cur.execute("SELECT count(*) FROM "+alert_sender.TABLE+" WHERE observation_hash=%s",(deferred_id,))
                                    assert cur.fetchone()[0]==0
                                assert sender.call_count==calls+5
                                return
                            # A new current proof in the other topic must proceed
                            # while the original unknown is still durable.
                            part2_stamp=part_stamp+timedelta(seconds=20);clock_ref[0]=part2_stamp
                            part2_rows=part_rows+[cut_order(103,"point2",2)]
                            part2_obs=pack_observation(VENDOR,part2_rows,len(part2_rows),part2_stamp,quiet_day-timedelta(days=1),quiet_day)
                            part2_raw=wire.envelope(pins,part2_obs)
                            two=[partial.evidence(x,part2_stamp,part2_stamp,"Новый test@example.net") for x in part2_obs["rows"] if x["visible_order_number"].endswith("0000103")]
                            two.append(partial.evidence(selected["0000101"],part_stamp,part2_stamp,reason="layout_unverified"))
                            stage.publish(source_fd,alert_proof.FILE,partial.build(part2_raw,epoch2,two))
                            periodic_publish(source_fd,pins,part2_obs,part2_stamp)
                            cut.setenv(partial.FLAG,"0")
                            with pytest.raises(auto.Blocked,match="order_alert_exact_receipt_required|comment_attestation_pending|source_not_healthy"):
                                asyncio.run(auto.cycle(lambda:clock_ref[0]))
                            cut.setenv(partial.FLAG,"1")
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                            assert sender.call_count==before_calls+10 and state_counts()["pending"]==1
                            assert sender.call_args.args[1:3]==(-1001234567890,8)
                            # New full exact snapshot, zero newly queued, but a
                            # genuinely re-read prior deferred card is now valid.
                            part3_stamp=part2_stamp+timedelta(seconds=20);clock_ref[0]=part3_stamp
                            part3_obs=pack_observation(VENDOR,part2_rows,len(part2_rows),part3_stamp,quiet_day-timedelta(days=1),quiet_day)
                            part3_raw=wire.envelope(pins,part3_obs)
                            fresh_item=partial.evidence(selected["0000101"],part_stamp,part3_stamp,"Подтверждённый текст test@example.net")
                            stage.publish(source_fd,alert_proof.FILE,partial.build(part3_raw,epoch2,[fresh_item]))
                            periodic_publish(source_fd,pins,part3_obs,part3_stamp)
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                            assert sender.call_count==before_calls+11 and not state_counts().get("pending")
                            assert sender.call_args.args[1:3]==(-1001234567890,8) and "test@example.net" not in repr(sender.call_args)
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT d.proof_state,s.state,count(c.observation_hash) FROM "+deferred.TABLE+" d JOIN wokker_vendor_reviews.order_observation_seen s USING(observation_hash) LEFT JOIN "+alert_sender.TABLE+" c USING(observation_hash) WHERE d.observation_hash=%s GROUP BY d.proof_state,s.state",(deferred_id,))
                                assert cur.fetchone()==("unverified","sent",1)
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                            assert sender.call_count==before_calls+11
                            # Valid evidence near lease margin is not attempted.
                            # It remains explicit waiting even over Moscow day.
                            old_stamp=part3_stamp+timedelta(seconds=20);clock_ref[0]=old_stamp
                            old_rows=part2_rows+[cut_order(104,"point1",4)]
                            old_obs=pack_observation(VENDOR,old_rows,len(old_rows),old_stamp,quiet_day-timedelta(days=1),quiet_day)
                            old_raw=wire.envelope(pins,old_obs)
                            old_item=next(x for x in old_obs["rows"] if x["visible_order_number"].endswith("0000104"))
                            stage.publish(source_fd,alert_proof.FILE,partial.build(old_raw,epoch2,[partial.evidence(old_item,old_stamp,old_stamp,None)]))
                            periodic_publish(source_fd,pins,old_obs,old_stamp)
                            clock_ref[0]=old_stamp+timedelta(minutes=4)
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                            assert sender.call_count==before_calls+11 and state_counts()["pending"]==1
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT d.observation_hash,d.proof_state,d.reason,s.state FROM "+deferred.TABLE+" d JOIN wokker_vendor_reviews.order_observation_seen s USING(observation_hash) WHERE s.state='pending'")
                                old_deferred,proof_state,reason,state=cur.fetchone()
                                assert (proof_state,reason,state)==("absent","lease_margin","pending")
                            # Faster private polling sees the exact ACKed old
                            # snapshot as empty; it does not attempt delivery or
                            # turn the retained observation into a new claim.
                            cut.setenv(auto.PREFIX+"FAST_PULL","1")
                            for delay in (1,2,3):
                                clock_ref[0]=old_stamp+timedelta(minutes=4,seconds=delay)
                                assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                                assert sender.call_count==before_calls+11
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT count(*) FROM "+alert_sender.TABLE+" WHERE observation_hash=%s",(old_deferred,))
                                assert cur.fetchone()[0]==0

                            rollover_stamp=old_stamp+timedelta(days=1);clock_ref[0]=rollover_stamp
                            rollover_day=rollover_stamp.astimezone(v.MOSCOW).date()
                            older_rows=[dict(x,day="Вчера") for x in old_rows if x["day"]=="Сегодня"]
                            rollover_obs=pack_observation(VENDOR,older_rows,len(older_rows),rollover_stamp,quiet_day,rollover_day)
                            wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",rollover_stamp+timedelta(hours=1),pins,b"test-rollover-partial")
                            cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","0")
                            rollover_raw=periodic_publish(source_fd,pins,rollover_obs,rollover_stamp)
                            slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,
                                lambda:clock_ref[0],serve_alerts=False)
                            server.slot=slot
                            assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                            assert slot.acknowledged()==hashlib.sha256(rollover_raw).hexdigest()
                            with conn,conn.cursor() as cur:
                                cur.execute("SELECT state,receipt,order_number IS NOT NULL FROM wokker_vendor_reviews.order_observation_seen WHERE observation_hash=%s",(old_deferred,))
                                assert cur.fetchone()==("pending",None,True)
                            status=v.action(session,own,"read",{"auto_intake_status":True})["auto_intake_status"]
                            assert status["pending"]==status["deferred"]==status["deferred_expired"]==1 and sender.call_count==before_calls+11
                            return
                        assert v.action(session,own,"territories",send_op)=={"state":"sent","sent":2}
                        assert sender.call_count==before_calls+5 and state_counts().get("pending",0)==0
                        assert {call.args[1:3] for call in sender.call_args_list[-2:]}=={(-1001234567890,8),(-1009876543210,9)}
                        assert all("test@example.net" not in repr(call) for call in sender.call_args_list[-2:])
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT proof_state,receipt_id FROM "+drain.CLAIMS+" ORDER BY proof_state")
                            assert [(x[0],str(x[1])) for x in cur.fetchall()]==[("absent",rec_id),("visible",rec_id)]
                        assert slot.acknowledged()==prior_receipt
                        with pytest.raises(v.Conflict):v.action(session,own,"territories",send_op)
                        assert sender.call_count==before_calls+5
                        cut.delenv(drain.READ);cut.delenv(drain.SEND)
                        cut.delenv(alert_sender.PREFIX+"ORDER_SOURCE_OK")
                        slot=periodic_listener.Slot(source_fd,receipt_fd,os.geteuid(),os.getegid(),slot.config,lambda:clock_ref[0])
                        server.slot=slot
                        # Separate order-observation sender: exact source proof,
                        # one durable claim per order, current two-territory pins.
                        alert_stamp=cut_stamp+timedelta(seconds=20);clock_ref[0]=alert_stamp
                        alert_rows=cut_rows+[cut_order(71,"point2",1),cut_order(72,"point1",4)]
                        alert_obs=pack_observation(VENDOR,alert_rows,len(alert_rows),alert_stamp,quiet_day-timedelta(days=1),quiet_day)
                        alert_raw=wire.envelope(pins,alert_obs)
                        epoch=str(uuid4());permit_end=alert_stamp+timedelta(hours=1)
                        wire_cfg=worker.Config(str(uuid4()),"127.0.0.1",permit_end,pins,b"test-alert")
                        grant_proof=(epoch,cut_stamp,permit_end,b"fixture-alert")
                        slot.read_alert_config=lambda base,stamp:grant_proof
                        new_rows=[x for x in alert_obs["rows"] if x["visible_order_number"].endswith(("0000071","0000072"))]
                        assert len(new_rows)==2
                        proof_rows=[alert_proof.evidence(x,"Гость: test@example.net +79991234567" if x["rating"]==1 else None,alert_stamp) for x in new_rows]
                        proof_raw=alert_proof.build(alert_raw,epoch,proof_rows)
                        stage_health=periodic.stage
                        stage_health.publish(source_fd,alert_proof.FILE,proof_raw)
                        periodic_publish(source_fd,pins,alert_obs,alert_stamp)
                        cut.setenv(auto.PREFIX+"AUTO_PREPARE","1")
                        for old,new in auto._SHORT.items():cut.delenv(auto.PREFIX+old,raising=False)
                        cut.setenv(auto.PREFIX+"PREP_SOURCE_OK","1")
                        cut.setenv(auto.PREFIX+"PREP_OWNER_ID",str(own))
                        cut.setenv(auto.PREFIX+"PREP_BINDING",bind)
                        cut.setenv(alert_sender.PREFIX+"ORDER_ALERTS","1")
                        with pytest.raises(auto.Blocked,match="order_alert_permission_required"):
                            asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        cut.setenv(alert_sender.PREFIX+"ORDER_SOURCE_OK","1")
                        cut.setenv(alert_sender.PREFIX+"ORDER_EPOCH",epoch)
                        cut.setenv(alert_sender.PREFIX+"ORDER_FROM",cut_stamp.isoformat())
                        cut.setenv(alert_sender.PREFIX+"ORDER_UNTIL",permit_end.isoformat())
                        # Actual peer returns exact proof; inject a missing proof
                        # at receiver to show the entire pending set blocks before
                        # any attempted claim or provider call.
                        original_exchange=worker._exchange
                        async def missing_evidence(*args,**kwargs):
                            reply=await original_exchange(*args,**kwargs)
                            if args[3:5]==("GET",alert_proof.PATH):
                                altered=wire.decode(reply);altered["proofs"]=altered["proofs"][:1]
                                return wire.encode(altered)
                            return reply
                        with cut.context() as missing:
                            missing.setattr(worker,"_exchange",missing_evidence)
                            with pytest.raises(auto.Blocked,match="order_alert_proof_unverified"):
                                asyncio.run(auto.cycle(lambda:clock_ref[0]))
                        assert state_counts()["pending"]==2 and sender.call_count==before_calls+5
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT count(*) FROM "+alert_sender.TABLE)
                            assert cur.fetchone()[0]==0
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="snapshot_acknowledged"
                        assert sender.call_count==before_calls+7 and state_counts().get("pending",0)==0
                        calls=sender.call_args_list[-2:]
                        assert {call.args[1:3] for call in calls}=={(-1001234567890,8),(-1009876543210,9)}
                        assert all("test@example.net" not in repr(call) and "79991234567" not in repr(call) for call in calls)
                        assert any("контакт скрыт" in repr(call) for call in calls)
                        with conn,conn.cursor() as cur:
                            cur.execute("SELECT proof_state,proof_sha256,snapshot_sha256 FROM "+alert_sender.TABLE+" ORDER BY proof_state")
                            rows=cur.fetchall()
                            assert [x[0] for x in rows]==["absent","visible"]
                            assert all(len(x[1])==64 and x[2]==hashlib.sha256(alert_raw).hexdigest() for x in rows)
                        assert slot.acknowledged()==hashlib.sha256(alert_raw).hexdigest()
                        assert asyncio.run(auto.cycle(lambda:clock_ref[0]))=="empty"
                        assert sender.call_count==before_calls+7
                        rollover_rows=alert_rows;quiet_stamp=alert_stamp
                        cut.delenv(alert_sender.PREFIX+"ORDER_ALERTS")
                        cut.delenv(auto.PREFIX+"AUTO_PREPARE")
                assert all(history()[i]==old for i,old in prior.items())
                with conn,conn.cursor() as cur:
                    cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_route")
                    assert cur.fetchone()[0]==6
                assert not v.action(session,own,"territories",op2("disable"))["binding"]["active"]
                # Keep the existing next scenario's snapshot/time consistent.
                rolled=rollover_rows;roll_at=quiet_stamp;new_day=quiet_day;d=quiet_day-timedelta(days=1)
            # Durable private-topic health lifecycle, independent of review sends.
            from utils import vendor_periodic_receiver as periodic, yandex_db
            from utils import vendor_periodic_stage as stage_health
            with conn,conn.cursor() as cur:
                ddl=(ROOT/"docs/sql/wokker-vendor-periodic-health.sql").read_text()
                cur.execute(ddl[ddl.index("CREATE TABLE wokker_vendor_reviews.order_observation_health_status"):ddl.index("ALTER TABLE wokker_vendor_reviews.order_observation_health_status")])
            with m.context() as cut:
                cut.setattr(yandex_db,"get_conn",pool)
                cut.setenv(periodic.PREFIX+"HEALTH_MONITOR","1")
                cut.setenv(periodic.PREFIX+"HEALTH_ALERT_ALLOWED","1")
                cut.setenv(periodic.PREFIX+"HEALTH_ALERT_BINDING",bind)
                alerts=Mock(return_value=701);cut.setattr(v,"send",alerts)
                ht=stamp+timedelta(seconds=30)
                ok=stage_health.health("healthy","healthy",ht,ht,2,"1"*64)
                stop=stage_health.health("stopped","activity_blocked",ht+timedelta(seconds=1),ht)
                checked=periodic.record(ok,ht)
                periodic.alert(ok,checked,ht);alerts.assert_not_called()
                checked=periodic.record(stop,ht+timedelta(seconds=1))
                periodic.alert(stop,checked,ht+timedelta(seconds=1))
                assert alerts.call_count==1 and alerts.call_args.args[1:3]==(-1001234567890,8)
                assert "ограничил" in alerts.call_args.args[3]
                checked=periodic.record(stop,ht+timedelta(seconds=2))
                periodic.alert(stop,checked,ht+timedelta(seconds=2))
                assert alerts.call_count==1
                assert periodic.last_verified(session,own)==ht
                checked=periodic.record(ok,ht+timedelta(seconds=3))
                periodic.alert(ok,checked,ht+timedelta(seconds=3))
                alerts.return_value=None
                checked=periodic.record(stop,ht+timedelta(seconds=4))
                periodic.alert(stop,checked,ht+timedelta(seconds=4))
                periodic.alert(stop,checked,ht+timedelta(seconds=4))
                assert alerts.call_count==2
                with conn,conn.cursor() as cur:
                    cur.execute("SELECT state,count(*) FROM wokker_vendor_reviews.order_observation_health_incident GROUP BY state")
                    assert dict(cur.fetchall())=={"sent":1,"unconfirmed":1}
            assert sender.call_count==13
            # Rollback rehearsal removes only the additive empty/inactive schema
            # in disposable PostgreSQL; old rows and binding survive.
            with conn,conn.cursor() as cur:
                cur.execute("DROP TABLE wokker_vendor_reviews.order_observation_route,wokker_vendor_reviews.order_observation_second_binding")
                cur.execute("SELECT revision,chat_id,topic_id FROM wokker_vendor_reviews.binding")
                assert cur.fetchone()==old_binding
            assert all(history()[i]==old for i,old in prior.items())
            # A second disposable calendar boundary proves an unconfirmed
            # provider attempt remains terminal; no old/new digest can retry it.
            stamp=roll_at+timedelta(seconds=90)
            later=rolled+[{"order":f"Заказ № {new_day.strftime('%y%m%d')}-0000012",
                           "address":VENDOR["point2"],"day":"Сегодня","rating":5}]
            new_obs=pack_observation(VENDOR,later,len(later),stamp,d,new_day)
            assert obs.ingest(header,new_obs,stamp)["queued"]==1
            tomorrow=roll_at+timedelta(days=1,seconds=-30)
            tomorrow_day=tomorrow.astimezone(v.MOSCOW).date()
            now_visible=[dict(x,day="Вчера") for x in later if x["day"]=="Сегодня"]
            another=pack_observation(VENDOR,now_visible,len(now_visible),tomorrow,new_day,tomorrow_day)
            next_batch=wire.parse(wire.envelope(pins,another),pins)
            with m.context() as cut:
                cut.setenv(worker.PREFIX+"REVIEW_ENABLED","1")
                cut.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
                cut.delenv(worker.PREFIX+"RECOVERY_ALLOWED",raising=False)
                no_permission=review.preview(header,session,own,next_batch,lambda:True,tomorrow)
                assert no_permission["pending_recoverable"]==1 and not no_permission["recover_ready"]
                with pytest.raises(obs.Reject):review.recover_one(header,session,own,next_batch,no_permission["decision_digest"],lambda:True,tomorrow)
                cut.setenv(worker.PREFIX+"RECOVERY_ALLOWED","1")
                permitted=review.preview(header,session,own,next_batch,lambda:True,tomorrow)
                assert permitted["recover_ready"] and permitted["decision_digest"]!=no_permission["decision_digest"]
                with pytest.raises(obs.Reject):review.recover_one(header,session,own,next_batch,permitted["decision_digest"],lambda:False,tomorrow)
                assert state_counts()["pending"]==1 and sender.call_count==13
                cut.setattr(sender,"return_value",None)
                assert review.recover_one(header,session,own,next_batch,permitted["decision_digest"],lambda:True,tomorrow,comment_proof=attestation(permitted))=={"state":"unconfirmed"}
                uncertain=review.preview(header,session,own,next_batch,lambda:True,tomorrow)
                assert uncertain["uncertain"]==1 and uncertain["pending_total"]==0 and not uncertain["recover_ready"] and not uncertain["rollover_ready"] and not uncertain["disposition_ready"]
                for digest in (permitted["decision_digest"],uncertain["decision_digest"]):
                    with pytest.raises(obs.Reject):review.recover_one(header,session,own,next_batch,digest,lambda:True,tomorrow)
                    with pytest.raises(obs.Reject):review.commit(header,session,own,next_batch,digest,lambda:True,tomorrow)
                assert state_counts()["unconfirmed"]==1 and sender.call_count==14
            # Conflicting scope on a single destination must not broaden sends.
            with conn,conn.cursor() as cur:
                cur.execute("""INSERT INTO wokker_yandex_ratings.binding(schedule_id,revision,owner_id,territory_id,
                    chat_id,topic_id,topic_link,daily_time,weekdays,overview_periods,test_state)
                    VALUES(%s,%s,11,12,-1001234567890,8,'synthetic','16:00',ARRAY[0],'{}','untested')""",
                    (str(uuid4()),str(uuid4())))
            assert not v.action(session,own,"read",{})["observation_delivery_territory"]["ready"]
            with pytest.raises(obs.Reject):obs.next_pending(header,t+timedelta(seconds=92))
            assert sender.call_count==14
        with conn,conn.cursor() as cur:
            cur.execute("DELETE FROM wokker_yandex_ratings.binding")
            cur.execute("UPDATE public.restaurants SET territory_manager_id=NULL")
        v.action(session,own,"disable",{"revision":bind})
        v.action(session,own,"enable",{"revision":bind})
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
        digest_id,digest_secret=minted["vendor_digest"]
        with conn,conn.cursor() as cur:
            cur.execute("UPDATE wokker_yandex_collector.credential SET last_attempted_at=NOW()-INTERVAL '30 seconds' WHERE credential_id=%s",(digest_id,))
        stamp=datetime.now(timezone.utc)
        count_obs=visible_vendor_count_observation(stamp)
        for point in count_obs["points"]:point["observed_at"]=stamp.isoformat()
        counts=c.visible_vendor_count_payload(VENDOR,count_obs,stamp)
        assert a.ingest(digest_id,digest_secret,"vendor_digest",counts)[0]["count"]==60
        with conn,conn.cursor() as cur:
            cur.execute("SELECT COALESCE(SUM(all_count),0) FROM wokker_vendor_reviews.daily_counts")
            assert cur.fetchone()[0]==60
        monkeypatch.delenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED",raising=False)
        with pytest.raises(a.Reject):mint("vendor_reviews")
        vid,vsecret=minted["vendor_reviews"]
        with pytest.raises(a.Reject):a.ingest(vid,vsecret,"vendor_reviews",payload("vendor_reviews"))
        with pytest.raises(v.Conflict):v.action(session,own,"snapshot",{"revision":bind,"source":"vendor","snapshot":payload("vendor_reviews")["snapshot"]})
        with pytest.raises(v.Conflict):v.action(session,own,"dispatch",{"revision":bind,"source":"vendor"})
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_IDS_VERIFIED","1")
        # A flip back to the same generation does not re-arm; a changed generation invalidates old token.
        with pytest.raises(a.Reject):a.ingest(vid,vsecret,"vendor_reviews",payload("vendor_reviews"))
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_PROOF_GENERATION",str(uuid4()))
        v.action(session,own,"rearm",{"revision":bind,"source":"vendor"})
        with pytest.raises(a.Reject):a.ingest(vid,vsecret,"vendor_reviews",payload("vendor_reviews"))
        new_vid,new_vsecret=mint("vendor_reviews")
        fresh=payload("vendor_reviews",datetime.now(timezone.utc))
        assert a.ingest(new_vid,new_vsecret,"vendor_reviews",fresh)[0]["accepted"]
        with conn,conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM wokker_vendor_reviews.seen WHERE state='pending'")
            assert cur.fetchone()[0]==0
        # Disabling remains allowed even if target collision appeared.
        with conn,conn.cursor() as cur:
            cur.execute("INSERT INTO public.sales_telegram_schedules VALUES(-1001234567890,8)")
        stopped=v.action(session,own,"source",{"revision":bind,"source":"vendor","enabled":False})
        assert stopped["binding"]["sources"]["vendor"]["selected"] is False
        monkeypatch.delenv("WOKKER_MAPS_REVIEW_SHARE_VERIFIED",raising=False)
        with pytest.raises(a.Reject):mint("maps_reviews")
        next_id,next_secret=mint("vendor_ratings")
        with conn,conn.cursor() as cur:cur.execute("INSERT INTO public.restaurants VALUES('new','new','open')")
        with pytest.raises(a.Reject):a.ingest(next_id,next_secret,"vendor_ratings",payload("vendor_ratings"))
        with conn,conn.cursor() as cur:
            cur.execute("DELETE FROM public.restaurants WHERE key='new'")
            cur.execute("UPDATE public.users SET is_fired=true WHERE user_id=11")
        with pytest.raises(PermissionError):a.ingest(next_id,next_secret,"vendor_ratings",payload("vendor_ratings"))
        never.assert_not_called()
    finally:
        if quarantine_case:
            # Exact disposable collector DB, reset only the explicit fixture objects
            # before the unchanged comprehensive case runs against the same DSN.
            conn.rollback()
            with conn,conn.cursor() as cur:
                cur.execute("DROP SCHEMA IF EXISTS wokker_yandex_collector,wokker_yandex_ratings,wokker_vendor_reviews,wokker_yandex_acl CASCADE")
                cur.execute("DROP TABLE IF EXISTS public.users,public.web_sessions,public.control_guest_identity_history,public.restaurants,public.sales_telegram_schedules,public.telegram_group_reminders CASCADE")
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


def maps_share(card,review,tracking="share"):
    from urllib.parse import urlencode
    return "https://yandex.com/maps/org/"+card+"/reviews?"+urlencode({"reviews[publicId]":review,"utm_source":tracking})


def visible_maps_observation(now=NOW):
    obs=observation("maps_reviews",now)
    for i,p in enumerate(obs["points"]):
        p["observed_at"]=(now-timedelta(seconds=i)).isoformat()
        p["rows"]=[{"visible_share_href":maps_share(p["source_key"],("a"*24)+f"{i:02}"),
            "source_date":r["source_date"],"rating":r["rating"],"issue":r["issue"]} for r in p["rows"]]
    return obs


def visible_vendor_count_observation(now=NOW):
    obs=observation("vendor_digest",now)
    obs["visible_service_filter"]="eda"
    points=[]
    for i,p in enumerate(obs["points"]):
        days=[]
        for j,day in enumerate(p["days"]):
            ratings={k:0 for k in ("1","2","3","4","5")}
            if j==0:
                ratings["1"]=1;ratings["4"]=1;ratings["5"]=2
            days.append(dict(day,count_observed=True,expected_count=sum(ratings.values()),ratings=ratings))
        points.append({"restaurant_key":p["restaurant_key"],"source_key":p["source_key"],"complete":True,
            "observed_at":(now-timedelta(seconds=i)).isoformat(),"days":days})
    obs["points"]=points
    return obs


def test_observed_maps_share_shape_and_no_raw_ids_in_payload():
    from urllib.parse import urlencode
    stamp=NOW.astimezone(c.MOSCOW).replace(hour=12,minute=0,second=0,microsecond=0).astimezone(timezone.utc)
    card=next(iter(MAPS.values()))
    review="a"*26
    url=maps_share(card,review)
    assert c.maps_public_review_id(url,card)==review
    assert c.maps_public_review_id(maps_share(card,review,"different"),card)==review
    outer="https://t.me/share/url?"+urlencode({"url":url,"text":"not retained"})
    assert c.maps_public_review_id(outer,card)==review
    for bad in (maps_share("999",review),maps_share(card,"A"*26),maps_share(card,"a"*25),
        url.replace("yandex.com","evil.invalid"),url.replace("/reviews","/profile"),
        url+"&reviews%5BpublicId%5D="+"b"*26,url+"&author=unknown",
        url.replace("https://","http://"),url+"#fragment"):
        with pytest.raises(ValueError):c.maps_public_review_id(bad,card)
    obs=visible_maps_observation(stamp)
    p=c.visible_maps_payload(MAPS,obs,stamp,KEY)
    assert p["snapshot"]["expected_count"]==15 and len(p["snapshot"]["cards"])==15
    assert p["snapshot"]["observed_at"]==(stamp-timedelta(seconds=14)).isoformat()
    assert "visible_share_href" not in repr(p) and "yandex.com" not in repr(p) and "a"*24 not in repr(p)
    obs["points"][0]["rows"][0]["visible_share_href"]=maps_share("999","a"*26)
    with pytest.raises(ValueError):c.visible_maps_payload(MAPS,obs,stamp,KEY)
    obs=visible_maps_observation(stamp)
    obs["points"][0]["observed_at"]=(stamp-timedelta(minutes=11)).isoformat()
    with pytest.raises(ValueError):c.visible_maps_payload(MAPS,obs,stamp,KEY)
    obs=visible_maps_observation(stamp)
    obs["points"][0]["rows"].append(copy.deepcopy(obs["points"][0]["rows"][0]))
    obs["points"][0]["expected_count"]=2
    with pytest.raises(ValueError):c.visible_maps_payload(MAPS,obs,stamp,KEY)
    # A fresh-looking 14-second observation is still stale across Moscow midnight.
    midnight=stamp.astimezone(c.MOSCOW).replace(hour=0,minute=0,second=13).astimezone(timezone.utc)
    with pytest.raises(ValueError,match="stale_point"):
        c.visible_maps_payload(MAPS,visible_maps_observation(midnight),midnight,KEY)


def test_vendor_count_only_complete_all_five_and_no_fabricated_ids():
    from utils import yandex_review_digest as d
    stamp=NOW.astimezone(c.MOSCOW).replace(hour=12,minute=0,second=0,microsecond=0).astimezone(timezone.utc)
    obs=visible_vendor_count_observation(stamp)
    p=c.visible_vendor_count_payload(VENDOR,obs,stamp)
    assert "reviews" not in p["snapshot"] and "source_hash" not in repr(p) and p["snapshot"]["expected_count"]==60
    assert c.validate_count_coverage(p["coverage"],VENDOR,p["snapshot"]["coverage"])==60
    points=[{"key":k,"name":k} for k in VENDOR]
    _,_,counts=d.parse_complete_snapshot(p["snapshot"],points,stamp)
    assert sum(x[0] for x in counts.values())==15 and sum(x[1] for x in counts.values())==30
    for edit in (
        lambda o:o.update(visible_service_filter="all"),
        lambda o:o["points"].pop(),
        lambda o:o["points"][0]["days"].pop(),
        lambda o:o["points"][0]["days"][0].update(count_observed=False),
        lambda o:o["points"][0]["days"][0]["ratings"].pop("4"),
        lambda o:o["points"][0]["days"][0].update(expected_count=999),
        lambda o:o["points"][0]["days"][0]["ratings"].update({"1":True}),
    ):
        obs=visible_vendor_count_observation(stamp);edit(obs)
        with pytest.raises(ValueError):c.visible_vendor_count_payload(VENDOR,obs,stamp)
    bad=copy.deepcopy(p["snapshot"]);bad["coverage"][0]["ratings"]["4"]=999
    with pytest.raises(ValueError):d.parse_complete_snapshot(bad,points,stamp)
    bad=copy.deepcopy(p["snapshot"]);bad["coverage"].pop()
    with pytest.raises(ValueError):d.parse_complete_snapshot(bad,points,stamp)
    midnight=stamp.astimezone(c.MOSCOW).replace(hour=0,minute=0,second=13).astimezone(timezone.utc)
    with pytest.raises(ValueError,match="stale_point"):
        c.visible_vendor_count_payload(VENDOR,visible_vendor_count_observation(midnight),midnight)

def test_observation_tls_diagnostic_only_authenticated_private_peer(monkeypatch,caplog):
    import hashlib
    import logging
    from types import SimpleNamespace
    from multidict import CIMultiDict
    from utils import vendor_observation_transport as obs
    token="Z"*43
    config=("g","b","m",hashlib.sha256(token.encode()).hexdigest(),b"k"*32)
    transport=Mock()
    transport.get_extra_info.return_value=("10.20.30.40",443)
    req=SimpleNamespace(
        host=a.PORTAL_HOST,secure=False,transport=transport,query={},
        headers=CIMultiDict({"Authorization":"WokkerVendorObservation "+token,
                             "X-Forwarded-Proto":"https"}))
    monkeypatch.setattr(a,"_OBSERVATION_TLS_DIAG_SEEN",set())
    monkeypatch.delenv("WOKKER_COLLECTOR_TLS_PROXY_IPS",raising=False)
    assert not a.transport_secure(req)
    with caplog.at_level(logging.WARNING):
        req.headers["Authorization"]="WokkerVendorObservation "+"X"*43
        a.observation_tls_rejected(req,config,obs)
        assert not caplog.records
        req.headers["Authorization"]="WokkerVendorObservation "+token
        req.headers["Cookie"]="secret-cookie"
        a.observation_tls_rejected(req,config,obs)
        assert not caplog.records
        del req.headers["Cookie"]
        a.observation_tls_rejected(req,config,obs)
        a.observation_tls_rejected(req,config,obs)
        assert len(caplog.records)==1
        assert "private_peer=10.20.30.40" in caplog.text
        assert "forwarded_https=True" in caplog.text
        assert token not in caplog.text and "secret-cookie" not in caplog.text
        assert not a.transport_secure(req)
        transport.get_extra_info.return_value=("8.8.8.8",443)
        a.observation_tls_rejected(req,config,obs)
        assert "private_peer=nonprivate" in caplog.text and "8.8.8.8" not in caplog.text
    # Route still rejects before invoking the ingestion worker, even with a
    # valid token and a captured proxy address.
    async def scenario():
        app=web.Application()
        app.add_routes(a.routes)
        fake=Mock(side_effect=AssertionError("must not ingest"))
        monkeypatch.setattr(obs,"config",lambda:config)
        monkeypatch.setattr(obs,"ingest",fake)
        async with TestClient(TestServer(app)) as client:
            response=await client.post("/api/internal/vendor-order-observation/snapshot",
                json={},headers={"Authorization":"WokkerVendorObservation "+token,
                                 "X-Forwarded-Proto":"https"})
            assert response.status==403 and await response.json()=={"error":"forbidden"}
        fake.assert_not_called()
    asyncio.run(scenario())


def test_observation_preflight_receiver_ready_only_no_send_or_queue(monkeypatch):
    import hashlib
    from contextlib import contextmanager
    from utils import vendor_observation_transport as obs
    token="Z"*43
    header="WokkerVendorObservation "+token
    cfg=("g","b","m",hashlib.sha256(token.encode()).hexdigest(),b"k"*32)
    monkeypatch.setattr(obs,"config",lambda:cfg)
    monkeypatch.delenv("WOKKER_VENDOR_OBSERVATION_SEND",raising=False)
    cur=Mock()
    from unittest.mock import MagicMock
    db=MagicMock()
    db.cursor.return_value.__enter__.return_value=cur
    @contextmanager
    def conn():
        yield db
    monkeypatch.setattr(obs,"get_conn",conn)
    context=Mock()
    monkeypatch.setattr(obs,"locked_context",context)
    denied=Mock(side_effect=AssertionError("preflight must not access feed, queue or provider"))
    monkeypatch.setattr(obs,"_feed",denied)
    monkeypatch.setattr(obs.v,"api",denied)
    assert obs.preflight(header)=={"state":"ready"}
    context.assert_called_once_with(cur,cfg)
    denied.assert_not_called();cur.execute.assert_not_called()
    with pytest.raises(obs.Reject):obs.preflight("WokkerVendorObservation "+"X"*43)
    context.side_effect=PermissionError
    with pytest.raises(PermissionError):obs.preflight(header)
    denied.assert_not_called()
    context.side_effect=None

    async def scenario():
        app=web.Application()
        app.add_routes(a.routes)
        fake=Mock(return_value={"state":"ready"})
        monkeypatch.setattr(obs,"preflight",fake)
        monkeypatch.setattr(obs,"ingest",denied)
        monkeypatch.setattr(obs,"next_pending",denied)
        monkeypatch.setattr(obs,"dispatch",denied)
        monkeypatch.setattr(a,"observation_tls_rejected",Mock())
        async with TestClient(TestServer(app)) as client:
            url="/api/internal/vendor-order-observation/preflight"
            headers={"Authorization":header}
            monkeypatch.setattr(a,"transport_secure",lambda req:False)
            reply=await client.post(url,json={},headers=headers)
            assert reply.status==403 and await reply.json()=={"error":"forbidden"}
            monkeypatch.setattr(a,"transport_secure",lambda req:True)
            for extra in ({"Cookie":"x"},{"Origin":"https://other.invalid"},{"X-Token":"x"}):
                reply=await client.post(url,json={},headers=headers|extra)
                assert reply.status==403
            reply=await client.post(url+"?x=1",json={},headers=headers)
            assert reply.status==403
            reply=await client.post(url,json={},headers={"Authorization":"WokkerVendorObservation "+"X"*43})
            assert reply.status==403
            reply=await client.post(url,json={"payload":1},headers=headers)
            assert reply.status==400
            fake.assert_not_called()
            reply=await client.post(url,json={},headers=headers)
            assert reply.status==200 and await reply.json()=={"state":"ready"}
            fake.assert_called_once_with(header)
            denied.assert_not_called()
    asyncio.run(scenario())

def test_order_sender_uncertain_or_lost_proof_never_calls_twice(monkeypatch):
    from unittest.mock import Mock,AsyncMock
    from types import SimpleNamespace
    from utils import vendor_order_alert_sender as sender,vendor_periodic_intake as auto,vendor_reverse_snapshot as wire
    initial=(SimpleNamespace(address="127.0.0.1"),1)
    monkeypatch.setattr(sender,"authorized",lambda *a:True)
    monkeypatch.setattr(sender,"validate_proofs",lambda *a:{})
    claim=Mock(return_value=("fixture-committed-attempt",))
    deliver=Mock(return_value="unconfirmed")
    monkeypatch.setattr(sender,"claim_one",claim)
    monkeypatch.setattr(sender,"deliver",deliver)
    exchange=AsyncMock(side_effect=[b"proof",b"proof"])
    monkeypatch.setattr(sender.peer,"_exchange",exchange)
    with pytest.raises(auto.Blocked,match="delivery_uncertain"):
        asyncio.run(sender.drain(initial,None,None,b"",None,lambda:NOW))
    claim.assert_called_once();deliver.assert_called_once()
    claim.reset_mock();deliver.reset_mock()
    exchange.side_effect=[b"proof",wire.PullError("fixture_revocation_after_claim")]
    with pytest.raises(wire.PullError,match="fixture_revocation"):
        asyncio.run(sender.drain(initial,None,None,b"",None,lambda:NOW))
    claim.assert_called_once();deliver.assert_not_called()


def test_short_prepare_alias_conflict(monkeypatch):
    from utils import vendor_periodic_intake as auto
    for old,new in auto._SHORT.items():
        old=auto.PREFIX+old;new=auto.PREFIX+new
        monkeypatch.delenv(old,raising=False);monkeypatch.delenv(new,raising=False)
    for old,new in auto._SHORT.items():
        oldname=auto.PREFIX+old;newname=auto.PREFIX+new
        assert len(newname)<=39 and auto.setting(old) is None
        monkeypatch.setenv(oldname,"x");assert auto.setting(old)=="x"
        monkeypatch.setenv(newname,"x");assert auto.setting(old)=="x"
        monkeypatch.setenv(newname,"")
        with pytest.raises(auto.Blocked,match="configuration_changed"):auto.setting(old)
        monkeypatch.delenv(oldname);monkeypatch.setenv(newname,"y");assert auto.setting(old)=="y"
        monkeypatch.delenv(newname)


def test_backend_mailbox_transfer_is_once_after_owner_transaction_and_never_send(tmp_path,monkeypatch):
    from hashlib import sha256
    from tests.vendor_reverse_snapshot_fixture import certificates
    from utils import vendor_cutover_recovery as drain,vendor_cutover_recovery_wire as recovery
    from utils import vendor_recovery_mailbox as mailbox,vendor_reverse_snapshot as wire,vendor_reverse_snapshot_worker as legacy
    from utils.vendor_visible_robot import pack_observation
    pki=certificates(tmp_path/"pki")
    stamp=NOW;pins=tuple(str(uuid4()) for _ in range(3));epoch=str(uuid4())
    today=stamp.astimezone(c.MOSCOW).date()
    one=pack_observation(VENDOR,[{"order":f"Заказ № {today.strftime('%y%m%d')}-0000001","address":VENDOR["point0"],"day":"Сегодня","rating":5}],
                         1,stamp,today-timedelta(days=1),today)
    initial=(legacy.Config(str(uuid4()),"127.0.0.1",stamp+timedelta(hours=1),pins,b"fixture"),epoch,stamp,stamp+timedelta(hours=1))
    first=one["rows"][0]
    item={k:first[k] for k in ("restaurant_key","visible_order_number","display_group_day","rating")} | {"binding_revision":str(uuid4())}
    g={"version":recovery.VERSION,"receipt":str(uuid4()),"epoch":epoch,"not_before":stamp.isoformat(),
       "until":(stamp+timedelta(minutes=30)).isoformat(),"feed_observed_at":stamp.isoformat(),"pins":list(pins),
       "route_sha256":"a"*64,"items":[item]}
    raw=wire.envelope(pins,one);digest=sha256(recovery.canonical(g)).hexdigest()
    result={"receipt":g["receipt"],"manifest":g,"manifest_json":recovery.canonical(g).decode("ascii"),
            "manifest_sha256":digest,"primary":1,"secondary":0}
    monkeypatch.setenv(mailbox.FLAG,"1")
    monkeypatch.setenv(drain.SEND,"0")
    monkeypatch.setenv(drain.periodic.PREFIX+"CLIENT_CERT_PEM",(pki/"client.crt").read_text())
    monkeypatch.setenv(drain.periodic.PREFIX+"CLIENT_KEY_PEM",(pki/"client.key").read_text())
    monkeypatch.setattr(drain,"context",lambda stamp,send=False:initial)
    monkeypatch.setattr(drain,"authorized",lambda *a,**kw:True)
    monkeypatch.setattr(drain.periodic,"client_context",lambda prefix:object())
    events=[];fail=[False]
    monkeypatch.setattr(drain.obs.v,"verify_identity",lambda key,uid:events.append("owner"))
    def authorize_read(key,uid,snapshot,initial,expected,stamp):
        assert expected=="b"*64 and snapshot.digest==sha256(raw).hexdigest()
        events.append("exact_transaction_committed")
        return dict(result)
    monkeypatch.setattr(drain,"authorize_read",authorize_read)
    async def exchange(address,port,ctx,method,path,body=None,**kwargs):
        if (method,path)==("GET",wire.GET_PATH):events.append("GET");return raw
        assert (method,path)==("POST",mailbox.PATH)
        assert events==["GET","exact_transaction_committed","owner"]
        assert wire.decode(body)["manifest"]==g
        events.append("POST")
        if fail[0]:raise wire.PullError("transport_unconfirmed")
        return mailbox.receipt_ack((g,digest))
    monkeypatch.setattr(drain.peer,"_exchange",exchange)
    for failed in (False,True):
        fail[0]=failed;events.clear()
        outcome=asyncio.run(drain.remote("synthetic-session",1,"authorize",expected="b"*64,clock=lambda:stamp))
        assert outcome["manifest_transfer"]==("unconfirmed" if failed else "installed")
        assert outcome["receipt"]==g["receipt"] and outcome["until"]==g["until"]
        assert "manifest" not in outcome and "manifest_json" not in outcome
        assert events==["GET","exact_transaction_committed","owner","POST"]
        assert os.getenv(drain.SEND)=="0"
    monkeypatch.setenv(drain.SEND,"1");events.clear()
    with pytest.raises(drain.obs.Reject):
        asyncio.run(drain.remote("synthetic-session",1,"authorize",expected="b"*64,clock=lambda:stamp))
    assert events==[]


def test_owner_recovery_authorize_rejections_are_preinsert_and_fixed(monkeypatch):
    from unittest.mock import Mock,AsyncMock
    from types import SimpleNamespace
    from utils import vendor_cutover_recovery as drain,vendor_recovery_mailbox as mailbox
    from utils import vendor_reverse_snapshot as wire
    from routes import vendor_reviews as v
    initial=(SimpleNamespace(address="127.0.0.1",pins=()),None,None,None)
    denied=Mock(side_effect=AssertionError("no receipt insert, mailbox or send"))
    monkeypatch.setattr(drain,"authorize_read",denied)
    monkeypatch.setattr(mailbox,"sign",denied)
    monkeypatch.setenv(mailbox.FLAG,"1")
    monkeypatch.setenv(drain.SEND,"1")
    monkeypatch.setattr(drain,"context",Mock(side_effect=drain.obs.Reject))
    with pytest.raises(drain.ReadRejected,match="recovery_authorization_unconfigured"):
        asyncio.run(drain.remote("fixture",1,"authorize",expected="b"*64))
    monkeypatch.setenv(drain.SEND,"0")
    with pytest.raises(drain.ReadRejected,match="recovery_authorization_unconfigured"):
        asyncio.run(drain.remote("fixture",1,"authorize",expected="b"*64))
    monkeypatch.setattr(drain,"context",lambda *a:initial)
    monkeypatch.setattr(drain.periodic,"client_context",lambda prefix:object())
    exchange=AsyncMock(side_effect=wire.PullError("fixture private diagnostic"))
    monkeypatch.setattr(drain.peer,"_exchange",exchange)
    with pytest.raises(drain.ReadRejected,match="^recovery_source_not_ready$"):
        asyncio.run(drain.remote("fixture",1,"authorize",expected="b"*64))
    exchange.assert_awaited_once()
    assert exchange.await_args.args[3:]==("GET",wire.GET_PATH)
    denied.assert_not_called()
    with pytest.raises(ValueError):drain.ReadRejected("untrusted detail")
    with pytest.raises(ValueError):v.RecoveryReadConflict("untrusted detail")


def test_recovery_read_reason_owner_route_and_unknown_outcome(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from unittest.mock import AsyncMock
    from psycopg2 import DatabaseError
    from routes import vendor_reviews as v
    from utils import vendor_cutover_recovery as drain
    monkeypatch.setattr(v,"owner",lambda:1)
    monkeypatch.setattr(v,"is_portal_same_origin",lambda req:True)
    actor=[1]
    monkeypatch.setattr(v,"request_identity",lambda req:("fixture",actor[0]))
    def verify(key,uid):
        if uid!=1:raise PermissionError
    monkeypatch.setattr(v,"verify_identity",verify)
    remote=AsyncMock(side_effect=drain.ReadRejected("recovery_decision_changed"))
    monkeypatch.setattr(drain,"remote",remote)
    async def scenario():
        app=web.Application()
        app.add_routes(v.routes)
        async with TestClient(TestServer(app)) as client:
            url=v.PREFIX+"/territories"
            body={"operation":"recovery_authorize","decision_digest":"b"*64,"confirm":True}
            actor[0]=2
            r=await client.post(url,json=body)
            assert r.status==403 and await r.json()=={"error":"forbidden"}
            remote.assert_not_awaited()
            actor[0]=1
            r=await client.post(url,json=body)
            assert r.status==409 and await r.json()=={"error":"recovery_decision_changed","receipt_created_by_attempt":False}
            remote.side_effect=drain.obs.Reject
            r=await client.post(url,json=body)
            assert r.status==409 and await r.json()=={"error":"conflict_or_not_ready"}
            remote.side_effect=DatabaseError
            r=await client.post(url,json=body)
            assert r.status==503 and await r.json()=={"error":"database_unavailable"}
            remote.side_effect=None
            remote.return_value={"receipt":"synthetic-receipt","until":"2026-12-26T14:00:00Z","manifest_transfer":"unconfirmed"}
            r=await client.post(url,json=body)
            assert r.status==200 and await r.json()==remote.return_value
            check={"operation":"recovery_check","receipt":"00000000-0000-0000-0000-000000000001"}
            remote.side_effect=drain.CheckRejected("recovery_check_proof_mismatch")
            actor[0]=2;remote.reset_mock()
            r=await client.post(url,json=check)
            assert r.status==403 and await r.json()=={"error":"forbidden"}
            remote.assert_not_awaited()
            actor[0]=1
            r=await client.post(url,json=check)
            assert r.status==409 and await r.json()=={"error":"recovery_check_proof_mismatch","check_completed":False}
            # No fixed check diagnostic may leak from a different operation.
            r=await client.post(url,json=body)
            assert r.status==409 and await r.json()=={"error":"conflict_or_not_ready"}
    asyncio.run(scenario())


def test_recovery_check_transport_phase_diagnostics_never_send(monkeypatch):
    from unittest.mock import AsyncMock,Mock
    from types import SimpleNamespace
    from utils import vendor_cutover_recovery as drain,vendor_reverse_snapshot as wire
    from utils import vendor_cutover_recovery_wire as recovery
    initial=(SimpleNamespace(address="127.0.0.1",pins=()),None,None,None)
    denied=Mock(side_effect=AssertionError("no send, claim or authorization"))
    for name in ("start_send","claim_one","deliver","authorize_read","preview_send"):
        monkeypatch.setattr(drain,name,denied)
    monkeypatch.setattr(drain,"context",Mock(side_effect=drain.obs.Reject))
    with pytest.raises(drain.CheckRejected,match="recovery_check_context_not_ready"):
        asyncio.run(drain.remote("fixture",1,"check",ident=str(uuid4())))
    monkeypatch.setattr(drain,"context",lambda *a:initial)
    monkeypatch.setattr(drain.periodic,"client_context",lambda prefix:object())
    exchange=AsyncMock(side_effect=wire.PullError("fixture private diagnostic"))
    monkeypatch.setattr(drain.peer,"_exchange",exchange)
    with pytest.raises(drain.CheckRejected,match="^recovery_check_snapshot_unavailable$"):
        asyncio.run(drain.remote("fixture",1,"check",ident=str(uuid4())))
    assert [x.args[3:5] for x in exchange.await_args_list]==[("GET",wire.GET_PATH)]
    exchange.reset_mock();exchange.side_effect=[b"synthetic visible snapshot",wire.PullError("private proof error")]
    monkeypatch.setattr(wire,"parse",lambda *a:object())
    with pytest.raises(drain.CheckRejected,match="^recovery_check_proof_unavailable$"):
        asyncio.run(drain.remote("fixture",1,"check",ident=str(uuid4())))
    assert [x.args[3:5] for x in exchange.await_args_list]==[("GET",wire.GET_PATH),("GET",recovery.PATH)]
    denied.assert_not_called()


@pytest.mark.parametrize("phase,reason",[("locked","context_not_ready"),("_receipt","receipt_mismatch"),
                                          ("_proof","proof_mismatch"),("pending","pending_mismatch")])
def test_recovery_check_exact_db_guard_diagnostics_do_not_change_send_path(monkeypatch,phase,reason):
    from unittest.mock import Mock
    from utils import vendor_cutover_recovery as drain
    cur=Mock()
    functions=("locked","_receipt","_proof","pending")
    calls=[]
    for name in functions:
        def outcome(*args,name=name):
            calls.append(name)
            if name==phase:raise drain.obs.Reject("private fixture details")
            return object()
        monkeypatch.setattr(drain,name,outcome)
    args=(cur,"fixture",1,object(),b"",b"",object(),str(uuid4()),NOW)
    with pytest.raises(drain.CheckRejected,match="^recovery_check_"+reason+"$"):
        drain._check(*args,diagnose=True)
    assert calls==list(functions[:functions.index(phase)+1])
    calls.clear()
    with pytest.raises(drain.obs.Reject) as original:
        drain._check(*args,send=True)
    assert type(original.value) is drain.obs.Reject
    assert calls==list(functions[:functions.index(phase)+1])
    cur.execute.assert_not_called()


def test_standing_sender_exact_digest_scope_legacy_default_and_revocation(monkeypatch):
    from types import SimpleNamespace
    from utils import vendor_order_alert_sender as sender,vendor_periodic_intake as auto,vendor_order_standing_grant as standing
    from datetime import timezone
    stamp=datetime(2026,12,28,12,tzinfo=timezone.utc)
    start=stamp-timedelta(days=2);end=stamp+timedelta(days=4)
    digest="b"*64;route_sha="a"*64;epoch=standing.effective_epoch(digest,route_sha)
    prefix=sender.PREFIX
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    for k,v in {"ORDER_ALERTS":"1","ORDER_SOURCE_OK":"1","PARTIAL_PROOF":"1",
                "ORDER_STANDING":"1","ORDER_SCOPE_SHA":digest,"ORDER_ROUTE_SHA":route_sha,"ORDER_EPOCH":epoch,
                "ORDER_FROM":start.isoformat(),"ORDER_UNTIL":end.isoformat()}.items():
        monkeypatch.setenv(prefix+k,v)
    monkeypatch.setattr(auto,"authorized",lambda initial:True)
    permit=sender.config(stamp)
    assert permit==(epoch,start,end)
    assert sender.config(stamp+timedelta(days=1))==permit
    assert sender.authorized((SimpleNamespace(until=end),1),permit,stamp)
    assert not sender.authorized((SimpleNamespace(until=end-timedelta(seconds=1)),1),permit,stamp)
    assert not sender.authorized((SimpleNamespace(until=end),1),permit,end)
    for k,v in (("ORDER_SCOPE_SHA","c"*64),("ORDER_SCOPE_SHA","invalid"),("ORDER_ROUTE_SHA","b"*64),("ORDER_ROUTE_SHA","invalid"),
                ("ORDER_STANDING","0"),("PARTIAL_PROOF","0"),("ORDER_SOURCE_OK","0"),
                ("ORDER_UNTIL",(start+timedelta(days=32)).isoformat())):
        with monkeypatch.context() as change:
            change.setenv(prefix+k,v)
            with pytest.raises(auto.Blocked,match="order_alert_permission_required"):
                sender.config(stamp)
            assert not sender.authorized((SimpleNamespace(until=end),1),permit,stamp)
    for name in standing.INCOMPATIBLE:
        with monkeypatch.context() as change:
            change.setenv(name,"1")
            with pytest.raises(auto.Blocked):sender.config(stamp)
    monkeypatch.setenv(standing.FLAG,"0")
    monkeypatch.delenv(standing.SCOPE_SHA)
    monkeypatch.delenv(standing.ROUTE_SHA)
    with pytest.raises(auto.Blocked):sender.config(stamp) # unchanged legacy 24h maximum
    monkeypatch.setenv(prefix+"ORDER_FROM",(stamp-timedelta(minutes=1)).isoformat())
    monkeypatch.setenv(prefix+"ORDER_UNTIL",(stamp+timedelta(hours=1)).isoformat())
    assert sender.config(stamp)[0]==epoch


def test_standing_actual_route_guard_refuses_secondary_change(monkeypatch):
    from utils import vendor_periodic_intake as auto,vendor_order_standing_grant as standing
    from utils import vendor_observation_territories as territorial
    cfg=(None,None,None,None,b"x"*32)
    names={"point0":"Synthetic point 0","point1":"Synthetic point 1"}
    plan={"primary":{"points":{"point0"}},"secondary":{"points":{"point1"}}}
    evidence=[{"binding":"primary-original","points":["point0"]},
              {"binding":"secondary-original","points":["point1"]}]
    monkeypatch.setattr(territorial,"routing",lambda *a:plan)
    monkeypatch.setattr(territorial,"evidence",lambda *a:evidence)
    monkeypatch.setenv(standing.FLAG,"0")
    exact=auto.route_digest(None,cfg,None,names,None)
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    monkeypatch.setenv(standing.PREFIX+"PARTIAL_PROOF","1")
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(standing.ROUTE_SHA,exact)
    assert auto.route_digest(None,cfg,None,names,None)==exact
    evidence[1]["binding"]="secondary-changed"
    with pytest.raises(auto.Blocked,match="order_alert_route_unverified"):
        auto.route_digest(None,cfg,None,names,None)
    monkeypatch.setenv(standing.FLAG,"0")
    assert auto.route_digest(None,cfg,None,names,None)!=exact # legacy path unchanged


def test_periodic_terminal_missing_mode_off_and_nonterminal_remain_blocked(monkeypatch):
    from utils import vendor_periodic_intake as auto,vendor_visibility_tombstones as missing,vendor_order_standing_grant as standing
    for n in standing.INCOMPATIBLE:monkeypatch.setenv(n,"0")
    monkeypatch.setenv(standing.PREFIX+"PARTIAL_PROOF","1")
    monkeypatch.setenv(standing.FLAG,"1")
    result=dict(uncertain=0,legacy_uncertain=0,pending_total=0,legacy_pending=0,
                exact_replay=False,day_transition=False,current_step=True,current_intake_ready=True,
                changed=0,not_visible_now=2,missing_terminal=2)
    monkeypatch.delenv(missing.FLAG,raising=False)
    with pytest.raises(auto.Blocked,match="observation_changed"):auto.mode(result)
    monkeypatch.setenv(missing.FLAG,"1")
    assert auto.mode(result)=="current"
    for altered in (dict(result,missing_terminal=1),dict(result,changed=1)):
        with pytest.raises(auto.Blocked,match="observation_changed"):auto.mode(altered)
    for altered in (dict(result,pending_total=1),dict(result,uncertain=1)):
        with pytest.raises(auto.Blocked):auto.mode(altered)
    deferred_result=dict(result,missing_terminal=1,missing_deferred=1)
    with pytest.raises(auto.Blocked,match="observation_changed"):auto.mode(deferred_result)
    assert auto.mode(deferred_result,deferred_gate=True)=="current"
    for altered in (dict(deferred_result,pending_total=1),dict(deferred_result,uncertain=1),
                    dict(deferred_result,changed=1),dict(deferred_result,missing_deferred=0)):
        with pytest.raises(auto.Blocked):auto.mode(altered,deferred_gate=True)
    rollover=dict(deferred_result,current_step=False,day_transition=True,rollover_ready=True,
                  changed=0,unseen_current_potentially_eligible=0,missing_deferred_rollover=1)
    with pytest.raises(auto.Blocked,match="rollover_requires_owner_review"):
        auto.mode(rollover,deferred_gate=True)


@pytest.mark.parametrize("failure,expected",[
    ("snapshot_get","snapshot_get"),("inspect","inspect"),("prepare","prepare")])
def test_periodic_intake_diagnostic_phase_is_fixed_and_preserves_failure(monkeypatch,failure,expected):
    import asyncio
    from types import SimpleNamespace
    from utils import vendor_periodic_intake as auto,vendor_order_alert_sender as sender,vendor_auto_rollover as rollover
    from utils import vendor_reverse_snapshot as wire
    from datetime import datetime,timezone
    initial=(SimpleNamespace(address="127.0.0.1",pins=()),1)
    stamp=datetime(2026,12,27,18,tzinfo=timezone.utc)
    monkeypatch.setattr(auto,"config",lambda:initial)
    monkeypatch.setattr(auto,"authorized",lambda x:True)
    monkeypatch.setattr(sender,"enabled",lambda:False)
    monkeypatch.setattr(rollover,"enabled",lambda:False)
    monkeypatch.setattr(auto.periodic,"client_context",lambda prefix:None)
    monkeypatch.setattr(auto.health,"valid_health",lambda raw,clock:{"state":"healthy"})
    monkeypatch.setattr(wire,"parse",lambda raw,pins:SimpleNamespace(digest="fixture"))
    calls=[]
    async def exchange(*args,**kw):
        calls.append(args[4])
        if failure=="snapshot_get" and args[4]==wire.GET_PATH:raise wire.PullError("fixture sensitive text")
        return b"fixture"
    monkeypatch.setattr(auto.peer,"_exchange",exchange)
    def old_ack(*args,**kw):raise auto.obs.Reject
    monkeypatch.setattr(auto,"ack_ready",old_ack)
    def inspect(*args):
        if failure=="inspect":raise auto.obs.Reject
        return "current","fixture"
    def prepare(*args):raise auto.obs.Reject
    monkeypatch.setattr(auto,"inspect",inspect);monkeypatch.setattr(auto,"prepare",prepare)
    async def scenario():
        with pytest.raises(wire.PullError if failure=="snapshot_get" else auto.obs.Reject) as exc:
            await auto.cycle(lambda:stamp)
        assert auto.failure_diagnostic(exc.value)==(expected,"pull_error" if failure=="snapshot_get" else "db_rejected")
    asyncio.run(scenario())
    assert calls==[auto.health.HEALTH_PATH,wire.GET_PATH] # no ACK or replay after failure


def test_periodic_worker_diagnostic_child_task_does_not_lose_phase():
    from utils import vendor_periodic_intake as auto
    from psycopg2 import OperationalError
    async def scenario():
        diagnostic=auto.WorkerDiagnostic()
        admission=OperationalError("private admission text")
        assert diagnostic.describe(admission)==("worker_admission","database_error","unknown")
        async def fail():
            auto.phase("stale_refresh")
            raise auto.Blocked("fixed_blocker")
        with pytest.raises(auto.Blocked) as exc:
            await asyncio.create_task(diagnostic.capture(fail))
        assert diagnostic.describe(exc.value)==("stale_refresh","blocked","not_database")
        # A cleanup/heartbeat exception replacing a child failure is not
        # misreported as the original query or assigned a stale phase.
        finalize=OperationalError("private cleanup text")
        assert diagnostic.describe(finalize)==("worker_finalize","database_error","unknown")
        assert auto.failure_diagnostic(exc.value)[0]=="configuration"
        assert "private" not in repr(diagnostic.describe(finalize))
    asyncio.run(scenario())


@pytest.mark.skipif(not DSN,reason="isolated PostgreSQL only")
def test_periodic_worker_diagnostic_actual_pg_sqlstate_is_whitelisted():
    from utils import vendor_periodic_intake as auto
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="yandex_collector_test"
    try:
        diagnostic=auto.WorkerDiagnostic()
        async def fail():
            auto.phase("prepare")
            with conn,conn.cursor() as cur:
                cur.execute("CREATE TEMP TABLE diagnostic_fixture (id integer PRIMARY KEY)")
                cur.execute("INSERT INTO diagnostic_fixture VALUES(1),(1)")
        async def scenario():
            with pytest.raises(psycopg2.Error) as exc:
                await asyncio.create_task(diagnostic.capture(fail))
            assert diagnostic.describe(exc.value)==("prepare","database_error","23505")
            assert "diagnostic_fixture" not in repr(diagnostic.describe(exc.value))
        asyncio.run(scenario())
    finally:conn.close()


def test_periodic_ack_diagnostic_keeps_exact_network_failure_and_no_mark(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from utils import vendor_periodic_intake as auto,vendor_reverse_snapshot as wire
    from datetime import datetime,timezone
    initial=(SimpleNamespace(address="127.0.0.1"),1);stamp=datetime(2026,12,27,18,tzinfo=timezone.utc)
    digest="a"*64;calls=[]
    monkeypatch.setattr(auto,"authorized",lambda x:True)
    monkeypatch.setattr(auto,"ack_ready",lambda *a,**kw:digest)
    def fail_mark(*a):raise AssertionError("must not mark unconfirmed ACK")
    monkeypatch.setattr(auto,"mark_ack",fail_mark)
    async def exchange(*a,**kw):
        calls.append(a[4]);raise wire.PullError("transport_unconfirmed")
    monkeypatch.setattr(auto.peer,"_exchange",exchange)
    async def scenario():
        with pytest.raises(wire.PullError) as exc:await auto.confirm_ack(initial,None,digest,lambda:stamp)
        assert auto.failure_diagnostic(exc.value)==("ack_post","transport_unconfirmed")
        assert auto.failure_category(RuntimeError("private order text"))=="unexpected"
        from psycopg2 import OperationalError
        assert auto.failure_category(OperationalError("private SQL text"))=="database_error"
    asyncio.run(scenario())
    assert calls==[wire.ACK_PATH]



@pytest.mark.parametrize("scenario",["recovered","expired","revoked","proof_lost","exhausted","post_provider_failure"])
def test_claim_revalidation_is_bounded_and_never_reclaims(monkeypatch,scenario):
    from unittest.mock import AsyncMock,Mock
    from types import SimpleNamespace
    from utils import vendor_order_alert_sender as sender,vendor_periodic_intake as auto,vendor_reverse_snapshot as wire
    stamp=NOW
    now=[stamp]
    initial=(SimpleNamespace(address="127.0.0.1",until=stamp+timedelta(hours=1)),1)
    permit=("fixture-epoch",stamp-timedelta(minutes=1),stamp+timedelta(hours=1))
    snapshot=SimpleNamespace(observation={"observed_at":stamp.isoformat()})
    allowed=[True]
    monkeypatch.setattr(sender,"authorized",lambda *a:allowed[0])
    monkeypatch.setattr(sender,"validate_proofs",lambda raw,*a:raw)
    monkeypatch.setattr(sender,"_PRE_SEND_LOCK_BACKOFF",0)
    token=object()
    claim=Mock(side_effect=[token,None])
    monkeypatch.setattr(sender,"claim_one",claim)
    exchange=AsyncMock(side_effect=[b"claim",b"first",b"second",b"third",b"next"])
    if scenario=="proof_lost":
        exchange.side_effect=[b"claim",b"first",wire.PullError("fixture_revocation_after_claim")]
    monkeypatch.setattr(sender.peer,"_exchange",exchange)
    events=[]
    def deliver(initial,snapshot,proofs,permit,claimed,at,**kwargs):
        assert claimed is token
        events.append(proofs)
        if scenario=="post_provider_failure":
            raise psycopg2.OperationalError("fixture post-provider transaction failure")
        if scenario=="expired":
            now[0]=stamp+timedelta(minutes=4)
        if scenario=="revoked":
            allowed[0]=False
        if scenario=="recovered" and len(events)==2:
            assert proofs==b"second" and kwargs["retry_clock"]() == stamp
            return "sent"
        return sender._PRE_SEND_LOCK_RETRY
    monkeypatch.setattr(sender,"deliver",deliver)
    run=lambda:asyncio.run(sender.drain(initial,None,snapshot,b"",permit,lambda:now[0]))
    if scenario=="recovered":
        run()
        assert events==[b"first",b"second"] and claim.call_count==2
        assert exchange.await_count==4
    else:
        expected=wire.PullError if scenario=="proof_lost" else (psycopg2.Error if scenario=="post_provider_failure" else auto.Blocked)
        with pytest.raises(expected):run()
        assert claim.call_count==1
        assert len(events)==(1+sender._MAX_PRE_SEND_LOCK_RETRIES if scenario=="exhausted" else 1)
        assert exchange.await_count==(4 if scenario=="exhausted" else (3 if scenario=="proof_lost" else 2))


def test_standalone_worker_default_off_and_configuration_fails_closed(monkeypatch):
    from scripts import vendor_worker as entry
    from utils import vendor_worker_runtime as runtime
    from utils import vendor_periodic_intake as auto
    import db
    monkeypatch.setattr(db,"close_pool",Mock())
    guard=Mock(side_effect=runtime.Denied("worker_witness_role_required"))
    monkeypatch.setattr(entry,"primary_witness_guard",guard)
    monkeypatch.setattr(auto,"config",Mock(side_effect=AssertionError("source must not be read")))
    monkeypatch.delenv(runtime.MODE,raising=False)
    monkeypatch.setenv(auto.PREFIX+"AUTO_PREPARE","1")
    assert asyncio.run(entry.main())==0 and not guard.called
    monkeypatch.setenv(runtime.MODE,"invalid")
    assert asyncio.run(entry.main())==0 and not guard.called
    monkeypatch.setenv(runtime.MODE,"external")
    assert asyncio.run(entry.main())==1 and guard.call_count==1
    monkeypatch.delenv(runtime.EPOCH,raising=False)
    with pytest.raises(runtime.Denied,match="epoch_required"):runtime.epoch()
    monkeypatch.setenv(runtime.EPOCH,"missing")
    with pytest.raises(runtime.Denied,match="epoch_required"):runtime.epoch()


def test_vendor_rollover_failure_diagnostic_is_fixed_and_aggregate_only(monkeypatch):
    from utils import vendor_rollover_queue as rollover
    from utils import vendor_observation_transport as obs
    diagnostic_log=Mock()
    monkeypatch.setattr(rollover._LOG,"warning",diagnostic_log)
    with pytest.raises(obs.Reject):
        rollover._reject("pending_fence",True,{
            "pending_total":35,"uncertain":3,"deferred_pending":1,
            "legacy_pending":0,"legacy_uncertain":0,"changed":True,
            "source":"SENSITIVE-SOURCE","order_number":"SENSITIVE-ORDER",
            "missing_prior":-1,"prior_visible":200001,
        })
    diagnostic_log.assert_called_once_with("Vendor rollover diagnostic: reason=%s counters=%s",
        "pending_fence",{"pending_total":35,"uncertain":3,"legacy_pending":0,"legacy_uncertain":0,"deferred_pending":1})
    with pytest.raises(obs.Reject):
        rollover._reject("SENSITIVE-REASON",True,{"pending_total":"SENSITIVE-COUNT"})
    assert diagnostic_log.call_args.args==("Vendor rollover diagnostic: reason=%s counters=%s","unexpected_rejection",{})
    size=diagnostic_log.call_count
    with pytest.raises(obs.Reject):rollover._reject("pending_fence",False,{"pending_total":35})
    assert diagnostic_log.call_count==size
