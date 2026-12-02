"""Transactional register storage. No bank transfers are initiated here."""

import json
import hashlib
import os
from contextlib import contextmanager
from decimal import Decimal
from psycopg2.extras import RealDictCursor

from db import get_conn
from utils.payment_alignment import align_payment


class RegisterConflict(ValueError):
    pass


def active_policy():
    # Only an explicitly approved production configuration can enable this policy.
    return ("down_reference_v1"
            if os.getenv("WOKKER_PAYMENT_POLICY") == "down_reference_v1" else None)


@contextmanager
def locked_cursor():
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(814726, 2)")
        yield cursor


def _policy_state(cursor):
    cursor.execute("""
        SELECT paused,actor_id,reason,created_at FROM timesheet_payment_policy_holds
        ORDER BY id DESC LIMIT 1
    """)
    hold = cursor.fetchone()
    configured = active_policy()
    return {"configured": bool(configured), "hold": hold,
            "policy": configured if not hold or not hold["paused"] else None}


def policy_state():
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
        return _policy_state(cursor)


def set_policy_hold(actor, paused, reason):
    with locked_cursor() as cursor:
        state = _policy_state(cursor)
        if not paused and not state["configured"]:
            raise RegisterConflict("Сначала требуется утверждённая настройка финансовой политики")
        if paused != bool(state["hold"] and state["hold"]["paused"]):
            cursor.execute("""
                INSERT INTO timesheet_payment_policy_holds (paused,actor_id,reason)
                VALUES (%s,%s,%s)
            """, (paused,actor,reason))
        return _policy_state(cursor)


def _event(cursor, register_id, operation_id, action, actor, note=None, signature=None):
    cursor.execute("""
        INSERT INTO timesheet_payment_events(register_id,operation_id,action,actor_id,note,input_signature)
        VALUES (%s,%s,%s,%s,%s,%s)
    """, (register_id, operation_id, action, actor, note, signature))


def _existing_operation(cursor, operation_id, register_id, action, actor, signature):
    cursor.execute("""
        SELECT register_id,action,actor_id,input_signature FROM timesheet_payment_events WHERE operation_id=%s
    """, (operation_id,))
    prior = cursor.fetchone()
    if not prior:
        return False
    if (prior["register_id"], prior["action"], prior["actor_id"], prior["input_signature"]) != (register_id, action, actor, signature):
        raise RegisterConflict("Идентификатор операции уже использован")
    return True


def _read_register(cursor, register_id):
    cursor.execute("SELECT * FROM timesheet_payment_registers WHERE id=%s", (register_id,))
    register = cursor.fetchone()
    if not register:
        return None
    cursor.execute("""
        SELECT * FROM timesheet_payment_register_lines WHERE register_id=%s
        ORDER BY restaurant_key,month_start,user_id
    """, (register_id,))
    register["lines"] = cursor.fetchall()
    cursor.execute("SELECT * FROM timesheet_payment_events WHERE register_id=%s ORDER BY id",
                   (register_id,))
    register["events"] = cursor.fetchall()
    return register


def read_register(register_id):
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return _read_register(cursor, register_id)


