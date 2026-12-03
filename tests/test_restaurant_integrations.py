import asyncio
import json
from unittest.mock import AsyncMock

from routes import core


class Request(dict):
    async def json(self):
        return dict(self)


def test_restaurant_integrations_forbid_regular_admin_even_with_edit(monkeypatch):
    monkeypatch.setattr(core, "get_admin_user", AsyncMock(return_value=(
        {"user_id": 7, "is_admin": True, "permissions": {"restaurant_edit": True}}, None,
    )))
    run = AsyncMock()
    monkeypatch.setattr(core, "_run", run)
    for action in ("read", "save_iiko", "save_email", "check_iiko"):
        assert asyncio.run(core.handle_admin_restaurant_integrations(Request(action=action, key="a"))).status == 403
    run.assert_not_called()


def test_save_fields_are_separate_and_check_only_uses_the_saved_identity(monkeypatch):
    monkeypatch.setattr(core, "get_admin_user", AsyncMock(return_value=(
        {"user_id": 1, "is_super_admin": True}, None,
    )))
    data = {"iiko_name": "Беляево", "iiko_code": "БЛ", "restaurant_email": "branch@example.test"}
    run = AsyncMock(return_value=data)
    monkeypatch.setattr(core, "_run", run)
    monkeypatch.setattr(core, "_IIKO_IDENTITY_NEXT_CHECK", 0)

    async def scenario():
        def call(action, **fields):
            return core.handle_admin_restaurant_integrations(Request(action=action, key="a", **fields))

        assert (await call("save_iiko", iiko_name="Беляево", iiko_code="")).status == 400
        assert (await call("save_email", restaurant_email="a@example.test,b@example.test")).status == 400
        assert (await call("save_email", restaurant_email="a@example.test\r\nBcc: other@example.test")).status == 400
        run.assert_not_called()
        result = await call("save_iiko", iiko_name=" Беляево ", iiko_code="БЛ", restaurant_email="unexpected")
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text)["settings"] == data
        run.assert_awaited_with(core._sync_restaurant_integrations, "a", "save_iiko", ("Беляево", "БЛ"), 1)
        assert (await call("save_email", restaurant_email="branch@EXAMPLE.TEST")).status == 200
        run.assert_awaited_with(core._sync_restaurant_integrations, "a", "save_email", ("branch@example.test",), 1)
        result = await call("check_iiko", iiko_name="Не использовать", iiko_code="ПР")
        assert result.status == 200 and json.loads(result.text) == {"ok": True, "matched": True}
        run.assert_awaited_with(core.verify_restaurant_identity, "Беляево", "БЛ")
        assert (await call("check_iiko")).status == 429

    asyncio.run(scenario())
