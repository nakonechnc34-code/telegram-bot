import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


@pytest.fixture
def setup_check(monkeypatch):
    guest = {"user_id": 123, "position": "Тайный гость",
             "permissions": {"control_access": True}}
    monkeypatch.setattr(control, "control_user", AsyncMock(return_value=guest))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow = AsyncMock()
    conn.fetch = AsyncMock(return_value=[])
    conn.execute = AsyncMock()
    conn.transaction = MagicMock()
    monkeypatch.setattr(control.db, "get_pool", lambda app: pool)
    request = SimpleNamespace(app={}, json=AsyncMock(return_value={
        "id": 42, "answers": {"0:0": "no"}
    }))
    return conn, request


def test_guest_cannot_complete_foreign_check(setup_check):
    conn, request = setup_check
    conn.fetchrow.return_value = None
    assert asyncio.run(control.complete_check(request)).status == 404
    query, *args = conn.fetchrow.call_args.args
    assert "c.guest_id=$3" in query
    assert args == [42, [], 123]
    conn.execute.assert_not_called()


def test_completed_check_cannot_be_submitted_twice(setup_check):
    conn, request = setup_check
    conn.fetchrow.return_value = {"completed_at": "already completed"}
    assert asyncio.run(control.complete_check(request)).status == 409
    conn.execute.assert_not_called()


@pytest.mark.parametrize("photo_required", [False, True])
def test_guest_check_creates_corrective_task_only_with_required_evidence(setup_check, photo_required):
    conn, request = setup_check
    conn.fetchrow.return_value = {"id": 42, "completed_at": None, "definition": {
        "sections": [{"questions": [{"type": "yes_no_na", "weight": 1,
            "required": True, "critical": True, "text": "Clean equipment",
            "photo_required": photo_required}]}]
    }}
    check_row = conn.fetchrow.return_value
    conn.fetchrow.side_effect = [check_row,None,check_row,None]
    response = asyncio.run(control.complete_check(request))
    if photo_required:
        assert response.status == 400
        conn.execute.assert_not_called()
        conn.fetch.return_value = [{"question_key": "0:0"}]
        response = asyncio.run(control.complete_check(request))
    assert response.status == 200
    assert json.loads(response.text) == {"score": 0, "violations": 1}
    assert conn.execute.await_count == 3
    assert "UPDATE control_checks" in conn.execute.call_args_list[0].args[0]
    assert "DELETE FROM control_check_drafts" in conn.execute.call_args_list[1].args[0]
    assert conn.execute.call_args_list[2].args[1:] == (42, "0:0", "Clean equipment", True)


def test_guest_report_is_scoped_to_own_completed_check(setup_check):
    conn, request = setup_check
    conn.fetchrow.return_value = None
    response = asyncio.run(control.check_report(request))
    assert response.status == 404
    query, *args = conn.fetchrow.call_args.args
    assert "c.completed_at IS NOT NULL" in query
    assert "c.guest_id=$3" in query
    assert "c.restaurant_key=ANY($2)" in query
    assert args == [42, [], 123]


def test_report_contains_only_read_only_answers_without_identity(setup_check):
    from datetime import datetime, timezone
    conn, request = setup_check
    conn.fetchrow.return_value = {
        "completed_at": datetime(2026, 11, 29, tzinfo=timezone.utc),
        "score": 50,
        "answers": '{"0:0":"no","0:1":"yes","0:2":"Private Name","other":"yes"}',
        "definition": {"sections": [{"title":"Kitchen", "questions":[
            {"text":"Clean", "critical":True},
            {"text":"Safe"},
            {"text":"Optional"}]}]},
        "completed_by":123, "guest_id":123,
    }
    response = asyncio.run(control.check_report(request))
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-store"
    payload = json.loads(response.text)
    assert set(payload) == {"completed_at","score","sections"}
    assert payload["score"] == 50
    assert payload["sections"][0]["questions"] == [
        {"text":"Clean","answer":"no","critical":True},
        {"text":"Safe","answer":"yes","critical":False},
        {"text":"Optional","answer":None,"critical":False}]
    assert "Private Name" not in response.text
    conn.execute.assert_not_called()


