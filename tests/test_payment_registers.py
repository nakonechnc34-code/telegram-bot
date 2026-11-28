from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from uuid import uuid4
import os

from openpyxl import load_workbook
import psycopg2
import pytest

from routes.timesheet_payments import _make_excel
from utils import payment_registers as register


@pytest.fixture
def payout_database(monkeypatch):
    dsn = os.getenv("ATTENDANCE_TEST_DSN")
    if not dsn:
        pytest.skip("ATTENDANCE_TEST_DSN not configured")
    schema = "register_" + uuid4().hex
    migration = Path(__file__).resolve().parents[1] / "database/019_timesheet_payment_registers.sql"
    with psycopg2.connect(dsn) as connection, connection.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {schema}; SET LOCAL search_path TO {schema}")
        cur.execute("""
            CREATE TABLE restaurants(key TEXT PRIMARY KEY, name TEXT NOT NULL, territory_manager_id BIGINT);
            CREATE TABLE users(user_id BIGINT PRIMARY KEY, restaurant_key TEXT, is_fired BOOLEAN);
            CREATE TABLE payments(id INTEGER PRIMARY KEY, user_id BIGINT, amount NUMERIC(10,2), payment_date DATE, status TEXT, record_type TEXT);
            CREATE TABLE timesheet_approvals(restaurant_key TEXT,month_start DATE,revision INTEGER,status TEXT);
            CREATE TABLE timesheet_accrual_snapshots(restaurant_key TEXT,month_start DATE,revision INTEGER,user_id BIGINT,
              full_name TEXT,restaurant_name TEXT,rate NUMERIC,total_salary NUMERIC(18,2),
              PRIMARY KEY(restaurant_key,month_start,revision,user_id));
            INSERT INTO restaurants VALUES ('a','Restaurant A',22),('b','Restaurant B',23);
            INSERT INTO users VALUES (7,'a',false);
            INSERT INTO timesheet_approvals VALUES ('a','2026-11-01',1,'approved');
            INSERT INTO timesheet_accrual_snapshots VALUES ('a','2026-11-01',1,7,'=literal','Restaurant A',350,60725);
        """)
        for _ in range(2):
            cur.execute(migration.read_text(encoding="utf-8"))

    @contextmanager
    def connection():
        conn = psycopg2.connect(dsn, options=f"-c search_path={schema}")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    monkeypatch.setattr(register, "get_conn", connection)
    try:
        yield
    finally:
        with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(f"DROP SCHEMA {schema} CASCADE")


DAY = date(2026, 11, 28)
MONTH = DAY.replace(day=1)


def operation(id, action, *, actor=11, operation_id=None, **data):
    return register.transition(actor, id, operation_id or str(uuid4()), action, today=DAY, **data)


def draft(company, amount="62725", request_id=None):
    return register.create_register(11, request_id or str(uuid4()), company, DAY,
                                    [("a", MONTH, 7, Decimal(amount))])


def test_register_partials_idempotency_and_historical_parameters(payout_database, monkeypatch):
    monkeypatch.delenv("WOKKER_PAYMENT_POLICY", raising=False)
    company = register.add_company(11, "=literal", MONTH, Decimal("1.1250"))
    with pytest.raises(register.RegisterConflict, match="зоны"):
        register.create_supplement(23,str(uuid4()),"a",MONTH,7,Decimal(2000),"Scope check")
    supplement = register.create_supplement(22,str(uuid4()),"a",MONTH,7,Decimal(2000),"Work")
    register.decide_supplement(11,supplement,"approved","Verified")
    key = str(uuid4())
    first = draft(company,"30000",key)
    assert draft(company,"30000",key)["id"] == first["id"]
    with pytest.raises(register.RegisterConflict,match="идентификатор|Идентификатор"):
        draft(company,"30001",key)
    with pytest.raises(register.RegisterConflict,match="политика отключена"):
        operation(first["id"],"reserve")
    monkeypatch.setenv("WOKKER_PAYMENT_POLICY","down_reference_v1")
    reserved = operation(first["id"],"reserve")
    line = reserved["lines"][0]
    assert (line["whole_hours"],line["amount"],line["debt_after"]) == (85,Decimal("29750"),Decimal("32975"))
    assert line["supplements"] == Decimal("2000")
    # A later policy version must not change the reserved or confirmed calculation.
    register.add_coefficient(11,company,DAY,Decimal("1.25"))
    operation(first["id"],"approve")
    with pytest.raises(register.RegisterConflict,match="расходится"):
        operation(first["id"],"confirm",actual_date=DAY,reference="bank-1",amount=Decimal("29749.99"))
    replay_id = str(uuid4())
    confirmed = operation(first["id"],"confirm",operation_id=replay_id,actual_date=DAY,reference="bank-1",amount=Decimal("29750"))
    replay = operation(first["id"],"confirm",operation_id=replay_id,actual_date=DAY,reference="bank-1",amount=Decimal("29750"))
    assert confirmed["coefficient"] == Decimal("1.125")
    assert replay["events"] == confirmed["events"]
    with pytest.raises(register.RegisterConflict):
        operation(first["id"],"cancel",note="must not cancel confirmed")
    excel = load_workbook(BytesIO(_make_excel(confirmed)))
    assert excel["Выплаты часами"]["F2"].value == 85
    assert excel["Выплаты часами"]["B2"].data_type == "s"
    assert excel["Отчёт"]["B2"].data_type == "s"
    another = draft(company,"32975")
    second = operation(another["id"],"reserve")
    assert second["coefficient"] == Decimal("1.25")
    assert second["lines"][0]["debt_after"] == Decimal("75")
    operation(another["id"],"cancel",note="release")
    balance = register.recent_accounts()[0]
    assert balance["paid"] == Decimal("29750") and balance["reserved"] == 0
    assert balance["available"] == balance["debt"] == Decimal("32975")


def test_two_hr_cannot_reserve_or_confirm_twice(payout_database, monkeypatch):
    monkeypatch.setenv("WOKKER_PAYMENT_POLICY","down_reference_v1")
    company = register.add_company(11,"Company",MONTH,Decimal(1))
    ids = [draft(company,"60000")["id"] for _ in range(2)]

    def try_operation(id, action, actor, **fields):
        try:
            return operation(id,action,actor=actor,**fields)
        except register.RegisterConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as threads:
        a = threads.submit(try_operation, ids[0], "reserve", 11)
        b = threads.submit(try_operation, ids[1], "reserve", 12)
        winners = [result for result in (a.result(),b.result()) if result]
    assert len(winners) == 1
    winner = winners[0]
    operation(winner["id"],"approve")
    fields = {"actual_date":DAY,"reference":"bank-reference","amount":winner["lines"][0]["amount"]}
    with ThreadPoolExecutor(max_workers=2) as threads:
        a = threads.submit(try_operation,winner["id"],"confirm",11,**fields)
        b = threads.submit(try_operation,winner["id"],"confirm",12,**fields)
        winners = [result for result in (a.result(),b.result()) if result]
    assert len(winners) == 1
    assert sum(e["action"]=="confirm" for e in winners[0]["events"]) == 1
    assert register.recent_accounts()[0]["paid"] == fields["amount"]
