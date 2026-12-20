from unittest.mock import MagicMock, patch

from routes.timesheet import _sync_preview_attendance


def preview(rows, allowed=True, employees=None):
    conn = MagicMock()
    cursor = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchall.side_effect = [
        employees if employees is not None else [{"user_id": 1, "personnel_number": "021", "restaurant_key": "a"}],
        [{"key": "a", "name": "A", "territory_manager_id": 1},
         {"key": "b", "name": "B", "territory_manager_id": 2}],
    ]
    with patch("routes.timesheet.get_conn", return_value=conn), \
         patch("routes.timesheet._restaurant_in_scope", return_value=allowed):
        result = _sync_preview_attendance({"user_id": 1}, rows)
    assert cursor.execute.call_count == 2
    assert all(call.args[0].strip().startswith("SELECT") for call in cursor.execute.call_args_list)
    return result


def test_preview_multiple_shifts():
    result = preview([
        ("2026-11-16", "021", "09:00-12:00", "A"),
        ("2026-11-16", "021", "11:00-13:00", "A"),
        ("2026-11-16", "021", "14:00-15:00", "B"),
    ])
    assert result["ok"]
    assert result["total_minutes"] == 300
    assert len(result["records"]) == 2
    assert result["records"][0]["personnel_number"] == "21"


def test_preview_cross_restaurant_overlap():
    result = preview([
        ("2026-11-16", "021", "09:00-12:00", "A"),
        ("2026-11-16", "021", "11:00-13:00", "B"),
    ])
    assert not result["ok"]
    assert result["total_minutes"] is None


def test_preview_denied_restaurant():
    result = preview([("2026-11-16", "021", "09:00-12:00", "A")], allowed=False)
    assert not result["ok"]
    assert not result["records"]


def test_preview_unknown_restaurant():
    result = preview([("2026-11-16", "021", "09:00-12:00", "Unknown")])
    assert not result["ok"]
    assert not result["records"]


def test_preview_night_shift():
    result = preview([("2026-11-16", "021", "22:00-06:00", "A")])
    assert result["ok"]
    assert result["total_minutes"] == 480


def test_preview_overlap_next_day():
    result = preview([
        ("2026-11-16", "021", "22:00-06:00", "A"),
        ("2026-11-17", "021", "05:00-09:00", "A"),
    ])
    assert not result["ok"]
    assert result["total_minutes"] is None


def test_preview_adjacent_night_shifts():
    result = preview([
        ("2026-11-16", "021", "22:00-06:00", "A"),
        ("2026-11-17", "021", "06:00-09:00", "B"),
    ])
    assert result["ok"]
    assert result["total_minutes"] == 660


def test_preview_absence_statuses():
    result = preview([
        ("2026-11-16", "021", "В", "A"),
        ("2026-11-17", "021", "Б", "A"),
        ("2026-11-18", "021", "Н", "A"),
    ])
    assert result["ok"]
    assert result["total_minutes"] == 0
    assert {r["status"] for r in result["records"]} == {"vacation", "sick", "absent"}


def test_preview_absence_work_conflict():
    result = preview([
        ("2026-11-16", "021", "В", "A"),
        ("2026-11-16", "021", "09:00-12:00", "B"),
    ])
    assert not result["ok"]
    assert result["total_minutes"] is None


def test_delete_attendance_denied_scope():
    from routes.timesheet import _sync_delete_attendance
    conn = MagicMock()
    cursor = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"key": "b", "territory_manager_id": 2}
    with patch("routes.timesheet.get_conn", return_value=conn), \
         patch("routes.timesheet._restaurant_in_scope", return_value=False):
        assert _sync_delete_attendance({"user_id": 1}, 42, "b") is None
    assert all(call.args[0].startswith("SELECT") for call in cursor.execute.call_args_list)


