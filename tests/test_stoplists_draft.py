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


def _identity_fixture(**override):
    return {"role_name":"app_fixture","session_name":"app_fixture","database_identity":"fixture_db",
            "pg_version":170011,**{k: False for k in draft._ID_FLAGS},**override}


def test_identity_projection_fails_closed_and_never_exposes_database_or_unverified_role():
    actual=_identity_fixture(can_login=True)
    result=draft._identity_result(actual,actual)
    assert result=={"status":"identity_confirmed","identity_confirmed":True,
                    "active":False,"runtime_role":"app_fixture","postgres_version_num":170011,
                    "role":{k:actual[k] for k in draft._ID_FLAGS}}
    assert "fixture_db" not in str(result)
    refused={"status":"identity_unverified","identity_confirmed":False,"active":False}
    for left,right in (
        (actual,_identity_fixture(role_name="other",session_name="other",can_login=True)),
        (actual,_identity_fixture(database_identity="different",can_login=True)),
        (actual,_identity_fixture(can_login=True,pg_version=160000)),
        (actual,_identity_fixture(can_login=True,bypass_rls=True)),
        (_identity_fixture(role_name="wrong",session_name="app"),_identity_fixture(role_name="wrong",session_name="app")),
        (_identity_fixture(role_name="unsafe role",session_name="unsafe role"),_identity_fixture(role_name="unsafe role",session_name="unsafe role")),
        ({**actual,"credential":"must never appear"},actual),
        (_identity_fixture(pg_version=True),_identity_fixture(pg_version=True)),
        (None,actual),
    ):
        assert draft._identity_result(left,right)==refused


def test_readiness_route_only_preview_superadmin_and_fixed_body(monkeypatch):
    async def case():
        body_value={}
        async def body():return body_value
        p=object()
        request=SimpleNamespace(content_type="application/json",content_length=2,
                                match_info={"operation":"readiness"},json=body,app=p)
        calls=[]
        async def auth(_):return {"user_id":91,"is_super_admin":True},None
        async def attestation(actor,pool):
            calls.append((actor,pool))
            return draft._identity_result(_identity_fixture(),_identity_fixture())
        monkeypatch.setattr(draft,"get_admin_user",auth)
        monkeypatch.setattr(draft,"get_pool",lambda app:p if app is p else None)
        monkeypatch.setattr(draft,"portal_admin_request",lambda _:True)
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
        monkeypatch.setattr(draft,"_runtime_identity",attestation)
        monkeypatch.delenv(draft.FLAG,raising=False)
        monkeypatch.delenv(draft.PERSIST_FLAG,raising=False)
        assert (await draft.handle_draft(request)).status==404
        monkeypatch.setenv(draft.FLAG,"1")
        monkeypatch.setenv(draft.PERSIST_FLAG,"1")
        assert (await draft.handle_draft(request)).status==404
        monkeypatch.delenv(draft.PERSIST_FLAG)
        monkeypatch.setattr(draft,"portal_admin_request",lambda _:False)
        assert (await draft.handle_draft(request)).status==403
        monkeypatch.setattr(draft,"portal_admin_request",lambda _:True)
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:True)
        assert (await draft.handle_draft(request)).status==403
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
        async def ordinary(_):return {"user_id":91,"is_super_admin":False},None
        monkeypatch.setattr(draft,"get_admin_user",ordinary)
        assert (await draft.handle_draft(request)).status==403
        monkeypatch.setattr(draft,"get_admin_user",auth)
        body_value={"role":"untrusted"}
        assert (await draft.handle_draft(request)).status==400
        assert calls==[]
        body_value={}
        response=await draft.handle_draft(request)
        assert response.status==200 and response.headers["Cache-Control"]=="no-store"
        assert json.loads(response.text)["data"]["runtime_role"]=="app_fixture"
        assert calls==[(91,p)]
        async def revoked(*_):raise PermissionError()
        monkeypatch.setattr(draft,"_runtime_identity",revoked)
        assert (await draft.handle_draft(request)).status==403
        async def unavailable(*_):raise asyncio.TimeoutError()
        monkeypatch.setattr(draft,"_runtime_identity",unavailable)
        assert (await draft.handle_draft(request)).status==503
    asyncio.run(case())



