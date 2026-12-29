import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


DEF = {"sections": [{"questions": [{"type": "number", "weight": 1, "lower": 0, "upper": 10}]}]}
DRAFT = {"answers": {"0:0": {"value": "-", "comment": "замер"}}, "comments": {"0:0": "замер"}, "index": 0}


def test_draft_accepts_incomplete_input_but_final_does_not():
    assert control.validate_check_draft(DEF, DRAFT) == DRAFT
    with pytest.raises(ValueError):
        control.score_check(DEF, DRAFT["answers"])


@pytest.mark.parametrize("change", [{"index": True}, {"index": 1}, {"comments": {"9:9": "x"}},
                                     {"answers": {"0:0": {"value": {}, "comment": "замер"}}}])
def test_invalid_draft(change):
    with pytest.raises(ValueError):
        control.validate_check_draft(DEF, {**DRAFT, **change})


@pytest.fixture
def setup(monkeypatch):
    user = {"user_id": 123, "position": "Тайный гость", "permissions": {"control_access": True}}
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=user))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.transaction = MagicMock()
    conn.fetchrow = AsyncMock(return_value={"id": 42, "completed_at": None, "draft_payload": DRAFT,
                                          "draft_revision": 5, "definition": DEF})
    conn.fetchval = AsyncMock(return_value=6)
    conn.execute = AsyncMock()
    conn.fetch = AsyncMock(return_value=[{"id": 11, "question_key": "0:0", "gallery_slot": 0, "uploaded_by":123}, {"id": 12, "question_key": "0:0", "gallery_slot": 1, "uploaded_by":456}])
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    return conn


def request(path, body):
    return SimpleNamespace(path="/api/control/checks/draft" + path, app={}, json=AsyncMock(return_value=body))


def test_restore_is_scoped_and_includes_photos(setup):
    setup.fetchrow.side_effect = [setup.fetchrow.return_value, {"answers": {}, "draft_payload": DRAFT}]
    r = asyncio.run(control.check_draft(request("", {"id": 42})))
    assert r.status == 200
    assert json.loads(r.text) == {"revision": 5, "draft": DRAFT, "photo_keys": ["0:0"], "photos": [{"id": "11", "question_key": "0:0", "gallery_slot": 0, "can_delete": True}, {"id": "12", "question_key": "0:0", "gallery_slot": 1, "can_delete": False}]}
    assert setup.fetchrow.call_args_list[0].args[1:] == (42, [], 123, 123)
    assert "c.rework_by=$4" in setup.fetchrow.call_args_list[0].args[0]
    assert "FOR UPDATE OF c" in setup.fetchrow.call_args_list[0].args[0]


def test_compare_and_swap_rejects_stale_revision(setup):
    r = asyncio.run(control.check_draft(request("/save", {"id": 42, "revision": 4, "draft": DRAFT})))
    assert r.status == 409
    setup.fetchval.assert_not_called()


def test_save_increments_revision(setup):
    r = asyncio.run(control.check_draft(request("/save", {"id": 42, "revision": 5, "draft": DRAFT})))
    assert r.status == 200
    assert json.loads(r.text) == {"revision": 6}


@pytest.mark.parametrize("row,status", [(None, 404), ({"completed_at": "done"}, 409)])
def test_missing_or_completed_check_cannot_be_saved(setup, row, status):
    setup.fetchrow.return_value = row
    assert asyncio.run(control.check_draft(request("/save", {"id": 42, "revision": 5, "draft": DRAFT}))).status == status
    setup.fetchval.assert_not_called()


def test_legacy_draft_is_converted_without_sharing_other_users(setup):
    setup.fetchrow.side_effect = [setup.fetchrow.return_value, {"answers": '{"0:0":"yes"}', "draft_payload": None}]
    response = asyncio.run(control.check_draft(request("", {"id": 42})))
    assert json.loads(response.text)["draft"] == {"answers":{"0:0":{"value":"yes","comment":""}},"comments":{},"index":0}
    assert setup.fetchrow.call_args_list[1].args[1:] == (42,123)
