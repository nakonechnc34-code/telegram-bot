"""Disposable PostgreSQL integration tests for WOKKER scheduling."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import date, timedelta
import os
from pathlib import Path
from threading import Barrier
import uuid

import psycopg2
from psycopg2 import sql
import pytest

from utils import schedule_repository as store


MONDAY = date(2026, 12, 7)
MIGRATION = Path(__file__).resolve().parents[1] / "database" / "043_schedule.sql"


@pytest.fixture
def database(monkeypatch):
    dsn = os.getenv("SCHEDULE_TEST_DSN")
    if not dsn:
        pytest.skip("SCHEDULE_TEST_DSN not configured")
    params = psycopg2.extensions.parse_dsn(dsn)
    if params.get("host") not in ("127.0.0.1", "localhost", "::1") or params.get("dbname") != "attendance_test":
        pytest.fail("Schedule tests require local disposable attendance_test database")
    schema = "schedule_" + uuid.uuid4().hex

    @contextmanager
    def connect():
        with closing(psycopg2.connect(dsn, connect_timeout=5)) as conn:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
                    cur.execute("SET LOCAL lock_timeout='8s'")
                    cur.execute("SET LOCAL statement_timeout='15s'")
                yield conn

    with closing(psycopg2.connect(dsn)) as conn, conn, conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE users(user_id bigint PRIMARY KEY,position text,restaurant_key text,
                    is_admin boolean,is_super_admin boolean,is_fired boolean);
                CREATE TABLE restaurants(key text PRIMARY KEY,name text,territory_manager_id bigint,force_status text);
                CREATE TABLE positions(id integer PRIMARY KEY,name text,is_archived boolean);
                CREATE TABLE control_guest_identity_history(user_id bigint NOT NULL,full_name text NOT NULL,login text NOT NULL);
                INSERT INTO restaurants VALUES ('a','A',1,'open'),('b','B',2,'open'),
                    ('closed','C',1,'closed'),('office','Офис',1,'open');
                INSERT INTO users VALUES
                    (1,'Территориальный управляющий','a',true,false,false),
                    (2,'Территориальный управляющий','b',true,false,false),
                    (3,'HR','a',false,false,false),(4,'HR','a',true,true,false),
                    (5,'Жарщик','a',false,false,false),(6,'Жарщик','b',false,false,false),
                    (7,'Тайный гость','a',true,false,false),(8,'Жарщик','a',false,false,true),
                    (9,'Территориальный управляющий','a',true,false,true),
                    (10,'Холодный цех','a',false,false,false),
                    (11,'Руководитель проекта','b',false,false,false);
                INSERT INTO positions VALUES (1,'Жарщик',false),(2,'Холодный цех',false),
                    (3,'Тайный гость',false),(4,'Жарщик',true);
            """)
            cur.execute("""
                ALTER TABLE users ADD COLUMN full_name text NOT NULL DEFAULT 'Synthetic';
                ALTER TABLE restaurants ADD COLUMN sort integer NOT NULL DEFAULT 0;
                ALTER TABLE restaurants ADD COLUMN hours text;
                ALTER TABLE positions ADD COLUMN sort integer NOT NULL DEFAULT 0;
                CREATE TABLE sales_daily_plans(restaurant_key text,plan_date date,amount numeric);
                CREATE TABLE sales_records(restaurant_key text,sale_date date,total_amount numeric,extra_data jsonb);
            """)
            cur.execute(MIGRATION.read_text(encoding="utf-8"))
            cur.execute(MIGRATION.read_text(encoding="utf-8"))
            cur.execute("""INSERT INTO schedule_restaurant_settings(restaurant_key,fot_percent) VALUES ('a',18);
                           INSERT INTO schedule_restaurant_hours SELECT 'a',i,600,1380 FROM generate_series(0,6) i""")
        monkeypatch.setattr(store, "get_conn", connect)
        yield connect
    finally:
        with closing(psycopg2.connect(dsn)) as conn, conn, conn.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def shift(employee=5, role=1, start=600, end=1320):
    return {"employee_id": employee, "role_id": role, "start": start, "end": end, "breaks": []}


def query(database, statement, params=None):
    with database() as conn, conn.cursor() as cur:
        cur.execute(statement, params)
        return cur.fetchall()


def test_save_read_edit_and_history(database):
    assert [d["revision"] for d in store.read_week(1,"a",MONDAY)] == [0]*7
    first = store.save_day(1,"a",MONDAY,0,[shift()])
    assert first["revision"] == 1
    assert store.save_day(1,"a",MONDAY,1,[shift()])["revision"] == 1
    edited = store.save_day(1,"a",MONDAY,1,[shift(end=1380)])
    assert edited["revision"] == 2
    week = store.read_week(3,"a",MONDAY)
    assert week[0]["shifts"] == edited["shifts"]
    assert week[1]["revision"] == 0
    assert query(database,"SELECT revision FROM schedule_day_history ORDER BY revision") == [(1,),(2,)]


@pytest.mark.parametrize("actor,key",[(2,"a"),(5,"a"),(7,"a"),(9,"a"),(1,"b"),(1,"closed"),(1,"office")])
def test_read_write_scope(database,actor,key):
    with pytest.raises(store.ScheduleForbidden):
        store.read_week(actor,key,MONDAY)
    with pytest.raises(store.ScheduleForbidden):
        store.save_day(actor,key,MONDAY,0,[])


@pytest.mark.parametrize("actor",[3,4,11])
def test_network_operations_can_edit_schedules(database,actor):
    assert len(store.read_week(actor,"a",MONDAY)) == 7
    assert store.save_day(actor,"a",MONDAY,0,[shift()])["revision"] == 1


@pytest.mark.parametrize("bad",[shift(6),shift(7,3),shift(8),shift(5,2),shift(5,4)])
def test_invalid_directory(database,bad):
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(1,"a",MONDAY,0,[bad])
    assert query(database,"SELECT count(*) FROM schedule_days") == [(0,)]


def test_replay_conflict_and_no_lost_updates(database):
    barrier = Barrier(2)
    def write(end):
        barrier.wait(timeout=5)
        try:
            return store.save_day(1,"a",MONDAY,0,[shift(end=end)])["revision"]
        except store.ScheduleConflict:
            return 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        a,b = pool.submit(write,1320),pool.submit(write,1380)
        assert sorted([a.result(timeout=25),b.result(timeout=25)]) == [1,409]
    assert query(database,"SELECT count(*) FROM schedule_day_history") == [(1,)]


