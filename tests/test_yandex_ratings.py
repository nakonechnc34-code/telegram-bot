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
from utils import yandex_review_digest as digest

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


def test_weekday_catchup_and_period():
    now=datetime(2026,12,23,14,30,tzinfo=r.MOSCOW) # Wednesday
    b={"daily_time":"12:00","weekdays":[0,2,4],"test_state":"sent",
        "enabled_at":now-timedelta(days=1),"overview_periods":{"0":[3,1],"2":[2,1],"4":[2,1]}}
    at=r.due(b,now)
    assert at.hour==12 and at.weekday()==2
    assert [x.isoformat() for x in r.period_for(b,at)]==["2026-12-21","2026-12-22"]
    assert r.due(b,now+timedelta(days=1)) is None # not Thursday
    assert r.due(dict(b,enabled_at=now),now) is None # no retroactive enable
    assert r.due(b,now.replace(hour=1)) is None
    assert r.parse_weekdays([4,0,2])==[0,2,4]
    # Approved Moscow reporting periods: Monday -> Fri-Sun, Wednesday ->
    # Mon-Tue, Friday -> Wed-Thu; UTC conversion must keep the same local date.
    for slot,expected in [(datetime(2026,12,21,15,tzinfo=r.MOSCOW),["2026-12-18","2026-12-20"]),
                          (datetime(2026,12,23,15,tzinfo=r.MOSCOW),["2026-12-21","2026-12-22"]),
                          (datetime(2026,12,25,15,tzinfo=r.MOSCOW),["2026-12-23","2026-12-24"])]:
        assert [x.isoformat() for x in r.period_for(b,slot.astimezone(timezone.utc))]==expected
    assert r.parse_periods({"0":[3,1],"2":[2,1],"4":[2,1]},[0,2,4])["0"]==[3,1]
    for values in [[],[1,1],[7],[True]]:
        with pytest.raises(ValueError):r.parse_weekdays(values)
    for values in [{"0":[0,1]},{"0":[1,2]},{"0":[8,1]},{"0":[3,1],"2":[2,1]}]:
        with pytest.raises(ValueError):r.parse_periods(values,[0])


def test_previous_due_is_previous_selected_weekday_not_calendar_yesterday():
    now=datetime(2026,12,21,10,30,tzinfo=r.MOSCOW) # Monday, before its slot
    b={"daily_time":"12:00","weekdays":[0,2,4],"test_state":"sent",
        "enabled_at":now-timedelta(days=10)}
    assert r.previous_due(b,now).isoformat()=="2026-12-18T12:00:00+03:00"
    assert r.previous_due(b,now+timedelta(days=1)).isoformat()=="2026-12-21T12:00:00+03:00"
    assert r.previous_due(dict(b,enabled_at=now-timedelta(days=1)),now) is None
    assert r.previous_due(dict(b,enabled_at=None),now) is None