def test_delete_attendance_scoped_and_repeat():
    from routes.timesheet import _sync_delete_attendance
    conn = MagicMock()
    cursor = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"key": "a", "territory_manager_id": 1}
    with patch("routes.timesheet.get_conn", return_value=conn), \
         patch("routes.timesheet._restaurant_in_scope", return_value=True):
        for count in (3, 0):
            cursor.rowcount = count
            assert _sync_delete_attendance({"user_id": 1}, 42, "a") == count
    deletes = [call.args for call in cursor.execute.call_args_list if call.args[0].startswith("DELETE")]
    assert len(deletes) == 4
    for sql, params in deletes[::2]:
        assert "import_id = %s AND restaurant_key = %s" in sql
        assert params == (42, "a")
    for sql, params in deletes[1::2]:
        assert "NOT EXISTS" in sql
        assert params == (42,)
    assert all("timesheet_records" not in sql for sql, _ in deletes)


def test_saved_attendance_conflicts():
    from routes.timesheet import _attendance_saved_conflict
    cursor = MagicMock()
    record = {"user_id": 1, "personnel_number": "021", "date": "2026-11-17",
              "restaurant_key": "a", "shifts": ["05:00-09:00"]}
    saved = {"restaurant_key": "b", "work_date": "2026-11-16",
             "status": "work", "start_minute": 1320, "end_minute": 1800}
    cursor.fetchall.return_value = [saved]
    assert _attendance_saved_conflict(cursor, [record], {"021": 1})
    cursor.fetchall.return_value = [dict(saved, end_minute=1740)]
    assert not _attendance_saved_conflict(cursor, [record], {"021": 1})
    cursor.fetchall.return_value = [dict(saved, restaurant_key="a",
        work_date="2026-11-17", start_minute=300, end_minute=540)]
    assert not _attendance_saved_conflict(cursor, [record], {"021": 1})
    cursor.fetchall.return_value = [dict(saved, work_date="2026-11-17",
        status="sick", start_minute=None, end_minute=None)]
    assert _attendance_saved_conflict(cursor, [record], {"021": 1})


def test_excel_to_preview_preserves_minutes_and_personnel_number():
    from datetime import date
    from io import BytesIO
    from openpyxl import Workbook
    from routes.timesheet import _parse_excel_rows

    wb = Workbook()
    ws = wb.active
    ws.append(["Отчёт посещаемости"])
    ws.append(["Табельный номер", "Ресторан", date(2026, 11, 16), date(2026, 11, 17)])
    ws.append(["021", "A", "09:05-12:20", "22:10-06:05"])
    ws.append([None, "A", "11:50-13:10", None])
    ws.append([None, "B", "14:00-14:35", None])
    buf = BytesIO()
    wb.save(buf)
    rows = _parse_excel_rows(buf.getvalue())
    assert len(rows) == 4
    assert all(row[1] == "021" for row in rows)
    result = preview(rows)
    assert result["ok"]
    assert result["total_minutes"] == 755
    assert sorted(record["minutes"] for record in result["records"]) == [35, 245, 475]

def test_preview_numeric_aliases_merge():
    result = preview([("2026-11-16", "21", "09:00-12:00", "A"),
                      ("2026-11-16", "0021", "11:00-13:00", "A")])
    assert result["ok"]
    assert result["total_minutes"] == 240
    assert len(result["records"]) == 1


def test_preview_ambiguous_numeric_aliases_rejected():
    result = preview([("2026-11-16", "021", "09:00-12:00", "A")],
                     employees=[{"user_id": 1, "personnel_number": "021", "restaurant_key": "a"},
                                {"user_id": 2, "personnel_number": "21", "restaurant_key": "a"}])
    assert not result["ok"]
    assert not result["records"]
    assert "021" in result["errors"][0]
    assert "неоднозначен" in result["errors"][0]


def test_matching_errors_are_grouped_by_employee_and_restaurant():
    result = preview([("2026-11-16", "9181", "10:03-21:59", "A"),
                      ("2026-11-17", "9181", "9:59-21:59", "A")])
    assert not result["ok"]
    assert result["error_count"] == 1
    assert "не найден" in result["errors"][0]