def test_history_failure_rolls_back_day(database):
    with database() as conn, conn.cursor() as cur:
        cur.execute("ALTER TABLE schedule_day_history ADD CHECK (revision <> 2)")
    store.save_day(1,"a",MONDAY,0,[shift()])
    with pytest.raises(psycopg2.errors.CheckViolation):
        store.save_day(1,"a",MONDAY,1,[shift(end=1380)])
    assert store.read_week(1,"a",MONDAY)[0]["revision"] == 1


def test_unstaffed_day_can_be_saved(database):
    assert store.save_day(1,"a",MONDAY,0,[])["revision"] == 1
    assert store.read_week(1,"a",MONDAY)[0]["shifts"] == []


def test_previous_restricted_identity_cannot_be_scheduled_or_overwritten(database):
    store.save_day(1,"a",MONDAY,0,[shift()])
    with database() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO control_guest_identity_history VALUES (5,'Synthetic','synthetic')")
    with pytest.raises(store.ScheduleConflict):
        store.save_day(1,"a",MONDAY,1,[])
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(1,"a",date(2026,12,8),0,[shift()])
    assert store.read_week(1,"a",MONDAY)[0]["revision"] == 1


def test_workspace_sales_forecast_and_weekly_fot(database):
    from utils import schedule_workspace as workspace
    from decimal import Decimal
    with database() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO sales_daily_plans
                       SELECT 'a', DATE '2026-12-07'+i, 100000 FROM generate_series(0,6) i;
                       INSERT INTO schedule_role_rules(position_id,hourly_rate,minimum_present)
                       VALUES (1,400,1),(2,350,1);
                       INSERT INTO sales_records VALUES
                       ('a','2026-11-16',6000,'{"opening_hour":10}'),
                       ('a','2026-11-23',9000,'{"opening_hour":10}'),
                       ('a','2026-11-30',12000,'{"opening_hour":10}'),
                       ('a','2026-11-16',600,'{"opening_hour":11}'),
                       ('a','2026-11-30',1200,'{"opening_hour":11}'),
                       ('a','2026-11-16',0,'{"opening_hour":12}'),
                       ('a','2026-11-30',1800,'{"opening_hour":12}'),
                       ('a','2026-11-16',0,'{"opening_hour":13,"iiko_hour_checks_contribution":1}'),
                       ('a','2026-11-30',1400,'{"opening_hour":13}'),
                       ('a','2026-11-30',0,'{"opening_hour":14}'),
                       ('a','2026-11-16',200,'{"opening_hour":15}'),
                       ('a','2026-11-16',-200,'{"opening_hour":15}'),
                       ('a','2026-11-30',-400,'{"opening_hour":16}'),
                       ('a','2026-11-09',99900,'{"opening_hour":14}'),
                       ('b','2026-11-30',99000,'{"opening_hour":10}'),
                       ('a','2026-12-07',99000,'{"opening_hour":10}');""")
    store.save_day(1,"a",MONDAY,0,[shift()])
    result = workspace.week(1,"a",MONDAY,today=date(2026,12,8))
    assert result["days"][0]["forecast"]["hours"][10] == Decimal("9000")
    assert result["days"][0]["plan"] == Decimal("100000")
    assert result["days"][0]["forecast"]["hours"][11:18] == [
        Decimal("900"), Decimal("1800"), Decimal("700"), None,
        Decimal("0"), Decimal("-400"), None,
    ]
    assert result["days"][0]["forecast"]["complete"] is True
    assert result["days"][1]["forecast"]["hours"][10] is None
    assert result["summary"]["budget"] == Decimal("126000")
    assert result["summary"]["scheduled_cost"] == Decimal("4800")
    assert {e["user_id"] for e in result["employees"]} == {5,10}
    assert workspace.restaurants(1,MONDAY)["restaurants"] == [
        {"key":"a","name":"A","saved_days":1}]
    assert {r["key"] for r in workspace.restaurants(3,MONDAY)["restaurants"]} == {"a","b"}
    with pytest.raises(store.ScheduleForbidden):
        workspace.week(1,"b",MONDAY)


def test_workspace_redacts_unavailable_assignments(database):
    from utils import schedule_workspace as workspace
    store.save_day(1,"a",MONDAY,0,[shift()])
    with database() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO control_guest_identity_history VALUES (5,'Synthetic','synthetic')")
    result = workspace.week(1,"a",MONDAY,today=MONDAY)
    assert result["days"][0]["shifts"] == []
    assert not result["days"][0]["can_edit"]
    assert result["summary"] is None
    assert 5 not in {e["user_id"] for e in result["employees"]}
    assert {"code":"unavailable_schedule_data","date":MONDAY.isoformat()} in result["warnings"]


def test_schedule_api_bearer_only_and_conflict(monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from routes import schedule
    auth = AsyncMock(return_value=({"user_id":1,"position":"Территориальный управляющий"},None))
    monkeypatch.setattr(schedule,"get_auth_user",auth)
    def request(headers,body):
        return SimpleNamespace(host="127.0.0.1",cookies={},headers=headers,content_length=10,json=AsyncMock(return_value=body))
    assert asyncio.run(schedule.restaurants(request({},{"monday":str(MONDAY)}))).status == 401
    auth.assert_not_called()
    headers = {"Authorization":"Bearer synthetic"}
    assert asyncio.run(schedule.restaurants(request(headers,{"monday":"bad"}))).status == 400
    monkeypatch.setattr(schedule,"_run",AsyncMock(side_effect=store.ScheduleConflict("Конфликт")))
    response = asyncio.run(schedule.save_day(request(headers,{"date":str(MONDAY),
        "restaurant_key":"a","revision":0,"shifts":[]})))
    assert response.status == 409
    assert json.loads(response.text)["error"] == "Конфликт"
    assert response.headers["Cache-Control"] == "no-store"
    monkeypatch.setattr(schedule,"_run",AsyncMock(side_effect=store.ScheduleForbidden()))
    assert asyncio.run(schedule.week(request(headers,{"monday":str(MONDAY),"restaurant_key":"b"}))).status == 403


def role_rule(position_id=1, rate="400.00", minimum=1):
    return {"position_id":position_id,"hourly_rate":rate,"min_shift_minutes":720,
            "max_shift_minutes":780,"minimum_present":minimum}


def restaurant_hours():
    return [{"weekday":i,"open_minute":600,"close_minute":1380} for i in range(7)]


def test_company_settings_version_and_history(database):
    from utils import schedule_settings as settings
    from decimal import Decimal
    assert settings.read(4)["company_revision"] == 0
    assert settings.save_company(4,0,[role_rule()]) == {"revision":1}
    assert settings.save_company(4,1,[role_rule()]) == {"revision":1}
    with pytest.raises(store.ScheduleConflict):
        settings.save_company(4,0,[role_rule(rate="450.00")])
    assert settings.save_company(4,1,[role_rule(rate="450.00")]) == {"revision":2}
    assert query(database,"SELECT hourly_rate FROM schedule_role_rules") == [(Decimal("450.00"),)]
    assert query(database,"SELECT revision FROM schedule_settings_history ORDER BY revision") == [(1,),(2,)]


@pytest.mark.parametrize("actor",[1,2,3,5,7,9,11])
def test_settings_are_privileged(database,actor):
    from utils import schedule_settings as settings
    with pytest.raises(store.ScheduleForbidden):
        settings.read(actor)
    with pytest.raises(store.ScheduleForbidden):
        settings.save_company(actor,0,[role_rule()])
    with pytest.raises(store.ScheduleForbidden):
        settings.save_restaurant(actor,"a",0,18,restaurant_hours())


def test_settings_reject_hidden_or_archived_role(database):
    from utils import schedule_settings as settings
    for pid in (3,4,99):
        with pytest.raises(store.ScheduleInvalid):
            settings.save_company(4,0,[role_rule(position_id=pid)])
    assert query(database,"SELECT count(*) FROM schedule_role_rules") == [(0,)]


def test_restaurant_settings_validation_and_revision(database):
    from utils import schedule_settings as settings
    assert settings.save_restaurant(4,"a",0,18,restaurant_hours()) == {"revision":0}
    assert settings.save_restaurant(4,"a",0,"19.25",restaurant_hours()) == {"revision":1}
    assert settings.read(4,"a")["restaurant"]["fot_percent"] == "19.25"
    with pytest.raises(store.ScheduleConflict):
        settings.save_restaurant(4,"a",0,20,restaurant_hours())
    with pytest.raises(store.ScheduleInvalid):
        settings.save_restaurant(4,"a",1,101,restaurant_hours())
    with pytest.raises(store.ScheduleInvalid):
        settings.save_restaurant(4,"a",1,20,restaurant_hours()[:6])
    with pytest.raises(store.ScheduleForbidden):
        settings.save_restaurant(4,"closed",0,20,restaurant_hours())
    assert query(database,"SELECT revision FROM schedule_settings_history") == [(1,)]


def test_overview_weekly_status_and_privacy(database):
    from utils import schedule_workspace as workspace
    from utils import schedule_settings as settings
    from decimal import Decimal
    from datetime import timedelta
    settings.save_company(4,0,[role_rule(),role_rule(2,"350.00")])
    settings.save_restaurant(4,"a",0,1,restaurant_hours())
    with database() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO sales_daily_plans
                       SELECT 'a', DATE '2026-12-07'+i, 100000 FROM generate_series(0,6) i""")
    assert workspace.overview(1,MONDAY)["restaurants"][0]["status"] == "not_created"
    for i in range(7):
        store.save_day(1,"a",MONDAY+timedelta(days=i),0,[shift(end=1380)])
    result = workspace.overview(1,MONDAY)["restaurants"]
    assert len(result)==1
    a=result[0]
    assert a["saved_days"]==7 and a["status"]=="needs_attention"
    assert a["fot"]["budget"]==Decimal("7000")
    assert a["fot"]["scheduled_cost"]==Decimal("36400")
    assert a["fot"]["difference"]==Decimal("29400")
    assert a["fot"]["complete"]
    assert any(w["code"]=="required_coverage" and w["role_id"]==2 for w in a["warnings"])
    assert all("employee_id" not in w for w in a["warnings"])
    assert {r["key"] for r in workspace.overview(4,MONDAY)["restaurants"]}=={"a","b"}
    assert workspace.overview(1,MONDAY+timedelta(days=7))["restaurants"][0]["status"]=="not_created"
    with pytest.raises(store.ScheduleForbidden):
        workspace.overview(7,MONDAY)


