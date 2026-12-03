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

from psycopg2.extras import RealDictCursor
from routes import timesheet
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
            CREATE TABLE users(user_id BIGINT PRIMARY KEY, restaurant_key TEXT, is_fired BOOLEAN, full_name TEXT, position TEXT DEFAULT 'Cook');
            CREATE TABLE control_guest_identity_history(user_id BIGINT,full_name TEXT,login TEXT);
            CREATE TABLE payments(id INTEGER PRIMARY KEY, user_id BIGINT, amount NUMERIC(10,2), payment_date DATE, status TEXT, record_type TEXT);
            CREATE TABLE timesheet_approvals(restaurant_key TEXT,month_start DATE,revision INTEGER,status TEXT);
            CREATE TABLE timesheet_accrual_snapshots(restaurant_key TEXT,month_start DATE,revision INTEGER,user_id BIGINT,
              full_name TEXT,restaurant_name TEXT,rate NUMERIC,total_salary NUMERIC(18,2),
              worked_minutes INTEGER DEFAULT 10410,position TEXT DEFAULT 'Cook',payment_type TEXT DEFAULT 'hourly',
              PRIMARY KEY(restaurant_key,month_start,revision,user_id));
            INSERT INTO restaurants VALUES ('a','Restaurant A',22),('b','Restaurant B',23);
            INSERT INTO users(user_id,restaurant_key,is_fired,full_name) VALUES (7,'a',false,'Сотрудник');
            INSERT INTO timesheet_approvals VALUES ('a','2026-11-01',1,'approved');
            INSERT INTO timesheet_accrual_snapshots(restaurant_key,month_start,revision,user_id,full_name,restaurant_name,rate,total_salary) VALUES ('a','2026-11-01',1,7,'=literal','Restaurant A',350,60725);
        """)
        for _ in range(2):
            cur.execute(migration.read_text(encoding="utf-8"))
        cur.execute(migration.with_name("018_timesheet_kol.sql").read_text(encoding="utf-8"))
        for _ in range(2):
            cur.execute(migration.with_name("020_timesheet_legacy_payout_periods.sql").read_text(encoding="utf-8"))
            cur.execute(migration.with_name("022_timesheet_payment_policy_hold.sql").read_text(encoding="utf-8"))
            cur.execute(migration.with_name("025_timesheet_supplement_workflow.sql").read_text(encoding="utf-8"))
            cur.execute(migration.with_name("026_timesheet_finance_directories.sql").read_text(encoding="utf-8"))

    @contextmanager
    def connection():
        conn = psycopg2.connect(dsn, options=f"-c search_path={schema}")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    monkeypatch.setattr(register, "get_conn", connection)
    monkeypatch.setattr(timesheet, "get_conn", connection)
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
    register.submit_supplement(22,supplement,0)
    register.decide_supplement(11,supplement,"approved","Verified",1)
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
    standalone = load_workbook(BytesIO(_make_excel(confirmed, "Выплаты часами")))
    assert standalone.sheetnames == ["Выплаты часами"]
    assert standalone.active["F2"].value == 85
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

def test_corrected_obligations_preserve_confirmed_amount(payout_database, monkeypatch):
    monkeypatch.setenv("WOKKER_PAYMENT_POLICY", "down_reference_v1")
    company = register.add_company(11, "Компания", MONTH, Decimal("1"))
    payout_id = draft(company, "4200")["id"]
    operation(payout_id, "reserve")
    operation(payout_id, "approve")
    established = operation(payout_id, "confirm", actual_date=DAY, reference="bank", amount=Decimal(4200))
    with register.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            INSERT INTO timesheet_accrual_snapshots VALUES
                ('a','2026-11-01',2,7,'Сотрудник','Restaurant A',400,4199.99),
                ('a','2026-11-01',3,7,'Сотрудник','Restaurant A',400,4200)
        """)
        assert timesheet._approval_exceeds_corrected_obligations(cur, "a", MONTH, 2)
        assert not timesheet._approval_exceeds_corrected_obligations(cur, "a", MONTH, 3)
        assert timesheet._approval_exceeds_corrected_obligations(cur, "a", MONTH, 4)
    assert register.read_register(payout_id) == established


