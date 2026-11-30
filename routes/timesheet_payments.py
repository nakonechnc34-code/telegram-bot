"""Authenticated API for the payment register and its accounting snapshots."""

import json
import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from aiohttp import web
from openpyxl import Workbook
from io import BytesIO

from db import _run
from routes.timesheet import _timesheet_user
from utils.auth_helpers import _is_hr_or_super, _is_hr_position, _is_tu, denied
from utils import payment_registers as store

routes = web.RouteTableDef()
PREFIX = "/api/timesheet/payment-registers"


def _identifier(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError
    return value


def _text(value, limit=255):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError
    return value.strip()


def _amount(value, places=2):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,9}(?:\.\d{1," + str(places) + r"})?", value):
        raise ValueError
    amount = Decimal(value)
    if not amount:
        raise ValueError
    return amount


def _month(value):
    month = date.fromisoformat(value)
    if month.day != 1:
        raise ValueError
    return month


def _uuid(value):
    return str(UUID(_text(value, 36)))


def _json(value, status=200):
    return web.json_response(value, status=status,
                             dumps=lambda data: json.dumps(data, default=str),
                             headers={"Cache-Control": "no-store"})


def _bad_input():
    return _json({"error": "Проверьте обязательные поля и форматы сумм и дат"}, 400)


def _finance_hr(user):
    return _is_hr_or_super(user) and _is_hr_position(user.get("position"))


