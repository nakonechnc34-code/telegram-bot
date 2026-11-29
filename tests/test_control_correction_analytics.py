import asyncio
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


def metric_row(**changes):
    return {"period": "current", "created": 4, "closed": 2, "review": 1, "open": 1,
            "overdue": 1, "critical": 1, "due_matured": 3, "on_time": 1,
            "timed_closed": 2, "average_hours": 12.125, **changes}


def test_correction_denominators():
    r = control.correction_metrics(metric_row())
    assert r["closure_rate"] == 50
    assert r["on_time_rate"] == 33.33
    assert r["average_hours"] == 12.12
    empty = control.correction_metrics(metric_row(created=0, closed=0, due_matured=0, on_time=0, average_hours=None))
    assert empty["closure_rate"] is None and empty["on_time_rate"] is None and empty["average_hours"] is None


def req(**changes):
    return SimpleNamespace(app={}, json=AsyncMock(return_value={"start": "2026-11-01", "end": "2026-11-07", **changes}))


@pytest.mark.parametrize("role,status", [
    ({"position": "Тайный гость", "permissions": {"control_access": True}}, 403),
    ({"is_super_admin": True, "control_client_kind": "mobile"}, 403),
    ({"position": "УС", "restaurant_key": "a", "permissions": {"control_access": True}}, 404),
])
def test_correction_denies_mobile_guest_and_foreign_restaurant(monkeypatch, role, status):
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value={"user_id": 1, **role}))
    pool = MagicMock()
    monkeypatch.setattr(control.db, "get_pool", pool)
    assert asyncio.run(control.correction_analytics(req(restaurant_key="b"))).status == status
    pool.assert_not_called()


def test_scoped_period_comparison_and_missing_previous(monkeypatch):
    user = {"user_id": 1, "position": "УС", "restaurant_key": "a", "permissions": {"control_access": True}}
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=user))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.transaction = MagicMock()
    conn.fetch = AsyncMock(side_effect=[[metric_row()], [{"restaurant_key": "a", "name": "A", "description": "Пункт", "checks": 2, "critical": 1, "unclosed": 1}]])
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    response = asyncio.run(control.correction_analytics(req()))
    assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
    data = json.loads(response.text)
    assert data["previous_start"] == "2026-10-25" and data["previous_end"] == "2026-10-31"
    assert data["previous"]["closure_rate"] is None and data["current"]["closure_rate"] == 50
    assert data["repeated"][0]["checks"] == 2
    assert conn.fetch.call_args_list[0].args[1:] == (date(2026,10,25), date(2026,11,1), date(2026,11,8), ["a"])
    assert conn.fetch.call_args_list[1].args[1:] == (date(2026,11,1), date(2026,11,8), ["a"])
    conn.transaction.assert_called_once_with(isolation="repeatable_read", readonly=True)