def test_restaurant_name_normalization():
    from routes.timesheet import _attendance_restaurant_name
    assert _attendance_restaurant_name("  Белая   дача ") == _attendance_restaurant_name("БЕЛАЯ ДАЧА")


def test_manual_mapping_permissions_and_validation():
    import pytest
    from routes.timesheet import _apply_attendance_mapping
    rows = [("2026-11-16", "9181", "09:00-12:00", "Белая дача")]
    mapping = {"employees": {"9181": "021"}, "restaurants": {"Белая дача": "A"}}
    with patch("routes.timesheet._is_hr_or_super", return_value=False):
        with pytest.raises(PermissionError):
            _apply_attendance_mapping({"user_id": 1}, rows, mapping)
    with patch("routes.timesheet._is_hr_or_super", return_value=True):
        mapped = _apply_attendance_mapping({"user_id": 1}, rows, mapping)
        assert mapped == [("2026-11-16", "021", "09:00-12:00", "A")]
        assert preview(mapped)["total_minutes"] == 180
        for invalid in [{"employees": {"missing": "021"}}, {"restaurants": {"Белая дача": 1}}, {"extra": {}}, {"employees": []}]:
            with pytest.raises(ValueError):
                _apply_attendance_mapping({"user_id": 1}, rows, invalid)


def test_manual_mapping_unknown_target_still_blocks_save():
    from routes.timesheet import _apply_attendance_mapping
    rows = [("2026-11-16", "9181", "09:00-12:00", "A")]
    with patch("routes.timesheet._is_hr_or_super", return_value=True):
        mapped = _apply_attendance_mapping({"user_id": 1}, rows, {"employees": {"9181": "999"}})
    assert not preview(mapped)["ok"]


def test_http_manual_mapping():
    import asyncio
    import json
    from aiohttp import web, FormData
    from aiohttp.test_utils import TestClient, TestServer
    from unittest.mock import AsyncMock
    from routes.timesheet import handle_import_attendance

    async def scenario():
        app = web.Application()
        for endpoint in ("preview", "stage"):
            app.router.add_post("/api/timesheet/import_attendance/" + endpoint, handle_import_attendance)
        rows = [("2026-11-16", "9181", "09:00-12:00", "A")]
        async def run(fn, *args):
            if fn.__name__ == "_parse_excel_rows":
                return rows
            if fn.__name__ == "_load_saved_attendance_mapping":
                return []
            assert args[1][0][1] == ("personnel_number", "021", "9181")
            return {"ok": True}
        async with TestClient(TestServer(app)) as client:
            for endpoint in ("preview", "stage"):
                for allowed, payload, expected in [
                    (False, {"employees": {"9181": "021"}}, 403),
                    (True, [], 400),
                    (True, None, 400),
                    (True, {"employees": {"absent": "021"}}, 400),
                    (True, {"employees": {"9181": "021"}}, 200),
                ]:
                    data = FormData()
                    data.add_field("file", b"fixture", filename="test.xlsx")
                    data.add_field("mapping", json.dumps(payload))
                    with patch("routes.timesheet._timesheet_user", new=AsyncMock(return_value=({"user_id": 1}, None))), \
                         patch("routes.timesheet._require_timesheet_access"), \
                         patch("routes.timesheet._is_hr_or_super", return_value=allowed), \
                         patch("routes.timesheet._is_tu", return_value=not allowed), \
                         patch("routes.timesheet._run", side_effect=run):
                        response = await client.post("/api/timesheet/import_attendance/" + endpoint, data=data)
                        assert response.status == expected
                        await response.read()
    asyncio.run(scenario())


