import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from routes import control


@pytest.mark.parametrize("role,status,scope,edit,assign", [
    ({"is_super_admin":True},200,"network",True,True),
    ({"position":"УС","restaurant_key":"a","permissions":{"control_access":True}},200,"restaurant",False,False),
    ({"position":"УС","restaurant_key":"a","permissions":{"control_access":True,"control_manage":True,"control_view_all":True}},200,"restaurant",False,True),
    ({"is_super_admin":True,"control_client_kind":"mobile"},403,None,None,None),
    ({"position":"Тайный гость","permissions":{"control_access":True}},403,None,None,None),
    (None,403,None,None,None),
])
def test_control_settings_current_capabilities(monkeypatch,role,status,scope,edit,assign):
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value=role))
    result=asyncio.run(control.control_settings(SimpleNamespace()))
    assert result.status==status
    assert result.headers["Cache-Control"]=="no-store"
    if status==200:
        data=json.loads(result.text)
        assert data["scope"]==scope
        assert data["capabilities"]["template_edit"]==edit
        assert data["capabilities"]["assign_checks"]==assign
        assert sum(data["rating_weights"].values())==100
        assert "permissions" not in data and "user_id" not in data
