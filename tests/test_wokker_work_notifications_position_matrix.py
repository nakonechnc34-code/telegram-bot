"""Position map and desktop-only API. No provider/dispatch interaction."""
import asyncio

import pytest

from utils.wokker_notification_position_policy import (
    MEDBOOK, NEWS, ORDER, SCHEDULE, draft_can_only_narrow, matrix_document,
    position_key, validate_denials,
)


def test_matrix_distinguishes_positions_and_only_narrows():
    assert position_key("  Повар  холодного\u00a0цеха ") == "cold_shop"
    assert position_key("Горячий цех") == "hot_shop"
    assert position_key("Управляющий сменой") == "shift_manager"
    assert position_key("Управляющий смены") == "shift_manager"
    assert position_key("Территориальный управляющий") == "territory_manager"
    assert position_key("HR‑специалист") == position_key("hr специалист") == "hr"
    for role in ["Тайный гость","Аудитор","Несуществующая",None]:
        assert position_key(role) is None
        assert not draft_can_only_narrow(role,NEWS,True,set())
    assert draft_can_only_narrow("Повар холодного цеха",SCHEDULE,True,set())
    assert not draft_can_only_narrow("Управляющий смены",ORDER,True,set())
    assert not draft_can_only_narrow("Территориальный управляющий",ORDER,False,set())
    assert not draft_can_only_narrow("HR",MEDBOOK,True,{("hr",MEDBOOK)})
    assert not draft_can_only_narrow("Повар горячего цеха",NEWS,True,{("hot_shop",NEWS)})
    assert draft_can_only_narrow("Повар холодного цеха",NEWS,True,{("hot_shop",NEWS)})


@pytest.mark.parametrize("value", [
    {"person": 123}, [{"position": "shift_manager", "kind": ORDER}],
    [{"position": "employee", "kind": NEWS, "user_id": 1}],
    [{"position": "hr", "kind": MEDBOOK}]*2, [{"position": [], "kind": NEWS}],
    [{"position": "guest", "kind": NEWS}], [{"position": "hr", "kind": "other"}],
])
def test_bad_cells_are_rejected(value):
    with pytest.raises(ValueError):
        validate_denials(value)