def test_http_excel_import_rejects_invalid_upload_forms():
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from unittest.mock import AsyncMock
    from routes.timesheet import handle_import_attendance

    async def scenario():
        app = web.Application()
        path = "/api/timesheet/import_attendance/{phase}"
        app.router.add_post(path, handle_import_attendance)
        async with TestClient(TestServer(app)) as client:
            for phase in ("preview", "stage"):
                url = path.format(phase=phase)
                response = await client.post(url, json={})
                assert response.status == 400
                assert (await response.json())["error"] == "Загрузите Excel через форму выбора файла"
                for content_type in ("multipart/form-data", "multipart/form-data; boundary=attendance"):
                    response = await client.post(
                        url, data=b"incomplete form", headers={"Content-Type": content_type}
                    )
                    assert response.status == 400
                    assert (await response.json())["error"] == "Не удалось прочитать форму загрузки Excel"

    with patch("routes.timesheet._timesheet_user", new=AsyncMock(return_value=({"user_id": 1}, None))), \
         patch("routes.timesheet._require_timesheet_access"), \
         patch("routes.timesheet._is_hr_or_super", return_value=True), \
         patch("routes.timesheet._run", new=AsyncMock(side_effect=AssertionError("database must not be used"))):
        asyncio.run(scenario())


def test_saved_mapping_is_single_pass_and_manual_override():
    from routes.timesheet import _merge_saved_attendance_mapping
    rows = [("2026-11-16", "9181", "09:00-12:00", "A")]
    saved = [
        {"kind": "employees", "source": "9181", "target": "021"},
        {"kind": "employees", "source": "021", "target": "999"},
        {"kind": "restaurants", "source": "A", "target": "B"},
    ]
    assert _merge_saved_attendance_mapping(rows, saved, None) == [
        ("2026-11-16", "021", "09:00-12:00", "B")]
    assert _merge_saved_attendance_mapping(rows, saved, {"employees": {"9181": "42"}}) == [
        ("2026-11-16", ("personnel_number", "42", "9181"), "09:00-12:00", "B")]


def test_matching_registry_http_denies_non_privileged_users():
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from unittest.mock import AsyncMock
    from routes.timesheet import handle_attendance_matching

    async def scenario():
        app = web.Application()
        for method in ("GET", "POST", "DELETE"):
            app.router.add_route(method, "/api/timesheet/matching", handle_attendance_matching)
        async with TestClient(TestServer(app)) as client:
            for method in ("GET", "POST", "DELETE"):
                with patch("routes.timesheet._timesheet_user", new=AsyncMock(return_value=({"user_id": 1}, None))), patch("routes.timesheet._is_hr_or_super", return_value=False), patch("routes.timesheet._run", new=AsyncMock()) as run:
                    response = await client.request(method, "/api/timesheet/matching")
                    assert response.status == 403
                    await response.read()
                    run.assert_not_called()
    asyncio.run(scenario())


def test_matching_registry_real_role_policy_http():
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import timesheet

    async def scenario():
        app = web.Application()
        for method in ("GET", "POST", "DELETE"):
            app.router.add_route(method, "/api/timesheet/matching", timesheet.handle_attendance_matching)
        cases = [
            ({"is_super_admin": True}, True, 200),
            ({"is_admin": True, "position": "HR"}, True, 200),
            ({"position": "HR"}, True, 403),
            ({"position": "Территориальный управляющий"}, True, 403),
            ({"position": "Управляющий сменой"}, True, 403),
            ({"position": "Повар"}, True, 403),
            ({"position": "Тайный гость"}, True, 403),
            ({"is_admin": True, "position": "Повар"}, True, 403),
            ({"is_super_admin": True, "is_fired": True}, True, 403),
            ({"is_admin": True, "position": "HR"}, False, 403),
            (None, True, 401),
        ]
        async with TestClient(TestServer(app)) as client:
            for role, permission, expected in cases:
                user = dict(role, user_id=1) if role is not None else None
                for method in ("GET", "POST", "DELETE"):
                    calls = []
                    async def run(fn, *args):
                        if fn is timesheet._sync_timesheet_session:
                            return user
                        assert fn is timesheet._sync_matching_registry
                        calls.append(args)
                        return {"entries": [], "history": []}
                    with patch.object(timesheet, "_run", side_effect=run), patch.object(
                        timesheet, "_sync_user_has_perm", return_value=permission
                    ):
                        response = await client.request(method, "/api/timesheet/matching",
                            headers={"Authorization": "Bearer test-token"},
                            json={"kind": "employees", "source": "external", "target": "1"})
                        assert response.status == expected, (role, method)
                        await response.read()
                        assert len(calls) == int(expected == 200)
                        if calls:
                            assert calls[0][1] == (None if method == "GET" else
                                ("employees", "external", "1" if method == "POST" else None))
    asyncio.run(scenario())