def recent_registers():
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""
            SELECT r.*, COALESCE(SUM(l.amount),0) AS amount,
                SUM(l.requested) AS requested_total,COUNT(DISTINCT l.user_id) AS employee_count,
                c.name AS current_company_name,author.full_name AS creator_name,reviewer.full_name AS confirmer_name
            FROM timesheet_payment_registers r JOIN timesheet_payment_register_lines l ON l.register_id=r.id
            JOIN timesheet_payment_companies c ON c.id=r.company_id
            LEFT JOIN users author ON author.user_id=r.created_by
            LEFT JOIN users reviewer ON reviewer.user_id=r.confirmed_by
            GROUP BY r.id,c.name,author.full_name,reviewer.full_name ORDER BY r.id DESC LIMIT 200
        """)
        return cursor.fetchall()


def create_register(actor, request_id, company, planned_date, lines, expected_preview=None):
    with locked_cursor() as cursor:
        cursor.execute("SELECT * FROM timesheet_payment_registers WHERE request_id=%s", (request_id,))
        prior = cursor.fetchone()
        if prior:
            existing = _read_register(cursor, prior["id"])
            remembered = {(x["restaurant_key"], x["month_start"], x["user_id"], x["requested"])
                          for x in existing["lines"]}
            if (prior["created_by"], prior["company_id"], prior["planned_date"], remembered) != (
                    actor, company, planned_date, set(lines)):
                raise RegisterConflict("Идентификатор черновика уже использован")
            return existing
        if expected_preview is not None and _preview_register(cursor,company,planned_date,lines)["fingerprint"] != expected_preview:
            raise RegisterConflict("Остаток, ставка, коэффициент или финансовая политика изменились. Обновите предпросмотр.")
        cursor.execute("SELECT 1 FROM timesheet_payment_events WHERE operation_id=%s", (request_id,))
        if cursor.fetchone():
            raise RegisterConflict("Идентификатор черновика уже используется как операция")
        cursor.execute("""
            INSERT INTO timesheet_payment_registers(request_id,company_id,planned_date,created_by)
            SELECT %s,id,%s,%s FROM timesheet_payment_companies WHERE id=%s AND active
            RETURNING id
        """, (request_id, planned_date, actor, company))
        row = cursor.fetchone()
        if not row:
            raise RegisterConflict("Выберите активную компанию")
        register_id = row["id"]
        for restaurant, month, employee, amount in lines:
            cursor.execute("SELECT 1 FROM restaurants WHERE key=%s", (restaurant,))
            if not cursor.fetchone():
                raise RegisterConflict("Ресторан не найден")
            cursor.execute("""
                INSERT INTO timesheet_payment_register_lines(register_id,restaurant_key,month_start,user_id,requested)
                VALUES (%s,%s,%s,%s,%s)
            """, (register_id, restaurant, month, employee, amount))
        _event(cursor, register_id, request_id, "create", actor)
        return _read_register(cursor, register_id)


def _calculate_line(cursor, line):
    employee, month, restaurant = line["user_id"], line["month_start"], line["restaurant_key"]
    cursor.execute("""
        SELECT s.revision,s.full_name,s.total_salary,s.rate,
           (SELECT COALESCE(SUM(amount),0) FROM timesheet_payment_supplements x
             WHERE x.restaurant_key=s.restaurant_key AND x.month_start=s.month_start
               AND x.user_id=s.user_id AND x.state='approved') AS supplements,
           (SELECT COALESCE(SUM(l.amount),0) FROM timesheet_payment_register_lines l
            JOIN timesheet_payment_registers r ON r.id=l.register_id
            WHERE l.restaurant_key=s.restaurant_key AND l.month_start=s.month_start AND l.user_id=s.user_id
              AND r.state IN ('reserved','approved','confirmed')) +
           (SELECT COALESCE(SUM(h.amount),0) FROM timesheet_legacy_payout_periods h
            WHERE h.restaurant_key=s.restaurant_key AND h.month_start=s.month_start AND h.user_id=s.user_id) AS committed
        FROM timesheet_accrual_snapshots s JOIN timesheet_approvals a
          USING (restaurant_key,month_start,revision)
        WHERE s.restaurant_key=%s AND s.month_start=%s AND s.user_id=%s AND a.status='approved'
    """, (restaurant, month, employee))
    account = cursor.fetchone()
    if not account:
        raise RegisterConflict("Сначала требуется утверждённый снимок начислений")
    cursor.execute("""
        SELECT 1 FROM payments p WHERE p.user_id=%s AND p.status='approved' AND p.record_type='payout'
            AND (p.payment_date IS NULL OR p.payment_date >= %s)
            AND NOT EXISTS (SELECT 1 FROM timesheet_legacy_payout_periods h WHERE h.payment_id=p.id) LIMIT 1
    """, (employee, month))
    if cursor.fetchone():
        raise RegisterConflict("Требуется сверка ранее проведённых выплат сотрудника")
    debt = account["total_salary"] + account["supplements"] - account["committed"]
    try:
        plan = align_payment(debt, line["requested"], account["rate"], "down")
    except ValueError as exc:
        raise RegisterConflict("Сумма превышает доступный остаток или ставка недействительна") from exc
    if not plan.hours:
        raise RegisterConflict("Для выбранной суммы нет целого часа; остаток сохранён")
    return account, plan


def _fund_line(cursor, line):
    account, plan = _calculate_line(cursor,line)
    employee, month, restaurant = line["user_id"], line["month_start"], line["restaurant_key"]
    cursor.execute("""
        UPDATE timesheet_payment_register_lines SET revision=%s,employee_name=%s,approved_wages=%s,
           supplements=%s,hourly_rate=%s,whole_hours=%s,amount=%s,debt_after=%s
        WHERE register_id=%s AND restaurant_key=%s AND month_start=%s AND user_id=%s AND revision IS NULL
    """, (account["revision"], account["full_name"], account["total_salary"], account["supplements"],
          account["rate"], plan.hours, plan.hourly_amount, plan.debt,
          line["register_id"], restaurant, month, employee))
    if cursor.rowcount != 1:
        raise RegisterConflict("Строка уже зафиксирована")


def _preview_register(cursor, company, planned_date, lines):
    cursor.execute("""
        SELECT c.name,k.coefficient,k.effective_from FROM timesheet_payment_companies c
        JOIN LATERAL (SELECT coefficient,effective_from FROM timesheet_payment_coefficients
            WHERE company_id=c.id AND effective_from<=%s ORDER BY effective_from DESC LIMIT 1) k ON TRUE
        WHERE c.id=%s AND c.active
    """,(planned_date,company))
    coefficient=cursor.fetchone()
    if not coefficient:
        raise RegisterConflict("Нет действующего коэффициента активной компании")
    rows=[]
    for restaurant,month,employee,requested in sorted(lines):
        account,plan=_calculate_line(cursor,{"restaurant_key":restaurant,"month_start":month,
            "user_id":employee,"requested":requested})
        rows.append({"restaurant_key":restaurant,"month_start":month,"user_id":employee,
                     "employee_name":account["full_name"],"revision":account["revision"],
                     "approved_wages":account["total_salary"],"supplements":account["supplements"],
                     "hourly_rate":account["rate"],"available":account["total_salary"]+account["supplements"]-account["committed"],
                     "requested":requested,"whole_hours":plan.hours,"amount":plan.hourly_amount,"debt_after":plan.debt})
    result={"company_id":company,"company_name":coefficient["name"],"coefficient":coefficient["coefficient"],
            "effective_from":coefficient["effective_from"],"planned_date":planned_date,
            "policy":_policy_state(cursor)["policy"],"lines":rows}
    result["fingerprint"]=hashlib.sha256(json.dumps(result,default=str,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return result


def preview_register(company,planned_date,lines):
    # Same transaction lock and exact calculation as reservation, no writes.
    with locked_cursor() as cursor:
        return _preview_register(cursor,company,planned_date,lines)


def transition(actor, register_id, operation_id, action, *, today, note=None,
               actual_date=None, reference=None, amount=None):
    signature = json.dumps([note, actual_date, reference, amount], default=str, ensure_ascii=False)
    with locked_cursor() as cursor:
        if _existing_operation(cursor, operation_id, register_id, action, actor, signature):
            return _read_register(cursor, register_id)
        cursor.execute("SELECT * FROM timesheet_payment_registers WHERE id=%s FOR UPDATE", (register_id,))
        register = cursor.fetchone()
        states = {("draft","reserve"):"reserved", ("reserved","approve"):"approved",
                  ("approved","confirm"):"confirmed", ("draft","cancel"):"cancelled",
                  ("reserved","cancel"):"cancelled", ("approved","cancel"):"cancelled"}
        target = states.get((register["state"], action)) if register else None
        if not target:
            raise RegisterConflict("Переход недоступен для текущего статуса")
        policy = _policy_state(cursor)["policy"] if action != "cancel" else None
        if action != "cancel" and (not policy or (action != "reserve" and policy != register["policy"])):
            raise RegisterConflict("Рабочая финансовая политика отключена")
        if action == "reserve":
            cursor.execute("""
                SELECT c.name,k.coefficient,k.effective_from FROM timesheet_payment_companies c
                JOIN LATERAL (SELECT coefficient,effective_from FROM timesheet_payment_coefficients
                    WHERE company_id=c.id AND effective_from<=%s
                    ORDER BY effective_from DESC LIMIT 1) k ON TRUE
                WHERE c.id=%s AND c.active
            """, (register["planned_date"], register["company_id"]))
            coefficient = cursor.fetchone()
            if not coefficient:
                raise RegisterConflict("Нет действующего коэффициента активной компании")
            lines = _read_register(cursor, register_id)["lines"]
            for line in lines:
                _fund_line(cursor, line)
            cursor.execute("""
                UPDATE timesheet_payment_registers SET policy=%s,company_name=%s,coefficient=%s,coefficient_from=%s
                WHERE id=%s
            """, (policy, coefficient["name"], coefficient["coefficient"], coefficient["effective_from"], register_id))
        elif action == "approve":
            cursor.execute("UPDATE timesheet_payment_registers SET approved_by=%s WHERE id=%s", (actor, register_id))
        elif action == "confirm":
            lines = _read_register(cursor, register_id)["lines"]
            if (not lines or not actual_date or actual_date > today or not reference
                    or any(line["whole_hours"] * line["hourly_rate"] != line["amount"] for line in lines)
                    or sum((line["amount"] for line in lines), Decimal(0)) != amount):
                raise RegisterConflict("Сумма или дата фактической выплаты расходится с реестром")
            cursor.execute("SELECT 1 FROM timesheet_payment_registers WHERE external_reference=%s", (reference,))
            if cursor.fetchone():
                raise RegisterConflict("Внешняя операция уже подтверждена")
            cursor.execute("""
                UPDATE timesheet_payment_registers SET actual_date=%s,external_reference=%s,confirmed_by=%s WHERE id=%s
            """, (actual_date, reference, actor, register_id))
        elif not note:
            raise RegisterConflict("Укажите основание отмены")
        cursor.execute("UPDATE timesheet_payment_registers SET state=%s WHERE id=%s", (target, register_id))
        _event(cursor, register_id, operation_id, action, actor, note, signature)
        return _read_register(cursor, register_id)


def companies():
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""
            SELECT c.*,COALESCE(k.history,'[]'::json) history
            FROM timesheet_payment_companies c
            LEFT JOIN LATERAL (
                SELECT json_agg(json_build_object('from',effective_from,'coefficient',coefficient::text,
                                                'created_by',created_by,'created_at',created_at)
                                ORDER BY effective_from DESC) AS history
                FROM timesheet_payment_coefficients WHERE company_id=c.id
            ) k ON TRUE ORDER BY c.name,c.id
        """)
        return cursor.fetchall()


