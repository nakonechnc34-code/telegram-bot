"""Opt-in disposable local PostgreSQL test; never point this at a working database."""
import asyncio
from datetime import date, datetime, time as wall_time, timedelta
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg2
import pytest


@pytest.mark.skipif(not os.getenv("WOKKER_TEAM_ROSTER_TEST_DSN"), reason="requires disposable PostgreSQL")
def test_team_roster_role_scope_and_latest_publication(monkeypatch):
    dsn = os.environ["WOKKER_TEAM_ROSTER_TEST_DSN"]
    url = urlsplit(dsn)
    assert url.scheme == "postgresql" and url.hostname == "127.0.0.1" and url.path == "/wokker_team_test"
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("ADMIN_PASSWORD", "synthetic-roster-runner-password")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY_ENABLED", "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_SUPERVISOR_ROSTER", "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-12-20")
    secret = bytes.fromhex("ab" * 32)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", secret.hex())
    import db
    from routes import portal_pilot, portal_session, schedule_roster, wokker_native
    from routes.portal_staff_mobile import register_mobile_content
    from utils.wokker_native_token import issue, session_key
    from utils.portal_staff_orders_policy import staff_module_allowed

    monkeypatch.setattr(db, "DB_URL", dsn)
    monkeypatch.setattr(db, "_pool", None)
    monkeypatch.setattr(schedule_roster, "_today", lambda: date(2026, 12, 21))
    # These are API-only checks of the registrar. Production host and origin
    # comparisons are real; Host header is set explicitly on loopback.
    monkeypatch.setattr(portal_pilot, "primary_enabled", portal_session.is_portal_host)
    cookies = {i: "m." + chr(96 + i) * 43 for i in range(1, 8)}
    native_secret = bytes.fromhex("cd" * 32)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET", native_secret.hex())
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ENABLED", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF", "1")
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED", raising=False)
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED", raising=False)
    now = int(time.time())
    tokens = {i: issue(now) for i in range(1, 8)}
    native_keys = {i: session_key(token, native_secret, now) for i, token in tokens.items()}
    conn = psycopg2.connect(dsn)
    try:
        # Refuse to reuse a database containing any application objects.
        with conn, conn.cursor() as cur:
            cur.execute("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace")
            assert not cur.fetchall()
            cur.execute("""
                CREATE TABLE users(user_id bigint PRIMARY KEY, full_name text, position text,
                     restaurant_key text, is_fired boolean DEFAULT false, office_employee boolean DEFAULT false,
                     is_super_admin boolean DEFAULT false, login text);
                CREATE TABLE restaurants(key text PRIMARY KEY, name text, sort int,
                     force_status text, territory_manager_id bigint);
                CREATE TABLE positions(id integer PRIMARY KEY, name text, is_archived boolean DEFAULT false);
                CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                CREATE TABLE control_guest_identity_history(user_id bigint PRIMARY KEY);
                CREATE TABLE schedule_day_publications(restaurant_key text, work_date date, revision int, shifts jsonb,
                     PRIMARY KEY(restaurant_key,work_date,revision));
                INSERT INTO users(user_id,full_name,position,restaurant_key) VALUES
                  (1,'ТУ 1','Территориальный управляющий',NULL),
                  (2,'ТУ 2','Территориальный управляющий',NULL),
                  (3,'HR','HR-специалист',NULL),(4,'РП','Руководитель проекта',NULL),
                  (5,'Сотрудник','Сотрудник','alpha'),(6,'Стандарты','Специалист по стандартам','alpha'),
                  (7,'Гость','Тайный гость','alpha'),(8,'Посетитель','Сотрудник','beta');
                INSERT INTO restaurants VALUES ('alpha','Альфа',1,'open',1),('beta','Бета',2,'open',2),
                  ('closed','Закрыт',3,'closed',1),('office','Офис',4,'open',1);
                INSERT INTO positions (id,name) VALUES (42,'Сотрудник');
                INSERT INTO schedule_day_publications VALUES
                  ('alpha','2026-12-21',1,'[{"employee_id":5,"role_id":42,"start":500,"end":600}]'),
                  ('alpha','2026-12-21',2,'[{"employee_id":5,"role_id":42,"start":600,"end":660,"salary":20}]'),
                  ('alpha','2026-12-22',1,'[{"employee_id":5,"role_id":42,"start":500,"end":600}]'),
                  ('alpha','2026-12-22',2,'[]'),
                  ('alpha','2026-12-28',1,'[{"employee_id":5,"role_id":42,"start":900,"end":960}]'),
                  ('beta','2026-12-21',1,'[{"employee_id":8,"role_id":42,"start":700,"end":800}]');
                """)
            for uid, cookie in cookies.items():
                cur.execute("UPDATE users SET login=%s WHERE user_id=%s", (f"dem{uid:02d}", uid))
                cur.execute("INSERT INTO web_sessions VALUES (%s,%s,NOW()),(%s,%s,NOW())",
                            (portal_session._session_db_key(cookie, secret), uid, native_keys[uid], uid))
            cur.execute("SELECT last_used_at FROM web_sessions WHERE token=%s", (native_keys[1],))
            native_seen_at = cur.fetchone()[0]

        async def run():
            app = web.Application()
            register_mobile_content(app, Path("frontend"), lambda user, module: staff_module_allowed(user))
            wokker_native.register_wokker_native(app)
            async with TestClient(TestServer(app)) as client:
                async def api(uid, data, expected, *, origin=portal_session.PORTAL_ORIGIN, raw_cookie=None, path=schedule_roster.API_PATH):
                    headers = {"Host": portal_session.PORTAL_HOST, "Origin": origin}
                    if uid:
                        headers["Cookie"] = f"{portal_session.PORTAL_COOKIE_NAME}={raw_cookie or cookies[uid]}"
                    async with client.post(path, json=data, headers=headers) as res:
                        assert res.status == expected, await res.text()
                        assert res.headers["Cache-Control"] == "no-store"
                        return await res.json()

                async def android(uid, payload, expected, *, host=portal_session.PORTAL_HOST, cookie=False, path="/team-schedule"):
                    headers = {"Host": host}
                    if uid and not cookie:
                        headers["Authorization"] = "Bearer " + tokens[uid]
                    if uid and cookie:
                        headers["Cookie"] = f"{portal_session.PORTAL_COOKIE_NAME}={cookies[uid]}"
                    async with client.post(wokker_native.PREFIX + path, json=payload, headers=headers) as res:
                        assert res.status == expected, await res.text()
                        assert res.headers["Cache-Control"] == "no-store"
                        return await res.json()

                await android(1, {}, 404)
                monkeypatch.setenv("WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED", "1")
                await android(None, {}, 401)
                await android(1, {}, 401, cookie=True)
                await android(1, {}, 404, host="untrusted.invalid")
                for uid, expected in ((5, 403), (6, 403), (7, 401)):
                    await android(uid, {}, expected)
                assert [r["key"] for r in (await android(1, {}, 200))["restaurants"]] == ["alpha"]
                assert [r["key"] for r in (await android(3, {}, 200))["restaurants"]] == ["alpha", "beta"]
                assert [r["key"] for r in (await android(4, {}, 200))["restaurants"]] == ["alpha", "beta"]
                for key in ("beta", "closed", "office"):
                    await android(1, {"restaurant": key, "week": "current"}, 403)
                weeks = await android(1, {"restaurant": "alpha", "week": "current"}, 200)
                assert weeks["days"][0]["shifts"] == [{
                    "employee": "Сотрудник", "position": "Сотрудник", "start": 600, "end": 660,
                }]
                assert weeks["days"][1]["shifts"] == [] and weeks["days"][2]["shifts"] is None
                assert (await android(1, {"restaurant": "alpha", "week": "next"}, 200))["days"][0]["shifts"][0]["start"] == 900
                with conn, conn.cursor() as cur:
                    cur.execute("SELECT last_used_at FROM web_sessions WHERE token=%s", (native_keys[1],))
                    assert cur.fetchone()[0] == native_seen_at
                fact_path="/team-attendance-day"
                query={"restaurant":"alpha","week":"current","attendance_date":"2026-12-21"}
                await android(4,query,404,path=fact_path)
                with monkeypatch.context() as pilot:
                    pilot.setenv("WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED","1")
                    pilot.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED","1")
                    pilot.setenv("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED","1")
                    from routes import schedule_iiko_network
                    pilot.setattr(schedule_iiko_network, "_now",
                                  lambda: datetime(2026, 12, 21, 12, tzinfo=schedule_iiko_network._MOSCOW))
                    # No map is deliberately different from a verified zero. Never call upstream.
                    pilot.setattr(schedule_iiko_network,"load_network_point",lambda *a,**kw:None)
                    await android(4,query,401,path=fact_path,cookie=True)
                    for uid in (1,3,4,5,6,7):
                        await android(uid,query,403,path=fact_path)
                    assert "explicit_iiko_day" not in await android(1,{},200)
                    with conn,conn.cursor() as cur:
                        cur.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=4")
                    try:
                        # Exercise the switches independently with a valid owner and every other gate open.
                        for flag in ("WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED",
                                     "WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED"):
                            with pilot.context() as disabled:
                                for value in (None, "0", "true"):
                                    if value is None:
                                        disabled.delenv(flag)
                                    else:
                                        disabled.setenv(flag, value)
                                    await android(4, query, 404, path=fact_path)
                                    if flag == "WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED":
                                        await android(4, {}, 404)
                                    else:
                                        assert "explicit_iiko_day" not in await android(4, {}, 200)
                        with pilot.context() as restricted:
                            restricted.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF", "0")
                            restricted.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS", "dem01")
                            await android(4, {}, 401)
                            await android(4, query, 403, path=fact_path)
                        with conn, conn.cursor() as cur:
                            cur.execute("INSERT INTO control_guest_identity_history VALUES (4)")
                        await android(4, {}, 401)
                        await android(4, query, 403, path=fact_path)
                        with conn, conn.cursor() as cur:
                            cur.execute("DELETE FROM control_guest_identity_history WHERE user_id=4")
                            cur.execute("UPDATE users SET is_fired=TRUE WHERE user_id=4")
                        await android(4, {}, 401)
                        await android(4, query, 403, path=fact_path)
                        with conn, conn.cursor() as cur:
                            cur.execute("UPDATE users SET is_fired=FALSE WHERE user_id=4")
                        assert (await android(4,{},200))["explicit_iiko_day"] is True
                        # #542 is deliberately web-only, even for an actual native owner.
                        native_week=await android(4,{"restaurant":"alpha","week":"current"},200)
                        assert all("mapping_plan" not in row for row in native_week["days"])

                        day=await android(4,query,200,path=fact_path)
                        assert day["attendance"]=={"state":"unavailable"} and day["shifts"][0]["employee"]=="Сотрудник"
                        await android(4,dict(query,attendance_date="2026-12-22"),400,path=fact_path)
                        await android(4,dict(query,restaurant="closed"),403,path=fact_path)
                        await android(4,dict(query,week="next"),400,path=fact_path)
                        await android(4,dict(query,login="adm01"),400,path=fact_path)
                        # Validate the production cache reader and projection on real PostgreSQL.
                        from utils import iiko_roster_sync_store as store
                        from utils.iiko_roster_network import NetworkPoint

                        clock = datetime.now(schedule_iiko_network._MOSCOW)
                        day = clock.date() - timedelta(days=1)
                        if day in {date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 28)}:
                            day -= timedelta(days=3)

                        def selected_for(reference_clock):
                            monday = reference_clock.date() - timedelta(days=reference_clock.weekday())
                            which = "previous" if day < monday else "current"
                            return dict(query, attendance_date=day.isoformat(), week=which)

                        selected = selected_for(clock)
                        point = NetworkPoint("alpha", "synthetic-org", ("synthetic-type",),
                                             ((5, "synthetic-worker"),), day,
                                             "synthetic-app", "synthetic-secret", "synthetic-key", day + timedelta(days=7))
                        pilot.setattr(schedule_iiko_network, "load_network_point", lambda *a, **kw: point)
                        pilot.setattr(schedule_iiko_network, "_now", lambda: clock)
                        pilot.setattr(schedule_roster, "_today", lambda: clock.date())
                        pilot.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-01-01")
                        scope = store.scope_from_point(point, (5,))
                        arrival = datetime.combine(day, wall_time(10, 10), tzinfo=clock.tzinfo)
                        close = arrival + timedelta(hours=8)

                        def publish(facts):
                            nonlocal clock, selected
                            with conn, conn.cursor() as cur:
                                ticket, observed = store.issue_ticket(cur)
                                assert store.publish(cur, scope, ticket, observed, observed,
                                                     observed + timedelta(days=1), facts,
                                                     complete=True, verified_empty=not facts)
                            # Match the synthetic app clock to the actual DB witness
                            # instead of guessing that a future wall-clock offset
                            # is enough. Both date callbacks share that clock.
                            clock = observed.astimezone(schedule_iiko_network._MOSCOW)
                            selected = selected_for(clock)

                        with conn, conn.cursor() as cur:
                            cur.execute(Path("database/iiko_sync_core.sql").read_text())
                            cur.execute("""INSERT INTO schedule_day_publications VALUES
                                ('alpha',%s,3,'[{"employee_id":5,"role_id":42,"start":600,"end":660},
                                                {"employee_id":5,"role_id":42,"start":900,"end":1000}]')""", (day,))
                        assert (await android(4, selected, 200, path=fact_path))["attendance"] == {"state": "unavailable"}
                        publish((store.Fact(5, arrival, close),))
                        scoped = await android(4, selected, 200, path=fact_path)
                        assert scoped["attendance"] == {"state": "ready", "mapped_only": True, "events": [
                            {"kind": "split_day", "shift_indexes": [0, 1], "arrived_minute": 610, "closed_minute": 1090},
                        ]}
                        assert set(scoped) == {"date", "restaurant_key", "shifts", "attendance"}
                        with pilot.context() as v7:
                            v7.setenv("WOKKER_SCHEDULE_ROSTER_V7_ENABLED","1")
                            summary=await android(4,{"date":day.isoformat()},200,path="/team-schedule-v7")
                            alpha=next(p for p in summary["restaurants"] if p["key"]=="alpha")
                            assert alpha["planned_count"]==1 and alpha["confirmed_count"]==1
                            assert alpha["attendance_state"]=="partial" # source count unavailable in legacy snapshot
                            actual=await android(4,{"date":day.isoformat(),"restaurant":"alpha"},200,path="/team-schedule-v7")
                            assert actual["attendance"]["events"]==scoped["attendance"]["events"]
                            unprivileged=await android(1,{"date":day.isoformat()},200,path="/team-schedule-v7")
                            assert unprivileged["restaurants"][0]["confirmed_count"] is None
                            v7.setenv("WOKKER_SCHEDULE_ROSTER_V7_SUPERVISOR_FACTS_ENABLED","1")
                            authorized=await android(1,{"date":day.isoformat()},200,path="/team-schedule-v7")
                            assert [p["key"] for p in authorized["restaurants"]]==["alpha"]
                            assert authorized["restaurants"][0]["confirmed_count"]==1
                            await android(1,{"date":day.isoformat(),"restaurant":"beta"},403,path="/team-schedule-v7")
                            hr=await android(3,{"date":day.isoformat()},200,path="/team-schedule-v7")
                            assert [p["key"] for p in hr["restaurants"]]==["alpha","beta"]
                            assert hr["restaurants"][0]["confirmed_count"]==1
                            assert hr["restaurants"][1]["confirmed_count"] is None
                            # The project-manager fixture was separately promoted to superadmin
                            # for the legacy pilot. Remove elevation temporarily to verify the
                            # ordinary project-manager grant, then restore for legacy assertions.
                            with conn,conn.cursor() as cur:
                                cur.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=4")
                            try:
                                project=await android(4,{"date":day.isoformat()},200,path="/team-schedule-v7")
                                assert [p["key"] for p in project["restaurants"]]==["alpha","beta"]
                                assert project["restaurants"][0]["confirmed_count"]==1
                                assert project["restaurants"][1]["confirmed_count"] is None
                            finally:
                                with conn,conn.cursor() as cur:
                                    cur.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=4")

                        assert "synthetic-worker" not in repr(scoped)
                        # Test stale cached evidence and an explicit Moscow date
                        # rollover at any real runner time. Crossing Sunday into
                        # Monday changes the selected week, NOT the selected day.
                        midnight = datetime.combine(clock.date() + timedelta(days=1),
                                                    wall_time.min, tzinfo=clock.tzinfo)
                        for stale_clock in (clock + timedelta(minutes=6), midnight):
                            with pilot.context() as stale:
                                stale.setattr(schedule_iiko_network, "_now", lambda: stale_clock)
                                stale.setattr(schedule_roster, "_today", lambda: stale_clock.date())
                                assert (await android(4, selected_for(stale_clock), 200,
                                                      path=fact_path))["attendance"] == {"state": "unavailable"}
                        with conn, conn.cursor() as cur:
                            cur.execute("INSERT INTO positions (id,name) VALUES (43,'Прежняя должность')")
                            cur.execute("""INSERT INTO schedule_day_publications VALUES
                                ('alpha',%s,4,'[{"employee_id":5,"role_id":43,"start":600,"end":660}]')""", (day,))
                        detached = await android(4, selected, 200, path=fact_path)
                        assert detached["shifts"] == []
                        assert detached["attendance"]["events"] == [
                            {"kind": "actual_only", "name": "Сотрудник", "position": "Сотрудник",
                             "arrived_minute": 610, "closed_minute": 1090},
                        ]
                        with conn, conn.cursor() as cur:
                            cur.execute("DELETE FROM schedule_day_publications WHERE restaurant_key='alpha' AND work_date=%s", (day,))
                        actual = await android(4, selected, 200, path=fact_path)
                        assert actual["shifts"] is None
                        assert actual["attendance"]["events"] == [
                            {"kind": "actual_only", "name": "Сотрудник", "position": "Сотрудник",
                             "arrived_minute": 610, "closed_minute": 1090},
                        ]
                        # V7 independently exposes the known positive actual
                        # count when the publication is absent; still no plan
                        # denominator, no asserted zero or complete coverage.
                        with pilot.context() as no_plan_v7:
                            no_plan_v7.setenv("WOKKER_SCHEDULE_ROSTER_V7_ENABLED","1")
                            path_v7="/team-schedule-v7"
                            query_v7={"date":day.isoformat()}
                            listing=await android(4,query_v7,200,path=path_v7)
                            alpha=next(p for p in listing["restaurants"] if p["key"]=="alpha")
                            assert alpha["planned_count"] is None and alpha["confirmed_count"] is None
                            assert alpha["attendance_state"]=="partial" and alpha["confirmed_actual_count"]==1
                            detail=await android(4,{**query_v7,"restaurant":"alpha"},200,path=path_v7)
                            assert detail["summary"]==alpha and detail["shifts"] is None
                            assert detail["attendance"]["events"]==actual["attendance"]["events"]
                            denied_facts=await android(1,query_v7,200,path=path_v7)
                            assert "confirmed_actual_count" not in denied_facts["restaurants"][0]
                            no_plan_v7.setenv("WOKKER_SCHEDULE_ROSTER_V7_SUPERVISOR_FACTS_ENABLED","1")
                            territory=await android(1,query_v7,200,path=path_v7)
                            assert [p["key"] for p in territory["restaurants"]]==["alpha"]
                            assert territory["restaurants"][0]["confirmed_actual_count"]==1
                            await android(1,{**query_v7,"restaurant":"beta"},403,path=path_v7)
                            hr=await android(3,query_v7,200,path=path_v7)
                            assert next(p for p in hr["restaurants"] if p["key"]=="alpha")["confirmed_actual_count"]==1
                            assert "confirmed_actual_count" not in next(p for p in hr["restaurants"] if p["key"]=="beta")
                            # Stale and previous observation date remain
                            # unavailable even when the exact old cache exists.
                            for stale_clock in (clock+timedelta(minutes=6),midnight):
                                with no_plan_v7.context() as stale:
                                    stale.setattr(schedule_iiko_network,"_now",lambda:stale_clock)
                                    stale.setattr(schedule_roster,"_today",lambda:stale_clock.date())
                                    old=await android(4,{**query_v7,"restaurant":"alpha"},200,path=path_v7)
                                    assert "confirmed_actual_count" not in old["summary"]
                                    assert old["attendance"]=={"state":"unavailable"}
                            # Bind a second saved generation to the actual
                            # map parser with legal synthetic UUIDs. Expiring
                            # that map must hide the still-fresh cached fact;
                            # no mocked "point=None" or provider call.
                            import json
                            from utils import iiko_roster_network as map_reader
                            doc={"version":1,"source":"iiko_cloud_attendance",
                                 "valid_from":day.isoformat(),
                                 "restaurants":[{"restaurant_key":"alpha",
                                    "organization_id":"00000000-0000-4000-8000-000000000001",
                                    "attendance_type_ids":["00000000-0000-4000-8000-000000000002"],
                                    "employees":[{"wokker_user_id":5,
                                      "iiko_employee_id":"00000000-0000-4000-8000-000000000003"}]}]}
                            map_env={map_reader._ENABLED:"1",map_reader._PREFIX+"APP_ID":"synthetic-app",
                                     map_reader._PREFIX+"CLIENT_SECRET":"synthetic-secret",
                                     map_reader._PREFIX+"API_KEY":"synthetic-key"}
                            with conn,conn.cursor() as cur:
                                ticket,observed=store.issue_ticket(cur)
                                map_at=observed.astimezone(schedule_iiko_network._MOSCOW)
                                doc["valid_until"]=map_at.date().isoformat()
                                map_env[map_reader._MAP]=json.dumps(doc)
                                verified=map_reader.load_network_point("alpha",map_at,map_env,attendance_date=day)
                                assert verified is not None
                                mapped_scope=store.scope_from_point(verified,(5,))
                                pilot_end=datetime.combine(map_at.date()+timedelta(days=1),wall_time.min,tzinfo=map_at.tzinfo)
                                assert store.publish(cur,mapped_scope,ticket,observed,observed,pilot_end,
                                  (store.Fact(5,arrival,close),),complete=True,source_counts=(1,1))
                            with no_plan_v7.context() as exact_map:
                                exact_map.setattr(schedule_iiko_network,"_now",lambda:map_at)
                                exact_map.setattr(schedule_roster,"_today",lambda:map_at.date())
                                exact_map.setattr(schedule_iiko_network,"load_network_point",
                                    lambda k,when,**kw:map_reader.load_network_point(k,when,map_env,**kw))
                                valid=await android(4,{**query_v7,"restaurant":"alpha"},200,path=path_v7)
                                assert valid["summary"]["confirmed_actual_count"]==1
                                doc["valid_until"]=(map_at.date()-timedelta(days=1)).isoformat()
                                map_env[map_reader._MAP]=json.dumps(doc)
                                assert map_reader.map_window_metadata(map_at,map_env)["state"]=="expired"
                                old=await android(4,{**query_v7,"restaurant":"alpha"},200,path=path_v7)
                                assert "confirmed_actual_count" not in old["summary"]
                                assert old["attendance"]=={"state":"unavailable"}
                            plan_only=await android(4,{**query_v7,"restaurant":"alpha","plan_only":True},200,path=path_v7)
                            assert "confirmed_actual_count" not in plan_only["summary"]
                            assert plan_only["attendance"]=={"state":"unavailable"}
                        publish(())
                        assert (await android(4, selected, 200, path=fact_path))["attendance"] == {
                            "state": "empty", "mapped_only": True,
                        }
                        with pilot.context() as no_plan_empty:
                            no_plan_empty.setenv("WOKKER_SCHEDULE_ROSTER_V7_ENABLED","1")
                            empty_v7=await android(4,{"date":day.isoformat(),"restaurant":"alpha"},200,path="/team-schedule-v7")
                            assert empty_v7["summary"]["confirmed_count"] is None
                            assert "confirmed_actual_count" not in empty_v7["summary"]
                            assert empty_v7["attendance"]=={"state":"unavailable"}
                        from dataclasses import replace
                        pilot.setattr(schedule_iiko_network, "load_network_point",
                                      lambda *a, **kw: replace(point, employees=((5, "changed-worker"),)))
                        assert (await android(4, selected, 200, path=fact_path))["attendance"] == {"state": "unavailable"}
                        with conn, conn.cursor() as cur:
                            cur.execute("SELECT COUNT(*) FROM wokker_iiko_budget")
                            assert cur.fetchone() == (0,)
                            cur.execute("SELECT last_value FROM wokker_sync_ticket")
                            assert cur.fetchone() == (3,)
                    finally:
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=4")
                    await android(4,query,403,path=fact_path)
                v7path="/team-schedule-v7"
                day="2026-12-21"
                await android(1,{"date":day},404,path=v7path)
                monkeypatch.setenv("WOKKER_SCHEDULE_ROSTER_V7_ENABLED","1")
                for uid, keys in ((1,["alpha"]),(2,["beta"]),(3,["alpha","beta"]),(4,["alpha","beta"])):
                    summary=await android(uid,{"date":day,"plan_only":True},200,path=v7path)
                    assert [p["key"] for p in summary["restaurants"]]==keys
                    assert all(p["planned_count"]==1 and p["confirmed_count"] is None
                               and p["attendance_state"]=="plan_only" for p in summary["restaurants"])
                v7web=schedule_roster.API_PATH+"-v7"
                web_scope=await api(1,{"date":day},200,path=v7web)
                assert [p["key"] for p in web_scope["restaurants"]]==["alpha"]
                coverage_key="attendance_cache_coverage_allowed"
                assert coverage_key not in web_scope
                assert coverage_key not in await api(3,{"date":day},200,path=v7web)
                assert coverage_key not in await api(4,{"date":day,"restaurant":"alpha"},200,path=v7web)
                with conn,conn.cursor() as cur:
                    cur.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=4")
                try:
                    assert (await api(4,{"date":day},200,path=v7web))[coverage_key] is True
                    assert (await api(4,{"date":day,"restaurant":"alpha","plan_only":True},200,path=v7web))[coverage_key] is True
                    assert coverage_key not in await android(4,{"date":day},200,path=v7path)
                finally:
                    with conn,conn.cursor() as cur:
                        cur.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=4")
                assert coverage_key not in await api(4,{"date":day},200,path=v7web)
                await api(1,{"date":day},403,path=v7web,origin="https://elsewhere.invalid")
                for key in ("beta","closed","office"):
                    await android(1,{"date":day,"restaurant":key},403,path=v7path)
                    await api(1,{"date":day,"restaurant":key},403,path=v7web)
                await android(5,{"date":day},403,path=v7path)
                await android(6,{"date":day},403,path=v7path)
                await android(7,{"date":day},401,path=v7path)
                await android(1,{"date":"2026-11-01"},400,path=v7path)
                assert (await android(1,{"date":"2026-12-22","restaurant":"alpha"},200,path=v7path))["shifts"]==[]
                assert (await android(1,{"date":"2026-12-23","restaurant":"alpha"},200,path=v7path))["shifts"] is None
                with conn,conn.cursor() as cur:
                    cur.execute("UPDATE users SET restaurant_key='alpha',position='Управляющий сменой' WHERE user_id=1")
                await android(1,{"date":day},403,path=v7path)
                monkeypatch.setenv("WOKKER_SCHEDULE_ROSTER_V7_MANAGER_PLAN_ENABLED","1")
                own=await android(1,{"date":day},200,path=v7path)
                assert own["scope"]=="own" and own["restaurant_key"]=="alpha"
                assert (await api(1,{"date":day},200,path=v7web))["scope"]=="own"
                await api(1,{"date":day,"restaurant":"beta"},403,path=v7web)
                assert own["summary"]["planned_count"]==1 and own["attendance"]=={"state":"unavailable"}
                await android(1,{"date":day,"restaurant":"beta"},403,path=v7path)
                await android(1,{},403) # no expansion of legacy endpoint
                with conn,conn.cursor() as cur:
                    cur.execute("UPDATE users SET restaurant_key=NULL,position='Территориальный управляющий' WHERE user_id=1")
                # Read-only synthetic network benchmark. Legacy has no territory summary:
                # compare directory + per-point published plan reads to one V7 summary.
                # This is localhost API latency, not physical-device render time.
                with conn,conn.cursor() as cur:
                    cur.execute("""INSERT INTO restaurants(key,name,sort,force_status,territory_manager_id)
                        SELECT 'bench-'||g,'Benchmark '||g,g+100,'open',1 FROM generate_series(1,13) g;
                        INSERT INTO users(user_id,full_name,position,restaurant_key)
                        SELECT 10000+g*20+u,'Worker '||g||'-'||u,'Сотрудник','bench-'||g
                        FROM generate_series(1,13) g CROSS JOIN generate_series(1,10) u;
                        INSERT INTO schedule_day_publications
                        SELECT 'bench-'||g,'2026-12-21'::date,1,
                        jsonb_agg(jsonb_build_object('employee_id',10000+g*20+u,'role_id',42,'start',540,'end',1260))
                        FROM generate_series(1,13) g CROSS JOIN generate_series(1,10) u GROUP BY g;""")
                baseline,candidate=[],[]
                for _ in range(12):
                    start_time=time.perf_counter()
                    points=(await android(3,{},200))["restaurants"]
                    for p in points:
                        await android(3,{"restaurant":p["key"],"week":"current"},200)
                    baseline.append((time.perf_counter()-start_time)*1000)
                    start_time=time.perf_counter()
                    summary=(await android(3,{"date":"2026-12-21","plan_only":True},200,path=v7path))["restaurants"]
                    candidate.append((time.perf_counter()-start_time)*1000)
                    assert len(summary)==15 and sum(p["planned_count"] for p in summary)==132
                # With 12 samples, nearest-rank p95 is the slowest sample.
                print(f"V7 plan-only localhost PG 15-point p95 baseline={max(baseline):.1f}ms candidate={max(candidate):.1f}ms")
                with conn,conn.cursor() as cur:
                    cur.execute("DELETE FROM schedule_day_publications WHERE restaurant_key LIKE 'bench-%'")
                    cur.execute("DELETE FROM users WHERE restaurant_key LIKE 'bench-%'")
                    cur.execute("DELETE FROM restaurants WHERE key LIKE 'bench-%'")
                monkeypatch.delenv("WOKKER_SCHEDULE_ROSTER_V7_ENABLED")
                monkeypatch.delenv("WOKKER_SCHEDULE_ROSTER_V7_MANAGER_PLAN_ENABLED")
                # A retired attendance source must never break the compact
                # authenticated legacy web schedule advertised by the portal.
                with monkeypatch.context() as retired:
                    for flag in ("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED",
                                 "WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED",
                                 "WOKKER_IIKO_ROSTER_WARMUP_ENABLED",
                                 "WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED"):
                        retired.setenv(flag,"0")
                    # Shared settings remain ON: stop only attendance, not Sales/stoplists.
                    for flag in ("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED",
                                 "WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED",
                                 "WOKKER_IIKO_ACCOUNT_HOLD_ENABLED"):
                        retired.setenv(flag,"1")
                    from routes import schedule_iiko_network as net
                    from utils import iiko_roster_network as source, iiko_roster_sync_store as cache
                    retired.setattr(net,"_now",lambda:datetime(2026,12,21,12,tzinfo=net._MOSCOW))
                    def forbidden(*args,**kwargs):
                        pytest.fail("plan-only compact entry touched iiko source/map/cache")
                    for module,name in ((net,"load_network_point"),(source,"load_network_point"),
                                        (net,"read_network_attendance"),(net,"_snapshot"),(cache,"read")):
                        retired.setattr(module,name,forbidden)
                    base=await api(1,{"open_today":True},200)
                    assert base=={"restaurants":[{"key":"alpha","name":"Альфа"}],
                                  "restaurant":"Альфа","restaurant_key":"alpha","today":"2026-12-21",
                                  "day":{"date":"2026-12-21","shifts":[{"employee":"Сотрудник",
                                      "position":"Сотрудник","start":600,"end":660}]}}
                    assert await api(1,{"open_today":True,"restaurant":"beta"},200)==base
                    assert await api(1,{"open_today":True,"restaurant":"closed"},200)==base
                    assert await api(1,{"restaurant":"alpha","week":"current","snapshot_day_only":True},200)=={
                        k:v for k,v in base.items() if k!="restaurants"}
                    await api(1,{"restaurant":"beta","week":"current","snapshot_day_only":True},403)
                    assert [x["key"] for x in (await api(3,{"open_today":True,"restaurant":"beta"},200))["restaurants"]]==["alpha","beta"]
                    with conn,conn.cursor() as cur:
                        cur.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=4")
                    try:
                        owner=await api(4,{"open_today":True,"restaurant":"beta"},200)
                        assert owner=={"restaurants":[{"key":"alpha","name":"Альфа"},{"key":"beta","name":"Бета"}],
                                       "restaurant":"Бета","restaurant_key":"beta","today":"2026-12-21",
                                       "day":{"date":"2026-12-21","shifts":[{"employee":"Посетитель",
                                           "position":"Сотрудник","start":700,"end":800}]}}
                    finally:
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=4")
                    await api(5,{"open_today":True},403)
                    await api(7,{"open_today":True},401)
                    await api(None,{"open_today":True},401)
                    await api(1,{"open_today":True},403,origin="https://elsewhere.invalid")
                assert (await api(1, {}, 200))["restaurants"] == [{"key": "alpha", "name": "Альфа"}]
                assert (await api(2, {}, 200))["restaurants"] == [{"key": "beta", "name": "Бета"}]
                for uid in (3, 4):
                    assert [row["key"] for row in (await api(uid, {}, 200))["restaurants"]] == ["alpha", "beta"]
                    assert (await api(uid, {"restaurant": "beta", "week": "current"}, 200))["days"][0]["shifts"]
                week = await api(1, {"restaurant": "alpha", "week": "current"}, 200)
                assert [day["shifts"] for day in week["days"]] == [[{
                    "employee": "Сотрудник", "position": "Сотрудник", "start": 600, "end": 660,
                }], [], None, None, None, None, None]
                assert (await api(1, {"restaurant": "alpha", "week": "next"}, 200))["days"][0]["shifts"][0]["start"] == 900
                for foreign in ("beta", "closed", "office"):
                    await api(1, {"restaurant": foreign, "week": "current"}, 403)
                await api(5, {}, 403)
                await api(6, {}, 403)
                await api(7, {}, 401)
                await api(None, {}, 401)
                await api(1, {}, 401, raw_cookie=cookies[1][2:])
                await api(1, {}, 403, origin="https://elsewhere.invalid")
                await api(1, {"restaurant": "alpha", "week": "current", "user_id": 3}, 400)
                with conn, conn.cursor() as cur:
                    cur.execute("UPDATE restaurants SET territory_manager_id=2 WHERE key='alpha'")
                await api(1, {"restaurant": "alpha", "week": "current"}, 403)
                await api(2, {"restaurant": "alpha", "week": "current"}, 200)
                with conn, conn.cursor() as cur:
                    cur.execute("UPDATE users SET restaurant_key='beta' WHERE user_id=5")
                assert not (await api(2, {"restaurant": "alpha", "week": "current"}, 200))["days"][0]["shifts"]
                monkeypatch.setenv("WOKKER_SCHEDULE_SUPERVISOR_ROSTER", "0")
                await api(1, {}, 404)
                await android(2, {"restaurant": "alpha", "week": "current"}, 200)
                await android(1, {"restaurant": "alpha", "week": "current"}, 403)
                with conn, conn.cursor() as cur:
                    cur.execute("DELETE FROM web_sessions WHERE token=%s", (native_keys[2],))
                await android(2, {}, 401)

        asyncio.run(run())
    finally:
        db.close_pool()
        conn.close()
