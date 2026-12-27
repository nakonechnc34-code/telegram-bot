"""Optional CI-only PostgreSQL check of the actual protected PWA roster route."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from zoneinfo import ZoneInfo
from psycopg2 import sql
from utils import iiko_roster_sync_budget as budget
from utils import iiko_roster_sync_store as store
import base64
import gzip
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg2
import pytest


@pytest.mark.skipif(not os.getenv("WOKKER_IIKO_BRIDGE_TEST_DSN"), reason="requires disposable PostgreSQL")
def test_iiko_pwa_overlay_uses_only_the_approved_person(monkeypatch, caplog):
    caplog.set_level("INFO", "routes.schedule_iiko_network")
    dsn = os.environ["WOKKER_IIKO_BRIDGE_TEST_DSN"]
    url = urlsplit(dsn)
    assert url.scheme == "postgresql" and url.hostname == "127.0.0.1" and url.path == "/wokker_iiko_bridge_test"
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("ADMIN_PASSWORD", "test-only-for-roster")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY_ENABLED", "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_SUPERVISOR_ROSTER", "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-12-20")
    monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NAK85_USER_ID", "1")
    secret = bytes.fromhex("ab" * 32)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", secret.hex())
    from routes import portal_pilot, portal_session, schedule_iiko_network, schedule_iiko_pilot, schedule_roster
    from routes.portal_staff_mobile import register_mobile_content
    from utils.iiko_roster_pilot import PilotSnapshot
    from utils.portal_staff_orders_policy import staff_module_allowed
    import db

    def uid(n):
        return f"00000000-0000-4000-8000-{n:012x}"

    day = date(2026, 12, 21)
    now = datetime(2026, 12, 21, 8, 30, tzinfo=timezone.utc)
    scope = {"source":"iiko_cloud_attendance","restaurant_key":"alpha","organization_id":uid(1),
             "employee_id":uid(2),"attendance_type_id":uid(3),"wokker_user_id":5,"date":day.isoformat()}
    monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_PILOT", json.dumps(scope))
    monkeypatch.delenv("WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED", raising=False)
    for key in ("APP_ID", "CLIENT_SECRET", "API_KEY"):
        monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_" + key, "synthetic-value")
    monkeypatch.setattr(db, "DB_URL", dsn)
    monkeypatch.setattr(db, "_pool", None)
    monkeypatch.setattr(schedule_roster, "_today", lambda: day)
    monkeypatch.setattr(schedule_iiko_pilot, "_now", lambda: now)
    monkeypatch.setattr(schedule_iiko_pilot, "_snapshot", None)
    monkeypatch.setattr(schedule_iiko_pilot, "_snapshot_key", None)
    monkeypatch.setattr(schedule_iiko_pilot, "_next_poll", 0)
    monkeypatch.setattr(portal_pilot, "primary_enabled", portal_session.is_portal_host)
    monkeypatch.setattr(schedule_iiko_network, "_now", lambda: now)
    monkeypatch.setattr(schedule_iiko_network, "_cache", {})
    monkeypatch.setattr(schedule_iiko_network, "_point_attempts", {})
    monkeypatch.setattr(schedule_iiko_network, "_last_app_attempt", None)
    monkeypatch.setattr(schedule_iiko_network, "_last_diagnostic", {})
    monkeypatch.setattr(schedule_iiko_network, "_last_coverage", {})
    cookies = {i: "m." + chr(96 + i) * 43 for i in range(1, 10)}
    conn = psycopg2.connect(dsn)
    state, calls = {"mode":"positive"}, []

    async def transport(*, restaurant_key, employee_user_id, clock):
        calls.append((restaurant_key, employee_user_id))
        assert restaurant_key == "alpha" and employee_user_id == 5 and clock() == now
        if state["mode"] == "error":
            return None
        rows = ({"id":uid(4),"employeeId":uid(2),"organizationId":uid(1),"attendanceTypeId":uid(3),
                 "startAt":(now-timedelta(minutes=2)).isoformat(),"endAt":(now-timedelta(minutes=1)).isoformat(),"isClosed":True},)
        return PilotSnapshot(day, "alpha", now, rows if state["mode"] == "positive" else ())

    monkeypatch.setattr(schedule_iiko_pilot, "read_pilot_attendance", transport)
    try:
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
                  (3,'HR','HR-специалист',NULL),(4,'Проект','Руководитель проекта',NULL),
                  (5,'Свой человек','Сотрудник','alpha'),(6,'Другой человек','Сотрудник','alpha'),
                  (7,'Гость','Тайный гость','alpha'),(8,'Сотрудник Б','Сотрудник','beta'),
                  (9,'Суперадмин','Сотрудник','beta');
                UPDATE users SET is_super_admin=TRUE, login='synthetic_native_admin' WHERE user_id=9;
                UPDATE users SET login='NAK85' WHERE user_id=1;
                INSERT INTO restaurants VALUES ('alpha','Альфа',1,'open',1),('beta','Бета',2,'open',2);
                INSERT INTO positions (id,name) VALUES (42,'Сотрудник');
                INSERT INTO schedule_day_publications VALUES
                  ('alpha','2026-12-21',1,'[{"employee_id":5,"role_id":42,"start":500,"end":600},
                    {"employee_id":6,"role_id":42,"start":510,"end":620}]'),
                  ('beta','2026-12-21',1,'[]');
                """)
            for uid_, cookie in cookies.items():
                cur.execute("INSERT INTO web_sessions VALUES (%s,%s,NOW())",
                            (portal_session._session_db_key(cookie, secret), uid_))

        async def run():
            app = web.Application()
            register_mobile_content(app, Path("frontend"), lambda user, module: staff_module_allowed(user))
            async with TestClient(TestServer(app)) as client:
                async def api(uid_, expected=200, *, restaurant="alpha", week="current", date_field=None, full=False, plan_only=None, snapshot_only=None, refresh_snapshot=None, snapshot_day_only=None, raw=None):
                    headers = {"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN}
                    if uid_:
                        headers["Cookie"] = f"{portal_session.PORTAL_COOKIE_NAME}={cookies[uid_]}"
                    payload = {"restaurant":restaurant,"week":week}
                    if plan_only is not None:
                        payload["plan_only"] = plan_only
                    if snapshot_only is not None:
                        payload["snapshot_only"] = snapshot_only
                    if refresh_snapshot is not None:
                        payload["refresh_snapshot"] = refresh_snapshot
                    if snapshot_day_only is not None:
                        payload["snapshot_day_only"] = snapshot_day_only
                    if date_field is not None:
                        payload["attendance_date"] = date_field
                    async with client.post(schedule_roster.API_PATH, json=(raw if raw is not None else payload),
                                           headers=headers) as res:
                        assert res.status == expected, await res.text()
                        assert res.headers["Cache-Control"] == "no-store"
                        data = await res.json()
                        return (data if full else data["days"][0]) if expected == 200 else None

                assert "attendance" not in await api(1)
                assert not any(r.name == "routes.schedule_iiko_network" for r in caplog.records)
                encoded_key = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP_GZIP_B64"
                monkeypatch.setenv(encoded_key, "synthetic-only")
                assert "attendance" not in await api(1)
                assert "attendance" not in await api(1)
                assert not calls
                assert [r.getMessage() for r in caplog.records
                        if r.name == "routes.schedule_iiko_network"
                           and r.getMessage().startswith("iiko_roster_diagnostic ")] == [
                    "iiko_roster_diagnostic reason=network_disabled"]
                monkeypatch.delenv(encoded_key)
                monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED", "1")
                await api(None, 401)
                await api(2, 403)
                await api(5, 403)
                assert "attendance" not in await api(2, restaurant="beta")
                assert "attendance" not in await api(1, week="next")
                assert not calls
                fact = (await api(1))["attendance"]
                assert fact["state"] == "ready" and fact["planned"] == [{"shift_index":0,"arrived_minute":688,"closed_minute":689}]
                assert fact["outside"] == []
                assert calls == [("alpha", 5)]
                with conn, conn.cursor() as cur:
                    cur.execute("""INSERT INTO schedule_day_publications VALUES
                    ('alpha','2026-12-21',2,'[{"employee_id":6,"role_id":42,"start":510,"end":620}]')""")
                fact = (await api(1))["attendance"]
                assert fact["planned"] == []
                assert fact["outside"] == [{"name":"Свой человек","position":"Сотрудник","arrived_minute":688,"closed_minute":689}]
                assert calls == [("alpha", 5)]
                for mode in ("empty", "error"):
                    state["mode"] = mode
                    monkeypatch.setattr(schedule_iiko_pilot, "_snapshot", None)
                    monkeypatch.setattr(schedule_iiko_pilot, "_next_poll", 0)
                    fact = (await api(1))["attendance"]
                    assert fact["state"] == ("empty" if mode == "empty" else "unavailable")
                    assert "planned" not in fact and "outside" not in fact
                    assert ("pilot_only" in fact) is (mode == "empty")
                with conn, conn.cursor() as cur:
                    cur.execute("UPDATE users SET restaurant_key='beta' WHERE user_id=5")
                assert "attendance" not in await api(1)
                assert calls == [("alpha", 5)] * 3

                # Independent network mode: all mapped venues, one lazily selected
                # authorized restaurant per request; the superadmin's assigned
                # restaurant and ordinary job title never narrow owner scope.
                with conn, conn.cursor() as cur:
                    cur.execute("UPDATE users SET restaurant_key='alpha' WHERE user_id=5")
                monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED", "0")
                monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED", "1")
                mapping = {"version":1,"source":"iiko_cloud_attendance","valid_from":"2026-12-20",
                           "valid_until":"2026-12-31","restaurants":[
                    {"restaurant_key":"alpha","organization_id":uid(1),"attendance_type_ids":[uid(3)],
                     "employees":[{"wokker_user_id":5,"iiko_employee_id":uid(2)},
                                  {"wokker_user_id":6,"iiko_employee_id":uid(12)},
                                  {"wokker_user_id":7,"iiko_employee_id":uid(14)}]},
                    {"restaurant_key":"beta","organization_id":uid(15),"attendance_type_ids":[uid(16)],
                     "employees":[{"wokker_user_id":8,"iiko_employee_id":uid(17)}]},
                ]}
                monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP", "")
                raw = json.dumps(mapping).encode()
                monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP_B64", base64.b64encode(raw).decode())
                encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode()
                monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP_GZIP_B64", encoded)
                net_calls = []
                # Internal service admission is disabled by default, exact map only.
                monkeypatch.setattr(schedule_roster, "_service_now", lambda: now)
                alpha_point = schedule_iiko_network.load_network_point("alpha", now)
                beta_point = schedule_iiko_network.load_network_point("beta", now)
                assert schedule_roster.service_eligible_ids(alpha_point) == ()
                monkeypatch.setenv("WOKKER_IIKO_ROSTER_WARMUP_ENABLED", "1")
                assert schedule_roster.service_eligible_ids(alpha_point) == (5, 6)
                # Diagnostics are compared with the authoritative service admission,
                # not just with a count from the configured mapping.
                from psycopg2.extras import RealDictCursor
                from routes.roster_coverage_eligibility import eligible_points
                from routes import roster_cache_coverage as coverage
                def compare_batch():
                    points={"alpha":alpha_point,"beta":beta_point}
                    expected={k:schedule_roster.service_eligible_ids(pt) for k,pt in points.items()}
                    with conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
                        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                        actual=eligible_points(cur,points,day,schedule_roster.publication_start(),
                                               schedule_roster.cross_assignments_enabled())
                    assert actual==expected
                compare_batch()
                with monkeypatch.context() as m:
                    m.setenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED","0")
                    compare_batch()
                async def check_button(who,status):
                    headers={"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,
                             "Cookie":f"{portal_session.PORTAL_COOKIE_NAME}={cookies[who]}"}
                    async with client.post(schedule_roster.API_PATH,json={"cache_coverage":True},headers=headers) as res:
                        assert res.status==status and res.headers["Cache-Control"]=="no-store"
                        return await res.json()
                with monkeypatch.context() as m:
                    measured=[]
                    def measure(settings):
                        measured.append(1)
                        return {"state":"unavailable"}
                    m.setattr(coverage,"_measure",measure)
                    before_button=len(net_calls)
                    for who in (1,3):await check_button(who,403)
                    assert not measured
                    assert await check_button(9,200)=={"state":"unavailable"}
                    assert measured==[1] and len(net_calls)==before_button
                assert schedule_roster.service_eligible_ids(beta_point) == (8,)

                # A private per-shift lookup returns ONLY statuses for the exact
                # already-visible plan. No live transport, including stale/map-miss cases.
                with monkeypatch.context() as m:
                    async def no_transport(**kw):
                        raise AssertionError("diagnostic must not call iiko")
                    m.setattr(schedule_iiko_network,"read_network_attendance",no_transport)
                    shifts=[
                        {"employee_id":5,"role_id":42,"start":500,"end":600},
                        {"employee_id":5,"role_id":42,"start":510,"end":620},  # overlapping -> ineligible
                        {"employee_id":6,"role_id":42,"start":520,"end":620},
                        {"employee_id":10,"role_id":42,"start":530,"end":630},
                    ]
                    with conn,conn.cursor() as c:
                        c.execute("INSERT INTO users(user_id,full_name,position,restaurant_key) VALUES (10,'Тест без карты','Сотрудник','alpha')")
                        c.execute("INSERT INTO schedule_day_publications VALUES ('alpha',%s,99,%s::jsonb)", (day,json.dumps(shifts)))
                    try:
                        owner_plan=await api(9,plan_only=True)
                        token=owner_plan["mapping_plan"]
                        assert len(token)==64 and len(owner_plan["shifts"])==4
                        assert "mapping_plan" not in await api(1,plan_only=True)
                        assert "mapping_plan" not in await api(3,plan_only=True)
                        q={"check_shift_mapping":True,"restaurant":"alpha","work_date":day.isoformat(),"mapping_plan":token}
                        answer=await api(9,raw=q,full=True)
                        assert answer=={"mapping_plan":token,"statuses":["ineligible","ineligible","mapped","unmapped"]}

                        # Approved same-home overlay must drive diagnostic labels too.
                        # Resolver itself has independent storage/authorization tests.
                        from dataclasses import replace
                        from types import SimpleNamespace
                        from utils import iiko_roster_link_read as link_read
                        with monkeypatch.context() as nested:
                            probe_calls=[]
                            outcomes=["extended","extended"]
                            revisions=["one","one"]
                            def resolved(cur,*,account,actor,session_key,point,now):
                                assert account["is_super_admin"] is True and actor["is_super_admin"] is True
                                assert point.restaurant_key=="alpha" and point.date==day
                                probe_calls.append(1)
                                status=outcomes.pop(0)
                                revision=revisions.pop(0)
                                return SimpleNamespace(
                                    point=replace(point,employees=(*point.employees,(10,uid(40)))),
                                    status=status,revision=revision)
                            nested.setattr(link_read,"resolve_selected",resolved)
                            assert (await api(9,raw=q,full=True))["statuses"]==["ineligible","ineligible","mapped","mapped"]
                            assert len(probe_calls)==2
                            outcomes[:]=["unavailable","unavailable"]
                            revisions[:]=[None,None]
                            assert (await api(9,raw=q,full=True))["statuses"]==["unchecked"]*4
                            outcomes[:]=["extended","extended"]
                            revisions[:]=["one","two"]
                            await api(9,409,raw=q)  # Authority generation changed.
                            before=len(probe_calls)
                            await api(1,403,raw=q)
                            await api(3,403,raw=q)
                            assert len(probe_calls)==before
                        await api(1,403,raw=q)
                        await api(3,403,raw=q)
                        await api(None,401,raw=q)
                        await api(9,409,raw={**q,"restaurant":"beta"})
                        await api(9,409,raw={**q,"work_date":(day-timedelta(days=1)).isoformat()})
                        await api(9,400,raw={**q,"mapping_plan":"X"*64})
                        await api(9,400,raw={**q,"employee_id":6})
                        with monkeypatch.context() as nested:
                            nested.setattr(schedule_roster,"_today",lambda:day+timedelta(days=1))
                            nested.setattr(schedule_roster,"_service_now",lambda:now+timedelta(days=1))
                            await api(9,409,raw=q)  # Moscow-day seal expired
                        with monkeypatch.context() as nested:
                            nested.delenv("WOKKER_PORTAL_SESSION_SECRET")
                            assert schedule_roster._mapping_context(
                                {"is_super_admin":True,"is_fired":False},"alpha","test-only",day) is None
                        with monkeypatch.context() as nested:
                            nested.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP","invalid-map")
                            assert (await api(9,raw=q,full=True))["statuses"]==["unchecked"]*4
                        # Identical visible names/time can belong to a changed publication.
                        # Reject even if the new revision has exactly the same shifts.
                        with conn,conn.cursor() as c:
                            c.execute("INSERT INTO schedule_day_publications VALUES ('alpha',%s,100,%s::jsonb)",(day,json.dumps(shifts)))
                        await api(9,409,raw=q)
                        fresh=await api(9,plan_only=True)
                        assert fresh["shifts"]==owner_plan["shifts"] and fresh["mapping_plan"]!=token
                        # Same display text, same publication revision: swapping two
                        # underlying employees must invalidate the old identity seal.
                        with conn,conn.cursor() as c:
                            c.execute("UPDATE users SET full_name='Одинаковая запись' WHERE user_id IN (6,10)")
                        same_display=await api(9,plan_only=True)
                        swapped=[dict(item) for item in shifts]
                        swapped[2]["employee_id"],swapped[3]["employee_id"]=10,6
                        with conn,conn.cursor() as c:
                            c.execute("UPDATE schedule_day_publications SET shifts=%s::jsonb WHERE restaurant_key='alpha' AND work_date=%s AND revision=100",(json.dumps(swapped),day))
                        changed_ids=await api(9,plan_only=True)
                        assert changed_ids["shifts"]==same_display["shifts"] and changed_ids["mapping_plan"]!=same_display["mapping_plan"]
                        await api(9,409,raw={**q,"mapping_plan":same_display["mapping_plan"]})
                        # A stale account object is not proof of the current role.
                        with conn,conn.cursor() as c:
                            c.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=9")
                        try:
                            account={"user_id":9,"position":"Сотрудник","is_super_admin":True}
                            assert schedule_roster.shift_mapping(account,portal_session._session_db_key(cookies[9],secret),
                                "alpha",day,fresh["mapping_plan"])[0]==403
                        finally:
                            with conn,conn.cursor() as c:
                                c.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=9")
                        assert not net_calls
                    finally:
                        with conn,conn.cursor() as c:
                            c.execute("DELETE FROM schedule_day_publications WHERE restaurant_key='alpha' AND work_date=%s AND revision IN (99,100)",(day,))
                            c.execute("UPDATE users SET full_name='Другой человек' WHERE user_id=6")
                            c.execute("DELETE FROM users WHERE user_id=10")
                from dataclasses import replace
                from utils.iiko_roster_sync_store import scope_from_point
                exact_scope = scope_from_point(alpha_point, (5, 6))
                assert exact_scope.revision != scope_from_point(alpha_point, (5,)).revision
                assert exact_scope.revision != scope_from_point(replace(alpha_point,api_key="test-only-rotation"),(5,6)).revision
                with pytest.raises(ValueError):
                    scope_from_point(alpha_point, (5, 8))
                with conn, conn.cursor() as cur:
                    cur.execute("UPDATE restaurants SET force_status='closed' WHERE key='beta'")
                assert schedule_roster.service_eligible_ids(beta_point) == ()
                with conn, conn.cursor() as cur:
                    cur.execute("UPDATE restaurants SET force_status='open' WHERE key='beta'")
                with conn, conn.cursor() as cur:
                    cur.execute("UPDATE users SET office_employee=TRUE WHERE user_id=6")
                assert schedule_roster.service_eligible_ids(alpha_point) == (5,)
                with conn, conn.cursor() as cur:
                    cur.execute("UPDATE users SET office_employee=FALSE WHERE user_id=6")

                async def network(*, restaurant_key, authorized_user_ids, clock):
                    net_calls.append((restaurant_key, authorized_user_ids))
                    assert clock() == now
                    return PilotSnapshot(day, restaurant_key, now, ())

                monkeypatch.setattr(schedule_iiko_network, "read_network_attendance", network)
                await api(None, 401)
                await api(5, 403)
                await api(7, 401)
                await api(1, 403, restaurant="beta")
                assert not net_calls
                for denied in (3, 4):
                    assert "attendance" not in await api(denied)
                for role in (1, 9):
                    selected = await api(role)
                    if role == 1:  # NAK85 is a private pilot, not a superadmin.
                        assert "attendance_coverage" not in selected and "attendance_core" not in selected
                    alpha = selected["attendance"]
                    assert alpha["state"] == "empty" and alpha["mapped_only"] is True
                    assert "pilot_only" not in alpha
                assert net_calls == [("alpha", (5, 6))]
                assert (await api(9, full=True))["history_available"] is True
                monkeypatch.setattr(schedule_iiko_network, "_last_app_attempt", None)
                for denied in (2, 3, 4):
                    assert "attendance" not in await api(denied, restaurant="beta")
                for role in (9,):
                    beta = (await api(role, restaurant="beta"))["attendance"]
                    assert beta["state"] == "empty" and beta["mapped_only"] is True
                assert net_calls == [("alpha", (5, 6)), ("beta", (8,))]
                records = [r.getMessage() for r in caplog.records
                           if r.name == "routes.schedule_iiko_network"
                           and r.getMessage().startswith("iiko_roster_diagnostic ")]
                assert records.count("iiko_roster_diagnostic reason=viewer_denied_before") == 1
                assert records.count("iiko_roster_diagnostic reason=fact_empty") == 1
                assert records.count("iiko_roster_diagnostic reason=map_blank_raw") == 1
                assert records.count("iiko_roster_diagnostic reason=map_duplicate_identical") == 1
                assert all(message in {"iiko_roster_diagnostic reason=" + code
                                       for code in schedule_iiko_network._DIAGNOSTIC_CODES} for message in records)


                # Different role with the same verified home receives its own fact.
                # A cross-home worker remains plan-only. Two separate valid same-home
                # shifts get one daily fact, not a fabricated per-shift attribution.
                monkeypatch.setenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED", "1")
                with conn, conn.cursor() as cur:
                    cur.execute("INSERT INTO positions (id,name) VALUES (43,'Сменная должность')")
                    cur.execute("""INSERT INTO schedule_day_publications VALUES
                        ('alpha','2026-12-21',3,'[
                        {"employee_id":5,"role_id":43,"start":500,"end":600,"assignment_home":"alpha"},
                        {"employee_id":8,"role_id":43,"start":505,"end":600,"assignment_home":"beta"},
                        {"employee_id":6,"role_id":42,"start":510,"end":620},
                        {"employee_id":6,"role_id":42,"start":630,"end":700}]')""")

                assert schedule_roster.service_eligible_ids(alpha_point) == (5, 6)

                async def positive_network(*, restaurant_key, authorized_user_ids, clock):
                    net_calls.append((restaurant_key, authorized_user_ids))
                    assert clock() == now
                    return PilotSnapshot(day, restaurant_key, now, (
                        {"id":uid(4),"employeeId":uid(2),"organizationId":uid(1),"attendanceTypeId":uid(3),
                         "startAt":(now-timedelta(minutes=2)).isoformat(),"endAt":None,"isClosed":False},
                        {"id":uid(24),"employeeId":uid(12),"organizationId":uid(1),"attendanceTypeId":uid(3),
                         "startAt":(now-timedelta(minutes=6)).isoformat(),"endAt":None,"isClosed":False},
                    ))

                monkeypatch.setattr(schedule_iiko_network, "read_network_attendance", positive_network)
                for cache in ("_cache", "_point_attempts", "_last_coverage"):
                    monkeypatch.setattr(schedule_iiko_network, cache, {})
                monkeypatch.setattr(schedule_iiko_network, "_last_app_attempt", None)
                alpha = await api(9)
                assert [row["position"] for row in alpha["shifts"]] == [
                    "Сменная должность","Сменная должность","Сотрудник","Сотрудник"]
                assert alpha["attendance"]["state"] == "ready" and alpha["attendance"]["mapped_only"] is True
                assert alpha["attendance"]["planned"] == [{"shift_index":0,"arrived_minute":688}]
                assert alpha["attendance"]["outside"] == []
                assert alpha["attendance"]["split_day"] == [{"shift_indexes":[2,3],"arrived_minute":684}]
                assert net_calls[-1] == ("alpha", (5, 6))
                assert alpha["attendance_coverage"] == {
                    "source":"upstream", "configured":3, "eligible":2, "upstream_distinct":2, "upstream_rows":2, "projected":2}
                assert set(alpha["attendance_core"]) == {"shared","gate","hold","warm","allowed_points","fresh_points"}
                assert alpha["attendance_core"]["fresh_points"] is None
                before_diagnostics = len(net_calls)
                cached_day = await api(9)
                assert cached_day["attendance_coverage"] == {
                    "source":"local_cache", "configured":3, "eligible":2, "upstream_distinct":2, "upstream_rows":2, "projected":2}
                assert len(net_calls) == before_diagnostics
                assert [r.getMessage() for r in caplog.records].count(
                    "iiko_roster_coverage configured=3 eligible=2 upstream_distinct=2 projected=2") == 1
                # Shared-cache hits must produce the exact same day-wide fact, not
                # revert to a guessed first shift or omit the second employee.
                with monkeypatch.context() as m:
                    m.setenv("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED", "1")
                    cached = store.Result("ready", now, (
                        store.Fact(5, now-timedelta(minutes=2)),
                        store.Fact(6, now-timedelta(minutes=6)),
                    ))
                    touched = []
                    async def read_split_cache(fn, *args, **kwargs):
                        touched.append(fn)
                        return cached
                    calls_before_cache = len(net_calls)
                    m.setattr(schedule_iiko_network, "_optional", read_split_cache)
                    cached_day = await api(9)
                    assert cached_day["attendance"] == alpha["attendance"]
                    assert cached_day["attendance_coverage"] == {
                        "source":"shared_cache", "configured":3, "eligible":2, "upstream_distinct":None, "upstream_rows":None, "projected":2}
                    assert touched == [store.read] and len(net_calls) == calls_before_cache
                    cached = store.Result("ready",now,cached.facts,(4,2))
                    touched.clear()
                    info=(await api(9))["attendance_coverage"]
                    assert (info["source"],info["upstream_rows"],info["upstream_distinct"],info["projected"]) == ("shared_cache",4,2,2)
                    assert touched == [store.read] and len(net_calls)==calls_before_cache

                # A verified active employee on one obsolete implicit role keeps their
                # positive fact, not a plan assignment. Guest/other-home never queried.
                with conn,conn.cursor() as cur:
                    cur.execute("""INSERT INTO schedule_day_publications VALUES ('alpha','2026-12-21',4,'[
                        {"employee_id":5,"role_id":43,"start":500,"end":600},
                        {"employee_id":6,"role_id":42,"start":510,"end":620}]')""")
                try:
                    compare_batch()
                    async def fetch_detached():
                        with monkeypatch.context() as m:
                            m.setattr(schedule_iiko_network, "_last_app_attempt",None)
                            m.setattr(schedule_iiko_network, "_point_attempts",{})
                            m.setattr(schedule_iiko_network, "_cache",{})
                            return await api(9)
                    before_detached=len(net_calls)
                    detached=await fetch_detached()
                    assert net_calls[before_detached:]==[("alpha",(5,6))]
                    assert [s["employee"] for s in detached["shifts"]]==["Другой человек"]
                    assert detached["attendance"]["planned"]==[{"shift_index":0,"arrived_minute":684}]
                    assert detached["attendance"]["outside"]==[]
                    assert detached["attendance"]["unlinked"]==[{"name":"Свой человек","position":"Сотрудник","arrived_minute":688}]
                    # Detached fact is not a visible plan row and gets no diagnostic status.
                    before_mapping=len(net_calls)
                    token=detached["mapping_plan"]
                    assert await api(9,raw={"check_shift_mapping":True,"restaurant":"alpha","work_date":day.isoformat(),
                                           "mapping_plan":token},full=True)=={"mapping_plan":token,"statuses":["mapped"]}
                    assert len(net_calls)==before_mapping
                    assert detached["attendance_coverage"]["projected"]==2
                    assert schedule_roster.service_eligible_ids(alpha_point)==(5,6)
                    # Normal role gating has not widened; incorrect/duplicate planned
                    # rows cannot make the same employee eligible for the new case.
                    assert schedule_roster.network_week({"user_id":1,"position":"Территориальный управляющий"},
                        portal_session._session_db_key(cookies[1],secret),"alpha",(5,),allow_no_plan=True)[1][5][0] is None
                    with conn,conn.cursor() as cur:
                        cur.execute("""UPDATE schedule_day_publications SET shifts=shifts||jsonb_build_array(shifts->0)
                                       WHERE restaurant_key='alpha' AND revision=4""")
                    assert schedule_roster.service_eligible_ids(alpha_point)==(6,)
                    compare_batch()
                finally:
                    with conn,conn.cursor() as cur:
                        cur.execute("DELETE FROM schedule_day_publications WHERE restaurant_key='alpha' AND revision=4")

                # Monday rollover: previous-week plan is still read-only and
                # does not load facts until an exact past date is requested.
                next_monday = now + timedelta(days=7)
                monkeypatch.setattr(schedule_roster, "_today", lambda: next_monday.date())
                monkeypatch.setattr(schedule_roster, "_service_now", lambda: next_monday)
                next_point = schedule_iiko_network.load_network_point("alpha", next_monday)
                assert schedule_roster.service_eligible_ids(next_point) == (5, 6)
                assert schedule_roster.service_eligible_ids(alpha_point) == ()
                monkeypatch.setattr(schedule_iiko_pilot, "_now", lambda: next_monday)
                monkeypatch.setattr(schedule_iiko_network, "_now", lambda: next_monday)
                monkeypatch.setattr(schedule_iiko_network, "_last_app_attempt", None)
                before_history = len(net_calls)

                async def historical_network(*, restaurant_key, authorized_user_ids, clock, attendance_date):
                    net_calls.append((restaurant_key, authorized_user_ids))
                    assert clock() == next_monday and attendance_date == day
                    return PilotSnapshot(day, restaurant_key, next_monday, (
                        {"id":uid(4),"employeeId":uid(2),"organizationId":uid(1),"attendanceTypeId":uid(3),
                         "startAt":(now-timedelta(minutes=2)).isoformat(),
                         "endAt":(now-timedelta(minutes=1)).isoformat(),"isClosed":True},
                    ), observation_date=next_monday.date())

                monkeypatch.setattr(schedule_iiko_network, "read_network_attendance", historical_network)
                previous = await api(9, week="previous", full=True)
                assert previous["today"] == "2026-12-28"
                assert previous["history_available"] is True
                assert previous["days"][0]["date"] == "2026-12-21"
                assert "attendance" not in previous["days"][0]
                await api(9, 400, date_field="2026-12-21")
                await api(9, 400, date_field="2026-12-29")
                await api(9, 400, week="previous", date_field="2026-12-20")
                await api(9, 400, week="next", date_field="2027-01-04")
                await api(3, 403, week="previous", date_field="2026-12-21")
                await api(3, 403, week="previous")
                assert "history_available" not in await api(3, full=True)
                assert len(net_calls) == before_history
                # Same date already cached during the previous observation day
                # may not prevent a new-day history read.
                response = await api(9, week="previous", date_field="2026-12-21", full=True)
                assert response["history_available"] is True
                past = response["days"][0]
                assert past["attendance"]["state"] == "ready" and past["attendance"]["mapped_only"] is True
                assert past["attendance"]["planned"] == [{"shift_index":0,"arrived_minute":688,"closed_minute":689}]
                assert past["attendance"]["as_of"].startswith("2026-12-28")
                assert len(net_calls) == before_history + 1
                await api(9, week="previous", date_field="2026-12-21")
                assert len(net_calls) == before_history + 1

                # No published plan: one protected, exact-date read; mapped active
                # employees only, positive facts separately, no outside claim.
                async def no_plan_network(*, restaurant_key, authorized_user_ids, clock, attendance_date=None, expected_point=None):
                    net_calls.append((restaurant_key, authorized_user_ids))
                    selected = attendance_date or next_monday.date()
                    assert restaurant_key == "alpha" and authorized_user_ids == (5, 6)
                    started = datetime.combine(selected, next_monday.timetz()) - timedelta(minutes=2)
                    return PilotSnapshot(selected, restaurant_key, next_monday, (
                        {"id":uid(4),"employeeId":uid(2),"organizationId":uid(1),"attendanceTypeId":uid(3),
                         "startAt":started.isoformat(),"endAt":None,"isClosed":False},),
                        observation_date=next_monday.date())

                monkeypatch.setattr(schedule_iiko_network, "read_network_attendance", no_plan_network)
                await api(3, 403, week="previous", date_field="2026-12-22")
                ordinary = await api(3, full=True)
                assert ordinary["days"][0]["shifts"] is None and "attendance" not in ordinary["days"][0]
                assert len(net_calls) == before_history + 1
                for selected, which, index in (("2026-12-22", "previous", 1), (None, "current", 0)):
                    monkeypatch.setattr(schedule_iiko_network, "_last_app_attempt", None)
                    monkeypatch.setattr(schedule_iiko_network, "_point_attempts", {})
                    monkeypatch.setattr(schedule_iiko_network, "_cache", {})
                    calls_before_selection = len(net_calls)
                    result = await api(9, week=which, date_field=selected, full=True)
                    assert len(net_calls) == calls_before_selection + 1, (selected, result["days"][index])
                    entry = result["days"][index]
                    assert entry["shifts"] is None
                    assert entry["attendance"]["state"] == "ready", (selected, entry)
                    assert entry["attendance"]["actual_only"] == [
                        {"name":"Свой человек","position":"Сотрудник","arrived_minute":688}]
                    assert not {"planned", "outside"} & set(entry["attendance"])
                    with monkeypatch.context() as m:
                        m.setenv("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED","1")
                        observed=next_monday
                        event_time=datetime.combine(date.fromisoformat(selected) if selected else observed.date(), observed.timetz())-timedelta(minutes=2)
                        cached=store.Result("ready",observed,(store.Fact(5,event_time),))
                        touched=[]
                        async def shared_read(fn,*args,**kwargs):
                            touched.append(fn)
                            return cached
                        m.setattr(schedule_iiko_network,"_optional",shared_read)
                        cached_view=await api(9,week=which,date_field=selected,full=True)
                        assert cached_view["days"][index]["attendance"]==entry["attendance"]
                        assert touched==[store.read]
                        assert len(net_calls)==calls_before_selection+1
                        touched.clear()
                        await api(3,full=True)
                        assert not touched
                assert len(net_calls) == before_history + 3
                # A point switch carrying a historical date must skip today's read.
                for transport_state in ("_cache", "_point_attempts"):
                    monkeypatch.setattr(schedule_iiko_network, transport_state, {})
                monkeypatch.setattr(schedule_iiko_network, "_last_app_attempt", None)
                held = await api(9, plan_only=True, full=True)
                assert held["history_available"] is True
                assert held["attendance_available"] is True
                assert all("attendance" not in entry for entry in held["days"])
                ordinary_hold = await api(3, plan_only=True, full=True)
                assert "history_available" not in ordinary_hold
                assert "attendance_available" not in ordinary_hold
                await api(9, 400, plan_only=False)
                await api(9, 400, week="previous", plan_only=True)
                await api(9, 400, plan_only=True, date_field="2026-12-28")
                assert schedule_iiko_network._last_app_attempt is None
                assert len(net_calls) == before_history + 3

                from dataclasses import replace
                from psycopg2 import ProgrammingError
                async def check_shared(state, *, mode="on", revoked=False, missing=False):
                    with monkeypatch.context() as m:
                        if mode=="on": m.setenv("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED","1")
                        else: m.delenv("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED",raising=False)
                        m.setattr(schedule_iiko_network,"_cache",{})
                        m.setattr(schedule_iiko_network,"_point_attempts",{})
                        m.setattr(schedule_iiko_network,"_last_app_attempt",None)
                        reads=[]; auth=[]; orig=schedule_roster.private_iiko_viewer
                        def gate(*a,**kw):
                            if kw.get("require_superadmin"):
                                auth.append(1)
                                if revoked and len(auth)>1: return False
                            return orig(*a,**kw)
                        m.setattr(schedule_roster,"private_iiko_viewer",gate)
                        def dbop(fn,*args,**kw):
                            reads.append(fn)
                            if missing: raise ProgrammingError("synthetic missing schema")
                            if fn is store.read:
                                if state=="empty": return store.Result("empty",next_monday,())
                                if state=="stale": return store.Result("stale",next_monday-timedelta(minutes=6),())
                                return store.UNAVAILABLE
                            if fn is store.issue_ticket: return None
                            raise AssertionError("unexpected cache operation")
                        m.setattr(schedule_iiko_network,"_store_call",dbop)
                        before_calls=len(net_calls)
                        response=await api(9,full=True)
                        fact=response["days"][0].get("attendance")
                        if revoked:
                            assert not fact or fact["state"]=="unavailable"
                        elif state=="empty" and not missing and mode=="on":
                            assert fact["state"]=="empty" and fact["mapped_only"]
                        else: assert fact["state"]=="ready" and len(fact["actual_only"])==1
                        delta=len(net_calls)-before_calls
                        assert delta==(0 if state=="empty" and mode=="on" and not missing else 1)
                        assert bool(reads)==(mode=="on")
                await check_shared("empty")
                await check_shared("empty",revoked=True)
                await check_shared("miss",revoked=True)
                await check_shared("miss")
                await check_shared("stale")
                await check_shared("miss",missing=True)
                await check_shared("miss",mode="off")
                # Explicit snapshot-only reads may expose retained positive observations,
                # never touch the upstream budget, and re-check current authorization.
                with monkeypatch.context() as m:
                    m.setenv("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED","1")
                    sample=store.Fact(5,next_monday-timedelta(minutes=9))
                    candidate=[store.Result("stale",next_monday-timedelta(minutes=6),(sample,))]
                    operations=[]
                    async def cache_read(fn,*args,**kwargs):
                        assert fn is store.read
                        operations.append(fn)
                        return candidate[0]
                    upstream=[]
                    async def wait(*args,**kwargs):
                        upstream.append(1)
                        return schedule_iiko_network._Waiting(20)
                    m.setattr(schedule_iiko_network,"_optional",cache_read)
                    m.setattr(schedule_iiko_network,"_snapshot",wait)
                    result=await api(9,snapshot_only=True,full=True)
                    assert result["attendance_refresh_available"] is True
                    old=result["days"][0]["attendance"]
                    assert old["state"]=="stale" and len(old["actual_only"])==1
                    assert not upstream and operations==[store.read]
                    assert "attendance" not in await api(3,snapshot_only=True)
                    assert len(operations)==1
                    result=await api(9,refresh_snapshot=True,full=True)
                    assert result["days"][0]["attendance"]["state"]=="stale"
                    assert result["days"][0]["attendance"]["retry_after_seconds"]==20
                    assert upstream==[1]
                    candidate[0]=store.Result("ready",next_monday,(sample,))
                    result=await api(9,snapshot_only=True,full=True)
                    assert result["days"][0]["attendance"]["state"]=="ready" and upstream==[1]
                    candidate[0]=store.Result("stale",next_monday-timedelta(minutes=16),(sample,))
                    assert "attendance" not in await api(9,snapshot_only=True)
                    candidate[0]=store.Result("stale",next_monday-timedelta(minutes=6),())
                    assert "attendance" not in await api(9,snapshot_only=True)
                    await api(9,400,snapshot_only=False)
                    await api(9,400,week="previous",snapshot_only=True)
                    await api(9,400,snapshot_only=True,date_field="2026-12-27")
                    await api(9,400,snapshot_only=True,refresh_snapshot=True)
                # Fast current-day DTO: one scoped transaction on cache miss, two
                # on cache hit. Neither provider nor full-week projection is used.
                from contextlib import contextmanager
                with monkeypatch.context() as m:
                    m.setenv("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED","1")
                    from psycopg2 import OperationalError
                    orig_get=schedule_roster.get_conn
                    transactions,reads,sql_calls=[],[],[]
                    class Meter:
                        def __init__(self,db): self.db=db
                        @contextmanager
                        def cursor(self,*args,**kwargs):
                            with self.db.cursor(*args,**kwargs) as cur:
                                class Tap:
                                    def __getattr__(self,key):
                                        return getattr(cur,key)
                                    def execute(self,stmt,*args):
                                        sql_calls.append(str(stmt).strip().split()[0].upper())
                                        return cur.execute(stmt,*args)
                                yield Tap()
                    @contextmanager
                    def counted():
                        transactions.append(1)
                        with orig_get() as c:
                            yield Meter(c)
                    m.setattr(schedule_roster,"get_conn",counted)
                    sample=store.Fact(5,next_monday-timedelta(minutes=9))
                    cached=[store.Result("ready",next_monday,(sample,))]
                    def read_one(cur,scope,clock):
                        assert (scope.point_key,scope.allowed_ids) in (("alpha",(5,6)),("beta",(8,)))
                        cur.execute("SHOW transaction_isolation")
                        assert cur.fetchone()==("repeatable read",)
                        reads.append(scope)
                        return cached[0] if scope.point_key=="alpha" else store.Result("empty",next_monday,())
                    m.setattr(store,"read",read_one)
                    async def no_external(*args,**kw):
                        raise AssertionError("cache-only path cannot claim or contact iiko")
                    m.setattr(schedule_iiko_network,"_snapshot",no_external)
                    m.setattr(schedule_iiko_network,"_optional",no_external)
                    m.setattr(schedule_iiko_network,"core_counts",no_external)
                    measured=[]
                    def measure_only_on_click(settings):
                        measured.append(1)
                        return {"state":"unavailable"}
                    m.setattr(coverage,"_measure",measure_only_on_click)
                    m.setattr(schedule_roster,"week",lambda *a,**kw: (_ for _ in ()).throw(AssertionError("full week")))
                    before_calls=len(net_calls)
                    response=await api(9,snapshot_day_only=True,full=True)
                    assert "days" not in response and response["restaurant_key"]=="alpha"
                    assert response["day"]["attendance"]["state"]=="ready"
                    assert response["day"]["attendance_cache_coverage_allowed"] is True
                    assert not {"attendance_coverage","attendance_core"} & set(response["day"])
                    assert len(transactions)==2 and len(reads)==2 and not measured
                    transactions.clear(); reads.clear(); sql_calls.clear()
                    entry=await api(9,raw={"open_today":True},full=True)
                    assert entry["restaurants"]==[{"key":"alpha","name":"Альфа"},{"key":"beta","name":"Бета"}]
                    assert entry["restaurant_key"]=="alpha" and entry["day"]["attendance"]["state"]=="ready"
                    assert entry["day"]["attendance_cache_coverage_allowed"] is True
                    assert not {"attendance_coverage","attendance_core"} & set(entry["day"])
                    assert "days" not in entry and len(transactions)==2 and len(reads)==2 and not measured
                    # Exact SQL calls in both authorized passes; synthetic store.read
                    # executes SHOW rather than the single production generation SELECT.
                    assert len(sql_calls)==16 and sql_calls.count("SET")==6 and sql_calls.count("SHOW")==2
                    transactions.clear(); reads.clear(); sql_calls.clear()
                    switched=await api(9,restaurant="beta",snapshot_day_only=True,full=True)
                    assert switched["restaurant_key"]=="beta" and switched["day"]["attendance"]["state"]=="empty"
                    assert switched["day"]["attendance_cache_coverage_allowed"] is True
                    assert not {"attendance_coverage","attendance_core"} & set(switched["day"])
                    assert len(transactions)==2 and len(reads)==2 and not measured
                    # The explicit click is the only measurement; no upstream transport.
                    for who in (1,2,3,4):
                        await check_button(who,403)
                    assert not measured
                    assert await check_button(9,200)=={"state":"unavailable"}
                    assert measured==[1] and len(net_calls)==before_calls
                    transactions.clear(); reads.clear(); sql_calls.clear()
                    # A TU cannot widen their directory by supplying a different preferred key.
                    restricted=await api(2,raw={"open_today":True,"restaurant":"alpha"},full=True)
                    assert restricted["restaurants"]==[{"key":"beta","name":"Бета"}]
                    assert restricted["restaurant_key"]=="beta" and "attendance" not in restricted["day"]
                    assert "attendance_cache_coverage_allowed" not in restricted["day"]
                    assert len(transactions)==1 and not reads
                    for who in (1,3,4):
                        assert "attendance_cache_coverage_allowed" not in (await api(who,snapshot_day_only=True,full=True))["day"]
                        assert "attendance_cache_coverage_allowed" not in (await api(who,raw={"open_today":True},full=True))["day"]
                    await api(7,401,raw={"open_today":True})
                    await api(9,400,raw={"open_today":False})
                    await api(9,400,raw={"open_today":True,"week":"previous"})
                    await api(9,400,raw={"open_today":True,"restaurant":None})
                    transactions.clear(); reads.clear()
                    cached[0]=store.Result("stale",next_monday-timedelta(minutes=6),(sample,))
                    assert (await api(9,snapshot_day_only=True,full=True))["day"]["attendance"]["state"]=="stale"
                    assert len(transactions)==2 and len(reads)==2
                    transactions.clear(); reads.clear()
                    cached[0]=store.UNAVAILABLE
                    response=await api(9,snapshot_day_only=True,full=True)
                    assert "attendance" not in response["day"] and response["attendance_refresh_available"] is True
                    assert len(transactions)==1 and len(reads)==1
                    transactions.clear(); reads.clear()
                    response=await api(3,snapshot_day_only=True,full=True)
                    assert "attendance" not in response["day"] and "attendance_refresh_available" not in response
                    assert "attendance_cache_coverage_allowed" not in response["day"]
                    assert len(transactions)==1 and not reads
                    # A superseding generation in the final pass replaces the
                    # first result (including a fresh verified-empty generation).
                    cached[0]=store.Result("ready",next_monday,(sample,))
                    generation_reads=[]
                    def superseded(cur,scope,clock):
                        generation_reads.append(1)
                        return cached[0] if len(generation_reads)==1 else store.Result("empty",next_monday,())
                    m.setattr(store,"read",superseded)
                    response=await api(9,snapshot_day_only=True,full=True)
                    assert response["day"]["attendance"]["state"]=="empty" and len(generation_reads)==2
                    m.setattr(store,"read",read_one)
                    # Concurrent publication between the two transactions:
                    # no old index mapping may be exposed against a new plan.
                    actual_view=schedule_roster.snapshot_day_view
                    changed_calls=[]
                    def changed(*args,read_snapshot,**kwargs):
                        result=actual_view(*args,read_snapshot=read_snapshot,**kwargs)
                        changed_calls.append(1)
                        if len(changed_calls)==1:
                            with conn,conn.cursor() as cur:
                                cur.execute("""INSERT INTO schedule_day_publications VALUES
                                   ('alpha','2026-12-28',987,'[{"employee_id":5,"role_id":42,"start":500,"end":600}]')""")
                        return result
                    try:
                        m.setattr(schedule_roster,"snapshot_day_view",changed)
                        response=await api(9,snapshot_day_only=True,full=True)
                        assert "attendance" not in response["day"] and len(response["day"]["shifts"])==1
                    finally:
                        with conn,conn.cursor() as cur:
                            cur.execute("DELETE FROM schedule_day_publications WHERE restaurant_key='alpha' AND work_date='2026-12-28' AND revision=987")
                    revoked_calls=[]
                    def revoked(*args,read_snapshot,**kwargs):
                        result=actual_view(*args,read_snapshot=read_snapshot,**kwargs)
                        revoked_calls.append(1)
                        if len(revoked_calls)==1:
                            with conn,conn.cursor() as cur:
                                cur.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=9")
                        return result
                    try:
                        m.setattr(schedule_roster,"snapshot_day_view",revoked)
                        await api(9,403,snapshot_day_only=True)
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=9")
                        revoked_calls.clear()
                        await api(9,403,raw={"open_today":True})
                    finally:
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=9")
                    # The role may downgrade to HR while ordinary roster remains allowed.
                    downgraded_calls=[]
                    def downgraded(*args,read_snapshot,**kwargs):
                        result=actual_view(*args,read_snapshot=read_snapshot,**kwargs)
                        downgraded_calls.append(1)
                        if len(downgraded_calls)==1:
                            with conn,conn.cursor() as cur:
                                cur.execute("UPDATE users SET is_super_admin=FALSE,position='HR-специалист' WHERE user_id=9")
                        return result
                    try:
                        m.setattr(schedule_roster,"snapshot_day_view",downgraded)
                        downgraded_result=await api(9,snapshot_day_only=True,full=True)
                        assert "attendance_cache_coverage_allowed" not in downgraded_result["day"]
                        assert "attendance" not in downgraded_result["day"]
                        await check_button(9,403)
                    finally:
                        with conn,conn.cursor() as cur:
                            cur.execute("UPDATE users SET is_super_admin=TRUE,position='Сотрудник' WHERE user_id=9")
                    m.setattr(schedule_roster,"snapshot_day_view",actual_view)
                    def failed(*args,**kwargs):
                        raise OperationalError("synthetic snapshot database failure")
                    m.setattr(store,"read",failed)
                    await api(9,503,snapshot_day_only=True)
                    await api(9,400,week="previous",snapshot_day_only=True)
                point=schedule_iiko_network.load_network_point("alpha",next_monday)
                first_scope=store.scope_from_point(point,(5,6))
                assert first_scope!=store.scope_from_point(point,(5,))
                assert first_scope!=store.scope_from_point(replace(point,api_key="different-synthetic-key"),(5,6))
                assert first_scope!=store.scope_from_point(replace(point,valid_through=point.valid_through+timedelta(days=1)),(5,6))

                async def check_operation_denial_and_limit(granted):
                    with monkeypatch.context() as m:
                        group=uuid4()
                        m.setenv("WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED","1")
                        m.setenv("WOKKER_IIKO_ROSTER_OPERATION_SCOPE",str(group))
                        m.setattr(schedule_iiko_network,"_cache",{})
                        m.setattr(schedule_iiko_network,"_point_attempts",{})
                        m.setattr(schedule_iiko_network,"_last_app_attempt",None)
                        operations=[]; calls=[]
                        async def optional(fn,*args,**kwargs):
                            operations.append((fn,args))
                            if fn is budget.claim_operation:return granted
                            if fn is budget.finish:return True
                            raise AssertionError("unexpected operation")
                        async def limited(**kwargs):
                            calls.append(kwargs)
                            assert kwargs["expected_point"]==point and kwargs["propagate_limits"] is True
                            raise schedule_iiko_network.RosterLimited("120")
                        m.setattr(schedule_iiko_network,"_optional",optional)
                        m.setattr(schedule_iiko_network,"read_network_attendance",limited)
                        result=await schedule_iiko_network._snapshot(point,(5,6),next_monday)
                        assert len(calls)==int(granted)
                        assert operations[0][0] is budget.claim_operation
                        if granted:
                            assert result is None and operations[-1][0] is budget.finish
                            assert operations[-1][1][0:3]==(group,False,120)
                        else:
                            assert isinstance(result,schedule_iiko_network._Waiting) and len(operations)==1
                with monkeypatch.context() as m:
                    from contextlib import contextmanager
                    from routes import schedule_iiko_refresh_day as compact
                    from time import perf_counter
                    here=datetime.now(tz=timezone.utc)
                    local_day=here.astimezone(ZoneInfo("Europe/Moscow")).date()
                    m.setattr(schedule_iiko_network,"_now",lambda:datetime.now(tz=timezone.utc))
                    m.setattr(schedule_iiko_pilot,"_now",lambda:datetime.now(tz=timezone.utc))
                    m.setattr(schedule_roster,"_today",lambda:local_day)
                    m.setenv("WOKKER_SCHEDULE_PUBLICATION_START",(local_day-timedelta(days=14)).isoformat())
                    localmap={**mapping,"valid_from":(local_day-timedelta(days=7)).isoformat(),"valid_until":(local_day+timedelta(days=7)).isoformat()}
                    m.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP",json.dumps(localmap))
                    m.delenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP_B64",raising=False)
                    m.delenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP_GZIP_B64",raising=False)
                    m.setenv("WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED","1")
                    m.setenv("WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED","1")
                    g=str(uuid4());acct=str(uuid4())
                    m.setenv("WOKKER_IIKO_ROSTER_OPERATION_SCOPE",g)
                    m.setenv("WOKKER_IIKO_ACCOUNT_HOLD_SCOPE",acct)
                    m.setenv("WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED","1")
                    m.setenv("WOKKER_IIKO_ROSTER_WARMUP_ENABLED","1")
                    m.setenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED","1")
                    with conn,conn.cursor() as c:
                        c.execute(Path("database/iiko_sync_core.sql").read_text())
                        c.execute("INSERT INTO wokker_iiko_budget(scope) VALUES(%s)",(g,))
                        c.execute("INSERT INTO wokker_iiko_point_gate(budget_scope,point_key) VALUES(%s,'alpha')",(g,))
                        c.execute("INSERT INTO wokker_iiko_account_hold(scope) VALUES(%s)",(acct,))
                    frames=[]; sqls=[]; ranges=[];provider=[]; sabotage=[None];outcome=['ready'];review_queries=[]
                    original_get=schedule_roster.get_conn
                    class Meter:
                        def __init__(self,db):self.db=db
                        @contextmanager
                        def cursor(self,*args,**kwargs):
                            with self.db.cursor(*args,**kwargs) as cur:
                                class Tap:
                                    def __getattr__(self,key):return getattr(cur,key)
                                    def execute(self,stmt,*args):
                                        sqls.append(str(stmt).strip().split()[0])
                                        if "wokker_review_private.roster_link_review" in str(stmt):review_queries.append(1)
                                        return cur.execute(stmt,*args)
                                    def executemany(self,stmt,args):
                                        sqls.extend(["INSERT"]*len(args));return cur.executemany(stmt,args)
                                yield Tap()
                    @contextmanager
                    def counted():
                        frames.append(1)
                        with original_get() as c:yield Meter(c)
                    m.setattr(schedule_roster,"get_conn",counted);m.setattr(schedule_iiko_network,"get_conn",counted)
                    original_rows=schedule_roster._read_published_rows
                    def counted_rows(cur,key,start,end):
                        ranges.append((start,end));return original_rows(cur,key,start,end)
                    m.setattr(schedule_roster,"_read_published_rows",counted_rows)
                    async def transport(*,restaurant_key,authorized_user_ids,clock,expected_point,propagate_limits):
                        provider.append(1);t=clock();assert restaurant_key=="alpha" and authorized_user_ids==(5,6)
                        if callable(sabotage[0]):sabotage[0]()
                        elif sabotage[0]:
                            with conn,conn.cursor() as c:c.execute(sabotage[0])
                        if outcome[0]=="unavailable":return None
                        if outcome[0]=="empty":return PilotSnapshot(local_day,restaurant_key,t,(),observation_date=local_day)
                        return PilotSnapshot(local_day,restaurant_key,t,(
                            {"id":uid(4),"employeeId":uid(2),"organizationId":uid(1),"attendanceTypeId":uid(3),
                             "startAt":t.isoformat(),"endAt":None,"isClosed":False},),observation_date=local_day)
                    m.setattr(schedule_iiko_network,"read_network_attendance",transport)
                    compact_body={"restaurant":"alpha","week":"current","refresh_today_only":True,"work_date":local_day.isoformat()}
                    legacy_body={"restaurant":"alpha","week":"current","refresh_snapshot":True}
                    def reset_case():
                        m.setattr(schedule_iiko_network,"_cache",{});m.setattr(schedule_iiko_network,"_point_attempts",{})
                        m.setattr(schedule_iiko_network,"_last_app_attempt",None)
                        with conn,conn.cursor() as c:
                            c.execute("DELETE FROM wokker_schedule_snapshot WHERE point_key='alpha'")
                            c.execute("UPDATE wokker_iiko_budget SET not_before='-infinity',owner=NULL,lease_until='-infinity',foreground_until='-infinity' WHERE scope=%s",(g,))
                            c.execute("UPDATE wokker_iiko_point_gate SET not_before='-infinity' WHERE budget_scope=%s",(g,))
                    def fresh_metrics():
                        frames.clear();sqls.clear();ranges.clear();provider.clear()
                    measurements={}
                    samples={};cases=(("legacy",legacy_body),("compact",compact_body))
                    repeats=min(30,max(1,int(os.getenv("WOKKER_ROSTER_BENCH_REPEATS","1"))))
                    for rep in range(repeats):
                        for key,body in (cases if rep%2==0 else reversed(cases)):
                            reset_case()
                            for temperature in ("miss","hit"):
                                fresh_metrics();start=perf_counter();resp=await api(9,raw=body,full=True)
                                selected_row=(resp["day"] if "day" in resp else next(d for d in resp["days"] if d["date"]==local_day.isoformat()))
                                assert selected_row["attendance"]["state"]=="ready" and selected_row["attendance"]["actual_only"][0]["name"]=="Свой человек"
                                assert selected_row["attendance_coverage"]["configured"]>=2 and "attendance_core" in selected_row
                                assert len(provider)==int(temperature=="miss")
                                measurements[key,temperature]=(len(frames),len(sqls),round((perf_counter()-start)*1000,1),len(json.dumps(resp,ensure_ascii=False).encode()))
                                samples.setdefault((key,temperature),[]).append(measurements[key,temperature][2])
                                if key=="compact":
                                    assert ranges and all(a==b==local_day for a,b in ranges)
                                    assert "days" not in resp and resp["restaurant_key"]=="alpha"
                                else:assert any(a!=b for a,b in ranges)
                    for k in ("miss","hit"):
                        assert measurements["compact",k][0]<measurements["legacy",k][0]
                        assert measurements["compact",k][1]<measurements["legacy",k][1]
                        assert measurements["compact",k][3]<measurements["legacy",k][3]
                    import math
                    percentiles={k:tuple(sorted(xs)[math.ceil(len(xs)*p)-1] for p in (0.50,0.95)) for k,xs in samples.items()}
                    print("SELECTED_DAY_MEASUREMENTS",measurements,"N",repeats,"P50_P95",percentiles)
                    reset_case();fresh_metrics()
                    await api(3,403,raw=compact_body)
                    await api(1,403,raw=compact_body)
                    await api(9,400,raw={**compact_body,"work_date":(local_day-timedelta(days=1)).isoformat()})
                    assert not provider
                    sabotage[0]="UPDATE users SET is_super_admin=FALSE WHERE user_id=9"
                    try:await api(9,403,raw=compact_body)
                    finally:
                        with conn,conn.cursor() as c:c.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=9")
                    assert len(provider)==1
                    with conn,conn.cursor() as c:
                        c.execute("SELECT COUNT(*) FROM wokker_schedule_snapshot WHERE point_key='alpha'")
                        assert c.fetchone()[0]==0
                    sabotage[0]=None
                    reset_case();fresh_metrics();outcome[0]="empty"
                    response=await api(9,raw=compact_body,full=True)
                    assert response["day"]["attendance"]["state"]=="empty" and len(provider)==1
                    reset_case();fresh_metrics();outcome[0]="unavailable"
                    response=await api(9,raw=compact_body,full=True)
                    assert response["day"]["attendance"]["state"]=="unavailable" and len(provider)==1
                    outcome[0]="ready";reset_case();fresh_metrics()
                    sabotage[0]="UPDATE users SET office_employee=TRUE WHERE user_id=6"
                    try:
                        result=await api(9,raw=compact_body,full=True)
                        assert "attendance" not in result["day"]
                    finally:
                        with conn,conn.cursor() as c:c.execute("UPDATE users SET office_employee=FALSE WHERE user_id=6")
                        sabotage[0]=None
                    with conn,conn.cursor() as c:
                        c.execute("SELECT COUNT(*) FROM wokker_schedule_snapshot WHERE point_key='alpha'")
                        assert c.fetchone()[0]==0
                    # A published revision arrives while iiko is in flight: re-render the
                    # authorized final plan without attaching a fact from the old shift indexes.
                    reset_case();fresh_metrics()
                    def republish():
                        with conn,conn.cursor() as c:
                            c.execute("""INSERT INTO schedule_day_publications VALUES ('alpha',%s,999,
                                '[{"employee_id":6,"role_id":42,"start":500,"end":600}]')""",(local_day,))
                    sabotage[0]=republish
                    try:
                        result=await api(9,raw=compact_body,full=True)
                        assert [row["employee"] for row in result["day"]["shifts"]]==["Другой человек"]
                        assert "attendance" not in result["day"]
                    finally:
                        with conn,conn.cursor() as c:
                            c.execute("DELETE FROM schedule_day_publications WHERE restaurant_key='alpha' AND work_date=%s AND revision=999",(local_day,))
                        sabotage[0]=None
                    reset_case();fresh_metrics()
                    with conn,conn.cursor() as c:c.execute("UPDATE wokker_iiko_budget SET not_before=clock_timestamp()+interval '60 seconds' WHERE scope=%s",(g,))
                    result=await api(9,raw=compact_body,full=True)
                    assert not provider and result["day"]["attendance"]["state"]=="waiting"
                    # A fresher verified-empty generation wins over the in-flight positive.
                    reset_case();fresh_metrics()
                    testpoint=compact.load_network_point("alpha",compact.net._now())
                    testscope=store.scope_from_point(testpoint,(5,6))
                    def install_newer():
                        clock=compact.net._now()
                        with conn,conn.cursor() as c:
                            ticket=store.issue_ticket(c)
                            assert store.publish(c,testscope,*ticket,clock,clock+timedelta(days=1),(),
                                                 verified_empty=True,complete=True,source_counts=(0,0))
                    sabotage[0]=install_newer
                    result=await api(9,raw=compact_body,full=True)
                    assert len(provider)==1 and result["day"]["attendance"]["state"]=="empty"
                    assert result["day"]["attendance_coverage"]["source"]=="shared_cache"
                    sabotage[0]=None
                    reset_case();fresh_metrics()
                    # A DB outage is not an invitation to read iiko or return cached PII.
                    with monkeypatch.context() as h:
                        def unavailable(*a,**kw):raise psycopg2.OperationalError("isolated synthetic outage")
                        h.setattr(store,"read",unavailable)
                        await api(9,503,raw=compact_body)
                        assert not provider
                    with monkeypatch.context() as h:
                        h.setattr(store,"issue_ticket",lambda *a:None)
                        result=await api(9,raw=compact_body,full=True)
                        assert not provider and result["day"]["attendance"]["state"]=="unavailable"
                    # Scope rechecked after permit, before the one source call.
                    reset_case();fresh_metrics()
                    with monkeypatch.context() as h:
                        orig=store.issue_ticket
                        def revoke(cur):
                            with conn,conn.cursor() as c:c.execute("UPDATE users SET is_super_admin=FALSE WHERE user_id=9")
                            return orig(cur)
                        h.setattr(store,"issue_ticket",revoke)
                        try:await api(9,403,raw=compact_body)
                        finally:
                            with conn,conn.cursor() as c:c.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=9")
                        assert not provider
                    # Stored old positives are explicit, dated, and never presented as current coverage.
                    # At Moscow midnight subtracting six minutes may legitimately cross the day boundary.
                    if (compact.net._now()-timedelta(minutes=6)).astimezone(ZoneInfo("Europe/Moscow")).date()==local_day:
                        reset_case();fresh_metrics()
                        await api(9,raw=compact_body,full=True)
                        with conn,conn.cursor() as c:
                            c.execute("UPDATE wokker_schedule_snapshot SET observed_at=observed_at-interval '6 minutes', expires_at=expires_at-interval '6 minutes' WHERE point_key='alpha'")
                            c.execute("UPDATE wokker_schedule_fact SET started_at=started_at-interval '6 minutes' WHERE point_key='alpha'")
                        m.setattr(schedule_iiko_network,"_cache",{})
                        result=await api(9,raw=compact_body,full=True)
                        assert result["day"]["attendance"]["state"]=="stale" and "as_of" in result["day"]["attendance"]
                        assert result["day"]["attendance_coverage"]["projected"] is None

                    # Opt-in addition: exercise the real same-home review table, real
                    # authenticated HTTP route, exact effective transport parser and exact
                    # cache generation. Only iiko HTTP is stubbed.
                    from utils import iiko_link_base as authority, iiko_roster_link_review as review
                    from utils import iiko_review_connection as dedicated
                    from utils import iiko_roster_network as upstream
                    from unittest.mock import AsyncMock
                    from psycopg2.extras import RealDictCursor
                    runtime_flag="WOKKER_IIKO_ROSTER_LINK_READ_ENABLED"
                    private_reads=[]
                    reader_role="review_read_"+uuid4().hex
                    @contextmanager
                    def restricted_read(*,read_only,serializable,primary_cur):
                        # Separate fixture session and a role with no public table
                        # grants. Connection binding/TLS is independently exercised
                        # by dedicated-connection PG tests; here exercise the route.
                        assert read_only is True and serializable is False and primary_cur is not None
                        private_reads.append(1)
                        reader=psycopg2.connect(dsn)
                        try:
                            with reader,reader.cursor(cursor_factory=RealDictCursor) as c:
                                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                                c.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(reader_role)))
                                yield c
                        finally:
                            reader.close()
                    with monkeypatch.context() as links:
                        links.setattr(dedicated,"transaction",restricted_read)
                        links.setattr(schedule_roster,"_service_now",lambda:datetime.now(timezone.utc))
                        links.setenv(review.FLAG,"1")
                        links.setenv("WOKKER_IIKO_ROSTER_LINK_BASE_GENERATION","1")
                        links.setenv(runtime_flag,"0")
                        reset_case();fresh_metrics();review_queries.clear()
                        baseline=await api(9,raw=compact_body,full=True)
                        assert baseline["day"]["attendance"]["state"]=="ready" and not review_queries and not private_reads
                        assert len(provider)==1  # missing review schema when OFF must be irrelevant
                        reset_case();fresh_metrics()
                        with conn,conn.cursor() as c:
                            c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS personnel_number text")
                            c.execute(Path("tests/fixtures/iiko_roster_link_review.sql").read_text())
                            c.execute(Path("tests/fixtures/iiko_roster_link_read_index.sql").read_text())
                            c.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOINHERIT").format(sql.Identifier(reader_role)))
                            c.execute(sql.SQL("GRANT USAGE ON SCHEMA wokker_review_private TO {}").format(sql.Identifier(reader_role)))
                            c.execute(sql.SQL("GRANT SELECT ON wokker_review_private.roster_link_review TO {}").format(sql.Identifier(reader_role)))
                            c.execute(sql.SQL("CREATE POLICY fixture_read_scope ON wokker_review_private.roster_link_review FOR SELECT TO {} USING (true)").format(sql.Identifier(reader_role)))
                            c.execute("""INSERT INTO users(user_id,full_name,position,restaurant_key,personnel_number)
                                         VALUES(101,'Новая синтетическая карточка','Сотрудник','alpha','000101')""")
                            c.execute("""INSERT INTO schedule_day_publications VALUES ('alpha',%s,10001,
                              '[{"employee_id":101,"role_id":42,"start":500,"end":600}]')""",(local_day,))
                        try:
                            check_at=compact.net._now()
                            source=authority.current("alpha",check_at)
                            evidence=review.Evidence(str(uuid4()),9,
                                review.session_fingerprint(secret,portal_session._session_db_key(cookies[9],secret)),
                                source.base.fingerprint(secret),"alpha",uid(1),101,uid(101),
                                review.code_fingerprint(secret,"000101"),check_at,local_day,source.base.valid_until)
                            # A synthetic previously approved immutable row is
                            # fixture data. Writer approval is verified separately.
                            with conn,conn.cursor() as c:
                                c.execute("""INSERT INTO wokker_review_private.roster_link_review
                                    (approval_id,actor_uid,base_digest,point_key,organization_id,staff_id,remote_id,
                                     code_digest,source_checked_at,effective_from,expires_on)
                                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                                    (evidence.approval_id,evidence.actor_uid,evidence.base_digest,evidence.key,
                                     evidence.organization,evidence.staff_id,evidence.remote_id,evidence.code_digest,
                                     evidence.source_checked_at,evidence.effective_from,evidence.expires_on))
                            for table in ("users","web_sessions","restaurants","schedule_day_publications"):
                                with conn,conn.cursor() as c:
                                    c.execute("SELECT has_table_privilege(%s,%s,'SELECT')",(reader_role,"public."+table))
                                    assert c.fetchone()[0] is False
                            links.setenv(runtime_flag,"1")
                            links.setattr(upstream,"_access_cache",upstream._Access(
                                ("synthetic-value",)*3,"test-token",upstream.monotonic()+3600))
                            async def source_reply(session, path, body, token):
                                assert path==upstream._ATTENDANCE_PATH and token=="test-token"
                                assert body["organizationId"]==uid(1)
                                assert set(body["employeeIds"])=={uid(2),uid(12),uid(101)}
                                assert body["attendanceTypeIds"]==[uid(3)]
                                clock=compact.net._now()
                                if callable(sabotage[0]):sabotage[0]()
                                elif sabotage[0]:
                                    with conn,conn.cursor() as c:c.execute(sabotage[0])
                                return {"offset":0,"totalCount":1,"items":[
                                    {"id":uid(102),"employeeId":uid(101),"organizationId":uid(1),
                                     "attendanceTypeId":uid(3),"startAt":clock.isoformat(),
                                     "endAt":None,"isClosed":False}]}
                            post=AsyncMock(side_effect=source_reply)
                            links.setattr(upstream,"_json_post",post)
                            for who in (1,3):await api(who,403,raw=compact_body)
                            assert post.await_count==0 and not private_reads
                            await api(9,400,raw={**compact_body,"work_date":(local_day-timedelta(days=1)).isoformat()})
                            assert post.await_count==0
                            resp=await api(9,raw=compact_body,full=True)
                            def has_new_fact(reply):
                                day=reply.get("day",{})
                                fact=day.get("attendance") or {}
                                return any(day["shifts"][r["shift_index"]]["employee"]=="Новая синтетическая карточка"
                                           for r in fact.get("planned",[]))
                            assert has_new_fact(resp) and post.await_count==1 and not provider and private_reads
                            assert not review_queries  # no private SQL on the main connection
                            assert resp["day"]["attendance"]["state"]=="ready"
                            assert str(uid(101)) not in json.dumps(resp)
                            # Actual protected first screen/cache route reuses the effective
                            # generation without issuing another read.
                            cached={"restaurant":"alpha","week":"current","snapshot_day_only":True}
                            assert has_new_fact(await api(9,raw=cached,full=True))
                            assert has_new_fact(await api(9,raw=compact_body,full=True))
                            assert post.await_count==1 and not review_queries
                            # A known base-only zero is not an authoritative
                            # answer when dedicated mapping lookup is unavailable.
                            with conn,conn.cursor() as c:
                                observed=compact.net._now();ticket=store.issue_ticket(c)
                                base_scope=store.scope_from_point(source.point,(5,6))
                                assert store.publish(c,base_scope,*ticket,observed,observed+timedelta(days=1),(),
                                                     verified_empty=True,complete=True,source_counts=(0,0))
                            with monkeypatch.context() as missing:
                                @contextmanager
                                def no_reader(**kw):
                                    raise dedicated.DedicatedUnavailable("unavailable")
                                    yield
                                missing.setattr(dedicated,"transaction",no_reader)
                                for body in (cached,compact_body):
                                    absent=await api(9,raw=body,full=True)
                                    assert absent["day"]["attendance"]["state"]=="unavailable"
                                    assert not has_new_fact(absent)
                                    assert post.await_count==1 and not provider and not review_queries
                            # Native v16 remains static-snapshot-only even while the web
                            # overlay is ON. Never query the review table or expose its IDs.
                            with monkeypatch.context() as native:
                                native.setenv("WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED","1")
                                token=portal_session._session_db_key(cookies[9],secret)
                                owner=schedule_roster.native_session_account(token)
                                review_queries.clear()
                                low_before=len(private_reads)
                                seen=schedule_roster.snapshot_day_view(owner,token,"alpha",local_day,
                                     source.point,compact.net._now(),read_snapshot=True,native_week="current")
                                assert seen and seen[1] and seen[2] is not None
                                assert 101 not in seen[2].allowed_ids and not review_queries and len(private_reads)==low_before
                                assert post.await_count==1
                            # Changing home, firing, or changing personnel number after approval
                            # invalidates the effective generation, even for an already-warm cache.
                            for invalid,restore in (
                                ("restaurant_key='beta'","restaurant_key='alpha'"),
                                ("is_fired=TRUE","is_fired=FALSE"),
                                ("personnel_number='000102'","personnel_number='000101'")):
                                with conn,conn.cursor() as c:c.execute("UPDATE users SET "+invalid+" WHERE user_id=101")
                                try:
                                    assert not has_new_fact(await api(9,raw=cached,full=True))
                                    assert post.await_count==1
                                finally:
                                    with conn,conn.cursor() as c:c.execute("UPDATE users SET "+restore+" WHERE user_id=101")
                            # Local flag OFF drops effective cache immediately. No persisted
                            # effective sample may be painted by the static reader.
                            links.setenv(runtime_flag,"0");review_queries.clear()
                            low_before=len(private_reads)
                            assert not has_new_fact(await api(9,raw=cached,full=True))
                            assert not review_queries and post.await_count==1 and len(private_reads)==low_before
                            links.setenv(runtime_flag,"1")
                            reset_case();fresh_metrics()
                            sabotage[0]="UPDATE users SET is_super_admin=FALSE WHERE user_id=9"
                            try:await api(9,403,raw=compact_body)
                            finally:
                                with conn,conn.cursor() as c:c.execute("UPDATE users SET is_super_admin=TRUE WHERE user_id=9")
                                sabotage[0]=None
                            assert post.await_count==2
                            with conn,conn.cursor() as c:
                                c.execute("SELECT count(*) FROM wokker_schedule_snapshot WHERE point_key='alpha'")
                                assert c.fetchone()[0]==0
                        finally:
                            sabotage[0]=None
                            with conn,conn.cursor() as c:
                                c.execute("DELETE FROM schedule_day_publications WHERE restaurant_key='alpha' AND work_date=%s AND revision=10001",(local_day,))
                                c.execute("DELETE FROM users WHERE user_id=101")
                                c.execute("DROP SCHEMA wokker_review_private CASCADE")
                                c.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(reader_role)))
                            reset_case();fresh_metrics()

                await check_operation_denial_and_limit(False)
                await check_operation_denial_and_limit(True)

        asyncio.run(run())
    finally:
        db.close_pool()
        conn.close()


@pytest.fixture
def connections():
    dsn=os.getenv('WOKKER_IIKO_BRIDGE_TEST_DSN')
    if not dsn:pytest.skip('requires disposable PostgreSQL')
    url=urlsplit(dsn)
    assert url.scheme=='postgresql' and url.hostname=='127.0.0.1' and url.path=='/wokker_iiko_bridge_test'
    schema='sync_core_test_'+uuid4().hex
    first=psycopg2.connect(dsn); second=psycopg2.connect(dsn)
    try:
        with first,first.cursor() as cur:
            cur.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
            cur.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
            cur.execute(Path('database/iiko_sync_core.sql').read_text(encoding='utf-8'))
        with second,second.cursor() as cur:
            cur.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
        yield first,second
    finally:
        first.rollback(); second.rollback(); second.close()
        with first,first.cursor() as cur:
            cur.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema)))
        first.close()


def issue(conn):
    with conn,conn.cursor() as cur:return store.issue_ticket(cur)


def read(conn,scope,now):
    with conn,conn.cursor() as cur:return store.read(cur,scope,now)


def test_guarded_generation_fresh_stale_empty_and_pruning(connections):
    a,b=connections
    t1,o1=issue(a);t2,o2=issue(b)
    day=o2.astimezone(ZoneInfo('Europe/Moscow')).date()
    scope=store.Scope('synthetic',day,'a'*64,(1,2))
    ends=o2+timedelta(minutes=30)
    f1=store.Fact(1,o1 if o1.astimezone(ZoneInfo('Europe/Moscow')).date()==day else o2)
    f2=store.Fact(2,o2)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t2,o2,o2,ends,(f2,),complete=True)
    with a,a.cursor() as cur:
        assert not store.publish(cur,scope,t1,o1,o2,ends,(f1,),complete=True)
    assert read(a,scope,o2).facts==(f2,)
    # Header + child replacement must be rolled back together.
    t3,o3=issue(a)
    with pytest.raises(RuntimeError):
        with a,a.cursor() as cur:
            assert store.publish(cur,scope,t3,o3,o3,ends,(f1,),complete=True)
            raise RuntimeError('synthetic interruption')
    assert read(b,scope,o3).facts==(f2,)
    if (o2+timedelta(minutes=6)).astimezone(ZoneInfo('Europe/Moscow')).date()==day:
        assert read(b,scope,o2+timedelta(minutes=6)).state=='stale'
    assert read(b,scope,o2+timedelta(minutes=16)).state=='unavailable'
    assert read(b,store.Scope('synthetic',day,'b'*64,(1,2)),o3).state=='unavailable'
    t4,o4=issue(b)
    with b,b.cursor() as cur:
        assert not store.publish(cur,scope,t4,o4,o4,ends,(),verified_empty=True,complete=False)
        assert not store.publish(cur,scope,t4,o4,o4,ends,(store.Fact(3,o4),),complete=True)
        assert store.publish(cur,scope,t4,o4,o4,ends,(),verified_empty=True,complete=True)
    assert read(a,scope,o4).state=='empty'
    assert read(a,scope,o4+timedelta(minutes=6)).state=='unavailable'
    with a,a.cursor() as cur:
        cur.execute("UPDATE wokker_schedule_snapshot SET observed_at=clock_timestamp()-interval '16 minutes',expires_at=clock_timestamp()-interval '2 minutes'")
        assert store.prune(cur)==1
    assert read(b,scope,o4).state=='unavailable'


def test_contradictory_empty_cannot_replace_positive_or_be_served(connections):
    a,b=connections
    t1,o1=issue(a)
    day=o1.astimezone(ZoneInfo('Europe/Moscow')).date()
    scope=store.Scope('synthetic-quality',day,'e'*64,(1,2))
    ends=o1+timedelta(minutes=30)
    fact=store.Fact(1,o1)
    with a,a.cursor() as cur:
        assert store.publish(cur,scope,t1,o1,o1,ends,(fact,),complete=True,source_counts=(1,1))
    t2,o2=issue(b)
    with b,b.cursor() as cur:
        assert not store.publish(cur,scope,t2,o2,o2,ends,(),verified_empty=True,complete=True,source_counts=(1,1))
        assert not store.publish(cur,scope,t2,o2,o2,ends,(),verified_empty=True,complete=True,source_counts=(0,1))
    assert read(a,scope,o2).facts==(fact,)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t2,o2,o2,ends,(),verified_empty=True,complete=True,source_counts=(0,0))
    assert read(a,scope,o2).state=='empty'
    # Simulate a legacy writer persisting contradictory but ticket-matching
    # source counts on an empty observation. All consumers must refuse it.
    with b,b.cursor() as cur:
        cur.execute("UPDATE wokker_schedule_snapshot SET source_counts=%s::bigint[] WHERE point_key=%s",
                    ([t2,1,1],scope.point_key))
    assert read(a,scope,o2).state=='unavailable'


def test_distributed_budget_two_connections_and_owner_token(connections):
    a,b=connections; scope=uuid4(); owners=(uuid4(),uuid4())
    with a,a.cursor() as cur:cur.execute('INSERT INTO wokker_iiko_budget(scope) VALUES(%s)',(str(scope),))
    barrier=Barrier(2)
    def try_claim(pair):
        conn,owner=pair;barrier.wait(timeout=5)
        with conn,conn.cursor() as cur:return budget.claim(cur,scope,owner)
    with ThreadPoolExecutor(2) as executor:
        result=list(executor.map(try_claim,((a,owners[0]),(b,owners[1]))))
    assert sum(result)==1
    winner=owners[result.index(True)]; loser=owners[result.index(False)]
    with b,b.cursor() as cur:
        assert not budget.finish(cur,scope,False,0,loser)
        assert budget.finish(cur,scope,False,90,winner)
        assert not budget.claim(cur,scope,loser)
        cur.execute('SELECT EXTRACT(epoch FROM not_before-clock_timestamp()) FROM wokker_iiko_budget WHERE scope=%s',(str(scope),))
        assert 85<=float(cur.fetchone()[0])<=90
        cur.execute("UPDATE wokker_iiko_budget SET not_before=clock_timestamp()-interval '1 second' WHERE scope=%s",(str(scope),))
        assert budget.claim(cur,scope,loser)
        assert not budget.finish(cur,scope,False,0,winner)
        assert budget.finish(cur,scope,False,0,loser)

def test_competing_operation_and_point_cooldown(connections):
    a,b=connections; g=uuid4(); s=str(g); owners=(uuid4(),uuid4())
    with a,a.cursor() as c:
        c.execute('INSERT INTO wokker_iiko_budget(scope) VALUES(%s)',(s,))
        c.executemany('INSERT INTO wokker_iiko_point_gate(budget_scope,point_key) VALUES(%s,%s)',[(s,'alpha'),(s,'beta')])
        assert not budget.claim_operation(c,g,'unknown',owners[0])
    barrier=Barrier(2)
    def race(pair):
        conn,owner=pair;barrier.wait(timeout=5)
        with conn,conn.cursor() as c:return budget.claim_operation(c,g,'alpha',owner)
    with ThreadPoolExecutor(2) as ex: result=list(ex.map(race,((a,owners[0]),(b,owners[1]))))
    assert sum(result)==1
    winner=owners[result.index(True)]; loser=owners[result.index(False)]
    with b,b.cursor() as c:
        assert budget.finish(c,g,False,0,winner)
        assert not budget.claim_operation(c,g,'beta',loser)
        c.execute("UPDATE wokker_iiko_budget SET not_before='-infinity' WHERE scope=%s",(s,))
        assert not budget.claim_operation(c,g,'alpha',loser)
        assert budget.claim_operation(c,g,'beta',loser)
        assert not budget.finish(c,g,False,0,winner)
        assert budget.finish(c,g,False,120,loser)
        assert not budget.claim_operation(c,g,'alpha',winner)

def test_shared_key_backoff_only(connections):
    from utils import iiko_account_hold as h
    a,b=connections; g,z=uuid4(),uuid4()
    with a,a.cursor() as c:
        with pytest.raises(h.CoordinationUnavailable):h.pending(c,g)
        c.executemany('INSERT INTO wokker_iiko_account_hold(scope) VALUES(%s)',[(str(g),),(str(z),)])
        assert h.pending(c,g)==0
    with b,b.cursor() as c:
        assert h.pending(c,g)==0
        h.record(c,g,120)
    with a,a.cursor() as c:
        assert 115<=h.pending(c,g)<=120
        h.record(c,g,1)
        assert 115<=h.pending(c,g)<=120 and h.pending(c,z)==0
        h.record(c,g,90000)
        assert h.pending(c,g)==86401

def test_warm_stands_aside_for_foreground(connections):
    a,b=connections; g,x,y=uuid4(),uuid4(),uuid4()
    with a,a.cursor() as c:
        c.execute('INSERT INTO wokker_iiko_budget(scope) VALUES(%s)',(str(g),))
        c.execute('INSERT INTO wokker_iiko_point_gate(budget_scope,point_key) VALUES(%s,%s)',(str(g),'alpha'))
        assert budget.foreground_interest(c,g)
    with b,b.cursor() as c:
        assert not budget.claim_warm(c,g,'alpha',x)
        assert budget.claim_operation(c,g,'alpha',y)
        assert budget.finish(c,g,False,0,y)



def test_warm_candidates_skip_cooldown_without_advancing_during_shared_pause(connections):
    first, other = connections
    group, account, owner = uuid4(), uuid4(), uuid4()
    sites = ['point-%02d' % i for i in range(15)]
    with first, first.cursor() as c:
        c.execute('INSERT INTO wokker_iiko_budget(scope) VALUES(%s)',(str(group),))
        c.executemany('INSERT INTO wokker_iiko_point_gate(budget_scope,point_key) VALUES(%s,%s)',[(str(group),k) for k in sites])
        # Without the current account hold record there is no candidate.
        assert budget.warm_keys(c,group,account) == ()
        c.execute('INSERT INTO wokker_iiko_account_hold(scope) VALUES(%s)',(str(account),))
        assert budget.warm_keys(c,group,account) == tuple(sites)
        assert budget.claim_operation(c,group,sites[0],owner)
        assert budget.warm_keys(c,group,account) == ()
        c.execute("UPDATE wokker_iiko_budget SET not_before='-infinity'")
        # A live lease blocks selection even when the global timer has elapsed.
        assert budget.warm_keys(c,group,account) == ()
        assert budget.finish(c,group,False,0,owner)
        assert budget.warm_keys(c,group,account) == tuple(sites[1:])
        assert budget.foreground_interest(c,group)
        assert budget.warm_keys(c,group,account) == ()
        c.execute("UPDATE wokker_iiko_budget SET foreground_until='-infinity'")
        c.execute("UPDATE wokker_iiko_account_hold SET not_before='infinity'")
        assert budget.warm_keys(c,group,account) == ()
        c.execute("UPDATE wokker_iiko_account_hold SET not_before='-infinity'")
        c.execute("INSERT INTO wokker_iiko_point_gate(budget_scope,point_key,not_before) VALUES(%s,'extra','infinity')",(str(group),))
        # Two points are in cooldown, but 16 configured is out of approved bounds.
        assert budget.warm_keys(c,group,account) == ()
        c.execute("DELETE FROM wokker_iiko_point_gate WHERE point_key='extra'")
        assert budget.warm_keys(c,group,account) == tuple(sites[1:])
    # Selection is advisory, never a dispatch permit. A foreground after the
    # independent SELECT must win the actual locked claim on another connection.
    with other, other.cursor() as c:
        assert budget.claim_operation(c,group,sites[1],owner)
    with first, first.cursor() as c:
        assert not budget.claim_warm(c,group,sites[1],uuid4())
        assert budget.warm_keys(c,group,account) == ()


def test_snapshot_source_counts_survive_exact_generation_and_old_schema(connections):
    a,b=connections
    t1,o1=issue(a)
    day=o1.astimezone(ZoneInfo('Europe/Moscow')).date()
    scope=store.Scope('synthetic-counts',day,'c'*64,(1,2))
    ends=o1+timedelta(minutes=30)
    fact=store.Fact(1,o1)
    with a,a.cursor() as cur:
        assert store.publish(cur,scope,t1,o1,o1,ends,(fact,),complete=True,source_counts=(3,2))
    first=read(b,scope,o1)
    assert first.state=='ready' and first.facts==(fact,) and first.source_counts==(3,2)
    # A legacy producer replacing the generation cannot falsely reuse the old counts.
    t2,o2=issue(b)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t2,o2,o2,ends,(fact,),complete=True)
    assert read(a,scope,o2).source_counts is None
    t3,o3=issue(a)
    with pytest.raises(RuntimeError):
        with a,a.cursor() as cur:
            assert store.publish(cur,scope,t3,o3,o3,ends,(fact,),complete=True,source_counts=(4,2))
            raise RuntimeError('interrupted synthetic publication')
    assert read(b,scope,o3).source_counts is None
    # The optional metadata column may not have been provisioned in Amvera yet.
    with a,a.cursor() as cur:
        cur.execute('ALTER TABLE wokker_schedule_snapshot DROP COLUMN source_counts')
    t4,o4=issue(b)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t4,o4,o4,ends,(fact,),complete=True,source_counts=(4,2))
    missing=read(a,scope,o4)
    assert missing.state=='ready' and missing.facts==(fact,) and missing.source_counts is None
    # Idempotently applying the optional schema permits the next complete generation.
    with a,a.cursor() as cur:
        migration=Path('database/iiko_sync_core.sql').read_text(encoding='utf-8')
        cur.execute(migration)
        cur.execute(migration)
    t5,o5=issue(b)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t5,o5,o5,ends,(fact,),complete=True,source_counts=(4,2))
    assert read(a,scope,o5).source_counts==(4,2)


def test_fifteen_points_retained_observations_without_fresh_coverage_claim(connections):
    a,b=connections
    # Production writes reject future observations against PostgreSQL clock.
    # Use the disposable server clock and leave midnight rollover to its own test.
    _, now=issue(a)
    local=now.astimezone(ZoneInfo("Europe/Moscow"))
    if local.hour==0 and local.minute<10:
        pytest.skip("15-point same-observation-day rotation crosses midnight")
    day=local.date()
    scopes=[]
    for i in range(15):
        scope=store.Scope(f"point-{i}",day,f"{i:064x}",(5,6))
        ticket,_=issue(a)
        observed=now-timedelta(seconds=i*35)
        facts=() if i==14 else (store.Fact(5,observed-timedelta(minutes=1)),)
        with a,a.cursor() as cur:
            assert store.publish(cur,scope,ticket,observed,observed,now+timedelta(hours=1),facts,
                                 complete=True,verified_empty=not facts)
        scopes.append(scope)
    results=[read(b,scope,now) for scope in scopes]
    assert [r.state for r in results]==["ready"]*9+["stale"]*5+["unavailable"]
    assert all(r.facts for r in results[:14]) and not results[14].facts
    assert all(read(b,scope,now+timedelta(minutes=16)).state=="unavailable" for scope in scopes)
    ticket,_=issue(a)
    with a,a.cursor() as cur:
        assert store.publish(cur,scopes[13],ticket,now,now,now+timedelta(hours=1),
                             (store.Fact(5,now-timedelta(minutes=1)),),complete=True)
    assert read(b,scopes[13],now).state=="ready"


def test_batch_eligibility_15_points_matches_production_per_point_oracle(connections,monkeypatch):
    """Real PostgreSQL JSONB/lateral joins, deterministic source clock, synthetic rows only."""
    from contextlib import contextmanager
    from uuid import UUID
    from psycopg2.extras import RealDictCursor
    from routes import schedule_roster as roster
    from routes.roster_coverage_eligibility import eligible_points
    from utils.iiko_roster_network import load_network_point
    a,b=connections
    now=datetime(2026,12,22,10,tzinfo=timezone.utc);day=now.date()
    keys=[f"test-{n:02}" for n in range(15)]
    def ident(n):return str(UUID(int=n))
    def ids(n):return 1000+n,2000+n
    def shift(n,role=1,start=500,end=600,**extra):
        return {"employee_id":ids(n)[0],"role_id":role,"start":start,"end":end,**extra}
    sites=[{"restaurant_key":k,"organization_id":ident(100+n),"attendance_type_ids":[ident(500)],
            "employees":[{"wokker_user_id":uid,"iiko_employee_id":ident(10000+uid)} for uid in ids(n)]}
           for n,k in enumerate(keys)]
    for name,val in {"WOKKER_SCHEDULE_SUPERVISOR_ROSTER":"1","WOKKER_SCHEDULE_PUBLICATION_START":"2026-12-20",
            "WOKKER_IIKO_ROSTER_WARMUP_ENABLED":"1","WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"1",
            "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP":json.dumps({"version":1,"source":"iiko_cloud_attendance",
                    "valid_from":"2026-12-20","valid_until":"2026-12-27","restaurants":sites})}.items():
        monkeypatch.setenv(name,val)
    for k in ("NETWORK_MAP_B64","NETWORK_MAP_GZIP_B64"):
        monkeypatch.delenv("WOKKER_IIKO_ROSTER_ATTENDANCE_"+k,raising=False)
    for k in ("APP_ID","CLIENT_SECRET","API_KEY"):
        monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_"+k,"synthetic-value")
    monkeypatch.setattr(roster,"_today",lambda:day);monkeypatch.setattr(roster,"_service_now",lambda:now)
    @contextmanager
    def oracle_connection():
        with b:yield b
    monkeypatch.setattr(roster,"get_conn",oracle_connection)
    with a,a.cursor() as cur:
        cur.execute("""CREATE TABLE restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
          CREATE TABLE positions(id bigint PRIMARY KEY,name text,is_archived boolean DEFAULT false);
          CREATE TABLE users(user_id bigint PRIMARY KEY,restaurant_key text,full_name text,position text,
                 office_employee boolean DEFAULT false,is_fired boolean DEFAULT false,is_super_admin boolean DEFAULT false);
          CREATE TABLE control_guest_identity_history(user_id bigint PRIMARY KEY);
          CREATE TABLE schedule_day_publications(restaurant_key text,work_date date,revision int,shifts jsonb,
                 PRIMARY KEY(restaurant_key,work_date,revision));
          INSERT INTO positions VALUES(1,'Сотрудник',false),(2,'Менеджер',false),(3,'Сотрудник',true)""")
        for n,k in enumerate(keys):
            cur.execute("INSERT INTO restaurants VALUES(%s,%s,%s,1)",(k,"Офис" if n==2 else "Test site","closed" if n==1 else "open"))
            for uid in ids(n):
                first=uid==ids(n)[0]
                cur.execute("""INSERT INTO users(user_id,restaurant_key,full_name,position,office_employee,is_fired)
                            VALUES(%s,%s,%s,%s,%s,%s)""",(uid,keys[10] if first and n==12 else k,"Test worker",
                            "Специалист по стандартам" if first and n==5 else "Сотрудник",first and n==3,first and n==6))
            def publication(rev,rows):
                cur.execute("INSERT INTO schedule_day_publications VALUES(%s,%s,%s,%s::jsonb)",(k,day,rev,json.dumps(rows)))
            if n==4:cur.execute("INSERT INTO control_guest_identity_history VALUES(%s)",(ids(n)[0],))
            if n==7:publication(1,[shift(n,role=2)])
            if n==8:publication(1,[shift(n),shift(n,start=550,end=700)])
            if n==9:publication(1,[shift(n),shift(n,start=600,end=700)])
            if n==10:
                publication(1,[shift(n,role=2)])
                publication(2,[shift(n)])
            if n==11:publication(1,[shift(n,role=3)])
            if n==13:publication(1,[shift(n,role=2,assignment_home=k)])
            if n==14:publication(1,[shift(n,start=500.5)])
    points={k:load_network_point(k,now) for k in keys}
    class CountCursor:
        def __init__(self,cur):self.cur=cur;self.n=0
        def execute(self,*args):self.n+=1;return self.cur.execute(*args)
        def fetchall(self):return self.cur.fetchall()
    for cross in (False,True):
        monkeypatch.setenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED","1" if cross else "0")
        expected={k:roster.service_eligible_ids(p) for k,p in points.items()}
        with a,a.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            counter=CountCursor(cur)
            actual=eligible_points(counter,points,day,roster.publication_start(),cross)
            assert counter.n==3
        assert actual==expected and len(actual)==15
        assert actual[keys[1]]==actual[keys[2]]==()
        for n in (3,4,5,6,8,11,12,14):assert actual[keys[n]]==(ids(n)[1],)
        for n in (0,7,9,10):assert actual[keys[n]]==ids(n)
        assert actual[keys[13]]==(ids(13) if cross else (ids(13)[1],))


    # A two-day measurement over the same 15 test points must not manufacture
    # yesterday's values from today's header or translate missing data to zero.
    from routes import roster_cache_coverage as diag
    import time
    env=dict(os.environ)
    test_start=day-timedelta(days=3)
    env["WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"]=json.dumps(
        {"version":1,"source":"iiko_cloud_attendance","valid_from":test_start.isoformat(),
         "valid_until":(day+timedelta(days=2)).isoformat(),"restaurants":sites})
    entries=[(key,"Point "+str(n),n not in {1,2}) for n,key in enumerate(keys)]
    with a,a.cursor() as cur:
        cur.execute("""INSERT INTO users(user_id,restaurant_key,full_name,position)
                       VALUES(6001,%s,'Test unmapped','Сотрудник'),
                             (6002,%s,'Excluded guest','Тайный гость')""",(keys[0],keys[0]))
        scope=store.scope_from_point(load_network_point(keys[0],now,environ=env),ids(0))
        cur.execute("""INSERT INTO wokker_schedule_snapshot(point_key,work_date,scope_rev,ticket,
                           observed_at,expires_at,verified_empty,covered_count,source_counts)
                       VALUES(%s,%s,%s,11,%s,%s,TRUE,2,ARRAY[11,0,0])""",
                    (*scope.db_key(),now,now+timedelta(minutes=15)))
    def measure(day):
        with b,b.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            return diag._day_report(cur, entries,day,now,(env,test_start,True,True),time.monotonic())
    today=measure(day)
    yesterday=measure(day-timedelta(days=1))
    assert len(today["points"])==len(yesterday["points"])==15
    a0,b0=today["points"][0],yesterday["points"][0]
    assert (a0["state"],a0["eligible"],a0["projected"],a0["upstream_rows"])==("fresh_empty",2,0,0)
    assert a0["mapped"]==2 and a0["unmapped_active_cards"]==b0["unmapped_active_cards"]==1
    assert b0["state"]=="no_snapshot" and b0["upstream_rows"] is b0["projected"] is None
    assert today["points"][7]["eligible"]==yesterday["points"][7]["eligible"]==2  # verified role-drift fact candidate
    assert today["points"][8]["eligible"]==1 and yesterday["points"][8]["eligible"]==2  # overlapping plan remains ambiguous
    assert all(set(r)==set(a0) for r in today["points"]+yesterday["points"])
    assert "Test worker" not in repr(today) and "synthetic-value" not in repr(today)


def test_cache_coverage_two_days_and_exact_ticket(connections):
    """Two dates for one point stay independent. No unrelated generation is read."""
    from psycopg2.extras import RealDictCursor
    from routes import roster_cache_coverage as diag
    a,b=connections
    now=datetime(2026,12,22,10,tzinfo=timezone.utc)
    today=now.date()
    wanted=[{"k":"alpha","rev":"a"*64,"ids":[123]}]
    def seed(cur, day, rev, ticket, samples):
        cur.execute("""INSERT INTO wokker_schedule_snapshot(point_key,work_date,scope_rev,ticket,
            observed_at,expires_at,verified_empty,covered_count,source_counts)
            VALUES('alpha',%s,%s,%s,%s,%s,true,1,%s::bigint[])""",
            (day,rev,ticket,now,now+timedelta(minutes=15),samples))
    with a,a.cursor() as cur:
        seed(cur,today,"a"*64,2,[2,0,0])
        seed(cur,today-timedelta(days=1),"a"*64,3,[1,0,0])
        seed(cur,today-timedelta(days=1),"b"*64,4,[4,1,1])
    with b,b.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        def read(day):
            cur.execute(diag._BATCH,(json.dumps(wanted),day))
            row,=cur.fetchall()
            return diag._classify(row,now)
        t,y=read(today),read(today-timedelta(days=1))
        assert t["state"]==y["state"]=="fresh_empty"
        assert t["upstream_rows"]==0 and y["upstream_rows"] is None
        assert t["projected"]==y["projected"]==0
        assert read(today-timedelta(days=2))["state"]=="no_snapshot"
    seen=now-timedelta(minutes=6)
    with a,a.cursor() as cur:
        cur.execute("""UPDATE wokker_schedule_snapshot SET observed_at=%s,expires_at=%s
                        WHERE scope_rev=%s""",(seen,now+timedelta(minutes=9),"a"*64))
    def read_at(day):
        with b,b.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute(diag._BATCH,(json.dumps(wanted),day))
            row,=cur.fetchall()
            return diag._classify(row,now)
    t,y=read_at(today),read_at(today-timedelta(days=1))
    assert t["state"]==y["state"]=="stale_empty_unusable"
    assert (t["upstream_rows"],t["upstream_distinct"],t["projected"])==(0,0,None)
    assert y["upstream_rows"] is y["upstream_distinct"] is y["projected"] is None
    with a,a.cursor() as cur:
        cur.execute("""UPDATE wokker_schedule_snapshot SET verified_empty=FALSE,source_counts=ARRAY[3,2,1]
                        WHERE work_date=%s AND scope_rev=%s""",(today-timedelta(days=1),"a"*64))
        cur.execute("""INSERT INTO wokker_schedule_fact(point_key,work_date,scope_rev,user_id,started_at)
                        VALUES('alpha',%s,%s,123,%s)""",(today-timedelta(days=1),"a"*64,now-timedelta(days=1)))
    old=read_at(today-timedelta(days=1))
    assert (old["state"],old["upstream_rows"],old["upstream_distinct"],old["projected"])==("stale_positive",2,1,1)
    assert old["observed_at"]==seen.isoformat(timespec="seconds")
    with a,a.cursor() as cur:
        cur.execute("""UPDATE wokker_schedule_snapshot SET source_counts=ARRAY[1,2,1]
                        WHERE work_date=%s AND scope_rev=%s""",(today-timedelta(days=1),"a"*64))
    old=read_at(today-timedelta(days=1))
    assert old["projected"]==1 and old["upstream_rows"] is old["upstream_distinct"] is None
    with a,a.cursor() as cur:
        cur.execute("""UPDATE wokker_schedule_snapshot SET expires_at=%s
                        WHERE work_date=%s AND scope_rev=%s""",(now-timedelta(minutes=1),today-timedelta(days=1),"a"*64))
    expired=read_at(today-timedelta(days=1))
    assert expired["state"]=="expired"
    assert expired["projected"] is expired["upstream_rows"] is expired["upstream_distinct"] is None


def test_cache_inventory_excludes_normalized_office_and_closed_points(connections, monkeypatch):
    """PostgreSQL btrim alone misses tabs and non-breaking spaces."""
    from routes import roster_cache_coverage as coverage

    a, b = connections
    scope = str(uuid4())
    with a, a.cursor() as cur:
        cur.execute("CREATE TABLE restaurants(key text PRIMARY KEY, name text, force_status text)")
        cur.execute("INSERT INTO wokker_iiko_budget(scope) VALUES (%s)", (scope,))
        for key, name, status in [
            ("alpha", "Активная точка", "open"), ("closed", "Закрытая", "closed"),
            ("admin", "\u00a0Офис\u00a0", "open"), ("\toffice", "Дирекция", "open"),
            ("blank", "\t", "open"), ("missing", None, None),
        ]:
            if name is not None:
                cur.execute("INSERT INTO restaurants VALUES (%s,%s,%s)", (key, name, status))
            cur.execute("INSERT INTO wokker_iiko_point_gate(budget_scope, point_key) VALUES (%s,%s)",
                        (scope, key))

    env = dict.fromkeys(coverage._FLAGS, "1")
    env["WOKKER_IIKO_ROSTER_OPERATION_SCOPE"] = scope
    settings = (env, date(2026, 1, 1), False, True)
    monkeypatch.setattr(coverage, "_not_before", 0)
    monkeypatch.setattr(coverage, "get_conn", lambda: b)
    monkeypatch.setattr(coverage, "_settings", lambda: settings)
    monkeypatch.setattr(coverage.roster, "enabled", lambda: True)
    result = coverage._measure(settings)
    assert result["state"] == "measured"
    assert (result["gate_points"], result["excluded_inactive_points"]) == (1, 5)
    today = datetime.fromisoformat(result["as_of"]).astimezone(ZoneInfo("Europe/Moscow")).date()
    assert [day["date"] for day in result["days"]] == [today.isoformat(), (today - timedelta(days=1)).isoformat()]
    for day in result["days"]:
        point, = day["points"]
        assert point["restaurant"] == "Активная точка"
        assert point["state"] == "mapping_unavailable" and point["projected"] is None
