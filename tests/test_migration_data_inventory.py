"""Synthetic only; no real /data or source DB accessed."""
import asyncio
import builtins
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat

import psycopg2
import pytest
from utils import migration_data_inventory as inv
from routes import migration_data_inventory as route
from routes import portal_session


def _fixture(root):
    (root/"uploads").mkdir(parents=True)
    (root/"uploads"/"private-photo-name.jpg").write_bytes(b"synthetic-photo")
    (root/"data"/"uploads"/"sales").mkdir(parents=True)
    (root/"data"/"uploads"/"sales"/"private-sales-name.xlsx").write_bytes(b"synthetic-sales")
    (root/"wokker-vendor-preflight").mkdir()
    (root/"wokker-vendor-preflight"/"private-marker-id").write_bytes(b"synthetic-marker")
    (root/"wokker-iiko-provision-12345678-1234-1234-1234-123456789abc.attempt").write_bytes(b"synthetic-attempt")
    (root/"private-other-name").write_bytes(b"synthetic-other")


def test_only_directory_and_proc_metadata_opens_no_name_or_content(tmp_path,monkeypatch):
    root=tmp_path/"fixture";_fixture(root)
    outside=tmp_path/"outside";outside.mkdir()
    (outside/"must-never-see").write_bytes(b"SYNTHETIC_EXTERNAL_CONTENT")
    (root/"uploads"/"private-link").symlink_to(outside,target_is_directory=True)
    (root/"private-file-link").symlink_to(outside/"must-never-see")
    os.mkfifo(root/"private-fifo")
    os.link(root/"private-other-name",root/"private-hardlink")
    orig_open=os.open;orig_builtin=builtins.open
    directory_opens=[]
    def only_dirs(path,flags,*a,**kw):
        assert flags&os.O_DIRECTORY and flags&os.O_NOFOLLOW
        directory_opens.append(str(path))
        return orig_open(path,flags,*a,**kw)
    def only_proc(path,*a,**kw):
        assert str(path)=="/proc/self/mountinfo" or str(path).startswith("/proc/self/fdinfo/")
        return orig_builtin(path,*a,**kw)
    monkeypatch.setattr(os,"open",only_dirs)
    monkeypatch.setattr(builtins,"open",only_proc)
    monkeypatch.delenv("DATA_DIR",raising=False)
    result=inv.scan(root,require_mount=False)
    assert result["status"]=="incomplete" and result["atomic_snapshot"] is False
    count=result["counts"];classes=result["classes"]
    assert count["regular_files"]==6 and count["symlinks"]==2
    assert count["special_entries"]==1 and count["hardlinked_entries"]==2
    assert count["logical_bytes"]==len(b"synthetic-photo")+len(b"synthetic-sales")+len(b"synthetic-marker")+len(b"synthetic-attempt")+2*len(b"synthetic-other")
    assert set(classes)==set(inv.CLASSES)
    assert classes["uploads"]["regular_files"]==1 and classes["sales_uploads"]["regular_files"]==1
    assert classes["operational_markers"]["regular_files"]==2 and classes["other"]["regular_files"]==2
    assert sum(x["regular_files"] for x in classes.values())==count["regular_files"]
    assert sum(x["logical_bytes"] for x in classes.values())==count["logical_bytes"]
    encoded=json.dumps(result).lower()
    for forbidden in ("private-", "must-never-see","synthetic-photo","12345678","/tmp/","outside"):
        assert forbidden not in encoded
    assert "private-link" not in directory_opens


def test_mount_no_symlink_root_bounds_and_dynamic_mount(tmp_path,monkeypatch):
    root=tmp_path/"fixture";_fixture(root)
    monkeypatch.delenv("DATA_DIR",raising=False)
    assert inv.scan(root,require_mount=True)["counts"] is None
    symlink=tmp_path/"root-link";symlink.symlink_to(root,target_is_directory=True)
    assert inv.scan(symlink,require_mount=False)["counts"] is None
    result=inv.scan(root,require_mount=False)
    assert result["status"]=="complete" and result["counts"]["regular_files"]==5
    limited=inv.scan(root,require_mount=False,max_entries=2)
    assert limited["status"]=="incomplete" and limited["counts"]["limit_reached"]==1
    depth=inv.scan(root,require_mount=False,max_depth=1)
    assert depth["status"]=="incomplete" and depth["counts"]["limit_reached"]==1
    ticks=iter([0,5])
    timed=inv.scan(root,require_mount=False,seconds=1,clock=lambda:next(ticks,5))
    assert timed["status"]=="incomplete" and timed["counts"]["limit_reached"]==1
    monkeypatch.setenv("DATA_DIR","/some/unknown/secret/path")
    override=inv.scan(root,require_mount=False)
    assert override["status"]=="incomplete" and override["data_dir_override"] is True
    assert "/some/unknown" not in json.dumps(override)
    monkeypatch.delenv("DATA_DIR")
    monkeypatch.setattr(inv,"_mounts",lambda _: (None,{("uploads",)}))
    nested=inv.scan(root,require_mount=False)
    assert nested["status"]=="incomplete" and nested["counts"]["cross_mounts"]==1
    assert nested["classes"]["uploads"]["regular_files"]==0
    monkeypatch.setattr(inv,"_mounts",lambda _: (None,set()))
    ino=(root/"uploads").stat().st_ino;original=inv._mount_id
    monkeypatch.setattr(inv,"_mount_id",lambda fd: -1 if os.fstat(fd).st_ino==ino else original(fd))
    dynamic=inv.scan(root,require_mount=False)
    assert dynamic["status"]=="incomplete" and dynamic["counts"]["cross_mounts"]==1
    assert dynamic["classes"]["uploads"]["regular_files"]==0
    monkeypatch.setattr(inv,"_mount_id",original)
    orig_open=os.open
    def unreadable(path,flags,*a,**kw):
        if path=="uploads":raise PermissionError("private-path-should-not-leak")
        return orig_open(path,flags,*a,**kw)
    monkeypatch.setattr(os,"open",unreadable)
    bad=inv.scan(root,require_mount=False)
    assert bad["status"]=="incomplete" and bad["counts"]["unreadable"]==2
    assert bad["classes"]["uploads"]["regular_files"]==0 and bad["classes"]["sales_uploads"]["regular_files"]==0
    assert "private-path" not in json.dumps(bad)