def _directory_event(cursor,kind,target,actor,before,after):
    cursor.execute("""
        INSERT INTO timesheet_directory_events(kind,target_id,actor_id,action,before_data,after_data)
        VALUES (%s,%s,%s,%s,%s::jsonb,%s::jsonb)
    """,(kind,str(target),actor,"edit" if before else "create",
          json.dumps(dict(before),default=str) if before else None,json.dumps(dict(after),default=str)))


def _unique_company(cursor,name,exclude=None):
    cursor.execute("""SELECT 1 FROM timesheet_payment_companies WHERE lower(btrim(name))=lower(btrim(%s))
                      AND (%s::bigint IS NULL OR id<>%s) LIMIT 1""",(name,exclude,exclude))
    if cursor.fetchone():
        raise RegisterConflict("Компания с таким названием уже существует")


def edit_company(actor,id,revision,name,tax_id,comment,active):
    with locked_cursor() as cursor:
        cursor.execute("SELECT * FROM timesheet_payment_companies WHERE id=%s FOR UPDATE",(id,))
        before=cursor.fetchone()
        if not before or before["revision"]!=revision:
            raise RegisterConflict("Компания изменена. Обновите список.")
        _unique_company(cursor,name,id)
        cursor.execute("""UPDATE timesheet_payment_companies SET name=%s,tax_id=%s,comment=%s,
                       active=%s,updated_by=%s,revision=revision+1 WHERE id=%s RETURNING *""",
                       (name,tax_id,comment,active,actor,id))
        _directory_event(cursor,"company",id,actor,before,cursor.fetchone())