@pytest.mark.parametrize("position,owner,allowed,configures", [
    ("Территориальный управляющий", False, True, False),
    ("HR‑специалист", False, True, False),
    ("Руководитель проекта", False, True, False),
    ("Администратор", True, True, True),
    ("Администратор", False, False, False),
    ("Управляющий сменой", False, False, False),
    ("Сотрудник", False, False, False),
    ("Тайный гость", True, False, False),
])
def test_schedule_access_depends_on_position_not_admin_flag(position, owner, allowed, configures):
    from utils.schedule_access import schedule_allowed
    for admin in (False, True):
        user = {"position": position, "is_super_admin": owner, "is_admin": admin}
        assert schedule_allowed(user) is allowed
        assert schedule_allowed(user, "schedule.write") is allowed
        assert schedule_allowed(user, "schedule.configure") is configures
        assert not schedule_allowed({**user, "is_fired": True})


def test_legacy_schedule_rejects_mobile_edits_and_primary_portal_requires_cookie(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from routes import schedule, portal_launch

    auth = AsyncMock(return_value=({"user_id": 1, "is_super_admin": True}, None))
    run = AsyncMock()
    monkeypatch.setattr(schedule, "get_auth_user", auth)
    monkeypatch.setattr(schedule, "_run", run)
    headers = {"Authorization": "Bearer synthetic"}
    for primary, extra_headers in ((False, {"Sec-CH-UA-Mobile": "?1"}), (True, {})):
        monkeypatch.setattr(portal_launch, "_entry_active", lambda: primary)
        request = SimpleNamespace(host="127.0.0.1", cookies={}, headers={**headers, **extra_headers})
        for operation in (schedule.save_day, schedule.save_company_settings,
                          schedule.save_restaurant_settings, schedule.read_settings):
            assert asyncio.run(operation(request)).status == 403
    run.assert_not_called()


@pytest.mark.parametrize("status",["temporary_closed","temporarily_closed"," TEMPORARY_CLOSED "])
def test_temporary_closure_hides_point_and_stops_open_draft_without_erasing_history(database,status):
    from utils import schedule_workspace as workspace, schedule_settings as settings
    archived = date(2020,1,6)
    future = date(2099,1,5)
    store.save_day(1,"a",archived,0,[shift()])
    store.save_day(1,"a",future,0,[shift()])
    with database() as conn, conn.cursor() as cur:
        cur.execute("UPDATE restaurants SET force_status=%s WHERE key='a'",(status,))
    for actor in (1,3,4,11):
        for read in (workspace.restaurants, workspace.overview):
            assert "a" not in {r["key"] for r in read(actor,future)["restaurants"]}
        with pytest.raises(store.ScheduleForbidden):
            workspace.week(actor,"a",future)
        with pytest.raises(store.ScheduleForbidden):
            store.save_day(actor,"a",future,1,[])
        with pytest.raises(store.ScheduleForbidden):
            store.save_day(actor,"a",archived,1,[])
        past = workspace.week(actor,"a",archived)
        assert not past["can_edit"] and not any(d["can_edit"] for d in past["days"])
        assert past["days"][0]["shifts"] == [shift()]
    with pytest.raises(store.ScheduleForbidden):
        workspace.week(2,"a",archived)
    with pytest.raises(store.ScheduleForbidden):
        settings.save_restaurant(4,"a",0,20,restaurant_hours())
    assert query(database,"SELECT revision,shifts FROM schedule_day_history") == [(1,[shift()])]*2


def test_transfer_preserves_hidden_shifts_on_edit_and_rejects_stale_draft(database):
    from utils import schedule_workspace as workspace
    moved = shift()
    moved["breaks"] = [[720,750]]
    local = shift(10,2)
    store.save_day(1,"a",MONDAY,0,[moved,local])
    with database() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET restaurant_key='b' WHERE user_id=5")
    week = workspace.week(1,"a",MONDAY,today=MONDAY)
    day = week["days"][0]
    assert day["can_edit"] and day["has_transfers"] and day["shifts"] == [local]
    assert week["summary"] is None
    assert {e["user_id"] for e in week["employees"]} == {10}
    assert {"code":"transferred_schedule_data","date":MONDAY.isoformat()} in week["warnings"]
    for stale in (None, [], [5,10], [True]):
        with pytest.raises(store.ScheduleConflict):
            store.save_day(1,"a",MONDAY,1,[],stale)
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(1,"a",MONDAY,1,[shift(end=1380)],[10])
    edit = shift(10,2,end=1290)
    expected = {"revision":2,"shifts":[edit]}
    assert store.save_day(1,"a",MONDAY,1,[edit],[10]) == expected
    assert store.save_day(1,"a",MONDAY,2,[edit],[10]) == expected
    assert query(database,"SELECT revision,shifts FROM schedule_day_history ORDER BY revision") == [
        (1,[moved,local]), (2,[moved,edit])]
    with database() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET restaurant_key='a' WHERE user_id=5")
    with pytest.raises(store.ScheduleConflict):
        store.save_day(1,"a",MONDAY,2,[],[10])
    assert workspace.week(1,"a",MONDAY)["days"][0]["shifts"] == [moved,edit]


@pytest.mark.parametrize("change",[
    "UPDATE users SET is_fired=true WHERE user_id=5",
    "UPDATE users SET position='Холодный цех' WHERE user_id=5",
    "UPDATE users SET position='Тайный гость' WHERE user_id=5",
    "INSERT INTO control_guest_identity_history VALUES (5,'Synthetic','synthetic')",
    "UPDATE positions SET is_archived=true WHERE id=1",
    "UPDATE users SET restaurant_key=NULL WHERE user_id=5",
])
def test_transfer_never_unblocks_restricted_rows(database,change):
    from utils import schedule_workspace as workspace
    store.save_day(1,"a",MONDAY,0,[shift()])
    with database() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET restaurant_key='b' WHERE user_id=5")
        cur.execute(change)
    day = workspace.week(1,"a",MONDAY)["days"][0]
    assert not day["can_edit"] and not day["has_transfers"] and day["shifts"] == []
    with pytest.raises(store.ScheduleConflict):
        store.save_day(1,"a",MONDAY,1,[],[])
    assert query(database,"SELECT revision,shifts FROM schedule_days") == [(1,[shift()])]


def test_concurrent_edits_after_transfer_preserve_the_old_shift(database):
    store.save_day(1,"a",MONDAY,0,[shift()])
    with database() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET restaurant_key='b' WHERE user_id=5")
    barrier = Barrier(2)

    def write(end):
        barrier.wait(timeout=5)
        try:
            return store.save_day(1,"a",MONDAY,1,[shift(10,2,end=end)],[])["revision"]
        except store.ScheduleConflict:
            return 409

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write,[1320,1380])) == [2,409]
    rows = query(database,"SELECT shifts FROM schedule_day_history ORDER BY revision")
    assert len(rows)==2 and rows[0][0]==[shift()]
    assert rows[1][0] in ([shift(),shift(10,2)],[shift(),shift(10,2,end=1380)])


