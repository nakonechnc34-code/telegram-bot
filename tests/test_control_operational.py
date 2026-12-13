import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from routes import control
from routes.control_operational import build_report, compare_network, compare_repeats

NOW = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
ROW = {"id": 42, "restaurant_key": "a", "restaurant_name": "Океания",
       "version_id": 8, "version": 1, "score": 50, "due_at": NOW, "completed_at": NOW,
       "definition": {"title": "Гостевой визит", "sections": [{"title": "Сервис", "questions": [
           {"type": "yes_no_na", "text": "Uniform", "weight": 1, "required": True, "critical": True},
           {"type": "yes_no_na", "text": "Greeting", "weight": 1},
           {"type": "yes_no_na", "text": "Optional", "weight": 1}]}]},
       "answers": {"0:0": {"value":"no","comment":"Fix uniform"}, "0:1":"yes","0:2":"na"}}
TASK = {"id": 18, "question_key":"0:0", "status":"review", "due_at":NOW,
        "overdue":True, "after_photo_ids":["12"]}


def test_operational_projection_keeps_saved_score_and_marks_unavailable_corrections():
    sections = control.report_sections(ROW["definition"],ROW["answers"],{"0:0":"9"})
    history = [{"completed_at": NOW,"score":50},{"completed_at":NOW,"score":70}]
    row = dict(ROW, score=49.75, guest_id=123, completed_by=123)
    report = build_report(row,ROW["definition"],sections,history,[],NOW)
    assert report["score"] == 49.75
    assert report["delta_pp"] == -20.25
    assert report["summary"]["excluded"] == 1
    assert report["photo_count"] == 1
    assert report["violations"][0]["before_photo_id"] == "9"
    assert report["violations"][0]["correction"] is None
    assert report["corrections"]["unavailable"] == 1
    assert report["auditor_identity"] == "hidden"
    assert "guest_id" not in report and "completed_by" not in report
    assert report["network_comparison"] is None and report["repeat_analysis"] is None


def test_operational_projection_refreshes_corrections_without_changing_score():
    sections = control.report_sections(ROW["definition"],ROW["answers"],{"0:0":"9"})
    first = build_report(ROW,ROW["definition"],sections,[],[TASK],NOW)
    second = build_report(ROW,ROW["definition"],sections,[],[dict(TASK,status="closed",overdue=False)],NOW)
    assert first["score"] == second["score"] == 50
    assert first["corrections"]["overdue"] == 1
    assert second["corrections"]["overdue"] == 0
    assert second["violations"][0]["correction"]["after_photo_ids"] == ["12"]
    assert second["history"] == [] and second["delta_pp"] is None


def req(body):
    return SimpleNamespace(app={},path="/api/control/checks/operational",
                           json=AsyncMock(return_value=body))


@pytest.mark.parametrize("role,scope,guest,manager", [
    ({"is_super_admin":True},None,None,True),
    ({"position":"HR","is_admin":True,"restaurant_key":"b","permissions":{"control_access":True},"control_client_kind":"mobile"},None,None,True),
    ({"position":"Территориальный управляющий","permissions":{"control_access":True},"control_client_kind":"desktop"},None,None,True),
    ({"position":"Территориальный управляющий","permissions":{"control_access":True},"control_client_kind":"mobile"},None,None,False),
    ({"position":"УС","restaurant_key":"a","permissions":{"control_access":True}},["a"],None,False),
    ({"position":"Тайный гость","permissions":{"control_access":True},"control_client_kind":"mobile"},[],123,False),
])
def test_operational_route_scopes_data(monkeypatch,role,scope,guest,manager):
    user = {"user_id":123, **role}
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value=user))
    pool = MagicMock()
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.fetchrow = AsyncMock(return_value=ROW)
    conn.fetch = AsyncMock(side_effect=[[{"id":9,"question_key":"0:0"}],
                                       [{"completed_at":NOW,"score":50}]] + ([] if guest else [[TASK]]) + ([[]] if scope is None else []))
    conn.fetchval = AsyncMock(return_value=NOW)
    monkeypatch.setattr(control.db,"get_pool",lambda app:pool)
    response = asyncio.run(control.operational_report(req({"id":42})))
    assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
    assert conn.fetchrow.call_args.args[1:] == (42,scope,guest)
    assert conn.fetch.call_args_list[1].args[1:] == ("a",8,NOW,42,guest)
    assert "LIMIT 5" in conn.fetch.call_args_list[1].args[0]
    assert conn.fetch.await_count == (2 if guest else 4 if scope is None else 3)
    if scope is None:
        query, *params = conn.fetch.call_args_list[3].args
        assert "DISTINCT ON (c.restaurant_key)" in query and "90 days" in query
        assert "(c.completed_at,c.id)<=($2,$3)" in query
        assert params == [8,NOW,42]
    if not guest:
        assert conn.fetch.call_args_list[2].args[1:] == (42,manager,123)
    else:
        assert json.loads(response.text)["report"]["violations"][0]["correction"] is None
    conn.transaction.assert_called_once_with(isolation="repeatable_read",readonly=True)
    conn.execute.assert_not_called()