def save_supplement_kind(actor,id,name,active,revision=None):
    with locked_cursor() as cursor:
        cursor.execute("SELECT * FROM timesheet_supplement_kinds WHERE id=%s FOR UPDATE",(id,))
        before=cursor.fetchone()
        if (revision is None and before) or (revision is not None and (not before or before["revision"]!=revision)):
            raise RegisterConflict("Вид выплаты изменён. Обновите список.")
        cursor.execute("SELECT 1 FROM timesheet_supplement_kinds WHERE lower(btrim(name))=lower(btrim(%s)) AND id<>%s",(name,id))
        if cursor.fetchone():
            raise RegisterConflict("Вид выплаты с таким названием уже существует")
        if before:
            cursor.execute("UPDATE timesheet_supplement_kinds SET name=%s,active=%s,revision=revision+1 WHERE id=%s RETURNING *",(name,active,id))
        else:
            cursor.execute("INSERT INTO timesheet_supplement_kinds(id,name,active) VALUES (%s,%s,%s) RETURNING *",(id,name,active))
        _directory_event(cursor,"supplement_kind",id,actor,before,cursor.fetchone())


def add_company(actor, name, effective, coefficient, tax_id=None, comment=""):
    with locked_cursor() as cursor:
        _unique_company(cursor,name)
        cursor.execute("""
            INSERT INTO timesheet_payment_companies(name,created_by,tax_id,comment,updated_by)
            VALUES (%s,%s,%s,%s,%s) RETURNING *
        """, (name,actor,tax_id,comment,actor))
        row=cursor.fetchone()
        company_id=row["id"]
        _directory_event(cursor,"company",company_id,actor,None,row)
        _add_coefficient(cursor, actor, company_id, effective, coefficient)
        return company_id