def test_kol_queue_requires_explicit_restaurant(payout_database):
    with register.get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO payments VALUES
                (1,7,10.50,'2026-11-10','approved','payout'),
                (2,7,20.15,NULL,'approved','payout'),
                (3,7,30.20,'2026-11-10','pending','payout')
        """)
    pending = timesheet._sync_unattributed_kol_payouts(2**31)
    assert [(row["id"], row["amount"]) for row in pending["payments"]] == [(1, Decimal("10.50"))]
    assert not timesheet._sync_unattributed_kol_payouts(1)["payments"]
    assert timesheet._sync_kol_attribute(11, "b", 1, "Подтверждено документом")
    assert not timesheet._sync_kol_attribute(11, "a", 1, "Перезапись")
    assert not timesheet._sync_unattributed_kol_payouts(2**31)["payments"]

def test_legacy_period_link_is_independent_and_reduces_payable_balance(payout_database, monkeypatch):
    monkeypatch.setenv("WOKKER_PAYMENT_POLICY", "down_reference_v1")
    with register.get_conn() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO payments VALUES (8,7,500.25,'2026-11-12','approved','payout')")
    company = register.add_company(11, "Компания", MONTH, Decimal(1))
    register_id = draft(company, "60225")["id"]
    assert timesheet._sync_kol_attribute(11, "b", 8, "Ресторан по банковским документам")
    assert register.recent_accounts()[0]["needs_reconciliation"]
    with pytest.raises(register.RegisterConflict, match="сверка"):
        operation(register_id, "reserve")
    with pytest.raises(register.RegisterConflict):
        register.link_legacy_period(11, 8, "b", MONTH, "Нет начислений")
    register.link_legacy_period(11, 8, "a", MONTH, "Период по расчётному листку")
    with pytest.raises(register.RegisterConflict):
        register.link_legacy_period(12, 8, "a", MONTH, "Попытка перезаписи")
    account = register.recent_accounts()[0]
    assert (account["paid"], account["debt"], account["available"]) == (Decimal("500.25"), Decimal("60224.75"), Decimal("60224.75"))
    assert not account["needs_reconciliation"]
    assert register.legacy_period_queue(2**31)["payments"][0]["created_by"] == 11
    with pytest.raises(register.RegisterConflict, match="превышает"):
        operation(register_id, "reserve")
    exact = draft(company, "60224.75")["id"]
    assert operation(exact, "reserve")["lines"][0]["debt_after"] == Decimal("24.75")
    with register.get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT restaurant_key FROM timesheet_kol_payment_locations WHERE payment_id=8")
        assert cur.fetchone() == ("b",)

def test_hr_hold_cannot_activate_unconfigured_policy(payout_database, monkeypatch):
    monkeypatch.delenv("WOKKER_PAYMENT_POLICY", raising=False)
    with pytest.raises(register.RegisterConflict):
        register.set_policy_hold(11, False, "Не утверждено")
    monkeypatch.setenv("WOKKER_PAYMENT_POLICY", "down_reference_v1")
    company = register.add_company(11, "Компания", MONTH, Decimal(1))
    payout = draft(company, "4200")["id"]
    assert register.set_policy_hold(11, True, "Сверка")["policy"] is None
    with pytest.raises(register.RegisterConflict, match="политика отключена"):
        operation(payout, "reserve")
    assert register.set_policy_hold(12, False, "Сверка завершена")["hold"]["actor_id"] == 12
    assert operation(payout, "reserve")["state"] == "reserved"
    reserved = register.read_register(payout)
    register.set_policy_hold(11, True, "Повторная сверка")
    with pytest.raises(register.RegisterConflict, match="политика отключена"):
        operation(payout, "approve")
    assert register.read_register(payout) == reserved
    register.set_policy_hold(12, False, "Сверка завершена")
    approved = operation(payout, "approve")
    register.set_policy_hold(11, True, "Банковская сверка")
    confirmation = {"actual_date": DAY, "reference": "held-bank-transfer", "amount": Decimal("4200")}
    operation_id = str(uuid4())
    with pytest.raises(register.RegisterConflict, match="политика отключена"):
        operation(payout, "confirm", operation_id=operation_id, **confirmation)
    assert register.read_register(payout) == approved
    account = register.recent_accounts(MONTH)[0]
    assert account["paid"] == 0 and account["reserved"] == Decimal("4200")
    register.set_policy_hold(12, False, "Банковская сверка завершена")
    confirmed = operation(payout, "confirm", operation_id=operation_id, **confirmation)
    assert confirmed["state"] == "confirmed"
    assert operation(payout, "confirm", operation_id=operation_id, **confirmation) == confirmed
    account = register.recent_accounts(MONTH)[0]
    assert account["paid"] == Decimal("4200") and account["reserved"] == 0



def test_cell_audit_tracks_committed_edits_and_restaurant_scope(payout_database):
    migration = Path(__file__).resolve().parents[1] / "database/021_timesheet_cell_edits.sql"
    day = date(2026, 11, 20)
    with register.get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE timesheet_records (user_id BIGINT, work_date DATE, hours NUMERIC,
                status TEXT, restaurant_key TEXT, start_time TIME, end_time TIME);
            INSERT INTO timesheet_records VALUES (7,'2026-11-20',2,'work','a','09:00','11:00');
        """)
        for _ in range(2):
            cur.execute(migration.read_text(encoding="utf-8"))
        cur.execute("SELECT set_config('wokker.timesheet_edit_actor','7',true), "
                    "set_config('wokker.timesheet_edit_reason','Исправлена смена',true)")
        cur.execute("UPDATE timesheet_records SET hours=3,end_time='12:00'")
        cur.execute("UPDATE timesheet_records SET hours=3")
        cur.execute("DELETE FROM timesheet_records")
    entries = timesheet._sync_cell_edit_history({"user_id":22}, 7, day, 2**63-1)["entries"]
    assert len(entries) == 2
    assert entries[0]["after_cell"] is None and entries[0]["before_cell"]["hours"] == 3
    assert entries[1]["before_cell"]["hours"] == 2
    assert entries[1]["after_cell"]["hours"] == 3
    assert entries[1]["reason"] == "Исправлена смена"
    assert entries[1]["actor_name"] == "Сотрудник"
    assert timesheet._sync_cell_edit_history({"user_id":23},7,day,2**63-1)["entries"] == []

