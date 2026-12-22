"""Owner-only grant controls, concurrency and lifecycle on synthetic PostgreSQL."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import make_mocked_request
from psycopg2.extras import RealDictCursor

from routes import mobile_medbook_grants as grants, mobile_medbooks
from tests.test_workspace_postgres import workspace_db


def call_http(monkeypatch, headers, body, *, operation="save", user=None):
    request = make_mocked_request("POST", f"/api/admin/mobile-medbook-grant/{operation}",
                                  headers=headers, match_info={"operation":operation})
    request.json = AsyncMock(return_value=body)
    run = AsyncMock(return_value=(200,{"enabled":True,"revision":"1"}))
    monkeypatch.setattr(grants,"_run",run)
    monkeypatch.setattr(grants,"get_admin_user", AsyncMock(return_value=(user,None)))
    result = asyncio.run(grants.handle(request))
    assert "no-store" in result.headers["Cache-Control"]
    return result, run


HEADERS = {"Host":"wokkeruser.ru", "Origin":"https://wokkeruser.ru", "Sec-Fetch-Site":"same-origin",
           "Content-Type":"application/json","Content-Length":"51","X-Wokker-Portal":"admin"}
BODY = {"user_id":4,"enabled":True,"revision":"0"}
OWNER = {"user_id":1,"is_super_admin":True}


def test_default_off_does_not_read_or_write(monkeypatch):
    monkeypatch.delenv("WOKKER_MOBILE_MEDBOOK_GRANTS_ENABLED",raising=False)
    for operation in ("read","save"):
        result, write = call_http(monkeypatch,HEADERS,BODY,operation=operation,user=OWNER)
        assert result.status == 404 and not write.called


@pytest.mark.parametrize("change",[
    {"Origin":"https://evil.invalid"}, {"Origin":"https://sub.wokkeruser.ru"}, {"Origin":"null"},
    {"Host":"other.invalid"}, {"Sec-Fetch-Site":"cross-site"}, {"X-Wokker-Portal":"staff"},
    {"Cookie":"__Host-wokker_portal=m."+"a"*43},
])
def test_cross_origin_old_token_and_mobile_cookie_never_reach_db(monkeypatch,change):
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOK_GRANTS_ENABLED","1")
    result, write = call_http(monkeypatch, HEADERS | change, BODY,user=OWNER)
    assert result.status == 403 and not write.called
    result, write = call_http(monkeypatch,{k:v for k,v in HEADERS.items() if k != "Origin"},BODY,user=OWNER)
    assert result.status == 403 and not write.called


@pytest.mark.parametrize("body",[
    {"user_id":True,"enabled":True,"revision":"0"},
    {"user_id":4,"enabled":"true","revision":"0"}, {"user_id":4,"enabled":True,"revision":0},
    {"user_id":4,"enabled":True,"revision":"00"}, {"user_id":4,"enabled":True,"revision":"9223372036854775808"},
    BODY | {"permissions":{"admin_access":True}}, {"user_id":4}, [BODY],
])
def test_strict_payload(monkeypatch,body):
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOK_GRANTS_ENABLED","1")
    result, write = call_http(monkeypatch,HEADERS,body,user=OWNER)
    assert result.status == 400 and not write.called


def test_desktop_owner_only(monkeypatch):
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOK_GRANTS_ENABLED","1")
    for actor in (None,{"user_id":2,"is_super_admin":False},{"user_id":2,"is_super_admin":"true"}):
        result, write = call_http(monkeypatch,HEADERS,BODY,user=actor)
        assert result.status == 403 and not write.called
    result, write = call_http(monkeypatch,HEADERS,BODY,user=OWNER)
    assert result.status == 200 and write.await_args.args == (grants._apply,1,4,True,True,0)


@pytest.fixture
def grant_db(workspace_db,monkeypatch):
    with workspace_db() as db, db.cursor() as cur:
        cur.execute("""CREATE TABLE positions(id serial PRIMARY KEY,name text UNIQUE NOT NULL,is_archived boolean DEFAULT false);
                       INSERT INTO positions(name) VALUES ('Специалист по стандартам');
                       UPDATE users SET position='Специалист по стандартам',
                           permissions='{"control_access":true,"other":{"keep":"value"}}' WHERE user_id=4;
                       UPDATE users SET position='Специалист по стандартам',permissions='{"do_not_touch":true}'
                           WHERE user_id=7;""")
        migration = (Path(__file__).parents[1]/"database/064_mobile_medbook_grants.sql").read_text()
        cur.execute(migration)
        cur.execute(migration)
    monkeypatch.setattr(grants,"get_conn",workspace_db)
    monkeypatch.setattr(mobile_medbooks,"get_conn",workspace_db)
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED","1")
    return workspace_db


def test_one_key_and_private_journal_revision_idempotency(grant_db):
    assert grants._apply(2,4,True,True,0)[0] == 403
    assert grants._apply(1,1,True,True,0)[0] == 403
    assert grants._apply(1,5)[0] == 404
    assert grants._apply(1,7)[0] == 404
    assert grants._apply(1,4) == (200,{"enabled":False,"revision":"0"})
    assert grants._apply(1,4,True,True,0) == (200,{"enabled":True,"revision":"1"})
    assert grants._apply(1,4,True,True,0)[0] == 409
    assert grants._apply(1,4,True,True,1) == (200,{"enabled":True,"revision":"1"})
    with grant_db() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT permissions,medbook,is_admin,is_super_admin,login,position,is_fired
                       FROM users WHERE user_id=4""")
        stale_session_actor = dict(cur.fetchone())
        assert stale_session_actor["permissions"] == {"control_access":True,"other":{"keep":"value"},"mobile_medbooks_network":True}
        assert stale_session_actor["medbook"]=={} and stale_session_actor["is_admin"] is False
        assert mobile_medbooks.capability(stale_session_actor) == "network_edit"
    assert grants._apply(1,4,True,False,1) == (200,{"enabled":False,"revision":"2"})
    # A cached positive entitlement cannot bypass the data transaction after revoke.
    assert mobile_medbooks.capability(stale_session_actor) == "network_edit"
    assert mobile_medbooks.execute(4,"list",{}) == (403,{"error":"forbidden"})
    assert mobile_medbooks.execute(4,"get",{"id":5}) == (403,{"error":"forbidden"})
    assert mobile_medbooks.execute(4,"date",{"id":5,"section":"doctors","reference":10,
                                            "date":"2026-06-07","expected":None}) == (403,{"error":"forbidden"})
    with grant_db() as db, db.cursor() as cur:
        cur.execute("SELECT actor_user_id,target_user_id,action FROM mobile_medbook_grant_audit ORDER BY id")
        assert cur.fetchall()==[(1,4,"granted"),(1,4,"revoked")]
        cur.execute("SELECT permissions,medbook FROM users WHERE user_id=4")
        assert cur.fetchone()==({"control_access":True,"other":{"keep":"value"}},{})