def test_excel_merged_restaurant_additional_shift():
    from io import BytesIO
    from openpyxl import Workbook
    from routes import timesheet
    book = Workbook()
    sheet = book.active
    sheet.append(["Табельный номер", "Подразделение", "20.11.2026", None, "21.11.2026"])
    sheet.append(["021", "A", "09:00-12:00", None, None])
    sheet.append([None, None, "22:05-22:12", None, None])
    sheet.merge_cells("A2:A3")
    sheet.merge_cells("B2:B3")
    sheet.merge_cells("C1:D1")
    sheet.append(["021", "B", None, None, "09:00-10:00"])
    buf = BytesIO()
    book.save(buf)
    assert timesheet._parse_excel_rows(buf.getvalue()) == [
        ("2026-11-20", "021", "09:00-12:00", "A"),
        ("2026-11-20", "021", "22:05-22:12", "A"),
        ("2026-11-21", "021", "09:00-10:00", "B"),
    ]


def test_partial_preview_requires_privilege_and_classifies_errors():
    rows = [
        ("2026-11-16", "021", "09:00-12:00", "A"),
        ("2026-11-16", "999", "10:00-13:00", "A"),
    ]
    with patch("routes.timesheet._is_hr_or_super", return_value=True):
        result = preview(rows)
        assert not result["ok"]
        assert result["partial_allowed"]
        assert len(result["records"]) == 1
        assert result["records"][0]["minutes"] == 180
        invalid = preview(rows + [("2026-11-16", "021", "invalid", "A")])
        assert invalid["partial_allowed"]
        assert invalid["records"][0]["minutes"] == 180
        assert any("некорректный интервал" in error for error in invalid["errors"])
        assert not preview(rows + [("2026-11-16", "021", "Н", "A")])["partial_allowed"]
    with patch("routes.timesheet._is_hr_or_super", return_value=False):
        assert not preview(rows)["partial_allowed"]


def test_partial_stage_rejects_missing_source():
    import pytest
    from routes.timesheet import _sync_stage_attendance
    result = {"ok": False, "partial_allowed": True, "records": [{"user_id": 1}], "errors": ["matching"]}
    with patch("routes.timesheet._sync_preview_attendance", return_value=result), \
         patch("routes.timesheet._is_hr_or_super", return_value=True), \
         patch("routes.timesheet.get_conn") as conn:
        with pytest.raises(ValueError):
            _sync_stage_attendance({"user_id": 1}, [], partial=True)
        conn.assert_not_called()


def test_saved_restaurant_alias_uses_id_and_never_guesses_between_conflicting_aliases():
    from routes.timesheet import _merge_saved_attendance_mapping

    report = [("2026-07-07", "00021", "08:00-12:00", "БЕЛАЯ  ДАЧА")]
    entries = [{"kind": "restaurants", "source": "Белая Дача",
                "target": ("restaurant_key", "city-a", "Белая Дача")}]
    assert _merge_saved_attendance_mapping(report, entries, None)[0][-1] == (
        "restaurant_key", "city-a", "БЕЛАЯ  ДАЧА")
    entries.append({"kind": "restaurants", "source": "белая дача",
                    "target": ("restaurant_key", "city-b", "белая дача")})
    assert _merge_saved_attendance_mapping(report, entries, None) == report
    exact = [(*report[0][:3], "белая дача")]
    assert _merge_saved_attendance_mapping(exact, entries, None)[0][-1][1] == "city-b"


