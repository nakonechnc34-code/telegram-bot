import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


def test_report_preserves_section_weights_and_photo_keys():
    definition = {"sections": [{"title": "Кухня", "questions": [
        {"text": "Температура", "type": "temperature", "weight": 4, "lower": 0, "upper": 5},
        {"text": "Чистота", "type": "yes_no_na", "weight": 6},
        {"text": "Фото", "type": "photo", "weight": 0},
        {"text": "НП", "type": "yes_no_na", "weight": 20}]}]}
    data = {"0:0": {"value": "6", "comment": "Отклонение"}, "0:1": "yes",
            "0:2": {"value": "photo"}, "0:3": "na"}
    r = control.report_sections(definition, data, {"0:2": "20"})[0]
    assert (r["earned"], r["possible"], r["score"], r["failed"], r["excluded"]) == (6, 10, 60, 1, 1)
    assert r["items"][0]["comment"] == "Отклонение"
    assert r["items"][2]["photo_id"] == "20"
    assert r["items"][2]["status"] == "evidence"


@pytest.mark.parametrize("role,scope,guest", [
    ({"is_super_admin": True}, None, None),
    ({"position": "УС", "restaurant_key": "a", "permissions": {"control_access": True}}, ["a"], None),
    ({"position": "Тайный гость", "permissions": {"control_access": True}}, [], 123),
])
def test_report_photo_bound_to_completed_check_and_scope(monkeypatch, role, scope, guest):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={"user_id": 123, **role}))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow = AsyncMock(return_value=None)
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    req = SimpleNamespace(app={}, json=AsyncMock(return_value={"id": 42, "photo_id": "51"}))
    assert asyncio.run(control.report_photo(req)).status == 404
    sql, *args = conn.fetchrow.call_args.args
    assert "c.id=$1 AND p.id=$2" in sql and "c.completed_at IS NOT NULL" in sql
    assert "c.report_state='active'" in sql
    assert "c.guest_id=$4" in sql
    assert args == [42, 51, scope, guest, bool(role.get('is_super_admin'))]
    assert 'control_guest_evidence_public(c)' in sql


def test_report_photo_invalid_id_rejected(monkeypatch):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={"user_id": 1, "is_super_admin": True}))
    pool = MagicMock()
    monkeypatch.setattr(control.db, "get_pool", pool)
    req = SimpleNamespace(app={}, json=AsyncMock(return_value={"id": 42, "photo_id": "１２"}))
    assert asyncio.run(control.report_photo(req)).status == 400
    pool.assert_not_called()