def test_monthly_accounts_export_uses_exact_approved_snapshot(payout_database):
    from routes.timesheet_payments import _monthly_accounts_excel
    rows = register.recent_accounts(MONTH)
    assert len(rows) == 1
    assert rows[0]["worked_minutes"] == 10410
    assert rows[0]["territory_key"] == "22"
    assert register.recent_accounts(date(2026,10,1)) == []
    book = load_workbook(BytesIO(_monthly_accounts_excel(rows)))
    sheet = book.active
    assert sheet["A2"].data_type == "s" and sheet["A2"].value == "=literal"
    assert sheet["E2"].value == 173.5
    assert sheet["I2"].value == 60725
    assert sheet["L2"].value == 60725

def test_supplement_draft_return_revision_and_accounting(payout_database):
    request = str(uuid4())
    id = register.create_supplement(22,request,"a",MONTH,7,Decimal("100.01"),"Draft","bonus",DAY)
    assert register.create_supplement(22,request,"a",MONTH,7,Decimal("100.01"),"Draft","bonus",DAY) == id
    assert register.recent_accounts(MONTH)[0]["extra"] == 0
    with pytest.raises(register.RegisterConflict):
        register.decide_supplement(11,id,"approved","",0)
    with pytest.raises(register.RegisterConflict):
        register.submit_supplement(23,id,0)
    register.submit_supplement(22,id,0)
    with pytest.raises(register.RegisterConflict):
        register.edit_supplement(22,id,1,"a",MONTH,7,Decimal("200"),"Edit","bonus",DAY)
    register.decide_supplement(11,id,"returned","Correct",1)
    register.edit_supplement(22,id,2,"a",MONTH,7,Decimal("200.02"),"Corrected","bonus",DAY)
    with pytest.raises(register.RegisterConflict):
        register.submit_supplement(22,id,2)
    register.submit_supplement(22,id,3)
    assert register.recent_accounts(MONTH)[0]["extra"] == 0
    register.decide_supplement(11,id,"approved","",4)
    assert register.recent_accounts(MONTH)[0]["extra"] == Decimal("200.02")
    row=register.supplements(22)[0]
    assert [e["action"] for e in row["history"]] == ["create","submit","returned","edit","submit","approved"]
    assert register.supplements(23) == []
    with register.get_conn() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO control_guest_identity_history VALUES (7,'Сотрудник','old')")
    assert register.supplements(22) == []
    assert register.supplement_options(22)["employees"] == []
    with pytest.raises(register.RegisterConflict):
        register.create_supplement(22,str(uuid4()),"a",MONTH,7,Decimal(100),"Scope")