def _add_coefficient(cursor, actor, company_id, effective, coefficient):
    cursor.execute("""
        INSERT INTO timesheet_payment_coefficients(company_id,effective_from,coefficient,created_by)
        SELECT id,%s,%s,%s FROM timesheet_payment_companies WHERE id=%s AND active
        ON CONFLICT (company_id,effective_from) DO NOTHING
    """, (effective, coefficient, actor, company_id))
    if cursor.rowcount != 1:
        raise RegisterConflict("Компания отсутствует или коэффициент на эту дату уже зафиксирован")


def add_coefficient(actor, company_id, effective, coefficient):
    with locked_cursor() as cursor:
        _add_coefficient(cursor, actor, company_id, effective, coefficient)


# Do not reveal current or historical mystery guest identities to territorial managers.
def _supplement_employee(cursor, actor, restaurant, employee):
    cursor.execute("""
        SELECT u.user_id FROM users u JOIN restaurants r ON r.key=u.restaurant_key
        WHERE r.key=%s AND r.territory_manager_id=%s AND u.user_id=%s
          AND NOT COALESCE(u.is_fired,false)
          AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
          AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
        FOR SHARE OF u,r
    """, (restaurant,actor,employee))
    if not cursor.fetchone():
        raise RegisterConflict("Сотрудник вне зоны ответственности")


def _supplement_kind(cursor, kind):
    cursor.execute("SELECT name FROM timesheet_supplement_kinds WHERE id=%s AND active FOR SHARE",(kind,))
    row=cursor.fetchone()
    if not row:
        raise RegisterConflict("Выберите активный вид выплаты")
    return row["name"]


def _supplement_event(cursor, id, revision, action, actor, comment):
    cursor.execute("""
        INSERT INTO timesheet_supplement_events(supplement_id,revision,action,actor_id,comment,details)
        SELECT id,%s,%s,%s,%s,jsonb_build_object('restaurant_key',restaurant_key,
            'user_id',user_id,'month_start',month_start,'amount',amount,'kind',kind_name,
            'planned_date',planned_date,'reason',comment,'state',state)
        FROM timesheet_payment_supplements WHERE id=%s
    """,(revision,action,actor,comment,id))