def test_source_identity_only_explicit_owner_and_no_leaks(monkeypatch):
    async def case():
        from utils import iiko_shared_admission as admission
        from utils.iiko_stoplists_owner_preflight import credential_relations
        body_value={}
        async def body():return body_value
        request=SimpleNamespace(content_type="application/json",content_length=2,
                            match_info={"operation":"source-identity"},json=body)
        async def owner(_):return {"user_id":91,"is_super_admin":True},None
        async def unauth(_):return None,401
        async def ordinary(_):return {"user_id":93,"is_super_admin":False},None
        calls=[]
        async def run(fn,*args):
            assert fn is draft._source_identity and args==(91,)
            calls.append(args)
            return credential_relations()
        monkeypatch.setattr(draft,"portal_admin_request",lambda _:True)
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
        monkeypatch.setattr(draft,"get_admin_user",owner)
        monkeypatch.setattr(draft,"_run",run)
        monkeypatch.setenv(draft.FLAG,"1")
        monkeypatch.setenv(draft.PERSIST_FLAG,"1")
        monkeypatch.delenv(draft.SOURCE_IDENTITY_FLAG,raising=False)
        assert (await draft.handle_draft(request)).status==404
        monkeypatch.setenv(draft.SOURCE_IDENTITY_FLAG,"1")
        monkeypatch.delenv(draft.PERSIST_FLAG)
        assert (await draft.handle_draft(request)).status==404
        monkeypatch.setenv(draft.PERSIST_FLAG,"1")
        monkeypatch.setattr(draft,"portal_admin_request",lambda _:False)
        assert (await draft.handle_draft(request)).status==403
        monkeypatch.setattr(draft,"portal_admin_request",lambda _:True)
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:True)
        assert (await draft.handle_draft(request)).status==403
        monkeypatch.setattr(draft,"is_mobile_portal_session",lambda _:False)
        monkeypatch.setattr(draft,"get_admin_user",unauth)
        assert (await draft.handle_draft(request)).status==401
        monkeypatch.setattr(draft,"get_admin_user",ordinary)
        assert (await draft.handle_draft(request)).status==403
        monkeypatch.setattr(draft,"get_admin_user",owner)
        body_value={"credential":"untrusted"}
        assert (await draft.handle_draft(request)).status==400 and not calls
        body_value={}
        for names in (admission._CREDENTIALS,admission._ROSTER_CREDENTIALS):
            for k,name in names.items():monkeypatch.setenv(name,"SYNTHETIC-"+k)
        response=await draft.handle_draft(request)
        assert response.status==200 and response.headers["Cache-Control"]=="no-store"
        assert json.loads(response.text)["data"]=={"sales_configured":True,"roster_configured":True,
            "same_company_key":True,"same_full_credential":True,"stoplist_permission_verified":False,
            "provider_calls":0,"publication_allowed":False}
        assert "SYNTHETIC" not in response.text
        async def invalid(*_):return {**credential_relations(),"credential":"SYNTHETIC_SECRET"}
        monkeypatch.setattr(draft,"_run",invalid)
        response=await draft.handle_draft(request)
        assert response.status==503 and "SYNTHETIC" not in response.text
        async def revoked(*_):raise PermissionError()
        monkeypatch.setattr(draft,"_run",revoked)
        assert (await draft.handle_draft(request)).status==403
        async def flag_revoked(*_):
            monkeypatch.delenv(draft.SOURCE_IDENTITY_FLAG)
            return credential_relations()
        monkeypatch.setattr(draft,"_run",flag_revoked)
        assert (await draft.handle_draft(request)).status==404
    asyncio.run(case())