def test_publication_is_explicit_scoped_and_idempotent(database):
    day = query(database, "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date + 7")[0][0]
    draft = store.save_day(1, "a", day, 0, [shift()])
    assert query(database, "SELECT revision FROM schedule_day_publications") == []
    with pytest.raises(store.ScheduleForbidden):
        store.publish_day(2, "a", day, draft["revision"])
    with pytest.raises(store.ScheduleConflict):
        store.publish_day(1, "a", day, draft["revision"] + 1)
    assert store.publish_day(1, "a", day, 1) == {"revision": 1, "published": True}
    assert store.publish_day(1, "a", day, 1) == {"revision": 1, "published": False}
    assert store.save_day(1, "a", day, 1, [shift(end=1380)])["revision"] == 2
    assert query(database, "SELECT revision,shifts->0->>'end' FROM schedule_day_publications") == [(1, "1320")]
    assert store.publish_day(3, "a", day, 2) == {"revision": 2, "published": True}
    assert query(database, "SELECT revision,shifts->0->>'end' FROM schedule_day_publications ORDER BY revision") == [
        (1, "1320"), (2, "1380")]

@pytest.mark.parametrize("title,allowed", [
    ("Холодный цех", True), ("Горячий цех", True), ("Управляющий смены", True),
    ("Повар холодного цеха", True), ("Повар горячего цеха", True), ("Управляющий сменой", True),
    ("Жарщик", False), ("Управляющий смены стажёр", False), ("CAE", False), ("Сотрудник", False),
    ("Тайный гость", False), ("Аудитор", False), ("Территориальный управляющий", False),
    ("HR", False), ("Руководитель проекта", False), ("Суперадмин", False),
])
def test_mobile_week_is_exact_and_publication_gated(monkeypatch, title, allowed):
    from routes.mobile_week import candidate
    account = {"position": title, "restaurant_key": "a"}
    monkeypatch.delenv("WOKKER_SCHEDULE_PUBLICATION_START", raising=False)
    assert not candidate(account)
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-12-01")
    assert candidate(account) is allowed
    for bit in ("is_super_admin", "is_fired", "office_employee"):
        assert not candidate({**account, bit: True})


