"""Direct-login least-privilege auth pool rehearsal; isolated database only."""
import asyncio
import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
from psycopg2.pool import ThreadedConnectionPool
import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "ops/employee_password_campaign/install_four_tables.sql"

def test_employee_auth_dsn_requires_verified_tls():
    from utils import employee_auth_pool as pool
    valid = "postgresql://test:synthetic@db.example.org:5432/db?sslmode=verify-full"
    assert pool._connection_parameters(valid)["port"] == 5432
    for invalid in (valid.replace("verify-full", "require"), valid.replace("5432", "6543"),
                    valid + "&options=-csearch_path%3Devil", valid.replace("?sslmode=verify-full", "")):
        with pytest.raises(pool.Unavailable):
            pool._connection_parameters(invalid)

@pytest.mark.skipif(not os.getenv("PORTAL_TEST_DSN"), reason="isolated PostgreSQL required")
def test_employee_auth_pool_direct_role_and_fail_closed_routing(monkeypatch, custom=False):
    from routes import control, portal_session, timesheet, wokker_native, sales
    from utils import auth_helpers, employee_browser_challenge as challenge
    from utils import employee_first_login as first, employee_auth_pool as pool
    from utils.security import hash_password, verify_password
    import asyncpg
    dsn = os.environ["PORTAL_TEST_DSN"]
    spec = parse_dsn(dsn)
    if spec.get("host") not in {"127.0.0.1", "localhost", "::1"} or spec.get("dbname") != "portal_test":
        pytest.skip("isolated loopback portal_test required")
    suffix = uuid.uuid4().hex
    schema, database, legacy, feature = "public", "auth_rehearsal_" + suffix, "auth_legacy_" + suffix, "auth_feature_" + suffix
    identifiers = {k: sql.Identifier(v) for k,v in (("schema",schema),("database",database),("legacy",legacy),("feature",feature))}
    old,new,secret="synthetic-old-password","synthetic-new-password",bytes(range(32))
    old_hash=hash_password(old)
    feature_password="ci-only-" + suffix
    legacy_password="ci-only-legacy-" + suffix
    control_conn=psycopg2.connect(dsn)
    control_conn.autocommit=True
    conn=sync_pool=None
    created_db=False
    created=[]
    def set_role(cur, role):
        cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
        cur.execute("SET search_path TO public")
    def bomb():
        raise AssertionError("legacy factory called during campaign")
    class Legacy:
        def acquire(self):
            raise AssertionError("legacy async pool used during campaign")
    def row(login):
        with conn.cursor() as cur:
            cur.execute("SELECT user_id,login,password_hash,is_fired,is_super_admin,is_admin,position,permissions,restaurant_key FROM users WHERE login=%s",(login,))
            return dict(zip(pool.USER_AUTH_COLUMNS,cur.fetchone()))
    try:
        with control_conn.cursor() as cur:
            cur.execute("SELECT current_database(), rolsuper FROM pg_roles WHERE rolname=current_user")
            if cur.fetchone()!=("portal_test",True):
                pytest.skip("isolated provisioning test role required")
            cur.execute(sql.SQL("CREATE ROLE {legacy} LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION BYPASSRLS PASSWORD {pw}").format(**identifiers,pw=sql.Literal(legacy_password)))
            created.append(legacy)
            cur.execute(sql.SQL("CREATE ROLE {feature} LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS PASSWORD {pw}").format(**identifiers,pw=sql.Literal(feature_password)))
            created.append(feature)
            cur.execute(sql.SQL("CREATE DATABASE {database} OWNER {legacy} TEMPLATE template0").format(**identifiers))
            created_db=True
        conn=psycopg2.connect(dsn,dbname=database)
        conn.autocommit=True
        with conn.cursor() as cur:
            set_role(cur, legacy)
            cur.execute("""CREATE TABLE users(user_id bigint PRIMARY KEY, login text UNIQUE,
                         password_hash text, is_fired boolean NOT NULL, is_super_admin boolean NOT NULL,
                         is_admin boolean NOT NULL DEFAULT false, position text,
                         permissions jsonb NOT NULL DEFAULT '{}', restaurant_key text,
                         private_note text);
                         CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                         CREATE TABLE sales_sessions(token_hash text PRIMARY KEY,user_id bigint);
                         CREATE TABLE timesheet_sessions(token_hash text PRIMARY KEY,user_id bigint);
                         CREATE TABLE control_sessions(token_hash text PRIMARY KEY,user_id bigint,client_kind text);
                         CREATE TABLE admin_audit(admin_id bigint,action text,target_type text,target_id text,details text);
                         CREATE TABLE unrelated_business_data(marker text);
                         INSERT INTO unrelated_business_data VALUES('synthetic-existing')""")
            cur.execute((ROOT / "database/022_control_session_revocation.sql").read_text())
            cur.execute("""INSERT INTO users(user_id,login,password_hash,is_fired,is_super_admin,is_admin,position,permissions,private_note)
                         VALUES(1,'emp01',%s,false,false,true,'Управляющий смены','{"control_access":true,"sales_access":true}','not-for-auth'),
                               (2,'gst02',%s,false,false,false,'Тайный гость','{"control_access":true,"sales_access":true}','not-for-auth'),
                               (3,'adm03',%s,false,true,true,'HR','{}','not-for-auth'),
                               (4,'emp04',%s,true,false,false,'Сотрудник','{}','not-for-auth'),
                               (5,'emp05',%s,false,false,true,'Управляющий смены','{"control_access":true,"sales_access":true}','not-for-auth')""",
                        (old_hash, old_hash, old_hash, old_hash, old_hash))
            for uid in (1, 2, 3, 5):
                cur.execute("INSERT INTO web_sessions VALUES(%s,%s,now())", (f"old-{uid}", uid))
                for table in ("sales_sessions", "timesheet_sessions"):
                    cur.execute(sql.SQL("INSERT INTO {} VALUES(%s,%s)").format(sql.Identifier(table)), (f"old-{uid}", uid))
                cur.execute("INSERT INTO control_sessions VALUES(%s,%s,'mobile')", (f"old-{uid}", uid))

            # Temporarily permit fresh setup in this disposable schema only.
            cur.execute(sql.SQL("GRANT USAGE,CREATE ON SCHEMA {schema} TO {feature}").format(**identifiers))
            cur.execute(sql.SQL("""GRANT SELECT(user_id,login,password_hash,is_fired,is_super_admin,is_admin,position,permissions,restaurant_key),
                                 UPDATE(password_hash),REFERENCES(user_id) ON users TO {feature}""").format(**identifiers))
            cur.execute(sql.SQL("GRANT SELECT(token,user_id,last_used_at), INSERT(token,user_id,last_used_at), DELETE ON web_sessions TO {feature}").format(**identifiers))
            cur.execute(sql.SQL("GRANT SELECT(token_hash,user_id), INSERT(token_hash,user_id), DELETE ON sales_sessions,timesheet_sessions TO {feature}").format(**identifiers))
            cur.execute(sql.SQL("GRANT SELECT(token_hash,user_id,client_kind), INSERT(token_hash,user_id,client_kind), DELETE ON control_sessions TO {feature}").format(**identifiers))
            set_role(cur, feature)
            cur.execute(INSTALL.read_text())
            set_role(cur, legacy)
            cur.execute(sql.SQL("REVOKE CREATE ON SCHEMA {schema} FROM {feature}").format(**identifiers))
            cur.execute(sql.SQL("REVOKE REFERENCES(user_id) ON users FROM {feature}").format(**identifiers))


            start=(ROOT/"ops/employee_password_campaign/start.sql").read_text()
            split="LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE;"
            prefix,sep,body=start.partition(split)
            assert sep
            cur.execute(prefix+sep)
            cur.execute(sql.SQL("SET LOCAL ROLE {feature}").format(**identifiers))
            cur.execute(body)
            set_role(cur,legacy)
        statement=pool.SQL.read_text()
        trigger_hash=pool._trigger_source_hash()
        identity=None
        if not custom:
            sync_pool=ThreadedConnectionPool(1,2,dsn,dbname=database,user=feature,password=feature_password)
            con=sync_pool.getconn()
            try:
                with con:
                    identity=pool._sync_audit(con,statement,trigger_hash)
            finally:
                sync_pool.putconn(con)
        async def exercise():
            nonlocal sync_pool, identity
            if custom:
                import hashlib
                from utils import direct_database_tls as primary
                path=os.environ["WOKKER_EMPLOYEE_AUTH_TLS_FIXTURE_CA"]
                wrong_ca=os.environ["WOKKER_EMPLOYEE_AUTH_TLS_FIXTURE_WRONG_CA"]
                digest=hashlib.sha256(Path(path).read_bytes()).hexdigest()
                for key in tuple(os.environ):
                    if key.startswith("PG"):
                        monkeypatch.delenv(key)
                for key in pool.MIXED:
                    monkeypatch.delenv(key,raising=False)
                raw=f"postgresql://{feature}:{feature_password}@db.employee.fixture.test:5432/{database}?sslmode=verify-full"
                primary_raw=f"postgresql://{primary.ROLE}:fixture-only@db.employee.fixture.test:5432/{database}?sslmode=verify-full"
                with conn.cursor() as cur:
                    cur.execute("SHOW server_version_num")
                    major=str(int(cur.fetchone()[0])//10000)
                settings={pool.ENABLE:"1",pool.CAMPAIGN:"1",pool.DIRECT:"1",pool.DSN:raw,
                          pool.DIRECT_HOST:"db.employee.fixture.test",pool.DIRECT_DB:database,
                          pool.DIRECT_ROLE:feature,pool.DIRECT_CA:path,pool.DIRECT_PIN:digest,
                          primary.MODE:"1","RUN_MIGRATIONS":"false","DATABASE_URL":primary_raw,
                          primary.PREFIX+"HOST":"db.employee.fixture.test",primary.PREFIX+"DB":database,
                          primary.PREFIX+"PORT":"5432",primary.PREFIX+"MAJOR":major,
                          primary.PREFIX+"CA_FILE":path,primary.PREFIX+"CA_SHA256":digest}
                for key,value in settings.items():
                    monkeypatch.setenv(key,value)
                wrong_digest=hashlib.sha256(Path(wrong_ca).read_bytes()).hexdigest()
                # Invalid configurations fail before granting a lease or falling back.
                for changes in ({pool.DIRECT:"0"},{pool.DIRECT_HOST:"wrong.employee.fixture.test"},
                                {pool.DIRECT_DB:"wrong_db"},{pool.DIRECT_ROLE:"other"},
                                {pool.DIRECT_PIN:"0"*64},{"PGHOSTADDR":"127.0.0.2"},
                                {primary.MODE:"0"},{"RUN_MIGRATIONS":"true"},
                                {pool.DIRECT_CA:wrong_ca,pool.DIRECT_PIN:wrong_digest,
                                 primary.PREFIX+"CA_FILE":wrong_ca,primary.PREFIX+"CA_SHA256":wrong_digest},
                                {pool.DIRECT_HOST:"wrong.employee.fixture.test",
                                 pool.DSN:raw.replace("db.employee","wrong.employee"),
                                 primary.PREFIX+"HOST":"wrong.employee.fixture.test",
                                 "DATABASE_URL":primary_raw.replace("db.employee","wrong.employee")}):
                    with monkeypatch.context() as mp:
                        for key,value in changes.items():
                            mp.setenv(key,value)
                        assert not await pool.start()
                        with pytest.raises(pool.Unavailable):
                            with pool.sync_connection(bomb):
                                pytest.fail("unsafe sync lease")
                        with pytest.raises(pool.Unavailable):
                            async with pool.async_connection(Legacy()):
                                pytest.fail("unsafe async lease")
                assert await pool.start()
                sync_pool, ap, identity=pool._sync_pool,pool._async_pool,pool._identity
                target=pool._direct_transport
                assert target is not None
                # Prove expansion beyond the startup connection uses the CA snapshot.
                first_conn, second_conn=sync_pool.getconn(),sync_pool.getconn()
                try:
                    for lease in (first_conn,second_conn):
                        with lease,lease.cursor() as cur:
                            pool._sync_transport(lease,cur,target)
                finally:
                    sync_pool.putconn(second_conn)
                    sync_pool.putconn(first_conn)
                # Same backend role and database on an actual plaintext transport is not enough.
                plain=psycopg2.connect(dsn,dbname=database,user=feature,password=feature_password,sslmode="disable")
                try:
                    with plain,plain.cursor() as cur,pytest.raises(pool.Unavailable):
                        pool._sync_transport(plain,cur,target)
                finally:
                    plain.close()
                plain_async=await asyncpg.connect(dsn=dsn,database=database,user=feature,password=feature_password,ssl=False)
                try:
                    with pytest.raises(pool.Unavailable):
                        await pool._async_transport(plain_async,target)
                finally:
                    await plain_async.close()
                async with ap.acquire() as a, ap.acquire() as b:
                    await pool._async_transport(a,target)
                    await pool._async_transport(b,target)
                with monkeypatch.context() as mp:
                    mp.setenv(pool.DIRECT_ROLE,"changed")
                    with pytest.raises(pool.Unavailable):
                        with pool.sync_connection(bomb):
                            pytest.fail("drift sync lease")
                    with pytest.raises(pool.Unavailable):
                        async with pool.async_connection(Legacy()):
                            pytest.fail("drift async lease")
            else:
                ap=await asyncpg.create_pool(dsn=dsn,database=database,user=feature,password=feature_password,ssl=False,min_size=1,max_size=2)
            try:
                async with ap.acquire() as ac:
                    async with ac.transaction(readonly=True):
                        assert await pool._async_audit(ac,statement,trigger_hash,pool._direct_transport if custom else None)==identity
                if not custom:
                    for name,val in (("_sync_pool",sync_pool),("_async_pool",ap),("_identity",identity),("_audit_sql",statement),("_trigger_hash",trigger_hash)):
                        monkeypatch.setattr(pool,name,val)
                monkeypatch.setenv(pool.ENABLE,"1")
                monkeypatch.setenv(pool.CAMPAIGN,"1")
                monkeypatch.setenv("WOKKER_EMPLOYEE_BROWSER_CHALLENGE","1")
                monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS","emp01,emp05")
                for name in pool.MIXED:
                    monkeypatch.delenv(name,raising=False)
                for module in (first,challenge,auth_helpers,portal_session,timesheet,wokker_native):
                    monkeypatch.setattr(module,"get_conn",bomb)
                monkeypatch.setattr(sales.db,"get_pool",lambda app:Legacy())
                async def run(fn, login):
                    if fn in (sales._sync_get_user_by_login,control._sync_get_user_by_login):
                        return row(login)
                    return fn(login)
                monkeypatch.setattr(sales.db,"_run",run)
                async def admit(*args): return True,object(),False
                async def succeeded(*args): return None
                monkeypatch.setattr(sales.shared_limit,"admit",admit)
                monkeypatch.setattr(sales.shared_limit,"succeeded",succeeded)
                monkeypatch.setattr(sales,"get_client_ip",lambda r:"127.0.0.1")
                monkeypatch.setattr(control,"get_client_ip",lambda r:"127.0.0.1")
                monkeypatch.setattr(control,"browser_session_kind",lambda r:None)
                def req(password, login="emp01"):
                    async def body(): return {"login":login,"password":password}
                    return SimpleNamespace(json=body,headers={},app={},path="/api/control/login")
                assert auth_helpers._sync_create_session(1,old_hash) is None
                assert portal_session._sync_rotate_portal_session(1,old_hash,None,secret) is None
                assert wokker_native._sync_issue_native(1,"emp01",old_hash,secret,None) is None
                assert not timesheet._sync_timesheet_create(1,"synthetic-token",old_hash)
                assert (await sales.sales_login(req(old))).status==409
                assert (await control.login(req(old))).status==409
                assert await control.issue_portal_guest_session(req(old),row("gst02")) is None
                cookie=challenge.issue(1,"emp01",old,secret,None)
                assert cookie and challenge.available(cookie,secret)
                assert challenge.complete(cookie,new,secret,"synthetic-new-web")=="ok"
                assert first.activate_campaign(row("gst02"),old,new)
                hashed=row("emp01")["password_hash"]
                assert verify_password(new,hashed)
                assert auth_helpers._sync_create_session(1,hashed)
                assert portal_session._sync_rotate_portal_session(1,hashed,None,secret)
                assert wokker_native._sync_issue_native(1,"emp01",hashed,secret,None)
                assert timesheet._sync_timesheet_create(1,"synthetic-new-timesheet",hashed)
                assert (await sales.sales_login(req(new))).status==200
                assert (await control.login(req(new))).status==200
                assert await control.issue_portal_guest_session(req(new),row("gst02"))
                # Actual post-start ACL drift is rejected on both lease paths.
                with conn.cursor() as cur:
                    cur.execute(sql.SQL("GRANT SELECT(private_note) ON users TO {feature}").format(**identifiers))
                with pytest.raises(pool.Unavailable):
                    auth_helpers._sync_create_session(1,hashed)
                with pytest.raises(pool.Unavailable):
                    async with pool.async_connection(Legacy()):
                        pytest.fail("unsafe lease granted")
                with conn.cursor() as cur:
                    cur.execute(sql.SQL("REVOKE SELECT(private_note) ON users FROM {feature}").format(**identifiers))
                assert auth_helpers._sync_create_session(1,hashed)
                # A third enrolled employee has not completed; keep a real
                # challenge outstanding to rehearse interruption mid-campaign.
                assert first.campaign_required(row("emp05"))
                pending_cookie=challenge.issue(5,"emp05",old,secret,None)
                assert pending_cookie and challenge.available(pending_cookie,secret)
                assert auth_helpers._sync_create_session(5,old_hash) is None
                assert (await sales.sales_login(req(old,"emp05"))).status==409
                if custom:
                    pool._identity=None
                else:
                    monkeypatch.setattr(pool,"_identity",None)
                with pytest.raises(pool.Unavailable):
                    auth_helpers._sync_create_session(1,hashed)
                # OFF: a full restart of the deployment must set all three
                # flags off on every replica before declaring rollback complete.
                # This fixture switches locally, then exercises actual direct
                # legacy role connections while the dedicated role is unavailable.
                monkeypatch.delenv(pool.CAMPAIGN)
                monkeypatch.delenv(pool.ENABLE)
                monkeypatch.delenv("WOKKER_EMPLOYEE_BROWSER_CHALLENGE")
                @contextmanager
                def legacy_factory():
                    ac=psycopg2.connect(dsn,dbname=database,user=legacy,password=legacy_password)
                    try:
                        with ac:
                            with ac.cursor() as cur:
                                cur.execute("SELECT current_user=session_user, current_user=%s", (legacy,))
                                assert cur.fetchone()==(True,True)
                            yield ac
                    finally:
                        ac.close()
                legacy_async=await asyncpg.create_pool(dsn=dsn,database=database,user=legacy,password=legacy_password,ssl=False,min_size=1,max_size=2)
                try:
                    for module in (first,challenge,auth_helpers,portal_session,timesheet,wokker_native):
                        monkeypatch.setattr(module,"get_conn",legacy_factory)
                    monkeypatch.setattr(sales.db,"get_pool",lambda app:legacy_async)
                    assert not first.campaign_required(row("emp05"))
                    assert not challenge.available(pending_cookie,secret)
                    assert challenge.complete(pending_cookie,new,secret,"must-not-issue")=="invalid"
                    assert auth_helpers._sync_create_session(1,old_hash) is None
                    assert auth_helpers._sync_create_session(1,hashed)
                    assert portal_session._sync_rotate_portal_session(1,hashed,None,secret)
                    assert wokker_native._sync_issue_native(1,"emp01",hashed,secret,None)
                    assert timesheet._sync_timesheet_create(1,"rollback-completed-timesheet",hashed)
                    assert (await sales.sales_login(req(old))).status==401
                    assert (await sales.sales_login(req(new))).status==200
                    assert (await control.login(req(old))).status==401
                    assert (await control.login(req(new))).status==200
                    assert await control.issue_portal_guest_session(req(new),row("gst02"))
                    # Pending accounts retain their existing passwords and
                    # regain ordinary sign-in; completed accounts use new ones.
                    assert auth_helpers._sync_create_session(5,old_hash)
                    assert portal_session._sync_rotate_portal_session(5,old_hash,None,secret)
                    assert wokker_native._sync_issue_native(5,"emp05",old_hash,secret,None)
                    assert timesheet._sync_timesheet_create(5,"rollback-pending-timesheet",old_hash)
                    assert (await sales.sales_login(req(old,"emp05"))).status==200
                    assert (await control.login(req(old,"emp05"))).status==200
                    # Superadmin never enrolled, remains valid.
                    assert auth_helpers._sync_create_session(3,old_hash)
                    # Inspect actual historical session stores; OFF never
                    # resurrects revoked tokens or rewrites any password hash.
                    with conn.cursor() as cur:
                        for table, token_column in (("web_sessions","token"),("sales_sessions","token_hash"),("timesheet_sessions","token_hash"),("control_sessions","token_hash")):
                            cur.execute(sql.SQL("SELECT user_id FROM {} WHERE {} IN ('old-1','old-2','old-3','old-5') ORDER BY user_id").format(sql.Identifier(table),sql.Identifier(token_column)))
                            assert cur.fetchall()==[(3,),(5,)]
                        cur.execute("SELECT count(*) FROM web_sessions WHERE token='must-not-issue'")
                        assert cur.fetchone()==(0,)
                    assert row("emp01")["password_hash"]==hashed
                    assert row("emp05")["password_hash"]==old_hash
                    # Simulate passage of challenge TTL on synthetic data only.
                    # Production runbook requires a full post-OFF cooldown,
                    # never direct editing/deleting challenge rows.
                    with conn.cursor() as cur:
                        set_role(cur,feature)
                        cur.execute("SELECT user_id,completed_at IS NOT NULL FROM wokker_employee_password_campaign_members ORDER BY user_id")
                        assert cur.fetchall()==[(1,True),(2,True),(5,False)]
                        cur.execute("UPDATE wokker_employee_browser_challenge SET expires_at=clock_timestamp()-interval '1 second' WHERE user_id=5")
                        assert cur.rowcount==1
                        set_role(cur,legacy)
                finally:
                    await legacy_async.close()
                # Resuming only after TTL expiry preserves membership history;
                # no stale challenge can complete, pending guard applies again.
                monkeypatch.setenv(pool.CAMPAIGN,"1")
                monkeypatch.setenv(pool.ENABLE,"1")
                monkeypatch.setenv("WOKKER_EMPLOYEE_BROWSER_CHALLENGE","1")
                if custom:
                    pool._identity=identity
                else:
                    monkeypatch.setattr(pool,"_identity",identity)
                for module in (first,challenge,auth_helpers,portal_session,timesheet,wokker_native):
                    monkeypatch.setattr(module,"get_conn",bomb)
                monkeypatch.setattr(sales.db,"get_pool",lambda app:Legacy())
                assert not challenge.available(pending_cookie,secret)
                assert challenge.complete(pending_cookie,new,secret,"must-not-resurrect")=="invalid"
                assert first.campaign_required(row("emp05"))
                assert auth_helpers._sync_create_session(5,old_hash) is None
                assert auth_helpers._sync_create_session(1,hashed)
            finally:
                if custom:
                    await pool.stop()
                    sync_pool=None
                else:
                    await ap.close()
        asyncio.run(exercise())
    finally:
        if sync_pool is not None: sync_pool.closeall()
        if conn is not None: conn.close()
        with control_conn.cursor() as cur:
            if created_db: cur.execute(sql.SQL("DROP DATABASE {database} WITH (FORCE)").format(**identifiers))
            for role in reversed(created): cur.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        control_conn.close()
