from contextlib import contextmanager
import asyncio
import json

import pytest

from routes import core


@pytest.mark.parametrize(("extra", "existing", "status", "commands"), [
    ({}, None, 200, ["UPDATE", "INSERT"]),
    ({"expected_permissions": {}}, None, 200, ["SELECT", "UPDATE", "INSERT"]),
    ({"expected_permissions": {}}, {"control_access": True}, 409, ["SELECT"]),
    ({"expected_permissions": {}}, {"unrecognized_grant": False}, 409, ["SELECT"]),
    ({"expected_permissions": None}, None, 400, []),
    ({"expected_permissions": {"unrecognized_grant": True}}, None, 400, []),
])
def test_existing_permissions_compare_and_save(monkeypatch, extra, existing, status, commands):
    statements = []

    class Request:
        async def json(self):
            return {"user_id": 2, "permissions": {"control_access": True}, **extra}

    class Cursor:
        rowcount = 1

        def execute(self, query, args):
            statements.append(query)
            if query.startswith("UPDATE"):
                assert args[0].adapted == {"control_access": True}
                assert "is_super_admin" in query and "is_fired" in query

        def fetchone(self):
            return (existing,)

    class Conn:
        @contextmanager
        def cursor(self):
            yield Cursor()

    @contextmanager
    def connection():
        yield Conn()

    async def get_admin(_):
        return {"is_super_admin": True, "user_id": 1}, None

    async def run(fn):
        return fn()

    monkeypatch.setattr(core, "get_conn", connection)
    monkeypatch.setattr(core, "get_admin_user", get_admin)
    monkeypatch.setattr(core, "_run", run)
    monkeypatch.setattr(core, "PERM_KEYS", {"control_access"})
    result = asyncio.run(core.handle_admin_set_permissions(Request()))
    assert result.status == status
    assert [query.split()[0] for query in statements] == commands
    if commands and commands[0] == "SELECT":
        assert statements[0].endswith(" FOR UPDATE")
    if status == 409:
        assert json.loads(result.text) == {"error": "permissions_changed"}