@pytest.mark.parametrize("change,restore",[
    ("position='Повар'","position='Специалист по стандартам'"),
    ("is_admin=true","is_admin=false"), ("is_super_admin=true","is_super_admin=false"),
    ("is_fired=true","is_fired=false"), ("login=NULL","login='aaa04'"),
])
def test_role_restore_never_resurrects_grant(grant_db,change,restore):
    assert grants._apply(1,4,True,True,0)[0] == 200
    with grant_db() as db, db.cursor() as cur:
        cur.execute(f"UPDATE users SET {change} WHERE user_id=4")
        cur.execute(f"UPDATE users SET {restore} WHERE user_id=4")
    assert grants._apply(1,4)==(200,{"enabled":False,"revision":"3"})
    assert grants._apply(1,4,True,False,1)[0] == 409
    with grant_db() as db, db.cursor() as cur:
        cur.execute("SELECT actor_user_id,target_user_id,action FROM mobile_medbook_grant_audit ORDER BY id")
        assert cur.fetchall()==[(1,4,"granted"),(None,4,"employee_changed")]


def test_catalog_archive_duplicate_and_reopen_never_restore_grant(grant_db):
    assert grants._apply(1,4,True,True,0)[0] == 200
    with grant_db() as db, db.cursor() as cur:
        cur.execute("UPDATE positions SET is_archived=true")
    assert grants._apply(1,4)[0] == 404
    with grant_db() as db, db.cursor() as cur:
        cur.execute("UPDATE positions SET is_archived=false")
    assert grants._apply(1,4)==(200,{"enabled":False,"revision":"2"})
    assert grants._apply(1,4,True,True,2)[0] == 200
    with grant_db() as db, db.cursor() as cur:
        cur.execute("INSERT INTO positions(name) VALUES ('Специалист  по стандартам')")
    assert grants._apply(1,4)[0] == 404
    with grant_db() as db, db.cursor() as cur:
        cur.execute("DELETE FROM positions WHERE name='Специалист  по стандартам'")
    assert grants._apply(1,4)==(200,{"enabled":False,"revision":"4"})


