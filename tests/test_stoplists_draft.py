from types import SimpleNamespace
import asyncio
import json

import pytest
from routes import stoplists_draft as draft


POINTS=[{"key":"a","territory":"10"},{"key":"b","territory":"20"}]
PLAN={"territory":"10","restaurants":["a"],"chat":"-1001234567890","topic":"42",
      "time":"15:30","days":[1,3,7],"report":True,"monitor":True}


def test_only_validation_and_never_activated():
    assert draft.validate_plan(PLAN,POINTS)=={
        "valid":True,"saved":False,"active":False,"restaurants":1}


@pytest.mark.parametrize("change",[
    {"restaurants":["b"]},{"restaurants":["a","a"]},{"restaurants":["office"]},
    {"territory":"20"},{"chat":"@some_group"},{"chat":"123"},{"topic":"0"},
    {"time":"24:00"},{"time":""},{"days":[]},{"days":[True]},{"days":[1,1]},{"report":1},
    {"monitor":"true"},{"unknown":True}])
def test_reject_cross_territory_and_invalid_fields(change):
    with pytest.raises(ValueError):
        draft.validate_plan({**PLAN,**change},POINTS)


def test_draft_route_owner_flag_and_revocation(monkeypatch):
    async def case():
        async def auth(_):
            return {"user_id":91,"is_super_admin":True},None
        async def run(fn,*args):
            assert fn is draft.catalog and args==(91,)
            return POINTS
        async def body():
            return PLAN
        request=SimpleNamespace(content_type="application/json",content_length=100,
                                match_info={"operation":"validate"},json=body)
        monkeypatch.setattr(draft,"portal_admin_request",lambda _:True)
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
        monkeypatch.setattr(draft,"get_admin_user",auth)
        monkeypatch.setattr(draft,"_run",run)
        monkeypatch.delenv(draft.FLAG,raising=False)
        assert (await draft.handle_draft(request)).status==404
        monkeypatch.setenv(draft.FLAG,"1")
        result=await draft.handle_draft(request)
        assert result.status==200 and result.headers["Cache-Control"]=="no-store"
        assert json.loads(result.text)["data"]["active"] is False
        async def ordinary(_):
            return {"user_id":91,"is_super_admin":False},None
        monkeypatch.setattr(draft,"get_admin_user",ordinary)
        assert (await draft.handle_draft(request)).status==403
        monkeypatch.setattr(draft,"get_admin_user",auth)
        async def revoked(*_):
            raise PermissionError()
        monkeypatch.setattr(draft,"_run",revoked)
        assert (await draft.handle_draft(request)).status==403
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:True)
        assert (await draft.handle_draft(request)).status==403
    asyncio.run(case())


def test_modes_are_independent_and_report_schedule_only_required_when_enabled():
    for plan in (
        {**PLAN,"report":False,"monitor":True,"days":[],"time":""},
        {**PLAN,"report":True,"monitor":False},
        {**PLAN,"report":False,"monitor":False,"days":[],"time":""},
    ):
        result=draft.validate_plan(plan,POINTS)
        assert result["valid"] and result["saved"] is False and result["active"] is False

def test_persistence_off_even_owner_and_missing_storage(monkeypatch):
    async def case():
        async def auth(_):return {"user_id":91,"is_super_admin":True},None
        async def body():return {}
        request=SimpleNamespace(content_type="application/json",content_length=2,
                                match_info={"operation":"list"},json=body)
        monkeypatch.setattr(draft,"portal_admin_request",lambda _:True)
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
        monkeypatch.setattr(draft,"get_admin_user",auth)
        monkeypatch.setenv(draft.FLAG,"1")
        monkeypatch.delenv(draft.PERSIST_FLAG,raising=False)
        assert (await draft.handle_draft(request)).status==404
        monkeypatch.setenv(draft.PERSIST_FLAG,"1")
        async def missing(*_):raise draft.DatabaseError()
        monkeypatch.setattr(draft,"_run",missing)
        assert (await draft.handle_draft(request)).status==503
    asyncio.run(case())
