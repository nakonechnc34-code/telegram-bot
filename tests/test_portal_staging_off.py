"""Import the exact registered application without startup or external I/O."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]

def test_full_portal_staged_inventory_only():
    env={k:os.environ[k] for k in ("PATH","SYSTEMROOT","SystemRoot","LANG") if k in os.environ}
    env.update(PYTHONDONTWRITEBYTECODE="1",PYTHON_DOTENV_DISABLED="1",ENV="development",
               DATABASE_URL="postgresql://fixture:fixture@127.0.0.1:1/unreachable",
               ADMIN_PASSWORD="fixture-only-not-a-real-password",WOKKER_PORTAL_PILOT="1",
               WOKKER_PORTAL_PRIMARY="1",WOKKER_PORTAL_SESSION_SECRET="ab"*32)
    result=subprocess.run([sys.executable,str(Path(__file__).resolve())],cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    assert "PORTAL_ACTUAL_REGISTERED_INVENTORY_OFF " in result.stdout

def exercise():
    sys.path.insert(0,str(ROOT))
    import dotenv
    dotenv.load_dotenv=lambda *a,**k:False
    import socket
    import psycopg2
    import asyncpg
    import db
    def forbidden(*a,**k):
        raise AssertionError("OFF route inventory attempted I/O or startup")
    socket.socket.connect=socket.socket.connect_ex=socket.socket.bind=socket.socket.listen=forbidden
    socket.create_connection=forbidden
    psycopg2.connect=asyncpg.connect=asyncpg.create_pool=forbidden
    db.init_pool=db.init_async_pool=db.get_conn=forbidden
    subprocess.Popen=forbidden
    import app as entry
    from routes import portal_session, portal_launch, portal_original, portal_sales, sales
    a=entry.app
    assert db._pool is db._async_pool is None
    assert portal_session._OWNER_PILOT not in a
    assert portal_sales.OVERVIEW_READER not in a
    assert portal_session.PORTAL_HOST=="wokkeruser.ru"
    r={(p.method,p.resource.canonical):p.handler for p in a.router.routes()}
    required={("GET","/"),("GET","/employer"),("GET","/admin"),("GET","/control"),("GET","/schedule"),
              ("GET","/timesheet"),("GET","/orders"),("GET","/academy"),("GET","/sales"),
              ("GET",portal_original.SALES_WORKSPACE),("GET","/sales/mobile"),
              ("POST","/api/portal/login"),("POST","/api/portal/mobile/login"),
              ("POST","/api/portal/launch"),("GET","/api/portal/session"),("POST","/api/portal/logout"),
              ("POST","/api/sales/dashboard")}
    assert required<=set(r) and len(r)>100
    assert r["POST","/api/portal/launch"] is portal_launch.launch_module
    assert r["GET","/api/portal/session"] is portal_session.handle_portal_session
    assert r["POST","/api/portal/logout"] is portal_session.handle_portal_logout
    assert r["POST","/api/sales/dashboard"] is sales.sales_dashboard
    assert a.middlewares.index(portal_launch.browser_portal_gate)<a.middlewares.index(portal_original.retire_pilot_documents)
    # Do not freeze, dispatch HTTP or run aiohttp startup/shutdown callbacks.
    print("PORTAL_ACTUAL_REGISTERED_INVENTORY_OFF "+str(len(r))+" "+hashlib.sha256(json.dumps(sorted(r)).encode()).hexdigest())

if __name__=="__main__":exercise()
