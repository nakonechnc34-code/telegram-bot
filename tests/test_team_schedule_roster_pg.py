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
            # Existing historical iiko facts survive retirement, without reads
            # or writes through the newly plan-only API.
            cur.execute(Path("database/iiko_sync_core.sql").read_text())
            cur.execute("""INSERT INTO wokker_schedule_snapshot(point_key,work_date,scope_rev,ticket,
                    observed_at,expires_at,verified_empty,covered_count,source_counts)
                VALUES ('beta','2026-12-20',%s,1,'2026-12-20 12:00+03','2026-12-20 12:10+03',false,1,ARRAY[1,1,1]);
                INSERT INTO wokker_schedule_fact VALUES ('beta','2026-12-20',%s,8,
                    '2026-12-20 10:00+03','2026-12-20 12:00+03');""",("a"*64,"a"*64))
            def historical():
                cur.execute("SELECT row_to_json(t)::text FROM wokker_schedule_snapshot t ORDER BY 1")
                snapshots=cur.fetchall()
                cur.execute("SELECT row_to_json(t)::text FROM wokker_schedule_fact t ORDER BY 1")
                return snapshots,cur.fetchall()
            # Capture explicit tuple values via a fresh cursor later.
            historical_before=historical()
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
                # Even stale feature flags cannot revive the retired native
                # attendance-only endpoint or advertise its old capability.
                with monkeypatch.context() as retired:
                    for flag in ("WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED",
                                 "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED",
                                 "WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED",
                                 "WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED",
                                 "WOKKER_IIKO_ROSTER_WARMUP_ENABLED",
                                 "WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED"):
                        retired.setenv(flag,"1")
                    from routes import native_roster_day_adapter, schedule_iiko_network
                    def forbidden(*args,**kwargs):
                        pytest.fail("retired native attendance path invoked")
                    retired.setattr(native_roster_day_adapter,"read_native_selected_day",forbidden)
                    retired.setattr(native_roster_day_adapter,"enabled",forbidden)
                    retired.setattr(schedule_iiko_network,"load_network_point",forbidden)
                    for uid in (1,3,4,5,6,7):
                        await android(uid,query,404,path=fact_path)
                    assert "explicit_iiko_day" not in await android(4,{},200)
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
                    assert coverage_key not in await api(4,{"date":day},200,path=v7web)
                    assert coverage_key not in await api(4,{"date":day,"restaurant":"alpha","plan_only":True},200,path=v7web)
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
                for flag_value in ("0","1"):
                    with monkeypatch.context() as retired:
                        for flag in ("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED",
                                     "WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED",
                                     "WOKKER_IIKO_ROSTER_WARMUP_ENABLED",
                                     "WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED"):
                            retired.setenv(flag,flag_value)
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
                        for retired_action in ({"check_shift_mapping":True},{"cache_coverage":True},
                                {"refresh_today_only":True},{"restaurant":"alpha","week":"current","attendance_date":"2026-12-21"}):
                            await api(4,retired_action,404)
                        retired.setenv("WOKKER_SCHEDULE_ROSTER_V7_ENABLED","1")
                        planned=await api(4,{"date":"2026-12-21","restaurant":"beta"},200,path=v7web)
                        assert planned["summary"]["confirmed_count"] is None
                        assert planned["summary"]["attendance_state"]=="plan_only"
                        assert planned["attendance"]=={"state":"unavailable"}
                        assert "confirmed_actual_count" not in planned["summary"]
                        assert coverage_key not in planned
                        await api(1,{"date":"2026-12-21","restaurant":"beta"},403,path=v7web)
                        native_planned=await android(4,{"date":"2026-12-21","restaurant":"beta"},200,path=v7path)
                        assert native_planned["summary"]==planned["summary"]
                with conn,conn.cursor() as historical_cur:
                    historical_cur.execute("SELECT row_to_json(t)::text FROM wokker_schedule_snapshot t ORDER BY 1")
                    snapshots=historical_cur.fetchall()
                    historical_cur.execute("SELECT row_to_json(t)::text FROM wokker_schedule_fact t ORDER BY 1")
                    assert (snapshots,historical_cur.fetchall())==historical_before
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