def test_desktop_owner_checks_and_version_conflict(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import notification_positions as module

    state = {"revision": 0, "denied": (), "calls": 0}

    from routes import portal_session

    async def current(request):
        login = request.cookies.get(portal_session.PORTAL_COOKIE_NAME)
        return {
            "owner": {"user_id":4, "position":"Владелец", "is_super_admin":True},
            "hr": {"user_id":5, "position":"HR", "is_admin":True},
            "fired": {"user_id":4, "position":"Владелец", "is_super_admin":True, "is_fired":True},
        }.get(login)

    async def execute(fn, *args):
        return fn(*args)

    def edit(actor, proposed, revision):
        assert actor == 4
        state["calls"] += 1
        if proposed is not None:
            if revision != state["revision"]:
                raise module.Conflict()
            if proposed != state["denied"]:
                state["revision"] += 1
                state["denied"] = proposed
        return matrix_document(state["revision"], state["denied"])

    monkeypatch.setattr(portal_session, "get_portal_session_user", current)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    monkeypatch.setattr(module, "_run", execute)
    monkeypatch.setattr(module, "edit_matrix", edit)
    read = "/api/admin/notification-positions/read"
    save = "/api/admin/notification-positions/save"

    async def scenario():
        application = web.Application()
        application.add_routes(module.routes)
        async with TestClient(TestServer(application)) as client:
            cookie = portal_session.PORTAL_COOKIE_NAME
            owner = {"Cookie":cookie+"=owner", "X-Wokker-Portal":"admin", "Host":portal_session.PORTAL_HOST,
                     "Origin":portal_session.PORTAL_ORIGIN, "Sec-Fetch-Site":"same-origin"}
            assert (await client.post(read, headers=owner)).status == 404
            monkeypatch.setenv(module.FLAG, "1")
            assert (await client.post(read, headers={"Authorization":"Bearer ignored"})).status == 403
            no_cookie = {k:v for k,v in owner.items() if k != "Cookie"}
            assert (await client.post(read, headers=no_cookie)).status == 401
            assert (await client.post(read, headers={**owner,"Origin":"https://foreign.example"})).status == 403
            assert (await client.post(read, headers={**owner,"Sec-Fetch-Site":"cross-site"})).status == 403
            for login in ("hr","fired","m."+"x"*43):
                assert (await client.post(read,headers={**owner,"Cookie":cookie+"="+login})).status == 403
            assert state["calls"] == 0
            before = await client.post(read, headers=owner)
            assert before.status == 200 and before.headers["Cache-Control"] == "no-store"
            assert (await before.json())["data"]["revision"] == 0
            denial = [{"position":"cold_shop","kind":SCHEDULE}]
            for bad in [{"revision":True,"denied":denial},{"revision":0,"denied":denial,"id":1}]:
                assert (await client.post(save,headers=owner,json=bad)).status == 400
            saved = await client.post(save,headers=owner,json={"revision":0,"denied":denial})
            assert saved.status == 200
            assert (await saved.json())["data"]["denied"] == denial
            stale = await client.post(save,headers=owner,json={"revision":0,"denied":[]})
            assert stale.status == 409
            reread = await client.post(read,headers=owner)
            assert (await reread.json())["data"]["revision"] == 1
    monkeypatch.delenv(module.FLAG, raising=False)
    asyncio.run(scenario())



def test_real_postgres_editor_revision_revocation_and_atomic_audit(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    import os
    from pathlib import Path
    from uuid import uuid4

    import psycopg2
    from psycopg2 import sql
    from routes import notification_positions as module

    dsn = "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci"
    if os.getenv("WOKKER_WORK_CI_DSN") != dsn:
        pytest.skip("requires dedicated disposable work notifications PostgreSQL service")
    name = "wokker_matrix_" + uuid4().hex
    control = psycopg2.connect(dsn)
    control.autocommit = True

    @contextmanager
    def connect():
        db = psycopg2.connect(dsn, dbname=name)
        try:
            with db:
                yield db
        finally:
            db.close()

    with control.cursor() as cur:
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with connect() as db, db.cursor() as cur:
            cur.execute("""
                CREATE TABLE public.users(user_id bigint PRIMARY KEY, position text,
                                         is_super_admin bool, is_fired bool);
                INSERT INTO public.users VALUES (1,'Владелец',true,false), (2,'HR',false,false);
                CREATE TABLE public.admin_audit(admin_id bigint, action text CHECK
                    (action = 'notification_position_matrix'), target_type text, target_id text, details text);
            """)
        with connect() as db, db.cursor() as cur:
            cur.execute(Path("docs/sql/wokker-notification-position-policy-draft.sql").read_text())
            cur.execute("""SELECT bool_and(c.relrowsecurity) FROM pg_class c JOIN pg_namespace n
                        ON c.relnamespace=n.oid WHERE n.nspname='wokker_push_policy' AND c.relkind='r'""")
            assert cur.fetchone() == (True,)
        monkeypatch.setattr(module, "get_conn", connect)
        assert module.edit_matrix(1)["revision"] == 0
        with pytest.raises(PermissionError):
            module.edit_matrix(2, (("hr",MEDBOOK),), 0)

        def save(cell):
            try:
                return module.edit_matrix(1,(cell,),0)
            except module.Conflict:
                return None

        with ThreadPoolExecutor(2) as pool:
            result = list(pool.map(save,[("hr",MEDBOOK),("cold_shop",SCHEDULE)]))
        assert sum(r is not None for r in result) == 1
        winning = next(r for r in result if r is not None)
        assert module.edit_matrix(1,validate_denials(winning["denied"]),1)["revision"] == 1
        with connect() as db, db.cursor() as cur:
            cur.execute("SELECT admin_id,action,details::jsonb FROM public.admin_audit")
            [(actor, action, detail)] = cur.fetchall()
            assert (actor,action) == (1,"notification_position_matrix")
            assert detail["before"] == [] and detail["after"] == winning["denied"]
            cur.execute("""ALTER TABLE public.admin_audit ADD CHECK
                        ((details::jsonb->>'revision')::int < 2)""")
        with pytest.raises(psycopg2.errors.CheckViolation):
            module.edit_matrix(1, (), 1)
        assert module.edit_matrix(1)["denied"] == winning["denied"]
        assert module.edit_matrix(1)["revision"] == 1
        with connect() as db, db.cursor() as cur:
            cur.execute("UPDATE public.users SET is_super_admin=false WHERE user_id=1")
        with pytest.raises(PermissionError):
            module.edit_matrix(1, (), 1)
    finally:
        try:
            with control.cursor() as cur:
                cur.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
        finally:
            control.close()