def test_concurrent_same_revision_one_commit_then_conflict(grant_db):
    with ThreadPoolExecutor(max_workers=2) as pool:
        a,b=[pool.submit(grants._apply,1,4,True,True,0) for _ in range(2)]
        assert sorted([a.result(timeout=12)[0],b.result(timeout=12)[0]]) == [200,409]
    with grant_db() as db, db.cursor() as cur:
        cur.execute("SELECT count(*) FROM mobile_medbook_grant_audit")
        assert cur.fetchone()[0]==1


def test_diagnostics_gate_and_no_identifiers(monkeypatch):
    action = {"operation":"diagnostics"}
    monkeypatch.delenv("WOKKER_MOBILE_MEDBOOK_GRANTS_ENABLED", raising=False)
    assert call_http(monkeypatch, HEADERS, {}, user=OWNER, **action)[0].status == 404
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOK_GRANTS_ENABLED","1")
    monkeypatch.setenv("WOKKER_MOBILE_MEDBOOKS_ENABLED","0")
    for headers, actor in ((HEADERS,{"user_id":2,"is_super_admin":False}),
                           (HEADERS | {"Cookie":"__Host-wokker_portal=m."+"a"*43},OWNER),
                           (HEADERS | {"Origin":"https://evil.invalid"},OWNER)):
        result, run = call_http(monkeypatch,headers,{},user=actor,**action)
        assert result.status == 403 and not run.called
    result, run = call_http(monkeypatch,HEADERS,{"user_id":1},user=OWNER,**action)
    assert result.status == 400 and not run.called
    result, run = call_http(monkeypatch,HEADERS,{},user=OWNER,**action)
    assert result.status == 200 and run.await_args.args == (grants._aggregate,1)


def test_diagnostics_counts_strict_legacy_values_and_does_not_mutate(grant_db):
    with grant_db() as db, db.cursor() as cur:
        cur.execute("""UPDATE users SET permissions='{"mobile_medbooks_network":true}' WHERE user_id=4;
                       UPDATE users SET permissions='{"mobile_medbooks_network":"true"}' WHERE user_id=7;""")
    assert grants._aggregate(1) == (200,{"keys":2,"enabled":1})
    assert grants._aggregate(2) == (403,{"error":"forbidden"})
    with grant_db() as db, db.cursor() as cur:
        cur.execute("SELECT count(*) FROM mobile_medbook_grant_audit")
        assert cur.fetchone()[0] == 0