@pytest.mark.parametrize("bad_id",[True,0,-1,None,{},2**63])
def test_report_rejects_invalid_id(setup_check,bad_id):
    conn, request = setup_check
    request.json.return_value = {"id":bad_id}
    assert asyncio.run(control.check_report(request)).status == 400
    conn.fetchrow.assert_not_called()


def test_draft_private_revision_and_validation(setup_check):
    conn, request = setup_check
    row = {"completed_at":None,"definition":{"sections":[{"questions":[
        {"type":"yes_no_na","critical":True}]}]}}
    request.json.return_value = {"id":42,"answers":{"0:0":"yes"},"revision":0}
    conn.fetchrow.side_effect = [row,None]
    response = asyncio.run(control.check_draft(request))
    assert response.status == 200
    assert json.loads(response.text) == {"revision":1}
    assert conn.fetchrow.call_args_list[0].args[1:] == (42,[],123)
    assert conn.fetchrow.call_args_list[1].args[1:] == (42,123)
    assert conn.execute.call_args.args[1:3] == (42,123)
    conn.execute.reset_mock()
    conn.fetchrow.side_effect = [row,{"revision":1,"answers":"{}"}]
    assert asyncio.run(control.check_draft(request)).status == 409
    conn.execute.assert_not_called()
    request.json.return_value = {"id":42,"answers":{"0:0":"na"},"revision":1}
    conn.fetchrow.side_effect = [row,{"revision":1,"answers":"{}"}]
    assert asyncio.run(control.check_draft(request)).status == 400
    conn.execute.assert_not_called()


def test_draft_read_and_denial(setup_check):
    conn, request = setup_check
    request.json.return_value = {"id":42}
    conn.fetchrow.side_effect = [{"completed_at":None},{"revision":2,"answers":'{"0:0":"yes"}'}]
    response = asyncio.run(control.check_draft(request))
    assert json.loads(response.text) == {"answers":{"0:0":"yes"},"revision":2}
    assert response.headers["Cache-Control"] == "no-store"
    conn.fetchrow.side_effect = [None]
    assert asyncio.run(control.check_draft(request)).status == 404
    conn.fetchrow.side_effect = [{"completed_at":"done"}]
    assert asyncio.run(control.check_draft(request)).status == 409


@pytest.mark.parametrize("submitted_revision,submitted_answer",[(1,"no"),(2,"yes"),(None,"no")])
def test_completion_rejects_stale_or_mismatched_draft(setup_check,submitted_revision,submitted_answer):
    conn, request = setup_check
    body = {"id":42,"answers":{"0:0":submitted_answer}}
    if submitted_revision is not None:
        body["revision"] = submitted_revision
    request.json.return_value = body
    conn.fetchrow.side_effect = [
        {"id":42,"completed_at":None},
        {"revision":2,"answers":'{"0:0":"no"}'},
    ]
    response = asyncio.run(control.complete_check(request))
    assert response.status == 409
    assert json.loads(response.text) == {"error":"draft_conflict"}
    conn.execute.assert_not_called()


def test_completion_accepts_matching_draft(setup_check):
    conn, request = setup_check
    request.json.return_value = {"id":42,"answers":{"0:0":"no"},"revision":2}
    conn.fetchrow.side_effect = [
        {"id":42,"completed_at":None,"definition":{"sections":[{"questions":[
            {"type":"yes_no_na","weight":1,"required":True,"text":"Clean","critical":True}]}]}},
        {"revision":2,"answers":'{"0:0":"no"}'},
    ]
    assert asyncio.run(control.complete_check(request)).status == 200
    assert conn.execute.await_count == 3