def create_supplement(actor, request_id, restaurant, month, employee, amount, reason, kind="extra", planned=None):
    with locked_cursor() as cursor:
        _supplement_employee(cursor,actor,restaurant,employee)
        cursor.execute("""
            SELECT s.* FROM timesheet_payment_supplements s
            JOIN restaurants r ON r.key=s.restaurant_key
            WHERE s.request_id=%s AND r.territory_manager_id=%s
        """, (request_id, actor))
        prior = cursor.fetchone()
        if prior:
            if tuple(prior[k] for k in ("created_by","restaurant_key","month_start","user_id","amount","comment","kind_id","planned_date")) != (
                    actor, restaurant, month, employee, amount, reason,kind,planned):
                raise RegisterConflict("Идентификатор заявки уже использован")
            return prior["id"]
        kind_name=_supplement_kind(cursor,kind)
        cursor.execute("""
            INSERT INTO timesheet_payment_supplements(restaurant_key,month_start,user_id,amount,comment,
                created_by,request_id,state,kind_id,kind_name,planned_date)
            VALUES (%s,%s,%s,%s,%s,%s,%s,'draft',%s,%s,%s)
            ON CONFLICT (request_id) DO NOTHING RETURNING id
        """, (restaurant,month,employee,amount,reason,actor,request_id,kind,kind_name,planned))
        row=cursor.fetchone()
        if not row:
            raise RegisterConflict("Идентификатор заявки уже использован")
        _supplement_event(cursor,row["id"],0,"create",actor,reason)
        return row["id"]


def edit_supplement(actor,id,revision,restaurant,month,employee,amount,reason,kind,planned):
    with locked_cursor() as cursor:
        cursor.execute("""
            SELECT s.* FROM timesheet_payment_supplements s JOIN restaurants r ON r.key=s.restaurant_key
            WHERE s.id=%s AND r.territory_manager_id=%s FOR UPDATE OF s
        """,(id,actor))
        row=cursor.fetchone()
        if not row or row["revision"]!=revision or row["state"] not in ("draft","returned"):
            raise RegisterConflict("Заявка недоступна или изменена")
        _supplement_employee(cursor,actor,row["restaurant_key"],row["user_id"])
        _supplement_employee(cursor,actor,restaurant,employee)
        kind_name=_supplement_kind(cursor,kind)
        cursor.execute("""
            UPDATE timesheet_payment_supplements SET restaurant_key=%s,month_start=%s,user_id=%s,
                amount=%s,comment=%s,kind_id=%s,kind_name=%s,planned_date=%s,revision=revision+1
            WHERE id=%s
        """,(restaurant,month,employee,amount,reason,kind,kind_name,planned,id))
        _supplement_event(cursor,id,revision+1,"edit",actor,reason)


def submit_supplement(actor,id,revision,reason=""):
    with locked_cursor() as cursor:
        cursor.execute("""
            SELECT s.* FROM timesheet_payment_supplements s JOIN restaurants r ON r.key=s.restaurant_key
            WHERE s.id=%s AND r.territory_manager_id=%s FOR UPDATE OF s
        """,(id,actor))
        row=cursor.fetchone()
        if not row or row["revision"]!=revision or row["state"] not in ("draft","returned"):
            raise RegisterConflict("Заявка недоступна или изменена")
        _supplement_employee(cursor,actor,row["restaurant_key"],row["user_id"])
        _supplement_kind(cursor,row["kind_id"])
        cursor.execute("""
            UPDATE timesheet_payment_supplements SET state='pending',revision=revision+1,
                decided_by=NULL,decided_at=NULL,decision_reason=NULL WHERE id=%s
        """,(id,))
        _supplement_event(cursor,id,revision+1,"submit",actor,reason)


def decide_supplement(actor,supplement_id,decision,reason,revision):
    if decision not in ("approved","rejected","returned") or (decision!="approved" and not reason.strip()):
        raise RegisterConflict("Некорректное решение")
    with locked_cursor() as cursor:
        cursor.execute("""
            UPDATE timesheet_payment_supplements
            SET state=%s,decided_by=%s,decision_reason=%s,decided_at=now(),revision=revision+1
            WHERE id=%s AND state='pending' AND revision=%s
        """, (decision, actor, reason, supplement_id,revision))
        if cursor.rowcount != 1:
            raise RegisterConflict("Заявка уже рассмотрена либо изменена")
        _supplement_event(cursor,supplement_id,revision+1,decision,actor,reason)