@pytest.mark.parametrize("body", [None,{},{"id":True},{"id":-1},{"id":"42"}])
def test_operational_invalid_ids(monkeypatch,body):
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value={"user_id":1,"is_super_admin":True}))
    pool = MagicMock()
    monkeypatch.setattr(control.db,"get_pool",lambda app:pool)
    assert asyncio.run(control.operational_report(req(body))).status == 400
    pool.acquire.assert_not_called()


def test_operational_no_session(monkeypatch):
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value=None))
    assert asyncio.run(control.operational_report(req({"id":42}))).status == 403


def test_network_comparison_excludes_unscored_preserves_zero_and_ties():
    latest=[
        {"score":50,"answers":ROW["answers"],"photo_keys":["0:0"]},
        {"score":50,"answers":ROW["answers"],"photo_keys":["0:0"]},
        {"score":100,"answers":{"0:0":"yes","0:1":"yes","0:2":"na"},"photo_keys":[]},
        {"score":0,"answers":{"0:0":"no","0:1":"no","0:2":"na"},"photo_keys":[]},
        {"score":None,"answers":{},"photo_keys":[]},
    ]
    data=compare_network(ROW,ROW["definition"],latest,control.report_sections)
    assert data["rank"] == 2
    assert data["scored_restaurants"] == 4 and data["checked_restaurants"] == 5
    assert data["average_score"] == 50 and data["delta_pp"] == 0
    assert data["sections"] == [{"index":0,"average_score":50,"sample_count":4}]
    assert not any(key in data for key in ("answers","restaurant_key","guest_id"))
    empty=compare_network(dict(ROW,score=None),ROW["definition"],[],control.report_sections)
    assert empty["rank"] is None and empty["average_score"] is None


def test_repeats_are_consecutive_and_unknown_is_not_success():
    sections=control.report_sections(ROW["definition"],ROW["answers"],{"0:0":"1"})
    fail={"answers":ROW["answers"],"photo_keys":["0:0"]}
    passed={"answers":{"0:0":"yes","0:1":"yes"},"photo_keys":[]}
    unknown={"answers":{},"photo_keys":[]}
    result=compare_repeats(ROW["definition"],sections,[fail,fail,passed,fail],control.report_sections)
    assert result["repeat_count"]==1
    assert result["items"]["0:0"] == {"previous_failed":True,"consecutive":2,"lower_bound":False,"prior_checks":3}
    result=compare_repeats(ROW["definition"],sections,[fail,unknown,fail],control.report_sections)
    assert result["items"]["0:0"]["previous_failed"] is None
    assert result["items"]["0:0"]["lower_bound"]
    result=compare_repeats(ROW["definition"],sections,[fail]*5,control.report_sections)
    assert result["items"]["0:0"]["consecutive"]==5
    assert result["items"]["0:0"]["lower_bound"]


