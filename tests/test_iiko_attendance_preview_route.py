import asyncio
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes.timesheet import handle_iiko_preview


def test_iiko_preview_is_test_only_and_only_for_payroll_privileged_roles(monkeypatch):
    async def scenario():
        app = web.Application()
        app.router.add_get("/api/timesheet/iiko_preview", handle_iiko_preview)
        with patch("routes.timesheet.get_conn", side_effect=AssertionError("No database writes or reads")), \
                patch("routes.timesheet._timesheet_user", new_callable=AsyncMock) as auth, \
                patch("routes.timesheet._require_timesheet_access"), \
                patch("routes.timesheet._is_hr_or_super") as privileged:
            async with TestClient(TestServer(app)) as client:
                url = "/api/timesheet/iiko_preview"
                monkeypatch.setenv("ENV", "production")
                monkeypatch.setenv("WOKKER_TEST_IIKO_ATTENDANCE_PREVIEW", "1")
                assert (await client.get(url)).status == 404
                auth.assert_not_called()
                monkeypatch.setenv("ENV", "test")
                monkeypatch.delenv("WOKKER_TEST_IIKO_ATTENDANCE_PREVIEW")
                assert (await client.get(url)).status == 404
                monkeypatch.setenv("WOKKER_TEST_IIKO_ATTENDANCE_PREVIEW", "1")
                auth.return_value = (None, 401)
                assert (await client.get(url)).status == 401
                auth.return_value = ({"user_id": 1}, None)
                privileged.return_value = False
                assert (await client.get(url)).status == 403
                privileged.return_value = True
                response = await client.get(url)
                assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
                data = await response.json()
                assert data["test_fixture"] and data["preview"]
                assert data["records"][0]["minutes"] == 243
                assert data["records"][0]["rounded_minutes"] == 245
                assert data["issues"] == {"open": 1, "unmapped": 1}
                assert (await client.post(url)).status == 405

    asyncio.run(scenario())