@pytest.mark.skipif(not DSN,reason="requires isolated PostgreSQL")
def test_owner_multi_schedule_scope_restart_independent_claims(monkeypatch):
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="yandex_rating_test"
    try:
        with conn,conn.cursor() as c:
            c.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text,full_name text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES (11,true,false,'Админ','Владелец'),(12,true,false,'Админ','Другой'),
                (21,false,false,'ТУ','Территория А'),(22,false,false,'ТУ','Территория Б');
            INSERT INTO public.web_sessions VALUES ('synthetic_owner',11,NOW()),('other_session',12,NOW());
            INSERT INTO public.restaurants VALUES ('a','Альфа','open',21),('b','Бета','open',22),('closed','Закрыт','closed',21),('office','Офис','open',22);
            INSERT INTO public.sales_telegram_schedules VALUES(-1001234567890,3);""")
            c.execute("CREATE SCHEMA wokker_yandex_acl")
            c.execute((Path(__file__).resolve().parents[1]/"docs/sql/wokker-yandex-dedicated.sql").read_text().split("-- BEGIN GUARDS: disposable PostgreSQL tests execute these definitions only.\n",1)[1].split("-- END GUARDS",1)[0])
            root=Path(__file__).resolve().parents[1]
            c.execute((root/"docs/sql/wokker-vendor-reviews.sql").read_text())
            c.execute((root/"docs/sql/wokker-review-daily-digest.sql").read_text())
            c.execute("""INSERT INTO wokker_vendor_reviews.binding(singleton,revision,owner_id,chat_id,topic_id,topic_link,interval_minutes,test_state)
                VALUES(true,'00000000-0000-4000-8000-000000000003',11,-1001234567890,8,'https://t.me/c/1234567890/8/100',15,'untested')""")
            sql=(Path(__file__).resolve().parents[1]/"docs/sql/wokker-yandex-ratings.sql").read_text()
            c.execute(sql)
            c.execute(sql) # repeat installation is non-destructive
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
        monkeypatch.setenv("WOKKER_YANDEX_OVERVIEW_ENABLE","1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_ADMIN","1")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_OWNER_ID","11")
        monkeypatch.setenv("WOKKER_VENDOR_REVIEW_AGGREGATE","1")
        assert r.overview_available()
        test_sender=Mock(return_value=100)
        photo_sender=Mock(return_value=101)
        monkeypatch.setattr(r,"send",test_sender)
        monkeypatch.setattr(r,"send_photo",photo_sender)
        seen_cards=[]
        card_sources=[]
        def checked_card(at,rows,**kwargs):
            seen_cards.append([p["name"] for p in rows]);card_sources.append((kwargs.get("include_maps",True),all("maps" not in p for p in rows)))
            return g.card(at,rows,**kwargs)
        monkeypatch.setattr(r,"card",checked_card)
        overview_calls=[]
        actual_overview=r.overview_payload
        def overview(cur,active,now,start,end):
            overview_calls.append(([p["key"] for p in active],start,end))
            return actual_overview(cur,active,now,start,end)
        monkeypatch.setattr(r,"overview_payload",overview)
        def act(op,payload): return r.action(KEY,OWNER,op,payload)
        def save(topic=8,territory="21",days=None,include=True,ref=None):
            selected=list(range(7)) if days is None else days
            prev=ref or {"schedule_id":None,"revision":None}
            return act("save_schedule",{**prev,"topic_link":f"https://t.me/c/1234567890/{topic}/100","territory_id":territory,
                "daily_time":"00:00","weekdays":selected,"overview_periods":{str(d):[2 if d in (2,4) else 3,1] for d in selected},"include_overview":include})
        def ref(b):return {"schedule_id":b["schedule_id"],"revision":b["revision"]}
        def select(state,topic):
            return next(s for s in state["schedules"] if s["topic_link"].endswith(f"/{topic}/100"))
        def test_enable(b):
            assert select(act("test",ref(b)),int(b["topic_link"].split("/")[-2]))["test_state"]=="sent"
            assert select(act("enable",ref(b)),int(b["topic_link"].split("/")[-2]))["enabled"]
        with pytest.raises(PermissionError):r.action("other_session",OWNER,"read",{})
        with conn,conn.cursor() as c:
            c.execute("INSERT INTO public.telegram_group_reminders VALUES(-1001234567890,4)")
            c.execute("UPDATE wokker_vendor_reviews.binding SET owner_id=12")
        for topic in (3,4,8):
            with pytest.raises(r.Conflict):save(topic)
        with conn,conn.cursor() as c:c.execute("UPDATE wokker_vendor_reviews.binding SET owner_id=11")
        state=act("save_mapping",{"mapping_revision":None,"mapping":MAPPING})
        mapping_rev=state["mapping_revision"]
        assert {t["id"] for t in state["territories"]}=={"21","22"} and len(state["points"])==2
        first=select(save(),8)
        # Both modules accept the same owner's existing topic, but the reverse
        # direction still denies a different owner or reserved topic.
        from routes import vendor_reviews as v
        from psycopg2.extras import RealDictCursor
        with conn,conn.cursor(cursor_factory=RealDictCursor) as c:
            v.target_ok(c,-1001234567890,8)
            for topic in (3,4):
                with pytest.raises(v.Conflict):v.target_ok(c,-1001234567890,topic)
            c.execute("UPDATE wokker_yandex_ratings.binding SET owner_id=12 WHERE schedule_id=%s",(first["schedule_id"],))
            with pytest.raises(v.Conflict):v.target_ok(c,-1001234567890,8)
            c.execute("UPDATE wokker_yandex_ratings.binding SET owner_id=11 WHERE schedule_id=%s",(first["schedule_id"],))
        test_sender.assert_not_called()
        second=select(save(topic=9,territory="22",include=False),9)
        assert not first["enabled"] and first["scope_count"]==1 and second["scope_count"]==1
        with pytest.raises(r.Conflict):save(topic=8,territory="22")
        with pytest.raises(r.Conflict):save(topic=11,territory="999")
        with pytest.raises(r.Conflict):act("enable",ref(first))
        test_enable(first)
        test_enable(second)
        with pytest.raises(r.Conflict):act("test",ref(first))
        data=snapshot("vendor")
        assert act("snapshot",{"mapping_revision":mapping_rev,"snapshot":data})["sources"]["vendor"]["fresh"]
        with pytest.raises(r.Conflict):act("snapshot",{"mapping_revision":mapping_rev,"snapshot":data})
        # Same existing schedule, no schema mutation or Maps snapshot required.
        with monkeypatch.context() as mp:
            mp.setenv(r.VENDOR_ONLY_SCHEDULE_ID,first["schedule_id"])
            current=act("read",{})
            assert select(current,8)["include_maps"] is False and select(current,9)["include_maps"] is True
            # A selected UUID alone cannot authorize an arbitrary one-point preview.
            with pytest.raises(r.Conflict):
                act("preview",{"schedule_id":first["schedule_id"],"kind":"ratings"})
            assert act("preview",{"schedule_id":second["schedule_id"],"kind":"ratings"}).startswith(b"\x89PNG")
            assert card_sources[-1]==(True,False) and seen_cards[-1]==["Бета"]
            with pytest.raises(r.Conflict):save(territory="22",ref=ref(first))
            assert photo_sender.call_count==0
        other=snapshot("maps")
        other["rows"][1]["rating"]="4,8"
        assert act("snapshot",{"mapping_revision":mapping_rev,"snapshot":other})["sources"]["maps"]["fresh"]
        assert act("preview",{"schedule_id":first["schedule_id"],"kind":"ratings"}).startswith(b"\x89PNG")
        assert seen_cards[-1]==["Альфа"]
        assert photo_sender.call_count==0
        # Simulate previously enabled schedules recovered after a restart on the current Moscow day.
        with conn,conn.cursor() as c:
            c.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NOW()-INTERVAL '2 days'")
        # Real complete aggregate snapshot consumed from separate schema, not mock or individual-alert history.
        from psycopg2.extras import RealDictCursor
        now=datetime.now(timezone.utc)
        local=now.astimezone(r.MOSCOW)
        start=local.date()-timedelta(days=2 if local.weekday() in (2,4) else 3)
        end=local.date()-timedelta(days=1)
        dates=digest.days_for(now,start,end)[1]
        coverage=[{"restaurant_key":p["key"],"source_date":day.isoformat(),"complete":True,
            "expected_count":3 if p["key"]=="a" and day==dates[0] else 0} for p in ACTIVE for day in dates]
        review_rows=[{"source_hash":str(i)*64,"source_date":dates[0].isoformat(),"restaurant_key":"a","rating":rating}
            for i,rating in enumerate((2,4,5),1)]
        aggregate=dict(service="yandex_eats",service_filter_confirmed=True,complete=True,all_ratings=True,
            expected_count=3,observed_at=now.isoformat(),from_date=start.isoformat(),through_date=end.isoformat(),coverage=coverage,reviews=review_rows)
        with conn,conn.cursor(cursor_factory=RealDictCursor) as c:
            digest.replace_snapshot(c,aggregate,ACTIVE,now)
            assert digest.read_overview(c,[ACTIVE[0]],now,start,end)["totals"][0]==(1,1,1,1)
            assert digest.read_overview(c,[ACTIVE[1]],now,start,end)["totals"][0]==(0,0,1,1)
        seen_cards.clear()
        r.tick(datetime.now(timezone.utc),{})
        assert photo_sender.call_count==3 # ratings A, overview A, ratings B
        assert seen_cards and all(x in (["Альфа"],["Бета"]) for x in seen_cards)
        assert overview_calls and all(x[0]==["a"] for x in overview_calls)
        last=select(act("read",{}),8)["last_dispatch"]
        assert last["ratings"]["state"]=="sent" and last["overview"]["state"]=="sent"
        r.tick(datetime.now(timezone.utc),{}) # new process retry state
        assert photo_sender.call_count==3
        with conn,conn.cursor() as c:
            c.execute("SELECT kind,report_date,period_from,period_through FROM wokker_yandex_ratings.dispatch WHERE schedule_id=%s ORDER BY kind",(first["schedule_id"],))
            claims=c.fetchall()
        assert len(claims)==2 and claims[0][0]=="overview" and claims[0][2]<claims[0][1] and claims[0][3]<claims[0][1]
        assert claims[1][0]=="ratings" and claims[1][2:] == (None,None)
        # Separate correction claim: explicit owner, original exact sent slot,
        # current verified data, no overview replay or schedule mutation.
        from utils import yandex_rating_correction as correction
        with conn,conn.cursor() as c:
            ddl=(root/"docs/sql/wokker-yandex-rating-corrections.sql").read_text().split("-- BEGIN TABLE: isolated fixture only",1)[1].split("-- END TABLE",1)[0]
            c.execute(ddl)
        with pytest.raises(r.Conflict):correction.action(KEY,OWNER,"correction_preview",ref(first))
        monkeypatch.setenv("WOKKER_YANDEX_RATINGS_CORRECTION","1")
        with pytest.raises(PermissionError):correction.action("other_session",OWNER,"correction_preview",ref(first))
        fresh=snapshot("vendor")
        fresh["rows"][0].update(number_of_five_star_reviews=3,current_user_rating="4,7",next_user_rating="4,8",needed_confirmed=True)
        act("snapshot",{"mapping_revision":mapping_rev,"snapshot":fresh})
        preview=correction.action(KEY,OWNER,"correction_preview",ref(first))
        assert preview["available"] and preview["restaurants"]==preview["vendor"]==preview["five_star_counts"]==1
        payload={**ref(first),"version":preview["version"],"confirmed":True}
        with pytest.raises(ValueError):correction.action(KEY,OWNER,"correct_ratings",{**payload,"confirmed":False})
        with pytest.raises(r.Conflict):correction.action(KEY,OWNER,"correct_ratings",{**payload,"version":"0"*64})
        correction_sender=Mock(return_value=222)
        with monkeypatch.context() as mp:
            mp.setattr(r,"send_photo",correction_sender)
            assert correction.action(KEY,OWNER,"correct_ratings",payload)=={"state":"sent"}
            correction_sender.assert_called_once()
            assert correction_sender.call_args.args[1:3]==(-1001234567890,8)
            assert correction_sender.call_args.args[3].startswith(b"\x89PNG")
            with pytest.raises(r.Conflict):correction.action(KEY,OWNER,"correct_ratings",payload)
            assert correction.action(KEY,OWNER,"correction_preview",ref(first))["state"]=="sent"
            # Same visible content with a newer observation timestamp does not re-arm.
            fresh["observed_at"]=datetime.now(timezone.utc).isoformat()
            act("snapshot",{"mapping_revision":mapping_rev,"snapshot":fresh})
            assert not correction.action(KEY,OWNER,"correction_preview",ref(first))["available"]
            fresh["rows"][0]["number_of_five_star_reviews"]=2
            fresh["observed_at"]=datetime.now(timezone.utc).isoformat()
            act("snapshot",{"mapping_revision":mapping_rev,"snapshot":fresh})
            next_version=correction.action(KEY,OWNER,"correction_preview",ref(first))
            assert next_version["available"] and next_version["version"]!=preview["version"]
            correction_sender.side_effect=TimeoutError()
            pending={**payload,"version":next_version["version"]}
            assert correction.action(KEY,OWNER,"correct_ratings",pending)=={"state":"unconfirmed"}
            with pytest.raises(r.Conflict):correction.action(KEY,OWNER,"correct_ratings",pending)
            assert correction_sender.call_count==2
        with conn,conn.cursor() as c:
            c.execute("SELECT kind,report_date,period_from,period_through FROM wokker_yandex_ratings.dispatch WHERE schedule_id=%s ORDER BY kind",(first["schedule_id"],))
            assert c.fetchall()==claims
            c.execute("SELECT state FROM wokker_yandex_ratings.correction ORDER BY state")
            assert c.fetchall()==[("sent",),("unconfirmed",)]
        assert not select(act("disable",ref(first)),8)["enabled"]
        revised=select(save(ref=ref(first)),8)
        assert revised["schedule_id"]==first["schedule_id"] and revised["test_state"]=="sent" and not revised["enabled"]
        act("enable",ref(revised))
        with conn,conn.cursor() as c:c.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NOW()-INTERVAL '2 days' WHERE schedule_id=%s",(first["schedule_id"],))
        r.tick(datetime.now(timezone.utc),{})
        assert photo_sender.call_count==3 # same schedule/time/day/kind survives revision
        # A separate schedule has no ready source after stale snapshots, then recovers once.
        third=select(save(topic=10,territory="22",include=False),10)
        test_enable(third)
        with conn,conn.cursor() as c:
            c.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NOW()-INTERVAL '2 days' WHERE schedule_id=%s",(third["schedule_id"],))
            c.execute("""UPDATE wokker_yandex_ratings.snapshot SET observed_at=NOW()-INTERVAL '3 hours',
                report_date=((NOW()-INTERVAL '3 hours') AT TIME ZONE 'Europe/Moscow')::date""")
        r.tick(datetime.now(timezone.utc),{})
        assert photo_sender.call_count==3
        act("snapshot",{"mapping_revision":mapping_rev,"snapshot":snapshot("vendor")})
        act("snapshot",{"mapping_revision":mapping_rev,"snapshot":other|{"observed_at":datetime.now(timezone.utc).isoformat()}})
        photo_sender.side_effect=TimeoutError()
        r.tick(datetime.now(timezone.utc),{})
        assert photo_sender.call_count==4
        r.tick(datetime.now(timezone.utc),{})
        assert photo_sender.call_count==4
        assert select(act("read",{}),10)["last_dispatch"]["ratings"]["state"]=="unconfirmed"
        # Weekday omitted: no send; snapshot period follows immutable chosen slot.
        today=datetime.now(r.MOSCOW).weekday()
        fourth=select(save(topic=11,territory="21",days=[(today-1)%7],include=False),11)
        test_enable(fourth)
        with conn,conn.cursor() as c:c.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NOW()-INTERVAL '2 days' WHERE schedule_id=%s",(fourth["schedule_id"],))
        r.tick(datetime.now(timezone.utc),{})
        assert photo_sender.call_count==4
        assert select(act("read",{}),11)["missed_previous_day"]["ratings"]
        gap=select(save(topic=12,territory="21",days=[(today-3)%7],include=False),12)
        test_enable(gap)
        with conn,conn.cursor() as c:c.execute("UPDATE wokker_yandex_ratings.binding SET enabled_at=NOW()-INTERVAL '4 days' WHERE schedule_id=%s",(gap["schedule_id"],))
        missed=select(act("read",{}),12)
        assert missed["missed_previous_day"]["ratings"]
        assert missed["previous_scheduled_day"]==(datetime.now(r.MOSCOW).date()-timedelta(days=3)).isoformat()
        r.tick(datetime.now(timezone.utc),{})
        assert photo_sender.call_count==4 # no replay of earlier scheduled days
        # Changing mapping pauses all schedules; stale revision cannot ingest.
        new=act("save_mapping",{"mapping_revision":mapping_rev,"mapping":MAPPING})
        assert not any(b["enabled"] for b in new["schedules"])
        with pytest.raises(r.Conflict):act("snapshot",{"mapping_revision":mapping_rev,"snapshot":snapshot("vendor")})
        # Exact selected Monday pipeline, using the existing collector adapter,
        # actual SQL resolver/mapping/binding and the due-slot preflight. This
        # fixture is deliberately not a source or Telegram integration test.
        from scripts import vendor_report_preflight as prep
        from routes import yandex_collector as collector
        from uuid import uuid4
        with conn,conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute((root/"docs/sql/wokker-vendor-all-service-digest.sql").read_text())
            monday=datetime(2026,12,28,15,30,tzinfo=r.MOSCOW)
            # Earlier current-clock fixture can have stored a newer same-day
            # two-point snapshot. Clear only its disposable test row before
            # the fixed-time fourteen-point scenario; production freshness
            # and monotonic acceptance remain unchanged and tested below.
            c.execute("DELETE FROM wokker_yandex_ratings.snapshot WHERE source='vendor' AND report_date=%s",(monday.date(),))
            keys=sorted(prep.TERRITORY)+sorted(prep.NETWORK-prep.TERRITORY)
            network=[{"key":k,"name":f"Ресторан {i:02d}"} for i,k in enumerate(keys)]
            scoped=network[:6]
            registry={p["key"]:{"vendor":f"Синтетический адрес {i:02d}"} for i,p in enumerate(network)}
            mapping={k:v["vendor"] for k,v in registry.items()}
            mapping_rev=str(uuid4());sid=str(uuid4());rev=str(uuid4())
            c.execute("UPDATE public.restaurants SET force_status='closed'")
            for p in network:
                c.execute("INSERT INTO public.restaurants(key,name,force_status,territory_manager_id) VALUES(%s,%s,'open',%s)",
                          (p["key"],p["name"],21 if p["key"] in prep.TERRITORY else 22))
            c.execute("UPDATE wokker_yandex_ratings.settings SET mapping=%s::jsonb,revision=%s WHERE owner_id=%s",
                      (json.dumps(registry),mapping_rev,OWNER))
            c.execute("""INSERT INTO wokker_yandex_ratings.binding(schedule_id,revision,owner_id,territory_id,
                       chat_id,topic_id,topic_link,daily_time,weekdays,overview_periods,include_overview,test_state,enabled_at)
                       VALUES(%s,%s,%s,21,-1001234567890,13,'https://t.me/c/1234567890/13/100','15:30',
                       ARRAY[0,2,4],%s::jsonb,true,'sent',%s)""",
                      (sid,rev,OWNER,json.dumps(r.VENDOR_PERIODS),monday-timedelta(days=1)))
            with monkeypatch.context() as mp:
                mp.setenv(r.VENDOR_ONLY_SCHEDULE_ID,sid)
                mp.setenv("WOKKER_YANDEX_COLLECTOR_ENABLED","1")
                mp.setenv(digest.ALL_FLAG,"1")
                b=r.schedule(c,OWNER,sid,rev)
                v=r.setting(c,OWNER)
                assert r.points(c)==network and r.scope_points(c,21)==scoped
                assert v["mapping"]==registry and str(v["revision"])==mapping_rev
                start,end=r.period_for(b,monday)
                assert [start.isoformat(),end.isoformat()]==["2026-12-25","2026-12-27"]
                with pytest.raises(r.Conflict):
                    r.check_due(c,OWNER,sid,rev,monday-timedelta(seconds=1),"ratings")
                # A separately prepared Eats-only snapshot, even if complete
                # with the same keys/dates, must not satisfy the all-service gate.
                legacy_cells=[{"restaurant_key":p["key"],"source_date":(start+timedelta(days=j)).isoformat(),
                               "complete":True,"count_observed":True,"expected_count":2,
                               "ratings":{"1":1,"2":0,"3":0,"4":0,"5":1}}
                              for p in network for j in range(3)]
                legacy={"service":"yandex_eats","service_filter_confirmed":True,"complete":True,"all_ratings":True,
                        "expected_count":84,"observed_at":(monday-timedelta(minutes=55)).isoformat(),
                        "from_date":start.isoformat(),"through_date":end.isoformat(),"coverage":legacy_cells}
                # Earlier scenarios may have used this date if CI is run on Monday.
                c.execute("DELETE FROM wokker_vendor_reviews.daily_snapshot WHERE report_date=%s AND start_date=%s AND end_date=%s",
                          (monday.date(),start,end))
                with monkeypatch.context() as old:
                    old.delenv(digest.ALL_FLAG)
                    assert digest.replace_snapshot(c,legacy,network,monday-timedelta(minutes=55))["restaurant_days"]==42
                    assert r.ready_payload(c,b,monday,monday,"overview") is None
                assert not r.vendor_readiness(c,b,scoped,network,v,monday)["aggregate_ready"]
                assert r.check_due(c,OWNER,sid,rev,monday,"overview")[2] is None
                assert r.check_due(c,OWNER,sid,rev,monday,"ratings")[2] is None

                # Independent synthetic visible evidence through the exact
                # #647 preflight and collector storage contract. Oldest actual
                # cell timestamp is preserved; no legacy Eda data is converted.
                counts_at=monday-timedelta(minutes=48) # 14:42 MSK
                oldest_count=counts_at-timedelta(minutes=2)
                points=[]
                for i,p in enumerate(network):
                    cells=[]
                    for j in range(3):
                        count=0 if i==0 and j==0 else 6
                        cells.append({"source_date":(start+timedelta(days=j)).isoformat(),"date_semantics":"review_date",
                            "complete":True,"pagination_complete":True,"count_observed":True,
                            "observed_at":oldest_count.isoformat() if i==0 and j==0 else counts_at.isoformat(),
                            "expected_count":count,"ratings":{"1":0,"2":int(bool(count)),"3":int(bool(count)),
                                                             "4":int(bool(count)),"5":3*int(bool(count))}})
                    points.append({"restaurant_key":p["key"],"source_key":mapping[p["key"]],"complete":True,"days":cells})
                observation={"source":"vendor","interface":"authorized_visible_ui","complete":True,
                    "service_filter_confirmed":True,"visible_service_filter":"Все сервисы","service":"vendor_all",
                    "visible_service_options":["Еда","Деливери"],"all_ratings":True,"observed_at":counts_at.isoformat(),
                    "from_date":start.isoformat(),"through_date":end.isoformat(),"points":points}
                aggregate=prep.prepare("digest",mapping,observation,counts_at)
                credential={"owner_id":OWNER,"coverage":sorted(mapping),"mapping_revision":mapping_rev}
                assert aggregate["snapshot"]["observed_at"]==oldest_count.isoformat()
                # Exact scope proof must not accept Eda-only, incomplete or stale counts.
                with pytest.raises(ValueError):
                    prep.prepare("digest",mapping,dict(observation,visible_service_options=["Еда"]),counts_at)
                with pytest.raises(ValueError):
                    collector.checked_snapshot(c,credential,"vendor_digest",
                        dict(aggregate,snapshot=dict(aggregate["snapshot"],coverage=aggregate["snapshot"]["coverage"][:-1])),
                        counts_at+timedelta(minutes=3))
                with pytest.raises(ValueError):
                    collector.checked_snapshot(c,credential,"vendor_digest",aggregate,oldest_count+timedelta(minutes=11))
                assert collector.checked_snapshot(c,credential,"vendor_digest",aggregate,counts_at+timedelta(minutes=3))==246
                c.execute("SELECT COUNT(*) AS n FROM wokker_vendor_reviews.daily_counts_all WHERE report_date=%s",(monday.date(),))
                assert c.fetchone()["n"]==42
                report=digest.read_overview(c,scoped,monday,start,end,all_points=network)
                assert report["observed_at"]==oldest_count
                assert report["rows"][0][1][0]==(0,0) and report["totals"][0]==(10,15,6,6)
                assert report["service"]=="vendor_all"
                assert r.check_due(c,OWNER,sid,rev,monday,"overview")[2].startswith(b"\x89PNG")
                assert r.check_due(c,OWNER,sid,rev,monday,"ratings")[2] is None

                rating_at=monday-timedelta(minutes=58) # 14:32 MSK
                oldest_rating=rating_at-timedelta(minutes=1)
                rate_points=[]
                for i,p in enumerate(network):
                    data={"restaurant_key":p["key"],"source_key":mapping[p["key"]],"complete":True,
                          "rating_observed_at":(oldest_rating if i==0 else rating_at).isoformat(),"rating":"4,7"}
                    if p["key"] in prep.TERRITORY:
                        data.update(forecast_observed_at=rating_at.isoformat(),number_of_five_star_reviews=i+1,
                                    current_user_rating="4,7",next_user_rating="4,8",needed_confirmed=True)
                    rate_points.append(data)
                rate_observation={"source":"vendor","interface":"authorized_visible_ui","complete":True,
                    "service_filter_confirmed":True,"visible_service_filter":"all","observed_services":["eda","delivery"],
                    "expected_count":14,"observed_at":rating_at.isoformat(),"points":rate_points}
                snap=prep.prepare("ratings",mapping,rate_observation,rating_at)
                assert snap["snapshot"]["observed_at"]==oldest_rating.isoformat()
                with pytest.raises(ValueError):
                    collector.checked_snapshot(c,credential,"vendor_ratings",snap,oldest_rating+timedelta(minutes=11))
                assert collector.checked_snapshot(c,credential,"vendor_ratings",snap,rating_at+timedelta(minutes=3))==14
                check=r.vendor_readiness(c,b,scoped,network,v,monday)
                assert check["scope_ready"] and check["service_ready"] and check["aggregate_ready"] and check["rating_snapshot_complete"]
                assert check["period"]==["2026-12-25","2026-12-27"] and check["ratings"]==check["forecasts"]==6
                rows=r.ready_report(c,b,monday,monday)
                assert len(rows)==6 and all("maps" not in p and p["vendor"]==47 for p in rows)
                assert sorted(p["number_of_five_star_reviews"] for p in rows)==list(range(1,7))
                assert r.check_due(c,OWNER,sid,rev,monday,"ratings")[2].startswith(b"\x89PNG")
                assert r.check_due(c,OWNER,sid,rev,monday,"overview")[2].startswith(b"\x89PNG")
                assert seen_cards[-1]==[p["name"] for p in scoped] and card_sources[-1]==(False,True)
                assert r.ready_payload(c,b,monday,oldest_rating+timedelta(minutes=91),"ratings") is None
                with pytest.raises(r.Conflict):
                    collector.checked_snapshot(c,credential,"vendor_ratings",snap,rating_at+timedelta(minutes=3))
                # Both cards remain independently gated, even beyond rating grace.
                c.execute("UPDATE wokker_yandex_ratings.snapshot SET ratings=ratings #- ARRAY[%s,'number_of_five_star_reviews'] WHERE source='vendor' AND report_date=%s",
                          (keys[0],monday.date()))
                assert r.vendor_readiness(c,b,scoped,network,v,monday)["forecasts"]==5
                assert r.ready_payload(c,b,monday,monday+timedelta(minutes=16),"ratings") is None
                assert r.ready_payload(c,b,monday,monday,"overview") is not None
                # A genuinely later verified synthetic rating capture restores it.
                later=rating_at+timedelta(seconds=1)
                updated=dict(rate_observation,observed_at=later.isoformat(),points=[
                    dict(p,rating_observed_at=(oldest_rating+timedelta(seconds=1)).isoformat() if i==0 else later.isoformat(),
                         **({"forecast_observed_at":later.isoformat()} if "forecast_observed_at" in p else {}))
                    for i,p in enumerate(rate_points)])
                fresh=prep.prepare("ratings",mapping,updated,later)
                assert collector.checked_snapshot(c,credential,"vendor_ratings",fresh,later+timedelta(minutes=3))==14
                c.execute("""INSERT INTO wokker_vendor_reviews.daily_counts_all
                    (report_date,start_date,end_date,restaurant_key,source_date,low_count,high_count,all_count)
                    VALUES(%s,%s,%s,'unexpected',%s,0,0,0)""",(monday.date(),start,end,start))
                assert r.ready_payload(c,b,monday,monday,"overview") is None
                c.execute("DELETE FROM wokker_vendor_reviews.daily_counts_all WHERE restaurant_key='unexpected'")
                c.execute("DELETE FROM wokker_vendor_reviews.daily_counts_all WHERE restaurant_key=%s",(keys[-1],))
                assert not r.vendor_readiness(c,b,scoped,network,v,monday)["aggregate_ready"]
                assert r.ready_payload(c,b,monday,monday,"overview") is None
                assert r.ready_payload(c,b,monday,monday,"ratings") is not None
                # An exact durable attempted slot prevents duplicate rating
                # dispatch; no actual Telegram call has been made in this block.
                c.execute("""INSERT INTO wokker_yandex_ratings.dispatch
                    (schedule_id,report_date,revision,scheduled_at,chat_id,topic_id,kind,state)
                    VALUES(%s,%s,%s,%s,%s,%s,'ratings','attempted')""",
                    (sid,monday.date(),rev,monday,b["chat_id"],b["topic_id"]))
                with pytest.raises(r.Conflict):
                    r.check_due(c,OWNER,sid,rev,monday,"ratings")

                # Exact Wednesday schedule after the Monday dispatch claim.
                # 28-29 Dec only: 14×2 closed days, no overlapping Sunday,
                # separately verified 14 ratings and six territory forecasts.
                wednesday=monday+timedelta(days=2)
                wed_start,wed_end=r.period_for(b,wednesday)
                assert [wed_start.isoformat(),wed_end.isoformat()]==["2026-12-28","2026-12-29"]
                assert r.check_due(c,OWNER,sid,rev,wednesday,"overview")[2] is None
                assert r.check_due(c,OWNER,sid,rev,wednesday,"ratings")[2] is None
                wed_counts_at=wednesday-timedelta(minutes=46)
                wed_points=[dict(pt,days=[
                    dict(cell,source_date=(wed_start+timedelta(days=j)).isoformat(),
                         observed_at=wed_counts_at.isoformat())
                    for j,cell in enumerate(pt["days"][:2])]) for pt in points]
                wed_observation=dict(observation,observed_at=wed_counts_at.isoformat(),
                    from_date=wed_start.isoformat(),through_date=wed_end.isoformat(),points=wed_points)
                wed_digest=prep.prepare("digest",mapping,wed_observation,wed_counts_at)
                assert len(wed_digest["snapshot"]["coverage"])==28
                assert collector.checked_snapshot(c,credential,"vendor_digest",wed_digest,
                    wed_counts_at+timedelta(minutes=3))==162
                c.execute("SELECT COUNT(*) AS n FROM wokker_vendor_reviews.daily_counts_all WHERE report_date=%s",
                          (wednesday.date(),))
                assert c.fetchone()["n"]==28
                assert r.check_due(c,OWNER,sid,rev,wednesday,"overview")[2].startswith(b"\x89PNG")
                assert r.check_due(c,OWNER,sid,rev,wednesday,"ratings")[2] is None
                wed_rate_at=wednesday-timedelta(minutes=56)
                wed_rates=dict(rate_observation,observed_at=wed_rate_at.isoformat(),points=[
                    dict(pt,rating_observed_at=wed_rate_at.isoformat(),
                         **({"forecast_observed_at":wed_rate_at.isoformat()} if "forecast_observed_at" in pt else {}))
                    for pt in rate_points])
                wed_snap=prep.prepare("ratings",mapping,wed_rates,wed_rate_at)
                assert collector.checked_snapshot(c,credential,"vendor_ratings",wed_snap,
                    wed_rate_at+timedelta(minutes=3))==14
                check=r.vendor_readiness(c,b,scoped,network,v,wednesday)
                assert check["period"]==["2026-12-28","2026-12-29"]
                assert check["aggregate_ready"] and check["rating_snapshot_complete"]
                assert check["ratings"]==check["forecasts"]==6
                rows=r.ready_report(c,b,wednesday,wednesday)
                assert len(rows)==6 and all("maps" not in p for p in rows)
                assert r.check_due(c,OWNER,sid,rev,wednesday,"ratings")[2].startswith(b"\x89PNG")
                # Prior-day attempt does not block this day's distinct slot;
                # a current overview attempt blocks only that kind. No upload.
                c.execute("""INSERT INTO wokker_yandex_ratings.dispatch
                    (schedule_id,report_date,revision,scheduled_at,chat_id,topic_id,kind,period_from,period_through,state)
                    VALUES(%s,%s,%s,%s,%s,%s,'overview',%s,%s,'attempted')""",
                    (sid,wednesday.date(),rev,wednesday,b["chat_id"],b["topic_id"],wed_start,wed_end))
                with pytest.raises(r.Conflict):
                    r.check_due(c,OWNER,sid,rev,wednesday,"overview")
                assert r.check_due(c,OWNER,sid,rev,wednesday,"ratings")[2].startswith(b"\x89PNG")
                # #780 recovery is a separately approved exact same-day lane,
                # never a fallback for ordinary schedule/attempted history.
                from utils import yandex_report_recovery as recovery
                mp.delenv(recovery.FLAG,raising=False)
                assert recovery.available(wednesday) is None
                mp.delenv(digest.ALL_FLAG)
                assert r.ready_payload(c,b,monday,monday,"overview") is None
            assert photo_sender.call_count==4
        with conn,conn.cursor() as c:c.execute("UPDATE public.users SET is_super_admin=false WHERE user_id=11")
        with pytest.raises(PermissionError):act("read",{})
        with pytest.raises(PermissionError):r.tick(datetime.now(timezone.utc),{})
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
            from utils import yandex_report_recovery
            recovery_action=Mock(return_value={"available":False,"state":"attempted"})
            monkeypatch.setattr(yandex_report_recovery,"action",recovery_action)
            for op in ("recovery_preview","recover_report"):
                endpoint=r.PREFIX+"/"+op
                assert (await client.post(endpoint,headers={**headers,"X-Wokker-Portal":"mobile"},json={})).status==403
                assert (await client.post(endpoint+"?unsafe=1",headers={**headers,"X-Wokker-Portal":"admin"},json={})).status==403
                assert (await client.post(endpoint,headers={**headers,"X-Wokker-Portal":"admin","Authorization":"Bearer not-real"},json={})).status==403
                good=await client.post(endpoint,headers={**headers,"X-Wokker-Portal":"admin"},json={})
                assert good.status==200 and await good.json()=={"available":False,"state":"attempted"}
                assert recovery_action.call_args.args[-2:]==(op,{})
    asyncio.run(scenario())


def test_prior_correction_slot_requires_explicit_recent_date():
    from utils import yandex_rating_correction as c
    now=datetime(2026,12,26,9,0,tzinfo=r.MOSCOW)
    binding={"enabled_at":now-timedelta(days=5),"test_state":"sent",
             "weekdays":[0,2,4],"daily_time":"15:30"}
    yesterday=now.date()-timedelta(days=1)
    assert c.correction_slot(binding,now) is None
    assert c.correction_slot(binding,now,yesterday)==datetime(2026,12,25,15,30,tzinfo=r.MOSCOW)
    assert c.correction_slot(binding,now,yesterday-timedelta(days=1)) is None
    assert c.correction_slot(binding,now,yesterday+timedelta(days=2)) is None
    assert c.correction_slot(binding,now.replace(hour=15,minute=30),yesterday) is None
    assert c.correction_slot({**binding,"enabled_at":now},now,yesterday) is None
    assert c.correction_slot({**binding,"weekdays":[0,2]},now,yesterday) is None


def test_prior_correction_context_requires_full_current_sources_and_exact_original(monkeypatch):
    from utils import yandex_rating_correction as c
    now=datetime(2026,12,26,9,0,tzinfo=r.MOSCOW)
    yesterday=now.date()-timedelta(days=1)
    sid="00000000-0000-0000-0000-000000000001"
    rev="00000000-0000-0000-0000-000000000002"
    binding={"schedule_id":sid,"revision":rev,"territory_id":1,
             "enabled_at":now-timedelta(days=5),"test_state":"sent",
             "weekdays":[0,2,4],"daily_time":"15:30","chat_id":-1001234567890,"topic_id":8}
    current=[{"name":"Альфа","vendor":47,"maps":48,"number_of_five_star_reviews":3,"next_user_rating":48}]
    statuses={"vendor":{"fresh":True},"maps":{"fresh":True}}
    cur=Mock()
    cur.fetchone.return_value={"receipt":123}
    monkeypatch.setattr(c,"enabled",lambda:True)
    actor=Mock()
    owner=Mock()
    target=Mock()
    schedule=Mock(return_value=binding)
    monkeypatch.setattr(r,"actor",actor)
    monkeypatch.setattr(r,"owner_current",owner)
    monkeypatch.setattr(r,"schedule",schedule)
    monkeypatch.setattr(r,"target_ok",target)
    monkeypatch.setattr(r,"setting",lambda *a:{"mapping":{"a":M["a"]},"revision":rev})
    monkeypatch.setattr(r,"scope_points",lambda *a:[ACTIVE[0]])
    monkeypatch.setattr(r,"report",lambda *a:(current,statuses))
    b,at,rows,version,day=c.context(cur,KEY,OWNER,sid,rev,now,yesterday)
    assert b is binding and rows is current and at.date()==yesterday and day==now.date()
    actor.assert_called_once_with(cur,KEY,OWNER)
    owner.assert_called_once_with(cur,OWNER)
    schedule.assert_called_once_with(cur,OWNER,sid,rev,True)
    target.assert_called_once_with(cur,binding["chat_id"],binding["topic_id"])
    sql,parameters=cur.execute.call_args.args
    assert "state='sent'" in sql and "kind='ratings'" in sql
    assert parameters==(sid,yesterday,at,rev,binding["chat_id"],binding["topic_id"])
    assert c.preview_token(version,at,day)!=c.preview_token(version,at,yesterday)
    assert c.preview_token(version,at,day)!=c.preview_token(version,at+timedelta(days=1),day)
    for source in r.SOURCES:
        statuses[source]["fresh"]=False
        with pytest.raises(r.Conflict):c.context(cur,KEY,OWNER,sid,rev,now,yesterday)
        statuses[source]["fresh"]=True
    for field in ("vendor","maps","number_of_five_star_reviews","next_user_rating"):
        original=current[0][field]
        current[0][field]=None
        with pytest.raises(r.Conflict):c.context(cur,KEY,OWNER,sid,rev,now,yesterday)
        current[0][field]=original
    cur.fetchone.return_value=None
    with pytest.raises(r.Conflict):c.context(cur,KEY,OWNER,sid,rev,now,yesterday)


def test_prior_correction_card_labels_current_date_and_original_report(monkeypatch):
    from PIL import ImageDraw
    original=ImageDraw.ImageDraw.text
    labels=[]
    def record(self,xy,text,*args,**kwargs):
        labels.append(text)
        return original(self,xy,text,*args,**kwargs)
    monkeypatch.setattr(ImageDraw.ImageDraw,"text",record)
    now=datetime(2026,12,26,9,0,tzinfo=r.MOSCOW)
    rows=[{"name":"Альфа","vendor":47,"maps":48,"number_of_five_star_reviews":3,"next_user_rating":48}]
    assert g.card(now-timedelta(days=1),rows,correction=True,observed_day=now.date()).startswith(b"\x89PNG")
    assert "На 26 декабря 2026 · к отчёту 25 декабря 2026" in labels


def test_vendor_only_monday_six_points_requires_no_maps_and_keeps_confirmed_forecast(monkeypatch):
    from PIL import ImageColor
    from uuid import uuid4
    at=datetime(2026,12,28,15,30,tzinfo=r.MOSCOW)
    now=at.astimezone(timezone.utc)
    sid=str(uuid4());other=str(uuid4())
    b={"schedule_id":sid,"owner_id":OWNER,"territory_id":21,"include_overview":True,
       "daily_time":"15:30","weekdays":[0,2,4],"overview_periods":{"0":[3,1],"2":[2,1],"4":[2,1]}}
    pts=[{"key":str(i),"name":f"Ресторан {i}"} for i in range(6)]
    network=pts+[{"key":str(i),"name":f"Ресторан {i}"} for i in range(6,14)]
    mapping={p["key"]:{"vendor":"Адрес "+p["key"]} for p in network}
    ratings={p["key"]:{"source_key":mapping[p["key"]]["vendor"],"tenths":47,
                "number_of_five_star_reviews":i+1,"next_user_rating":48} for i,p in enumerate(network)}
    v={"revision":str(uuid4()),"mapping":mapping}
    cur=Mock()
    cur.fetchall.return_value=[{"source":"vendor","observed_at":now-timedelta(minutes=20),"ratings":ratings}]
    monkeypatch.setattr(r,"setting",lambda *a:v)
    monkeypatch.setattr(r,"scope_points",lambda *a:pts)
    monkeypatch.setattr(r,"points",lambda *a:network)
    monkeypatch.setattr(r,"VENDOR_NETWORK_KEYS",frozenset(p["key"] for p in network))
    monkeypatch.setattr(r,"VENDOR_TERRITORY_KEYS",frozenset(p["key"] for p in pts))
    monkeypatch.delenv(r.VENDOR_ONLY_SCHEDULE_ID,raising=False)
    assert r.rating_sources(b)==r.SOURCES
    monkeypatch.setenv(r.VENDOR_ONLY_SCHEDULE_ID,sid)
    assert r.rating_sources(b)==("vendor",) and r.rating_sources(dict(b,schedule_id=other))==r.SOURCES
    assert [d.isoformat() for d in r.period_for(b,at)]==["2026-12-25","2026-12-27"]
    rows=r.ready_report(cur,b,at,now)
    assert len(rows)==6 and all("maps" not in x for x in rows)
    assert sorted(x["number_of_five_star_reviews"] for x in rows)==list(range(1,7))
    assert cur.execute.call_args.args[1][-1]==["vendor"]
    assert r.ready_report(cur,dict(b,schedule_id=other),at,now) is None
    png=r.ready_payload(cur,b,at,now,"ratings")
    assert png==g.card(at,rows,include_maps=False)
    # Force name order and growth-count order to disagree. The same renderer
    # serves the direct owner preview and the scheduled ready payload.
    for i,p in enumerate(pts):
        ratings[p["key"]]["number_of_five_star_reviews"]=6-i
    rows=r.ready_report(cur,b,at,now)
    assert rows[0]["name"]=="Ресторан 0"
    png=r.ready_payload(cur,b,at,now,"ratings")
    assert png==r.rating_card(at,rows,("vendor",))
    from PIL import ImageChops,ImageDraw
    rendered=Image.open(BytesIO(png)).convert("RGB")
    for i in range(6):
        top=200+i*88
        cell=rendered.crop((45,top+1,430,top+88))
        expected=Image.new("RGB",cell.size,"#ffffff")
        ImageDraw.Draw(expected).text((7,43),f"Ресторан {5-i}",font=g.font(28),
                                      fill="#252930",anchor="lm")
        assert ImageChops.difference(cell,expected).getbbox() is None
    # Even a supplied Maps value is not rendered in this explicitly selected card.
    assert png==g.card(at,[dict(x,maps=10) for x in rows],include_maps=False)
    image=Image.open(BytesIO(png))
    assert image.width==1080 and image.getpixel((475,244))==ImageColor.getrgb(g.LIGHT_GREEN)
    ratings["0"]["number_of_five_star_reviews"]=None
    assert r.ready_report(cur,b,at,now) is None
    assert r.ready_payload(cur,b,at,now+timedelta(minutes=16),"ratings") is None
    ratings["0"]["number_of_five_star_reviews"]=1
    ratings["13"]["tenths"]=None
    assert r.ready_payload(cur,b,at,now,"ratings") is None
    monkeypatch.setenv(r.VENDOR_ONLY_SCHEDULE_ID,"not-a-uuid")
    with pytest.raises(r.Conflict):r.rating_sources(b)
    monkeypatch.setenv(r.VENDOR_ONLY_SCHEDULE_ID,sid)
    with pytest.raises(r.Conflict):r.rating_sources(dict(b,territory_id=None))