@routes.get(PREFIX)
async def registers(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    return _json({"policy": (await _run(store.policy_state))["policy"], "can_approve": _finance_hr(user),
                  "registers": await _run(store.recent_registers)})


@routes.get(PREFIX + "/policy")
@routes.post(PREFIX + "/policy")
async def payment_policy(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    if request.method == "GET":
        return _json(await _run(store.policy_state))
    try:
        body = await request.json()
        paused = body["paused"]
        if type(paused) is not bool:
            raise ValueError
        return _json(await _run(store.set_policy_hold,user["user_id"],paused,_text(body["reason"],1000)))
    except store.RegisterConflict as exc:
        return _json({"error":str(exc)},409)
    except (KeyError, ValueError, TypeError):
        return _bad_input()


@routes.get(PREFIX + "/accounts")
async def accounts(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    if "month" not in request.query:
        return _json({"accounts": await _run(store.recent_accounts)})
    try:
        month = _month(request.query["month"])
        restaurant = request.query.get("restaurant", "")
        territory = request.query.get("territory", "")
        search = request.query.get("search", "").strip().casefold()
        sort = request.query.get("sort", "name")
        if len(restaurant)>255 or len(search)>200 or len(territory)>32 or sort not in ("name","amount","debt"):
            raise ValueError
        if territory and not re.fullmatch(r"(?:[0-9]{1,19}|unassigned)",territory):
            raise ValueError
    except (ValueError,TypeError):
        return _bad_input()
    rows = await _run(store.recent_accounts, month)
    rows = [row for row in rows if (not restaurant or row["restaurant_key"]==restaurant)
            and (not territory or row["territory_key"]==territory)
            and (not search or search in row["full_name"].casefold() or search==str(row["user_id"]))]
    rows.sort(key=lambda row: (-(row["total_salary"]+row["extra"]) if sort=="amount" else -row["debt"] if sort=="debt" else 0,
                               row["full_name"].casefold(),row["restaurant_key"],row["user_id"]))
    if request.query.get("format") == "xlsx":
        return web.Response(body=await _run(_monthly_accounts_excel,rows),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Cache-Control":"no-store","Content-Disposition":f'attachment; filename="accruals-{month:%Y-%m}.xlsx"'})
    return _json({"accounts": rows})


@routes.get(PREFIX + "/account-history")
async def account_history(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        employee = _identifier(int(request.query["user_id"]))
        restaurant = _text(request.query["restaurant"])
        month = _month(request.query["month"])
    except (KeyError, ValueError, TypeError, OverflowError):
        return _bad_input()
    result = await _run(store.account_payment_history, restaurant, month, employee)
    if result is None:
        return _json({"error": "Утверждённый счёт не найден"}, 404)
    return _json(result)


def _monthly_accounts_excel(rows):
    book = Workbook()
    sheet = book.active
    sheet.title = "Начисления"
    sheet.append(["Сотрудник","ID","Ресторан","Период","Часы HR","Ставка","За часы","Доплаты",
                  "Начислено","Выплачено","Резерв","Долг","Доступно","Статус"])
    for row in rows:
        status = ("Требуется сверка" if row["needs_reconciliation"] or row["debt"]<0 else
                  "Выплачено" if row["debt"]==0 else "Есть резерв" if row["reserved"]>0 else "Готово к выплате")
        sheet.append([row["full_name"],str(row["user_id"]),row["restaurant_name"],str(row["month_start"]),
                      row["worked_minutes"]/60,row["rate"],row["total_salary"],row["extra"],
                      row["total_salary"]+row["extra"],row["paid"],row["reserved"],row["debt"],row["available"],status])
        for column in (1,2,3,4,14):
            sheet.cell(sheet.max_row,column).data_type="s"
        for cell in sheet[sheet.max_row][4:13]:
            cell.number_format="0.00"
    sheet.freeze_panes="D2"
    sheet.auto_filter.ref=sheet.dimensions
    for cell in sheet[1]:
        sheet.column_dimensions[cell.column_letter].width=24 if cell.column in (1,3,14) else 15
    output=BytesIO()
    book.save(output)
    return output.getvalue()


@routes.get(PREFIX + "/legacy-periods")
async def legacy_periods(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        before = int(request.query.get("before", 2**31))
        if not 1 <= before <= 2**31:
            raise ValueError
    except ValueError:
        return _bad_input()
    return _json(await _run(store.legacy_period_queue, before))


@routes.post(PREFIX + "/legacy-periods")
async def assign_legacy_period(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        body = await request.json()
        payment_id = _identifier(body["payment_id"])
        if payment_id >= 2**31:
            raise ValueError
        await _run(store.link_legacy_period, user["user_id"], payment_id,
                   _text(body["restaurant_key"]), _month(body["month_start"]), _text(body["reason"], 1000))
    except store.RegisterConflict as exc:
        return _json({"error": str(exc)}, 409)
    except (KeyError, ValueError, TypeError):
        return _bad_input()
    return _json({"ok": True}, 201)


def _register_fields(body):
    inputs=body["lines"]
    if not isinstance(inputs,list) or not 1<=len(inputs)<=200:
        raise ValueError
    lines=[(_text(row["restaurant_key"]),_month(row["month_start"]),_identifier(row["user_id"]),
            _amount(row["amount"])) for row in inputs]
    if len({row[:3] for row in lines})!=len(lines):
        raise ValueError
    return _identifier(body["company_id"]),date.fromisoformat(body["planned_date"]),lines


@routes.post(PREFIX + "/preview")
async def preview_register(request):
    user,err=await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        fields=_register_fields(await request.json())
        return _json(await _run(store.preview_register,*fields))
    except store.RegisterConflict as exc:
        return _json({"error":str(exc)},409)
    except (KeyError,ValueError,TypeError,OverflowError):
        return _bad_input()


@routes.post(PREFIX)
async def create_register(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        body=await request.json()
        company,planned_date,lines=_register_fields(body)
        fingerprint=body.get("preview_fingerprint")
        if fingerprint is not None and (not isinstance(fingerprint,str) or not re.fullmatch(r"[a-f0-9]{64}",fingerprint)):
            raise ValueError
        result=await _run(store.create_register,user["user_id"],_uuid(body["request_id"]),
                          company,planned_date,lines,fingerprint)
    except store.RegisterConflict as exc:
        return _json({"error":str(exc)},409)
    except (KeyError,ValueError,TypeError,OverflowError):
        return _bad_input()
    return _json(result,201)


@routes.get(PREFIX + r"/{register_id:\d+}")
@routes.get(PREFIX + r"/{register_id:\d+}/excel")
async def register_details(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        register_id = _identifier(int(request.match_info["register_id"]))
    except ValueError:
        return _bad_input()
    result = await _run(store.read_register, register_id)
    if not result:
        return _json({"error": "Реестр не найден"}, 404)
    if not request.path.endswith("/excel"):
        return _json(result)
    if result["state"] not in ("approved", "confirmed"):
        return _json({"error": "Для выгрузки требуется утверждение HR"}, 409)
    if result["state"] == "approved" and result["policy"] != (await _run(store.policy_state))["policy"]:
        return _json({"error": "Рабочая финансовая политика отключена"}, 409)
    subset = request.query.get("sheet")
    sheets = {"hours": "Выплаты часами", "reconciliation": "Финансовая сверка"}
    if subset is not None and subset not in sheets:
        return _bad_input()
    filename = f"payment-register-{register_id}" + (f"-{subset}" if subset else "")
    output = await _run(_make_excel, result, sheets.get(subset))
    return web.Response(body=output, headers={
        "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "Content-Disposition": f'attachment; filename="{filename}.xlsx"',
        "Cache-Control": "no-store",
    })


def _make_excel(result, only_sheet=None):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Отчёт"
    sheet.append(["Реестр", "Компания", "Коэффициент (справочно)", "Дата выплаты", "Статус"])
    sheet.append([result["id"], result["company_name"], result["coefficient"],
                  result["actual_date"] or result["planned_date"], result["state"]])
    sheet["B2"].data_type = "s"
    hours = workbook.create_sheet("Выплаты часами")
    hours.append(["ID сотрудника", "Сотрудник", "Ресторан", "Период", "Ставка", "Целые часы", "Сумма"])
    check = workbook.create_sheet("Финансовая сверка")
    check.append(["ID сотрудника", "Ресторан", "Период", "Начислено", "Доплаты", "Запрошено", "Выплата", "Долг на дату резерва"])
    for line in result["lines"]:
        hours.append([line["user_id"],line["employee_name"],line["restaurant_key"],line["month_start"],
                      line["hourly_rate"],line["whole_hours"],line["amount"]])
        check.append([line["user_id"],line["restaurant_key"],line["month_start"],line["approved_wages"],
                      line["supplements"],line["requested"],line["amount"],line["debt_after"]])
        hours.cell(hours.max_row,2).data_type = "s"
        hours.cell(hours.max_row,3).data_type = "s"
        check.cell(check.max_row,2).data_type = "s"
    if only_sheet:
        for tab in list(workbook):
            if tab.title != only_sheet:
                workbook.remove(tab)
        workbook.active = 0
    for tab in workbook:
        tab.auto_filter.ref = tab.dimensions
        tab.freeze_panes = "A2"
        for column in tab.columns:
            tab.column_dimensions[column[0].column_letter].width = 24
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


@routes.post(PREFIX + r"/{register_id:\d+}/transition")
async def register_transition(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    try:
        body = await request.json()
        action = body["action"]
        if action not in ("reserve", "approve", "confirm", "cancel"):
            raise ValueError
        if action in ("approve","confirm") and not _finance_hr(user):
            return denied(403)
        register_id = _identifier(int(request.match_info["register_id"]))
        operation = _uuid(body["operation_id"])
        note = _text(body["reason"], 1000) if action == "cancel" else None
        actual, reference, amount = None, None, None
        if action == "confirm":
            actual = date.fromisoformat(body["actual_date"])
            reference, amount = _text(body["external_reference"], 150), _amount(body["amount"])

        def apply():
            return store.transition(user["user_id"], register_id, operation, action,
                                    today=datetime.now(ZoneInfo("Europe/Moscow")).date(), note=note,
                                    actual_date=actual, reference=reference, amount=amount)

        return _json(await _run(apply))
    except store.RegisterConflict as exc:
        return _json({"error": str(exc)}, 409)
    except (KeyError, ValueError, TypeError):
        return _bad_input()


@routes.get(PREFIX + "/companies")
@routes.post(PREFIX + "/companies")
@routes.post(PREFIX + r"/companies/{company_id:\d+}/coefficients")
@routes.post(PREFIX + r"/companies/{company_id:\d+}/edit")
async def companies(request):
    user, err = await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    if request.method == "GET":
        return _json({"companies": await _run(store.companies)})
    try:
        body = await request.json()
        if request.path.endswith("/edit"):
            company=_identifier(int(request.match_info["company_id"]))
            name,tax,comment=_company_metadata(body)
            if type(body["active"]) is not bool:
                raise ValueError
            await _run(store.edit_company,user["user_id"],company,_supplement_revision(body["revision"]),
                       name,tax,comment,body["active"])
            return _json({"id":company})
        day, coefficient = date.fromisoformat(body["effective_from"]), _amount(body["coefficient"], 4)
        if coefficient >= Decimal("1000000"):
            raise ValueError
        if "company_id" in request.match_info:
            company = _identifier(int(request.match_info["company_id"]))
            await _run(store.add_coefficient, user["user_id"], company, day, coefficient)
        else:
            name,tax,comment=_company_metadata(body)
            company = await _run(store.add_company,user["user_id"],name,day,coefficient,tax,comment)
        return _json({"id": company}, 201)
    except store.RegisterConflict as exc:
        return _json({"error": str(exc)}, 409)
    except (KeyError, ValueError, TypeError):
        return _bad_input()


def _company_metadata(body):
    tax=body.get("tax_id","")
    comment=body.get("comment","")
    if not isinstance(tax,str) or (tax and not re.fullmatch(r"[0-9]{10}|[0-9]{12}",tax)):
        raise ValueError
    if not isinstance(comment,str) or len(comment)>300:
        raise ValueError
    return _text(body["name"],150),tax or None,comment.strip()


@routes.get(PREFIX + "/supplement-kinds")
@routes.post(PREFIX + "/supplement-kinds")
@routes.post(PREFIX + "/supplement-kinds/{kind_id}/edit")
async def supplement_kinds(request):
    user,err=await _timesheet_user(request)
    if err or not _is_hr_or_super(user):
        return denied(err or 403)
    if request.method=="GET":
        return _json(await _run(store.supplement_options))
    try:
        body=await request.json()
        active=body["active"]
        if type(active) is not bool:
            raise ValueError
        editing="kind_id" in request.match_info
        id=_text(request.match_info["kind_id"],90) if editing else str(uuid4())
        revision=_supplement_revision(body["revision"]) if editing else None
        await _run(store.save_supplement_kind,user["user_id"],id,_text(body["name"],90),active,revision)
        return _json({"id":id})
    except store.RegisterConflict as exc:
        return _json({"error":str(exc)},409)
    except (KeyError,ValueError,TypeError):
        return _bad_input()


def _supplement_revision(value):
    if type(value) is not int or not 0 <= value < 2147483647:
        raise ValueError
    return value


def _supplement_fields(body):
    return (_text(body["restaurant_key"]),_month(body["month_start"]),_identifier(body["user_id"]),
            _amount(body["amount"]),_text(body["reason"],1000),_text(body["kind_id"],90),
            date.fromisoformat(body["planned_date"]) if body.get("planned_date") else None)


@routes.get(PREFIX + "/supplements")
@routes.post(PREFIX + "/supplements")
@routes.post(PREFIX + r"/supplements/{supplement_id:\d+}/decision")
@routes.post(PREFIX + r"/supplements/{supplement_id:\d+}/edit")
@routes.post(PREFIX + r"/supplements/{supplement_id:\d+}/submit")
async def supplements(request):
    user, err = await _timesheet_user(request)
    if err:
        return denied(err)
    tu = _is_tu(user) and not _is_hr_or_super(user)
    actor = user["user_id"]
    if request.method == "GET":
        scope = actor if tu else None
        return _json({"can_create":tu,"can_decide":_finance_hr(user),
                      "supplements":await _run(store.supplements,scope),
                      **await _run(store.supplement_options,scope)})
    try:
        body=await request.json()
        if "supplement_id" in request.match_info:
            id=_identifier(int(request.match_info["supplement_id"]))
            revision=_supplement_revision(body["revision"])
            if request.path.endswith("/decision"):
                if not _finance_hr(user):
                    return denied(403)
                decision=body["decision"]
                if decision not in ("approved","rejected","returned"):
                    raise ValueError
                reason=_text(body["reason"],1000) if decision!="approved" or body.get("reason") else ""
                await _run(store.decide_supplement,actor,id,decision,reason,revision)
            elif not tu:
                return denied(403)
            elif request.path.endswith("/edit"):
                await _run(store.edit_supplement,actor,id,revision,*_supplement_fields(body))
            else:
                reason=_text(body["reason"],1000) if body.get("reason") else ""
                await _run(store.submit_supplement,actor,id,revision,reason)
            return _json({"ok":True})
        if not tu:
            return denied(403)
        id=await _run(store.create_supplement,actor,_uuid(body["request_id"]),*_supplement_fields(body))
        return _json({"id":id},201)
    except store.RegisterConflict as exc:
        return _json({"error":str(exc)},409)
    except (KeyError,ValueError,TypeError,OverflowError):
        return _bad_input()