@pytest.mark.parametrize("title,expanded", [
    ("Холодный цех", False), ("Горячий цех", False), ("Управляющий смены", False),
    ("Сотрудник", True), ("Аудитор", True),
])
def test_mobile_week_clients_use_same_published_snapshot(database, monkeypatch, title, expanded):
    import asyncio
    import time
    from datetime import timedelta
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import mobile_week, portal_pilot, portal_session, wokker_native as native
    from routes.portal_original import retire_pilot_documents
    from utils import auth_helpers
    from utils.wokker_native_token import issue, session_key

    monkeypatch.setattr(mobile_week, "get_conn", database)
    monkeypatch.setattr(auth_helpers, "get_conn", database)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET", "ab" * 32)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ENABLED", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF", "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-12-10")
    monkeypatch.setenv("WOKKER_SCHEDULE_PERSONAL_ALL_STAFF", "1" if expanded else "0")
    sunday = date(2026, 12, 13)
    monkeypatch.setattr(mobile_week, "_today", lambda: sunday)
    cookie = "m." + "a" * 43
    desktop_cookie = "b" * 43
    token = issue(int(time.time()))
    bearer = {"Host": "wokkeruser.ru", "Authorization": "Bearer " + token}
    browser = {"Host": "wokkeruser.ru", "Cookie": portal_session.PORTAL_COOKIE_NAME + "=" + cookie}
    mobile_key = portal_session._session_db_key(cookie, portal_session._portal_secret())
    desktop = {"Host": "wokkeruser.ru", "Cookie": portal_session.PORTAL_COOKIE_NAME + "=" + desktop_cookie}
    desktop_key = portal_session._session_db_key(desktop_cookie, portal_session._portal_secret())
    native_key = session_key(token, bytes.fromhex("ab" * 32), int(time.time()))

    def change(sql, params=()):
        with database() as conn, conn.cursor() as cur:
            cur.execute(sql, params)

    change("""ALTER TABLE users ADD COLUMN login text DEFAULT 'emp01',
                ADD COLUMN office_employee boolean DEFAULT FALSE;
              CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint, last_used_at timestamptz);
              INSERT INTO web_sessions VALUES (%s,10,now()),(%s,10,now()),(%s,10,now());
              UPDATE positions SET name=%s WHERE id=2;
              UPDATE users SET position=%s WHERE user_id=10;
              INSERT INTO schedule_days(restaurant_key,work_date,revision,shifts) VALUES
                ('a','2026-12-13',4,'[{"employee_id":10,"role_id":2,"start":711,"end":843}]')""",
           (mobile_key, native_key, desktop_key, title, title))

    async def scenario():
        app = web.Application(middlewares=[retire_pilot_documents])
        portal_pilot.register_portal_pilot(app)
        native.register_wokker_native(app)
        async with TestClient(TestServer(app)) as client:
            async def get(prefix, headers, suffix="current", status=200):
                response = await client.get(prefix + "/personal-week/" + suffix, headers=headers)
                assert response.status == status
                assert response.headers["Cache-Control"] == "no-store"
                return await response.json()

            pwa = "/api/portal/mobile"
            desktop_prefix = "/api/portal/desktop"
            channels = [(pwa, browser), (native.PREFIX, bearer)]
            if expanded:
                channels.append((desktop_prefix, desktop))
            else:
                await get(desktop_prefix, desktop, status=404)
            for prefix, headers in channels:
                workspace_path = "/api/portal/workspace" if prefix == desktop_prefix else prefix + "/workspace"
                home = await (await client.get(workspace_path, headers=headers)).json()
                assert "personal_week" in home.get("connected_modules", home.get("modules"))
                assert all(d["shifts"] is None for d in (await get(prefix, headers))["days"])
                for key in ("user_id", "restaurant_key", "role_id", "date"):
                    await get(prefix, headers, "current?" + key + "=5", 400)
                await get(prefix, bearer if prefix == pwa else browser, status=401)
            change("""INSERT INTO schedule_day_publications(restaurant_key,work_date,revision,shifts) VALUES
                ('a','2026-12-09',1,'[{"employee_id":10,"role_id":2,"start":1,"end":555}]'),
                ('a','2026-12-10',1,'[]'),
                ('a','2026-12-11',1,'[{"employee_id":10,"role_id":2,"start":580,"end":980}]'),
                ('a','2026-12-11',2,'[]'),
                ('b','2026-12-12',1,'[{"employee_id":10,"role_id":2,"start":1,"end":555}]'),
                ('a','2026-12-13',1,'[{"employee_id":10,"role_id":2,"start":1,"end":555}]'),
                ('a','2026-12-13',2,'[{"employee_id":5,"role_id":2,"start":1,"end":555},
                                    {"employee_id":10,"role_id":1,"start":1,"end":555},
                                    {"employee_id":10,"role_id":2,"start":600,"end":780,"rate":555},
                                    {"employee_id":10,"role_id":2,"start":900,"end":1440}]'),
                ('a','2026-12-14',1,'[{"employee_id":10,"role_id":2,"start":600,"end":1200}]')""")
            for prefix, headers in channels:
                rows = [None, None, None, [], [], None, [[600,780],[900,1440]]]
                assert await get(prefix, headers) == {
                    "today": sunday.isoformat(), "restaurant": "A",
                    **({"position": title} if prefix != desktop_prefix else {}),
                    "days": [{"date": (MONDAY + timedelta(days=i)).isoformat(), "shifts": item}
                             for i, item in enumerate(rows)]}
                assert (await get(prefix, headers, "next"))["days"][0]["shifts"] == [[600,1200]]
            monkeypatch.setattr(mobile_week, "_today", lambda: sunday + timedelta(days=1))
            assert (await get(pwa, browser))["days"][0]["date"] == "2026-12-14"
            change("UPDATE users SET restaurant_key='b' WHERE user_id=10")
            assert (await get(native.PREFIX, bearer))["restaurant"] == "B"
            assert all(d["shifts"] is None for d in (await get(pwa, browser))["days"])
            for edit, undo in (
                ("UPDATE users SET position='Специалист по стандартам' WHERE user_id=10",
                 "UPDATE users SET position=(SELECT name FROM positions WHERE id=2) WHERE user_id=10"),
                ("UPDATE users SET office_employee=true WHERE user_id=10",
                 "UPDATE users SET office_employee=false WHERE user_id=10"),
                ("UPDATE positions SET is_archived=true WHERE id=2", "UPDATE positions SET is_archived=false WHERE id=2"),
                ("INSERT INTO positions SELECT 9,' '||name,false FROM positions WHERE id=2", "DELETE FROM positions WHERE id=9"),
                ("UPDATE restaurants SET force_status='temporary_closed'", "UPDATE restaurants SET force_status='open'"),
                ("INSERT INTO control_guest_identity_history VALUES (10,'Test','abc01')", "DELETE FROM control_guest_identity_history"),
            ):
                change(edit)
                for prefix, headers in channels:
                    await get(prefix, headers, status=403)
                change(undo)
            change("UPDATE users SET position='Тайный гость' WHERE user_id=10")
            for prefix, headers in channels:
                await get(prefix, headers, status=401)
            change("UPDATE users SET position=(SELECT name FROM positions WHERE id=2) WHERE user_id=10")
            monkeypatch.delenv("WOKKER_SCHEDULE_PUBLICATION_START")
            await get(pwa, browser, status=404)
            if expanded:
                await get(desktop_prefix, desktop, status=404)
            monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-12-10")
            change("DELETE FROM web_sessions")
            for prefix, headers in channels:
                await get(prefix, headers, status=401)
    asyncio.run(scenario())