def test_matrix_excel_exports_actual_days_absences_and_restaurant_filter():
    from io import BytesIO
    from openpyxl import load_workbook
    from routes.timesheet import _timesheet_matrix_workbook

    employee = {
        "full_name":"=FORMULA()", "position":"Повар", "main_restaurant_key":"a",
        "data_by_date":{"2026-06-01":{"h":4,"s":"work"},"2026-06-02":{"h":0,"s":"sick"}},
        "imported_by_date":{"2026-06-01":{"b":{"minutes":150,"s":"work"}}},
    }
    contents = _timesheet_matrix_workbook([employee],"2026-06-01","2026-06-02","b","повар")
    sheet = load_workbook(BytesIO(contents)).active
    assert sheet.freeze_panes == "D2"
    assert sheet["A2"].data_type == "s"
    assert list(next(sheet.values))[3:] == ["2026-06-01","2026-06-02","Всего часов"]
    assert list(sheet.values)[1][2:] == ("b",2.5,None,2.5)


def test_matrix_excel_exact_employee_id_does_not_export_namesakes():
    from io import BytesIO
    from openpyxl import load_workbook
    from routes.timesheet import _timesheet_matrix_workbook

    employees = [
        {"user_id": ident, "full_name": "Однофамилец", "position": "Повар",
         "main_restaurant_key": "a", "imported_by_date": {},
         "data_by_date": {"2026-06-01": {"h": hours, "s": "work"}}}
        for ident, hours in [(12, 4), (123, 8)]
    ]
    sheet = load_workbook(BytesIO(_timesheet_matrix_workbook(
        employees, "2026-06-01", "2026-06-01", "", "ID:12"))).active
    assert sheet.max_row == 2
    assert sheet["D2"].value == 4


def test_matrix_excel_intersects_territory_with_restaurant_filter():
    from io import BytesIO
    from openpyxl import load_workbook
    from routes.timesheet import _timesheet_matrix_workbook

    employees = [
        {"user_id": 1, "full_name": "Cook", "main_restaurant_key": "a",
         "data_by_date": {}, "imported_by_date": {"2026-06-01": {
             "a": {"minutes": 60, "s": "work"},
             "b": {"minutes": 120, "s": "work"}}}}
    ]
    def rows(restaurant, allowed):
        contents = _timesheet_matrix_workbook(employees, "2026-06-01", "2026-06-01",
                                             restaurant, "", allowed)
        return list(load_workbook(BytesIO(contents)).active.values)[1:]
    assert [row[2] for row in rows("", {"a"})] == ["a"]
    assert rows("b", {"a"}) == []
    assert rows("", set()) == []

def test_report_center_hours_scope_and_import_precedence():
    from routes.timesheet import _report_hours_rows, _report_center_excel
    from io import BytesIO
    from openpyxl import load_workbook
    employees=[{"user_id":1,"full_name":"=literal","main_restaurant_key":"a",
        "data_by_date":{"2026-11-01":{"s":"work","h":10,"rk":"a"},"2026-11-02":{"s":"work","minutes":30,"rk":"a"}},
        "imported_by_date":{"2026-11-01":{"a":{"s":"work","minutes":90},"b":{"s":"work","minutes":180}}}},
        {"user_id":2,"full_name":"Outside","main_restaurant_key":"b","data_by_date":{"2026-11-01":{"s":"work","h":8}}}]
    rows=_report_hours_rows(employees,{"a":"А"},lambda e:e["user_id"]==1)
    assert rows==[["=literal","А",2]]
    report={"title":"Отработанное время","period":"2026-11","headers":["Сотрудник","Ресторан","Часы"],
            "numeric":[2],"rows":rows,"notice":""}
    sheet=load_workbook(BytesIO(_report_center_excel(report))).active
    assert sheet["A3"].data_type=="s" and sheet["A3"].value=="=literal"
    assert sheet["C3"].value==2


