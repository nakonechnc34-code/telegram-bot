import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


@pytest.mark.parametrize("role", [
    {"position": "Тайный гость", "is_admin": True, "permissions": {"control_access": True, "control_manage": True}},
    {"position": "УС", "permissions": {"control_access": True}},
    {"is_super_admin": True, "is_fired": True},
    {"position": "Повар", "permissions": {"control_access": True}},
])
def test_assignment_catalog_denies_unauthorized_role(monkeypatch, role):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=role))
    pool = MagicMock()
    monkeypatch.setattr(control.db, "get_pool", pool)
    assert asyncio.run(control.assignment_catalog(SimpleNamespace(app={}))).status == 403
    pool.assert_not_called()


@pytest.mark.parametrize(("role", "scope"), [
    ({"is_super_admin": True}, None),
    ({"position": "УС", "restaurant_key": "a", "permissions": {"control_access": True, "control_manage": True}}, ["a"]),
])
def test_catalog_is_scoped_read_only_and_executable(monkeypatch, role, scope):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=role))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    def template(i, kind, comment=False):
        return {"id": i, "title": "Проверка", "version": 1,
                "definition": {"category": "audit", "sections": [{"questions": [
                    {"type": kind, "comment_required": comment, "text": "Question"}]}]}}
    conn.fetch = AsyncMock(side_effect=[[{"key": "a", "name": "A"}], [
        template(1, "yes_no_na"), template(2, "temperature"), template(3, "yes_no_na", True)]])
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    response = asyncio.run(control.assignment_catalog(SimpleNamespace(app={})))
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert json.loads(response.text) == {"restaurants": [{"key": "a", "name": "A"}],
        "templates": [{"id": 1, "title": "Проверка", "version": 1, "category": "audit", "question_count": 1}, {"id": 3, "title": "Проверка", "version": 1, "category": "audit", "question_count": 1}]}
    sql, actual_scope = conn.fetch.call_args_list[0].args
    assert "key=ANY($1)" in sql
    assert actual_scope == scope
    conn.execute.assert_not_called()