def test_pdf_rejects_large_evidence_before_reading_binary(monkeypatch):
    user={"user_id":123,"is_super_admin":True}
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value=user))
    pool=MagicMock()
    conn=pool.acquire.return_value.__aenter__.return_value
    conn.transaction=MagicMock()
    conn.transaction.return_value.__aenter__=AsyncMock()
    conn.transaction.return_value.__aexit__=AsyncMock()
    conn.fetchrow=AsyncMock(return_value=ROW)
    conn.fetch=AsyncMock(side_effect=[
        [{"id":9,"question_key":"0:0"}], [{"completed_at":NOW,"score":50}],
        [], [{"id":9,"size":40*1024*1024+1}]
    ])
    conn.fetchval=AsyncMock()
    monkeypatch.setattr(control.db,"get_pool",lambda app:pool)
    request=req({"id":42,"photo_ids":[999]})
    request.path="/api/control/checks/operational/pdf"
    response=asyncio.run(control.operational_report(request))
    assert response.status==413
    assert json.loads(response.text)=={"error":"report_photo_limit"}
    assert conn.fetch.call_args_list[3].args[1:]==(42,[9])
    assert conn.fetch.await_count==4
    assert all("control_task" not in call.args[0] for call in conn.fetch.call_args_list)
    conn.fetchval.assert_not_awaited()


def test_pdf_rejects_excessive_photo_count_without_loading_evidence(monkeypatch):
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value={"user_id":123,"is_super_admin":True}))
    pool=MagicMock()
    conn=pool.acquire.return_value.__aenter__.return_value
    conn.transaction=MagicMock()
    conn.transaction.return_value.__aenter__=AsyncMock()
    conn.transaction.return_value.__aexit__=AsyncMock()
    conn.fetchrow=AsyncMock(return_value=ROW)
    conn.fetch=AsyncMock(side_effect=[
        [{"id":i,"question_key":str(i)} for i in range(1,202)],
        [{"completed_at":NOW,"score":50}], []
    ])
    conn.fetchval=AsyncMock()
    monkeypatch.setattr(control.db,"get_pool",lambda app:pool)
    request=req({"id":42})
    request.path="/api/control/checks/operational/pdf"
    response=asyncio.run(control.operational_report(request))
    assert response.status==413
    assert conn.fetch.await_count==3
    conn.fetchval.assert_not_awaited()


def test_public_report_page_is_only_shell_and_has_security_headers():
    from app import handle_control_operational_page, security_headers_middleware

    async def run():
        request=SimpleNamespace(path="/control/operational")
        response=await security_headers_middleware(request,handle_control_operational_page)
        assert response.status==200
        assert response.content_type=="text/html"
        assert "no-store" in response.headers["Cache-Control"]
        assert response.headers["Referrer-Policy"]=="no-referrer"
        assert response.headers["X-Frame-Options"]=="DENY"
        assert "noindex" in response.headers["X-Robots-Tag"]
        csp=response.headers["Content-Security-Policy"]
        assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp
        assert "'unsafe-inline'" not in csp
        assert 'id="login" hidden' in response.text
        assert 'id="workspace" hidden' in response.text
        assert 'id="report"></article>' in response.text
        assert "CI Restaurant" not in response.text
    asyncio.run(run())


@pytest.mark.parametrize("role,scope,all_evidence",[
    ({"position":"HR","is_admin":True,"permissions":{"control_access":True}},None,True),
    ({"position":"HR","is_admin":True,"permissions":{}},None,True),
    ({"position":"HR","is_admin":True,"is_fired":True,"permissions":{"control_access":True}},[],False),
    ({"position":"УС","permissions":{"control_access":True,"control_view_all":True}},["a"],False),
    ({"position":"Кассир","permissions":{"control_access":True}},[],False),
    ({"position":"Тайный гость","permissions":{"control_access":True,"control_manage":True}},[],False),
])
def test_completed_report_permission_matrix(role,scope,all_evidence):
    user={"user_id":123,"restaurant_key":"a","control_client_kind":"mobile",**role}
    assert asyncio.run(control.completed_report_scope(user))==scope
    assert control.completed_report_task_view(user) is all_evidence
    if role["position"]=="HR" and all_evidence:
        assert asyncio.run(control.restaurant_scope(user)) is None
        assert control.task_manager(user)