def test_timesheet_role_permissions_at_login_and_existing_session_http():
    """Real role/permission helpers; no database reads for denied requests."""
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import timesheet

    async def scenario():
        app = web.Application()
        app.router.add_post("/login", timesheet.timesheet_login)
        app.router.add_post("/api/timesheet/restaurants", timesheet.handle_timesheet_restaurants)
        app.router.add_get("/api/timesheet/workspace", timesheet.handle_workspace_settings)
        app.router.add_post("/api/timesheet/workspace", timesheet.handle_workspace_settings)
        app.router.add_get("/audit", timesheet.handle_workspace_audit)
        app.router.add_get("/reports", timesheet.handle_report_center)
        cases = [
            ("super", {"is_super_admin": True}, True, True),
            ("hr", {"is_admin": True, "position": "HR", "permissions": {"timesheet_access": True}}, True, True),
            ("hr_without_permission", {"is_admin": True, "position": "HR"}, True, True),
            ("project_lead", {"is_admin": True, "position": "Руководитель проекта"}, True, False),
            ("explicit_admin", {"is_admin": True, "position": "Менеджер", "permissions": {"timesheet_access": True}}, True, False),
            ("tu", {"position": "Территориальный управляющий", "permissions": {"timesheet_access": True}}, True, False),
            ("tu_without_permission", {"position": "Территориальный управляющий", "permissions": {}}, False, False),
            ("us", {"position": "Управляющий сменой", "permissions": {"timesheet_access": True}}, False, False),
            ("employee", {"position": "Повар", "permissions": {"timesheet_access": True}}, False, False),
            ("non_hr_admin", {"is_admin": True, "position": "Повар"}, False, False),
            ("hr_position_only", {"position": "HR", "permissions": {"timesheet_access": True}}, False, False),
            ("private_guest", {"is_super_admin": True, "position": " Тайный гость "}, False, False),
            ("fired", {"is_super_admin": True, "is_fired": True}, False, False),
        ]
        headers = {"Authorization": "Bearer existing-token"}
        async with TestClient(TestServer(app)) as client:
            for label, role, allowed, privileged in cases:
                user = dict(role, user_id=42, password_hash="test")
                calls = []
                async def run(fn, *args):
                    if fn in (timesheet._sync_get_user_by_login, timesheet._sync_timesheet_session):
                        return user
                    calls.append(fn)
                    if fn is timesheet._sync_timesheet_create:
                        assert args[0] == 42 and args[2] == "test"
                        return True
                    if fn is timesheet._sync_timesheet_restaurants:
                        return []
                    if fn is timesheet._sync_workspace_settings:
                        return {"can_manage": privileged}
                    if fn is timesheet._sync_workspace_audit:
                        return []
                    if fn is timesheet._sync_report_center:
                        return {"title": "test", "rows": []}
                    raise AssertionError(fn)
                with patch.object(timesheet, "_run", side_effect=run), patch.object(
                    timesheet, "validate_login_data", return_value=({"login": "test", "password": "test"}, None)
                ), patch.object(timesheet, "verify_password", return_value=True), patch.object(
                    timesheet, "_check_rate_limit", return_value=True
                ), patch.object(timesheet, "_reset_rate_limit"):
                    response = await client.post("/login", json={"login": "test", "password": "test"})
                    assert response.status == (200 if allowed else 403), label
                    await response.read()
                    assert calls == ([timesheet._sync_timesheet_create] if allowed else []), label
                    for method, url, permitted, expected_fn, body in [
                        ("POST", "/api/timesheet/restaurants", allowed, timesheet._sync_timesheet_restaurants, None),
                        ("GET", "/api/timesheet/workspace", allowed, timesheet._sync_workspace_settings, None),
                        ("POST", "/api/timesheet/workspace", role.get("is_super_admin") is True and allowed, timesheet._sync_workspace_settings,
                         {"name": "Test", "suggestions": True, "revision": 0, "default_month": None}),
                        ("GET", "/audit", privileged, timesheet._sync_workspace_audit, None),
                        ("GET", "/reports?kind=balances&date_from=2026-11-01&date_to=2026-11-30",
                         privileged, timesheet._sync_report_center, None),
                    ]:
                        calls.clear()
                        kwargs = {"headers": headers}
                        if body is not None:
                            kwargs["json"] = body
                        response = await client.request(method, url, **kwargs)
                        assert response.status == (200 if permitted else 403), (label, method, url)
                        await response.read()
                        assert calls == ([expected_fn] if permitted else []), (label, method, url)

    asyncio.run(scenario())