def test_reopened_restaurant_reads_admin_hours_without_legacy_hours(database):
    from datetime import timedelta
    from utils import schedule_workspace as workspace, schedule_settings as settings
    today = query(database, "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date")[0][0]
    monday = today - timedelta(days=today.weekday())
    query(database, "UPDATE restaurants SET force_status='temporary_closed',hours='11:00–21:00' WHERE key='b' RETURNING key")
    assert "b" not in {r["key"] for r in workspace.overview(2,monday)["restaurants"]}
    with pytest.raises(store.ScheduleForbidden):
        workspace.week(2,"b",monday,today=today)
    query(database, "UPDATE restaurants SET force_status='open' WHERE key='b' RETURNING key")
    assert "b" in {r["key"] for r in workspace.overview(2,monday)["restaurants"]}
    shown=workspace.week(2,"b",monday,today=today)
    d=shown["days"][today.weekday()]
    assert (d["open"],d["close"],d["hours_source"],d["can_edit"]) == (660,1260,"directory",True)
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(2,"b",today,0,[shift(employee=6,start=600,end=1200)])
    assert store.save_day(2,"b",today,0,[shift(employee=6,start=660,end=1200)])["revision"] == 1
    assert settings.read(4,"b")["restaurant"]["hours"] == []
    assert settings.save_restaurant(4,"b",0,"18.50")["revision"] == 1
    assert settings.read(4,"b")["restaurant"]["hours"] == []
    with pytest.raises(store.ScheduleForbidden):
        settings.save_restaurant(2,"b",1,"19.00")


def test_weekday_admin_hours_drive_read_and_write(database):
    from datetime import timedelta
    from utils import schedule_workspace as workspace
    from utils.schedule_directory_hours import format_weekly_hours
    today = query(database, "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date")[0][0]
    monday = today - timedelta(days=today.weekday())
    if today.weekday() == 6:
        monday += timedelta(days=7)
    working = max(today, monday)
    closed = working + timedelta(days=1)
    week = [["10:00", "22:00"] for _ in range(7)]
    week[working.weekday()] = ["11:00", "21:00"]
    week[closed.weekday()] = None
    query(database, "UPDATE restaurants SET force_status='open',hours=%s WHERE key='b' RETURNING key",
          (format_weekly_hours(week),))
    days = workspace.week(2,"b",monday,today=today)["days"]
    day = days[working.weekday()]
    assert (day["open"],day["close"],day["can_edit"]) == (660,1260,True)
    day = days[closed.weekday()]
    assert (day["open"],day["close"],day["hours_source"],day["can_edit"]) == (None,None,"directory_closed",False)
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(2,"b",working,0,[shift(employee=6,start=600,end=1200)])
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(2,"b",closed,0,[shift(employee=6,start=660,end=1200)])
    # Preparation and closing work may fall outside public operating hours.
    assert (days[working.weekday()]["shift_open"],days[working.weekday()]["shift_close"]) == (630,1290)
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(2,"b",working,0,[shift(employee=6,start=629,end=1290)])
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(2,"b",working,0,[shift(employee=6,start=630,end=1291)])
    assert store.save_day(2,"b",working,0,[shift(employee=6,start=630,end=1290)])["revision"] == 1
    refreshed = workspace.week(2,"b",monday,today=today)["days"][working.weekday()]
    assert refreshed["can_edit"] and not refreshed["hours_conflict"]


def test_expanded_next_shift_uses_latest_publication_and_never_uses_draft(database, monkeypatch):
    from datetime import datetime
    from psycopg2.extras import RealDictCursor
    from zoneinfo import ZoneInfo
    from routes import mobile_week

    monkeypatch.setenv("WOKKER_SCHEDULE_PERSONAL_ALL_STAFF", "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-12-10")
    account = {"user_id": 5, "position": "Жарщик", "restaurant_key": "a"}
    now = datetime(2026, 12, 9, 8, 0, tzinfo=ZoneInfo("Europe/Moscow"))
    with database() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""INSERT INTO schedule_days(restaurant_key,work_date,revision,shifts) VALUES
            ('a','2026-12-09',1,'[{"employee_id":5,"role_id":1,"start":510,"end":770}]'),
            ('a','2026-12-10',1,'[{"employee_id":5,"role_id":1,"start":510,"end":770}]')""")
        assert mobile_week.next_published_shift(cur, account, now) is None
        cur.execute("""INSERT INTO schedule_day_publications(restaurant_key,work_date,revision,shifts) VALUES
            ('a','2026-12-09',1,'[{"employee_id":5,"role_id":1,"start":510,"end":770}]'),
            ('a','2026-12-10',1,'[{"employee_id":5,"role_id":1,"start":510,"end":770}]'),
            ('a','2026-12-10',2,'[]'),
            ('a','2026-12-11',1,'[{"employee_id":6,"role_id":1,"start":510,"end":770},
                                    {"employee_id":5,"role_id":2,"start":510,"end":770},
                                    {"employee_id":5,"role_id":1,"start":610,"end":880,"rate":555}]')""")
        assert dict(mobile_week.next_published_shift(cur, account, now)) == {
            "work_date": date(2026,12,11), "start":610, "stop":880, "restaurant":"A"}
        assert mobile_week.next_published_shift(cur, {**account,"position":"Специалист по стандартам"}, now) is None
        cur.execute("INSERT INTO control_guest_identity_history VALUES (5,'Synthetic','abc01')")
        assert mobile_week.next_published_shift(cur, account, now) is None
        monkeypatch.delenv("WOKKER_SCHEDULE_PUBLICATION_START")
        assert mobile_week.next_published_shift(cur, account, now) is None