@pytest.mark.parametrize("role,scope,manager",[
    ({"position":"HR","is_admin":True,"permissions":{"control_access":True}},None,True),
    ({"position":"УС","permissions":{"control_access":True}},["a"],False),
    ({"position":"Территориальный управляющий","permissions":{"control_access":True}},None,False),
])
def test_operational_evidence_is_completed_and_scoped(monkeypatch,role,scope,manager):
    user={"user_id":123,"restaurant_key":"a","control_client_kind":"mobile",**role}
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value=user))
    pool=MagicMock()
    conn=pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow=AsyncMock(return_value=None)
    monkeypatch.setattr(control.db,"get_pool",lambda app:pool)
    request=req({"id":18,"kind":"after","photo_id":"12"})
    request.path="/api/control/checks/operational/evidence"
    response=asyncio.run(control.operational_evidence_photo(request))
    assert response.status==404
    sql,*params=conn.fetchrow.call_args.args
    assert "c.completed_at IS NOT NULL" in sql
    assert "t.id=$1 AND p.id=$2" in sql
    assert params==[18,12,scope,manager,123,bool(role.get('position')=='HR')]
    assert 'control_guest_evidence_public(c)' in sql


def test_guest_cannot_read_operational_correction_evidence(monkeypatch):
    guest={"user_id":123,"position":"Тайный гость","permissions":{"control_access":True}}
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value=guest))
    pool=MagicMock()
    monkeypatch.setattr(control.db,"get_pool",pool)
    assert asyncio.run(control.operational_evidence_photo(req({"id":18,"kind":"after","photo_id":"12"}))).status==403
    pool.assert_not_called()


@pytest.mark.parametrize("role,visible",[
    ({"is_super_admin":True},True),
    ({"position":"HR","is_admin":True,"permissions":{"control_access":True}},True),
    ({"position":"УС","permissions":{"control_access":True}},False),
    ({"position":"Тайный гость","permissions":{"control_access":True}},True),
])
def test_unapproved_guest_report_privacy_projection(role,visible):
    definition=dict(ROW["definition"],category="mystery_guest")
    row=dict(ROW,is_guest_audit=True,evidence_public=False)
    assert control.guest_report_pending(role,row,definition) is (not visible)
    assert not control.guest_report_pending(role,dict(row,evidence_public=True),definition)
    sections=control.report_sections(definition,ROW["answers"],{"0:0":"9"})
    control.hide_unreviewed_report_evidence(sections)
    assert sections[0]["score"]==50 and sections[0]["failed"]==1
    assert sections[0]["items"][0]["comment"]==""
    assert sections[0]["items"][0]["photo_id"] is None
    assert sections[0]["items"][0]["value"]=="no"


@pytest.mark.parametrize("role",[
    {"position":"УС","permissions":{"control_access":True,"control_manage":True}},
    {"position":"Тайный гость","permissions":{"control_access":True}},
    {"is_super_admin":True,"control_client_kind":"mobile"},
])
def test_review_guest_report_rejects_unauthorized_publishers(monkeypatch,role):
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value=role))
    pool=MagicMock()
    monkeypatch.setattr(control.db,"get_pool",pool)
    assert asyncio.run(control.review_guest_report(req({"id":42,"revision":"1","approved":True}))).status==403
    pool.assert_not_called()


def native_request(token="a"*64, **overrides):
    form = {"id":"42","kind":"mobile","session_hint":token[-16:]}
    request = SimpleNamespace(app={},path="/api/control/checks/operational/download",
        headers={"Origin":"https://wokkeruser.ru","Sec-Fetch-Site":"same-origin"},
        host="wokkeruser.ru",content_type="application/x-www-form-urlencoded",
        content_length=80,cookies={control.SESSION_COOKIE_NAMES["mobile"]:token},
        post=AsyncMock(return_value=form))
    for k,v in overrides.items():
        setattr(request,k,v)
    return request


def test_native_pdf_session_requires_matching_cookie_and_scope_hint():
    import hashlib
    token="a"*64
    assert asyncio.run(control.native_pdf_session(native_request(token))) == (
        hashlib.sha256(token.encode()).hexdigest(),"mobile",42)