def test_account_payment_history_http_access_and_validation():
    """Exercise the real attendance authentication and role checks, not a mocked role gate."""
    import asyncio
    from datetime import date
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import timesheet, timesheet_payments as finance

    async def scenario():
        app = web.Application()
        app.router.add_get("/history", finance.account_history)
        cases = [
            ({"is_super_admin": True}, 200),
            ({"is_admin": True, "position": "HR", "permissions": {"timesheet_access": True}}, 200),
            ({"is_admin": True, "position": "HR"}, 200),
            ({"is_admin": True, "position": "Руководитель проекта"}, 403),
            ({"position": "Территориальный управляющий", "permissions": {"timesheet_access": True}}, 403),
            ({"position": "Управляющий сменой", "permissions": {"timesheet_access": True}}, 403),
            ({"position": "Повар", "permissions": {"timesheet_access": True}}, 403),
            ({"is_admin": True, "position": "Повар"}, 403),
            ({"position": "HR", "permissions": {"timesheet_access": True}}, 403),
            ({"is_super_admin": True, "position": "Тайный гость"}, 403),
            ({"is_super_admin": True, "is_fired": True}, 403),
            (None, 401),
        ]
        headers = {"Authorization": "Bearer session"}
        params = {"user_id": "7", "restaurant": "a", "month": "2026-11-01"}
        async with TestClient(TestServer(app)) as client:
            for role, expected in cases:
                user = dict(role, user_id=42) if role is not None else None
                calls = []
                async def session_run(fn, *args):
                    assert fn is timesheet._sync_timesheet_session
                    return user
                async def finance_run(fn, *args):
                    assert fn is finance.store.account_payment_history
                    calls.append(args)
                    return {"entries": []}
                with patch.object(timesheet, "_run", side_effect=session_run), patch.object(
                    finance, "_run", side_effect=finance_run
                ):
                    response = await client.get("/history", params=params, headers=headers)
                    assert response.status == expected, role
                    await response.read()
                    assert calls == ([("a", date(2026, 11, 1), 7)] if expected == 200 else []), role
                    if expected != 200:
                        continue
                    for invalid in (
                        {"user_id": "0"}, {"user_id": str(2**63)}, {"user_id": "abc"},
                        {"restaurant": ""}, {"restaurant": "a"*256},
                        {"month": "2026-11-02"}, {"month": "2026-02-30"},
                    ):
                        calls.clear()
                        response = await client.get("/history", params={**params, **invalid}, headers=headers)
                        assert response.status == 400, invalid
                        await response.read()
                        assert calls == []
                    calls.clear()
                    with patch.object(finance, "_run", return_value=None):
                        response = await client.get("/history", params=params, headers=headers)
                        assert response.status == 404
                        await response.read()
                    response = await client.get("/history", params=params)
                    assert response.status == 401
                    await response.read()
                    assert calls == []

    asyncio.run(scenario())