def test_one_scan_lock_no_unbounded_duplicate():
    assert inv._LOCK.acquire(blocking=False)
    try:
        assert inv.inspect_inventory()==inv._unavailable("busy")
    finally:inv._LOCK.release()


@pytest.mark.skipif(os.getenv("MIGRATION_DATA_INVENTORY_FIXTURE")!="1",
                    reason="explicit isolated PostgreSQL fixture only")
def test_real_portal_cookie_owner_readonly_http_and_revocation(tmp_path,monkeypatch):
    # Fixed DB endpoint only; no config discovery and no app/runtime credentials.
    dsn="postgresql://inventory_fixture:fixture_only_password@127.0.0.1:5432/inventory_fixture"
    @contextmanager
    def db():
        conn=psycopg2.connect(dsn)
        try:
            with conn:yield conn
        finally:conn.close()
    secret=bytes.fromhex("11"*32)
    tokens={name:chr(65+i)*43 for i,name in enumerate(("owner","hr","fired","guest","expired","revoked"))}
    tokens["mobile"]="m."+"M"*43
    with db() as conn,conn.cursor() as cur:
        assert conn.info.dbname=="inventory_fixture"
        cur.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            INSERT INTO public.users VALUES(1,true,false,'Владелец'),(2,false,false,'HR'),
              (3,true,true,'Владелец'),(4,true,false,'тайный гость'),(5,true,false,'Другой владелец');""")
        for (name,uid) in (("owner",1),("hr",2),("fired",3),("guest",4),("expired",1),("revoked",5),("mobile",1)):
            key=portal_session._session_db_key(tokens[name],secret)
            cur.execute("INSERT INTO public.web_sessions VALUES(%s,%s,NOW()-(%s*INTERVAL '1 day'))",
                        (key,uid,1000 if name=="expired" else 1))
        cur.execute("SELECT token,last_used_at FROM web_sessions ORDER BY token")
        before=cur.fetchall()
    monkeypatch.setattr(route,"get_conn",db)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET",secret.hex())
    monkeypatch.setenv("WOKKER_PORTAL_PILOT","1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY","1")
    monkeypatch.delenv(route.FLAG,raising=False)
    root=tmp_path/"fixture";_fixture(root)
    calls=[]
    def scan():
        calls.append(True)
        return inv.scan(root,require_mount=False)
    monkeypatch.setattr(route,"inspect_inventory",scan)
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    async def case():
        app=web.Application();app.add_routes(route.routes)
        async with TestClient(TestServer(app)) as client:
            base={"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,
                  "Sec-Fetch-Site":"same-origin","X-Wokker-Portal":"admin"}
            def headers(name="owner",**extra):
                return {**base,"Cookie":portal_session.PORTAL_COOKIE_NAME+"="+tokens[name],**extra}
            async def post(name="owner",body=None,header=None):
                return await client.post(route.PATH,json={} if body is None else body,
                           headers=headers(name) if header is None else header)
            assert (await post()).status==404 and not calls
            monkeypatch.setenv(route.FLAG,"1")
            assert (await post(header=base)).status==401
            assert (await post("expired")).status==401
            for name in ("hr","fired","guest","mobile"):
                assert (await post(name)).status==403
            assert (await post(header=headers(Origin="https://attacker.invalid"))).status==403
            assert (await post(header=headers(Host="attacker.invalid"))).status==403
            assert (await post(body={"path":"/etc/private"})).status==400
            assert not calls
            response=await post()
            assert response.status==200 and response.headers["Cache-Control"]=="no-store"
            payload=await response.json()
            assert payload["data"]["counts"]["regular_files"]==5
            assert "private-" not in json.dumps(payload)
            assert len(calls)==1
            def revoke():
                with db() as conn,conn.cursor() as cur:
                    cur.execute("DELETE FROM web_sessions WHERE token=%s",
                                (portal_session._session_db_key(tokens["revoked"],secret),))
                return scan()
            monkeypatch.setattr(route,"inspect_inventory",revoke)
            assert (await post("revoked")).status==401
            monkeypatch.setattr(route,"inspect_inventory",scan)
            def withdraw():
                monkeypatch.delenv(route.FLAG)
                return scan()
            monkeypatch.setattr(route,"inspect_inventory",withdraw)
            assert (await post()).status==404
    asyncio.run(case())
    with db() as conn,conn.cursor() as cur:
        cur.execute("SELECT token,last_used_at FROM web_sessions ORDER BY token")
        after=cur.fetchall()
        removed=portal_session._session_db_key(tokens["revoked"],secret)
        assert after==[row for row in before if row[0]!=removed]