@pytest.mark.parametrize("overrides",[
    {"cookies":{}},
    {"cookies":{control.SESSION_COOKIE_NAMES["mobile"]:"b"*64}},
    {"headers":{"Origin":"https://other.example","Sec-Fetch-Site":"same-origin"}},
    {"headers":{"Origin":"https://wokkeruser.ru","Sec-Fetch-Site":"cross-site"}},
    {"content_type":"application/json"},
    {"content_length":1025},
    {"post":AsyncMock(return_value={"id":"42","kind":"mobile","session_hint":"a"*16,"extra":"x"})},
    {"post":AsyncMock(return_value={"id":"42","kind":"mobile","session_hint":"b"*16})},
    {"post":AsyncMock(return_value={"id":"42","kind":"desktop","session_hint":"a"*16})},
    {"post":AsyncMock(return_value={"id":"-1","kind":"mobile","session_hint":"a"*16})},
])
def test_native_pdf_rejects_bad_requests_before_database(monkeypatch,overrides):
    auth=AsyncMock(side_effect=AssertionError("Invalid native download accessed authentication"))
    monkeypatch.setattr(control,"control_user",auth)
    result=asyncio.run(control.operational_report(native_request(**overrides)))
    assert result.status==403 and result.headers["Cache-Control"]=="no-store"
    auth.assert_not_awaited()


def test_native_pdf_refuses_other_session_kind(monkeypatch):
    auth=AsyncMock(return_value={"user_id":1,"control_client_kind":"desktop","is_super_admin":True})
    monkeypatch.setattr(control,"control_user",auth)
    result=asyncio.run(control.operational_report(native_request()))
    assert result.status==403
    assert auth.await_args.kwargs["session_digest"]


def test_pdf_filename_contains_restaurant_audit_date_and_id_without_header_injection():
    from urllib.parse import unquote
    row=dict(ROW,restaurant_name='Океания/\\\r\n"')
    header=control.pdf_content_disposition(row,{"title":"Гостевой визит"})
    assert header.startswith('attachment; filename="')
    assert header.isascii() and "\r" not in header and "\n" not in header
    name=unquote(header.split("filename*=UTF-8''",1)[1])
    assert name=="WOKKER — Океания — Гостевой визит — 2026-11-29 — 42.pdf"
    assert not any(c in name for c in "/\\\r\n")

def test_only_control_mobile_page_allows_blob_images():
    from aiohttp import web
    from app import security_headers_middleware

    async def page(_request):
        return web.Response(text="<html></html>", content_type="text/html")

    async def run():
        for path in ("/control/mobile", "/control/mobile/", "/control", "/control/operational", "/"):
            response = await security_headers_middleware(SimpleNamespace(path=path), page)
            csp = response.headers["Content-Security-Policy"]
            directives = dict(item.strip().split(maxsplit=1) for item in csp.split(";") if item.strip())
            assert ("blob:" in directives["img-src"].split()) == (path in ("/control/mobile", "/control/mobile/"))
            assert all("blob:" not in value for name, value in directives.items() if name != "img-src")
            assert "no-store" in response.headers["Cache-Control"]

    asyncio.run(run())


def test_network_audit_read_role_does_not_change_management_or_guest_visibility(monkeypatch):
    from routes import control
    monkeypatch.setattr(control, "executable_template", lambda definition: definition.get("valid", True))
    allowed = {"control_access": True, "control_view_all": True}
    for position in ("специалист  по стандартам", "Территориальный управляющий",
                     "HR‑специалист", "Руководитель проекта"):
        user = {"position": position, "permissions": allowed, "restaurant_key": "test"}
        assert control.control_audit_staff(user)
        for category in ("audit", "checklist", "mystery_guest"):
            assert control.self_template_allowed(user, {"category": category})
        assert not control.self_template_allowed(user, {"category": "audit", "valid": False})
        assert not control.control_audit_staff(dict(user, permissions={}))
    for position in ("Аудитор", "Сотрудник", "Управляющий сменой"):
        user = {"position": position, "permissions": allowed}
        assert not control.control_audit_staff(user)
        assert not control.self_template_allowed(user, {"category": "mystery_guest"})
    guest = {"position": "Тайный гость", "permissions": allowed}
    assert not control.control_audit_staff(guest)
    assert control.self_template_allowed(guest, {"category": "mystery_guest"})
    assert not control.self_template_allowed(guest, {"category": "audit"})