def supplement_options(actor=None):
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SELECT id,name,active,revision FROM timesheet_supplement_kinds ORDER BY name,id")
        kinds=cursor.fetchall()
        employees=[]
        if actor is not None:
            cursor.execute("""
                SELECT u.user_id,u.full_name,u.restaurant_key FROM users u JOIN restaurants r ON r.key=u.restaurant_key
                WHERE r.territory_manager_id=%s AND NOT COALESCE(u.is_fired,false)
                  AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
                  AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                ORDER BY u.full_name,u.user_id
            """,(actor,))
            employees=cursor.fetchall()
        return {"kinds":kinds,"employees":employees}


def supplements(actor=None):
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""
            SELECT s.*,r.name AS restaurant_name,u.full_name,creator.full_name AS creator_name,
                COALESCE(events.history,'[]'::jsonb) AS history
            FROM timesheet_payment_supplements s JOIN restaurants r ON r.key=s.restaurant_key
            LEFT JOIN users u ON u.user_id=s.user_id
            LEFT JOIN users creator ON creator.user_id=s.created_by
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(jsonb_build_object('action',e.action,'comment',e.comment,
                    'created_at',e.created_at,'revision',e.revision,
                    'actor_name',CASE WHEN %s IS NULL THEN a.full_name
                        WHEN e.action IN ('create','edit','submit') THEN 'ТУ' ELSE 'HR' END)
                    ORDER BY e.revision) AS history
                FROM timesheet_supplement_events e LEFT JOIN users a ON a.user_id=e.actor_id
                WHERE e.supplement_id=s.id
            ) events ON TRUE
            WHERE (%s IS NULL OR (r.territory_manager_id=%s
                AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'
                AND lower(btrim(COALESCE(creator.position,'')))<>'тайный гость'
                AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id IN (s.user_id,s.created_by,s.decided_by))))
            ORDER BY s.id DESC LIMIT 200
        """, (actor,actor,actor))
        return cursor.fetchall()


def recent_accounts(month=None,company=None):
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""
            SELECT s.restaurant_key,s.restaurant_name,s.month_start,s.user_id,s.full_name,s.rate,
                s.worked_minutes,s.position,s.payment_type,COALESCE(r.territory_manager_id::text,'unassigned') AS territory_key,
                s.total_salary, COALESCE(x.extra,0) AS extra, COALESCE(f.reserved,0) AS reserved,
                (COALESCE(f.paid,0)+COALESCE(h.paid,0)) AS paid,
                s.total_salary+COALESCE(x.extra,0)-(COALESCE(f.paid,0)+COALESCE(h.paid,0)) AS debt,
                s.total_salary+COALESCE(x.extra,0)-COALESCE(f.reserved,0)-(COALESCE(f.paid,0)+COALESCE(h.paid,0)) AS available,
                EXISTS(SELECT 1 FROM payments p WHERE p.user_id=s.user_id AND p.status='approved'
                    AND p.record_type='payout' AND (p.payment_date IS NULL OR p.payment_date>=s.month_start)
                    AND NOT EXISTS (SELECT 1 FROM timesheet_legacy_payout_periods lp WHERE lp.payment_id=p.id)
                ) AS needs_reconciliation
            FROM timesheet_accrual_snapshots s JOIN timesheet_approvals a
                USING (restaurant_key,month_start,revision)
            LEFT JOIN restaurants r ON r.key=s.restaurant_key
            LEFT JOIN LATERAL (
                SELECT SUM(amount) extra FROM timesheet_payment_supplements
                WHERE restaurant_key=s.restaurant_key AND month_start=s.month_start AND user_id=s.user_id AND state='approved'
            ) x ON TRUE
            LEFT JOIN LATERAL (
                SELECT SUM(l.amount) FILTER (WHERE r.state IN ('reserved','approved')) reserved,
                       SUM(l.amount) FILTER (WHERE r.state='confirmed') paid
                FROM timesheet_payment_register_lines l JOIN timesheet_payment_registers r ON r.id=l.register_id
                WHERE l.restaurant_key=s.restaurant_key AND l.month_start=s.month_start AND l.user_id=s.user_id
            ) f ON TRUE
            LEFT JOIN LATERAL (
                SELECT SUM(amount) paid FROM timesheet_legacy_payout_periods
                WHERE restaurant_key=s.restaurant_key AND month_start=s.month_start AND user_id=s.user_id
            ) h ON TRUE
            WHERE a.status='approved' AND (%s::date IS NULL OR s.month_start=%s::date)
              AND (%s::bigint IS NULL OR EXISTS (
                  SELECT 1 FROM timesheet_payment_register_lines l
                  JOIN timesheet_payment_registers reg ON reg.id=l.register_id
                  WHERE l.restaurant_key=s.restaurant_key AND l.month_start=s.month_start
                    AND l.user_id=s.user_id AND reg.company_id=%s AND reg.state IN ('reserved','approved','confirmed')
              ))
            ORDER BY s.month_start DESC,s.restaurant_name,s.full_name,s.user_id
        """ + (" LIMIT 500" if month is None else ""), (month,month,company,company))
        return cursor.fetchall()

