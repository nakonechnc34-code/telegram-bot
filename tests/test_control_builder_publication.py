import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control


@pytest.mark.parametrize("kind,comment", [("temperature", False), ("number", False), ("photo", False), ("text", False), ("yes_no_na", True)])
def test_unexecutable_template_cannot_be_published(monkeypatch, kind, comment):
    monkeypatch.setattr(control, "template_editor", AsyncMock(return_value={"user_id": 1}))
    pool = MagicMock()
    monkeypatch.setattr(control.db, "get_pool", pool)
    body = {"title": "Аудит", "sections": [{"title": "Кухня", "questions": [
        {"text": "Вопрос", "type": kind, "weight": 1, "comment_required": comment}]}]}
    response = asyncio.run(control.save_template(SimpleNamespace(json=AsyncMock(return_value=body), app={})))
    assert response.status == 400
    assert "unsupported_template" in response.text
    pool.assert_not_called()
