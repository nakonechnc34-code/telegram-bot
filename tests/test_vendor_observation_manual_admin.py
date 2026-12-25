"""Manual bridge reuses the order observation engine; no production DB."""
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock
from multidict import CIMultiDict
import pytest
from routes import vendor_reviews as v
from utils import vendor_observation_transport as obs

@pytest.fixture
def setup(monkeypatch):
    cfg=("g","b","m","h",b"x"*32)
    monkeypatch.setenv("WOKKER_VENDOR_OBSERVATION_MANUAL_ADMIN","1")
    monkeypatch.setattr(v,"owner",lambda:11)
    monkeypatch.setattr(obs,"config",lambda:cfg)
    return cfg

def test_manual_operations_reuse_same_engine_and_no_token(setup,monkeypatch):
    deny=Mock(side_effect=AssertionError("manual path must not use a token"))
    monkeypatch.setattr(obs,"authenticate",deny)
    for op,fn,data in [("snapshot","_ingest",{"test":True}),("next","_next_pending",{}),("dispatch","_dispatch",{"comment":None})]:
        runner=Mock(return_value={"state":"ok"})
        monkeypatch.setattr(obs,fn,runner)
        assert obs.manual_action("key",11,"observation-"+op,data)=={"state":"ok"}
        if op=="next":runner.assert_called_once_with(setup,manual=("key",11))
        else:runner.assert_called_once_with(setup,data,manual=("key",11))
    deny.assert_not_called()
    with pytest.raises(ValueError):obs.manual_action("key",11,"observation-next",{"extra":1})

def test_manual_off_owner_and_revocation_fail_closed(setup,monkeypatch):
    ingest=Mock()
    monkeypatch.setattr(obs,"_ingest",ingest)
    for key,uid in [("",11),("key",12)]:
        with pytest.raises(obs.Reject):obs.manual_action(key,uid,"observation-snapshot",{})
    monkeypatch.delenv("WOKKER_VENDOR_OBSERVATION_MANUAL_ADMIN")
    with pytest.raises(obs.Reject):obs.manual_action("key",11,"observation-snapshot",{})
    ingest.assert_not_called()
    actor=Mock(side_effect=PermissionError)
    monkeypatch.setattr(v,"actor",actor)
    with pytest.raises(obs.Reject):obs._recheck_manual(Mock(),("key",11))
    actor.assert_not_called()
    monkeypatch.setenv("WOKKER_VENDOR_OBSERVATION_MANUAL_ADMIN","1")
    with pytest.raises(PermissionError):obs._recheck_manual(Mock(),("key",11))
    actor.assert_called_once()

def test_owner_session_checked_before_binding(setup,monkeypatch):
    monkeypatch.setattr(obs.r,"owner",lambda:11)
    monkeypatch.setattr(obs.r,"owner_current",Mock())
    monkeypatch.setattr(v,"review_ids_verified",lambda source:False)
    actor=Mock(side_effect=PermissionError)
    binding=Mock()
    monkeypatch.setattr(v,"actor",actor)
    monkeypatch.setattr(v,"lock_binding",binding)
    cur=Mock()
    with pytest.raises(PermissionError):obs.locked_context(cur,setup,("revoked",11))
    actor.assert_called_once_with(cur,"revoked",11)
    binding.assert_not_called()

class Content:
    async def iter_chunked(self,n):
        yield b"{}"

def request(headers=None,query=None):
    return SimpleNamespace(headers=CIMultiDict(headers or {"X-Wokker-Portal":"admin"}),query=query or {},
        content_type="application/json",content=Content(),match_info={"op":"observation-next"})

def test_manual_route_requires_origin_admin_marker_and_desktop_owner(setup,monkeypatch):
    monkeypatch.setattr(v,"is_portal_same_origin",lambda r:True)
    monkeypatch.setattr(v,"request_identity",lambda r:("owner-session",11))
    call=AsyncMock(return_value={"state":"empty"})
    monkeypatch.setattr(v,"_run",call)
    for req in (request({"X-Wokker-Portal":"admin","Authorization":"token"}),
                request({"X-Wokker-Portal":"admin","X-Token":"token"}),request({"X-Wokker-Portal":"mobile"}),
                request(query={"x":"1"})):
        assert asyncio.run(v.handle(req)).status==403
    monkeypatch.setattr(v,"is_portal_same_origin",lambda r:False)
    assert asyncio.run(v.handle(request())).status==403
    monkeypatch.setattr(v,"is_portal_same_origin",lambda r:True)
    def denied(_request):raise PermissionError
    monkeypatch.setattr(v,"request_identity",denied)
    assert asyncio.run(v.handle(request())).status==403
    call.assert_not_called()
    monkeypatch.setattr(v,"request_identity",lambda r:("owner-session",11))
    assert asyncio.run(v.handle(request())).status==200
    call.assert_awaited_once_with(obs.manual_action,"owner-session",11,"observation-next",{})