def test_flagged_specialist_has_separate_migrated_grant(grant_db, monkeypatch):
    feature = "WOKKER_MOBILE_MEDBOOKS_FLAGGED_SPECIALIST_ENABLED"
    monkeypatch.delenv(feature, raising=False)
    with grant_db() as db, db.cursor() as cur:
        cur.execute("UPDATE users SET is_admin=TRUE WHERE user_id=4")
        cur.execute("""UPDATE users SET permissions=permissions
                       || '{"mobile_medbooks_network":true,"admin_access":"true"}'::jsonb
                       WHERE user_id=4""")
    assert grants._apply(1,4)[0] == 404
    monkeypatch.setenv(feature,"1")
    with grant_db() as db, db.cursor() as cur:
        cur.execute("""UPDATE users SET permissions=permissions || '{"mobile_medbooks_network_flagged":true}'::jsonb
                       WHERE user_id=4""")
    assert grants._apply(1,4)[0] == 404
    assert mobile_medbooks.execute(4,"list",{})[0] == 403
    with grant_db() as db, db.cursor() as cur:
        cur.execute("UPDATE users SET permissions=permissions-'mobile_medbooks_network_flagged' WHERE user_id=4")
    migration = (Path(__file__).parents[1]/"database/066_mobile_medbook_flagged_specialist.sql").read_text()
    with grant_db() as db, db.cursor() as cur:
        cur.execute(migration)
        cur.execute(migration)
    status, state = grants._apply(1,4)
    assert status == 200 and state["admin_flagged"] and not state["enabled"]
    assert mobile_medbooks.execute(4,"get",{"id":5})[0] == 403
    assert grants._apply(1,4,True,True,int(state["revision"]))[1]["enabled"] is True
    monkeypatch.setattr(mobile_medbooks,"_read_medbook_refs",lambda cur: ([{"id":10,"name":"Демо осмотр","validity_months":12}],[],[]))
    with grant_db() as db, db.cursor() as cur:
        cur.execute((Path(__file__).parents[1]/"database/063_mobile_medbooks_audit.sql").read_text())
        cur.execute("CREATE TABLE medbook_doctors (id integer PRIMARY KEY); INSERT INTO medbook_doctors VALUES (10)")
        cur.execute("ALTER TABLE restaurants ADD COLUMN IF NOT EXISTS force_status text")
    assert mobile_medbooks.execute(4,"get",{"id":5})[1]["editable"] is True
    assert mobile_medbooks.execute(4,"date",{"id":5,"section":"doctors","reference":10,"date":"2026-06-07","expected":None})[0] == 200
    with grant_db() as db, db.cursor() as cur:
        cur.execute("SELECT actor_user_id,target_user_id FROM mobile_medbook_audit")
        assert cur.fetchall() == [(4,5)]
    with grant_db() as db, db.cursor() as cur:
        cur.execute("""UPDATE users SET permissions=permissions || '{"admin_access":1}'::jsonb
                       WHERE user_id=4""")
    assert grants._apply(1,4)[1]["enabled"] is True
    with grant_db() as db, db.cursor() as cur:
        cur.execute("""UPDATE users SET permissions=permissions || '{"admin_access":true}'::jsonb
                       WHERE user_id=4""")
    assert grants._apply(1,4)[0] == 404
    assert mobile_medbooks.execute(4,"date",{"id":5,"section":"doctors","reference":10,
                                           "date":"2026-06-07","expected":None})[0] == 403
    with grant_db() as db, db.cursor() as cur:
        cur.execute("UPDATE users SET permissions=permissions-'admin_access' WHERE user_id=4")
        cur.execute("SELECT permissions FROM users WHERE user_id=4")
        after = cur.fetchone()[0]
        assert after["mobile_medbooks_network"] is True and "mobile_medbooks_network_flagged" not in after
        assert after["control_access"] is True and after["other"] == {"keep":"value"}
        cur.execute("SELECT actor_user_id,target_user_id,action FROM mobile_medbook_grant_audit ORDER BY id")
        assert cur.fetchall() == [(1,4,"granted"),(None,4,"employee_changed")]
    assert grants._apply(1,4)[1]["enabled"] is False
    assert mobile_medbooks.execute(4,"list",{})[0] == 403