def account_payment_history(restaurant, month, employee):
    """Only movements attributable to this exact approved account, including historical payouts."""
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cursor.execute("""
            SELECT 1 FROM timesheet_accrual_snapshots s JOIN timesheet_approvals a
                USING (restaurant_key,month_start,revision)
            WHERE s.restaurant_key=%s AND s.month_start=%s AND s.user_id=%s AND a.status='approved'
        """, (restaurant, month, employee))
        if not cursor.fetchone():
            return None
        cursor.execute("""
            SELECT 'register' AS kind,r.id,r.state,r.company_name AS company,
                r.planned_date,r.actual_date,l.amount,l.whole_hours
            FROM timesheet_payment_register_lines l
            JOIN timesheet_payment_registers r ON r.id=l.register_id
            WHERE l.restaurant_key=%s AND l.month_start=%s AND l.user_id=%s
                AND r.state IN ('reserved','approved','confirmed','cancelled') AND l.amount IS NOT NULL
            UNION ALL
            SELECT 'legacy',h.payment_id,'confirmed',NULL,NULL,p.payment_date,h.amount,NULL
            FROM timesheet_legacy_payout_periods h JOIN payments p ON p.id=h.payment_id
            WHERE h.restaurant_key=%s AND h.month_start=%s AND h.user_id=%s
            ORDER BY actual_date DESC NULLS LAST,planned_date DESC NULLS LAST,kind,id DESC
        """, (restaurant, month, employee, restaurant, month, employee))
        return {"entries": cursor.fetchall()}


def legacy_period_queue(before):
    with get_conn() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""
            SELECT p.id,p.user_id,u.full_name,p.payment_date,p.amount,
                   h.restaurant_key,h.month_start,h.created_at,h.created_by,h.reason
            FROM payments p LEFT JOIN users u ON u.user_id=p.user_id
            LEFT JOIN timesheet_legacy_payout_periods h ON h.payment_id=p.id
            WHERE p.record_type='payout' AND p.status='approved' AND p.id<%s
            ORDER BY p.id DESC LIMIT 51
        """, (before,))
        rows = cursor.fetchall()
        return {"payments": rows[:50], "next_before": rows[49]["id"] if len(rows) > 50 else None}


def link_legacy_period(actor, payment, restaurant, month, reason):
    with locked_cursor() as cursor:
        cursor.execute("""
            INSERT INTO timesheet_legacy_payout_periods
                (payment_id,restaurant_key,month_start,revision,user_id,amount,created_by,reason)
            SELECT p.id,s.restaurant_key,s.month_start,s.revision,p.user_id,p.amount,%s,%s
            FROM payments p
            JOIN timesheet_accrual_snapshots s ON s.user_id=p.user_id
            JOIN timesheet_approvals a USING (restaurant_key,month_start,revision)
            WHERE p.id=%s AND p.status='approved' AND p.record_type='payout'
              AND p.amount>0 AND s.restaurant_key=%s AND s.month_start=%s AND a.status='approved'
              AND NOT EXISTS (
                SELECT 1 FROM timesheet_payment_register_lines l
                JOIN timesheet_payment_registers r ON r.id=l.register_id
                WHERE l.restaurant_key=s.restaurant_key AND l.month_start=s.month_start
                  AND l.user_id=p.user_id AND r.state IN ('reserved','approved')
              )
            ON CONFLICT (payment_id) DO NOTHING
        """, (actor, reason, payment, restaurant, month))
        if not cursor.rowcount:
            raise RegisterConflict("Нет утверждённых начислений, выплата уже сопоставлена или есть активный реестр")