def test_register_preview_has_no_side_effect_and_rejects_changed_financial_data(payout_database,monkeypatch):
    company=register.add_company(11,"Preview",MONTH,Decimal("1.1250"))
    lines=[("a",MONTH,7,Decimal("1000.00"))]
    preview=register.preview_register(company,DAY,lines)
    assert preview["lines"][0]["whole_hours"] == 2
    assert preview["lines"][0]["amount"] == Decimal("700.00")
    assert register.recent_registers() == []
    assert register.recent_accounts(MONTH)[0]["reserved"] == 0
    register.add_coefficient(11,company,DAY,Decimal("1.2500"))
    with pytest.raises(register.RegisterConflict,match="Обновите предпросмотр"):
        register.create_register(11,str(uuid4()),company,DAY,lines,preview["fingerprint"])
    assert register.recent_registers() == []
    fresh=register.preview_register(company,DAY,lines)
    request_id=str(uuid4())
    draft=register.create_register(11,request_id,company,DAY,lines,fresh["fingerprint"])
    assert draft["state"] == "draft"
    assert register.recent_registers()[0]["employee_count"] == 1
    assert register.recent_accounts(MONTH)[0]["reserved"] == 0
    assert register.create_register(11,request_id,company,DAY,lines,fresh["fingerprint"])["id"] == draft["id"]

def test_finance_directory_revisions_and_historical_labels(payout_database):
    company=register.add_company(11,"Directory",MONTH,Decimal("1.1250"),"1234567890","Initial")
    with pytest.raises(register.RegisterConflict):
        register.add_company(11,"directory",MONTH,Decimal("1"))
    register.edit_company(11,company,0,"Renamed","1234567890","Updated",False)
    with pytest.raises(register.RegisterConflict):
        register.edit_company(11,company,0,"Stale",None,"",True)
    row=next(c for c in register.companies() if c["id"]==company)
    assert row["name"]=="Renamed" and not row["active"] and row["revision"]==1
    assert row["history"][0]["coefficient"]=="1.1250"
    register.save_supplement_kind(11,"custom","Test kind",True)
    id=register.create_supplement(22,str(uuid4()),"a",MONTH,7,Decimal("100"),"Reason","custom")
    register.save_supplement_kind(11,"custom","Changed kind",False,0)
    assert next(s for s in register.supplements() if s["id"]==id)["kind_name"]=="Test kind"
    with pytest.raises(register.RegisterConflict):
        register.create_supplement(22,str(uuid4()),"a",MONTH,7,Decimal("100"),"Reason","custom")
    with register.get_conn() as conn,conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM timesheet_directory_events")
        assert cur.fetchone()[0]==4


def test_account_payment_history_is_scoped_and_includes_legacy(payout_database, monkeypatch):
    monkeypatch.setenv("WOKKER_PAYMENT_POLICY", "down_reference_v1")
    company = register.add_company(11, "Компания", MONTH, Decimal("1"))
    with register.get_conn() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO payments VALUES (9,7,500.25,'2026-11-10','approved','payout')")
    register.link_legacy_period(11,9,"a",MONTH,"По документу")
    confirmed_id = draft(company,"4200")["id"]
    operation(confirmed_id,"reserve")
    operation(confirmed_id,"approve")
    operation(confirmed_id,"confirm",actual_date=DAY,reference="account-history",amount=Decimal("4200"))
    reserved_id = draft(company,"700")["id"]
    operation(reserved_id,"reserve")
    draft(company,"350")
    history = register.account_payment_history("a",MONTH,7)["entries"]
    assert {(r["kind"],r["id"],r["state"],r["amount"]) for r in history} == {
        ("register",confirmed_id,"confirmed",Decimal("4200")),
        ("register",reserved_id,"reserved",Decimal("700")),
        ("legacy",9,"confirmed",Decimal("500.25")),
    }
    assert register.account_payment_history("b",MONTH,7) is None
    assert register.account_payment_history("a",date(2026,10,1),7) is None
    assert register.account_payment_history("a",MONTH,8) is None
    operation(reserved_id,"cancel",note="Отмена")
    assert next(r for r in register.account_payment_history("a",MONTH,7)["entries"]
                if r["kind"]=="register" and r["id"]==reserved_id)["state"]=="cancelled"
    account=register.recent_accounts(MONTH)[0]
    assert account["paid"]==Decimal("4700.25") and account["reserved"]==0