def test_staff_schedule_notice_rechecks_current_personal_publication(database, monkeypatch):
    """Use the same isolated database and policy as the real mobile-week read."""
    from psycopg2.extras import RealDictCursor
    from routes import mobile_week, wokker_work_notifications as work
    from utils.wokker_notification_contract import restaurant_ref

    day = date(2026, 12, 20)
    monkeypatch.setattr(mobile_week, "_today", lambda: day)
    monkeypatch.setattr(work, "get_conn", database)
    monkeypatch.setattr(work, "home_access", lambda _: {"directory": True})
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-12-01")
    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE", "1")
    monkeypatch.setenv("WOKKER_WORK_PUSH_STAFF_DELIVERY", "1")

    def change(statement, args=()):
        with database() as conn, conn.cursor() as cur:
            cur.execute(statement, args)

    change("""ALTER TABLE users ADD COLUMN login text DEFAULT 'emp01',
                   ADD COLUMN office_employee boolean DEFAULT FALSE;
              CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint, last_used_at timestamptz);
              CREATE TABLE wokker_native_push_devices(session_key text,work_consent bool,
                      expires_at timestamptz,installed integer);
              CREATE TABLE wokker_notification_outbox(id bigint,kind text,occurrence text,
                      restaurant_key text, created_at timestamptz NOT NULL DEFAULT now());
              CREATE TABLE wokker_notification_deliveries(outbox_id bigint,user_id bigint,
                      expires_at timestamptz,state text,lease_until timestamptz);
              INSERT INTO web_sessions VALUES ('wk-fixture',10,now());
              INSERT INTO wokker_native_push_devices VALUES ('wk-fixture',true,now()+interval '1 hour',14);
              INSERT INTO wokker_notification_deliveries VALUES (19,10,now()+interval '1 hour','accepted',NULL);
              INSERT INTO schedule_days(restaurant_key,work_date,revision,shifts) VALUES ('a',%s,3,'[]');
              INSERT INTO wokker_notification_outbox (id,kind,occurrence,restaurant_key) VALUES (19,'schedule.published',%s,'a');
              INSERT INTO schedule_day_publications(restaurant_key,work_date,revision,shifts) VALUES
                 ('a',%s,1,'[{"employee_id":10,"role_id":2,"start":500,"end":600}]'),
                 ('a',%s,2,'[{"employee_id":5,"role_id":2,"start":100,"end":200},
                             {"employee_id":10,"role_id":1,"start":200,"end":300},
                             {"employee_id":10,"role_id":2,"start":600,"end":780}]')""",
           (day, f"pub:{restaurant_ref('a')}:{day}:2", day, day))

    assert work.read_staff_delivery("wk-fixture", 10) == {"notice": "19"}
    assert work.read_staff_delivery("wk-fixture", 10, 19) == {
        "notice": "19", "target": "personal_schedule", "day": day.isoformat(), "shifts": [[600, 780]]}
    for block, undo in (
        ("UPDATE users SET restaurant_key='b' WHERE user_id=10", "UPDATE users SET restaurant_key='a' WHERE user_id=10"),
        ("UPDATE users SET position='Бухгалтер' WHERE user_id=10", "UPDATE users SET position='Холодный цех' WHERE user_id=10"),
        ("UPDATE users SET office_employee=true WHERE user_id=10", "UPDATE users SET office_employee=false WHERE user_id=10"),
        ("INSERT INTO control_guest_identity_history VALUES (10,'Test','abc01')", "DELETE FROM control_guest_identity_history"),
        ("UPDATE positions SET is_archived=true WHERE id=2", "UPDATE positions SET is_archived=false WHERE id=2"),
        ("UPDATE wokker_native_push_devices SET work_consent=false", "UPDATE wokker_native_push_devices SET work_consent=true"),
    ):
        change(block)
        assert work.read_staff_delivery("wk-fixture", 10, 19) is None
        change(undo)
    change("""INSERT INTO schedule_day_publications(restaurant_key,work_date,revision,shifts)
              VALUES ('a',%s,3,'[{"employee_id":5,"role_id":2,"start":600,"end":780}]')""", (day,))
    assert work.read_staff_delivery("wk-fixture", 10, 19) is None
    with database() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM users WHERE user_id=10")
        assert mobile_week.read_published_day_notice(cur, cur.fetchone(), "wk-fixture", day, 3) is None


def _run_cross_fixture(database, monkeypatch):
    monkeypatch.setenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED","1")
    with database() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE restaurants SET territory_manager_id=1,
                       hours='Пн–Вс: 10:00–22:00' WHERE key='b';
                       ALTER TABLE users ADD COLUMN login text;
                       ALTER TABLE users ADD COLUMN office_employee boolean NOT NULL DEFAULT FALSE;
                       UPDATE users SET login='synthetic-'||user_id;
                       CREATE TABLE web_sessions(user_id bigint,token text,last_used_at timestamptz);
                       INSERT INTO web_sessions VALUES (1,'tu-test',NOW()),(5,'worker-test',NOW());
                       INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                         VALUES ('foreign','Other',2,'open');
                       INSERT INTO positions(id,name,is_archived) VALUES (9,'Специалист по стандартам',false);
                       INSERT INTO users(user_id,position,restaurant_key,login)
                         VALUES (12,'Жарщик','foreign','outside'),(13,'Специалист по стандартам','a','standards');
                       SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date""")
        today = cur.fetchone()[0]
    day = today-timedelta(days=today.weekday())+timedelta(days=7)
    # Pin only the local test date; never change server flags outside pytest.
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START",day.isoformat())
    monkeypatch.setenv("WOKKER_SCHEDULE_PERSONAL_ALL_STAFF","1")
    monkeypatch.setenv("WOKKER_SCHEDULE_SUPERVISOR_ROSTER","1")
    return today, day


def test_cross_assignment_preserves_profile_and_projects_published_only(database,monkeypatch):
    from routes import mobile_week,schedule_roster
    from utils import schedule_workspace
    today, day = _run_cross_fixture(database,monkeypatch)
    monkeypatch.setattr(mobile_week,"get_conn",database)
    monkeypatch.setattr(mobile_week,"_today",lambda:today)
    monkeypatch.setattr(schedule_roster,"get_conn",database)
    monkeypatch.setattr(schedule_roster,"_today",lambda:today)
    account = {"user_id":5,"login":"synthetic-5","position":"Жарщик","restaurant_key":"a"}
    supervisor = {"user_id":1,"position":"Территориальный управляющий"}
    with database() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET is_fired=false,is_super_admin=false WHERE user_id=5")

    for denied in (shift(12),shift(13),shift(5,9),shift(7,2),shift(8,2)):
        with pytest.raises(store.ScheduleInvalid):
            store.save_day(1,"b",day,0,[denied])
    proposed = {**shift(role=2,start=570,end=1350),"assignment_home":"foreign"}
    saved = store.save_day(1,"b",day,0,[proposed])
    assert saved["revision"] == 1 and saved["shifts"][0]["assignment_home"] == "a"
    ui = schedule_workspace.week(1,"b",day,today=today)
    assert ui["days"][0]["shifts"] == [shift(role=2,start=570,end=1350)]
    assert {5,6,10} <= {p["user_id"] for p in ui["assignment_staff"]}
    assert not {7,8,12,13} & {p["user_id"] for p in ui["assignment_staff"]}
    assert "assignments" not in mobile_week.read_week(account,"worker-test","next")["days"][0]
    assert store.publish_day(1,"b",day,1)["published"]
    row = mobile_week.read_week(account,"worker-test","next")["days"][0]
    assert row["shifts"] is None
    assert row["assignments"] == [{"restaurant":"B","position":"Холодный цех","start":570,"end":1350}]
    team = schedule_roster.week(supervisor,"tu-test","b","next")["days"][0]["shifts"]
    assert team == [{"employee":"Synthetic","position":"Холодный цех","start":570,"end":1350}]
    assert query(database,"SELECT position,restaurant_key FROM users WHERE user_id=5") == [("Жарщик","a")]


def test_cross_assignment_serializes_two_restaurants_on_first_write(database,monkeypatch):
    _, day = _run_cross_fixture(database,monkeypatch)
    barrier = Barrier(2)
    def write(key):
        barrier.wait(timeout=5)
        try:
            return store.save_day(1,key,day,0,[shift()])["revision"]
        except store.ScheduleConflict:
            return 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        a,b = pool.submit(write,"a"),pool.submit(write,"b")
        assert sorted([a.result(timeout=25),b.result(timeout=25)]) == [1,409]
    assert query(database,"SELECT count(*) FROM schedule_days") == [(1,)]


def test_outside_territory_assignment_stays_protected_for_destination_tu(database,monkeypatch):
    from utils import schedule_workspace
    today, day = _run_cross_fixture(database,monkeypatch)
    with database() as conn, conn.cursor() as cur:
        cur.execute("UPDATE restaurants SET territory_manager_id=2 WHERE key='b'")
    with pytest.raises(store.ScheduleInvalid):
        store.save_day(2,"b",day,0,[shift(5,2,start=570,end=1350)])
    revision = store.save_day(3,"b",day,0,[shift(5,2,start=570,end=1350)])["revision"]
    editor = schedule_workspace.week(2,"b",day,today=today)
    assert editor["days"][0]["shifts"] == [] and editor["days"][0]["has_transfers"]
    assert {u["user_id"] for u in editor["assignment_staff"]} == {6,12}
    with pytest.raises(store.ScheduleConflict):
        store.save_day(2,"b",day,revision,[shift(6,start=570,end=1350)])
    update = store.save_day(2,"b",day,revision,[shift(6,start=570,end=1350)],[])
    assert update["shifts"] == [shift(6,start=570,end=1350)]
    assert store.publish_day(2,"b",day,update["revision"])["published"]
    row = query(database,"SELECT shifts FROM schedule_day_publications WHERE restaurant_key='b'")
    assert row[0][0] == [
        {**shift(5,2,start=570,end=1350),"assignment_home":"a"},
        shift(6,start=570,end=1350),
    ]


def test_cross_assignment_cannot_overlap_a_still_published_shift(database,monkeypatch):
    _, day = _run_cross_fixture(database,monkeypatch)
    assert store.save_day(1,"a",day,0,[shift()])["revision"] == 1
    assert store.publish_day(1,"a",day,1)["published"]
    assert store.save_day(1,"a",day,1,[])["revision"] == 2
    with pytest.raises(store.ScheduleConflict,match="пересекающаяся"):
        store.save_day(1,"b",day,0,[shift()])
    assert store.publish_day(1,"a",day,2)["published"]
    assert store.save_day(1,"b",day,0,[shift()])["revision"] == 1


def test_admin_only_hours_do_not_disappear_after_midnight(database):
    from utils import schedule_workspace as workspace
    from utils.schedule_directory_hours import format_weekly_hours
    today = query(database, "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date")[0][0]
    day = today - timedelta(days=1)
    monday = day - timedelta(days=day.weekday())
    week_hours = [["10:00", "22:00"] for _ in range(7)]
    week_hours[day.weekday()] = ["11:00", "21:00"]
    query(database, "UPDATE restaurants SET hours=%s WHERE key='b' RETURNING key",
          (format_weekly_hours(week_hours),))
    original = shift(employee=6, start=630, end=1290)
    # The past-date save uses the same validated fallback as the workspace.
    assert store.save_day(2, "b", day, 0, [original])["revision"] == 1
    before = workspace.week(2, "b", monday, today=day)["days"][day.weekday()]
    after = workspace.week(2, "b", monday, today=today)["days"][day.weekday()]
    assert before["shifts"] == after["shifts"] == [original]
    assert (after["open"], after["close"], after["shift_open"], after["shift_close"]) == (660, 1260, 630, 1290)
    assert after["hours_source"] == "directory_history" and after["can_edit"] and not after["hours_conflict"]
    overview = workspace.overview(2, monday, today=today)["restaurants"][0]
    assert overview["key"] == "b" and overview["days"][day.weekday()]["saved"]
    assert not any(w["code"] == "missing_working_hours" and w["date"] == day.isoformat() for w in overview["warnings"])
    query(database, "UPDATE restaurants SET hours='12:00–20:00' WHERE key='b' RETURNING key")
    changed = workspace.week(2, "b", monday, today=today)["days"][day.weekday()]
    assert changed["shifts"] == [original] and changed["hours_conflict"] and not changed["can_edit"]
    with pytest.raises(store.ScheduleConflict):
        store.save_day(2, "b", day, 1, [])
    query(database, "UPDATE restaurants SET hours=NULL WHERE key='b' RETURNING key")
    missing = workspace.week(2, "b", monday, today=today)["days"][day.weekday()]
    assert missing["shifts"] == [original] and missing["open"] == 630 and missing["close"] == 1290
    assert missing["hours_conflict"] and not missing["can_edit"]
    assert store.read_week(2, "b", monday)[day.weekday()]["revision"] == 1


def test_fast_navigation_directory_is_scoped_in_same_workspace(database):
    from utils import schedule_workspace as workspace
    day = MONDAY
    store.save_day(1, "a", day, 0, [shift()])
    result = workspace.week(1, "a", day, include_navigation=True, today=day)
    assert result["restaurant"]["key"]=="a"
    assert result["navigation"]["restaurants"]==[{"key":"a","name":"A","saved_days":1}]
    assert "navigation" not in workspace.week(1,"a",day,today=day)
    with pytest.raises(store.ScheduleForbidden):
        workspace.week(1,"b",day,include_navigation=True,today=day)
    privileged=workspace.week(4,"a",day,include_navigation=True,today=day)
    assert {r["key"] for r in privileged["navigation"]["restaurants"]}=={"a","b"}
    for row in privileged["navigation"]["restaurants"]:
        assert set(row)=={"key","name","saved_days"}
