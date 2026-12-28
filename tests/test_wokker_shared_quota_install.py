"""Isolated PG17 proof; refuses any DSN other than disposable CI."""
import asyncio
from contextlib import contextmanager, asynccontextmanager
import hashlib
import hmac
import os

import asyncpg
import psycopg2
import pytest

from ops.shared_quota import install as installer

ADMIN_DSN="postgresql://quota_admin:ci-only@127.0.0.1:5432/quota_install_test"
OPERATOR_DSN="postgresql://quota_install_operator:ci-operator@127.0.0.1:5432/quota_install_test"
LOGIN_DSN="postgresql://quota_login_runtime:ci-login@127.0.0.1:5432/quota_install_test"
POST_DSN="postgresql://quota_post_runtime:ci-post@127.0.0.1:5432/quota_install_test"
LOGIN_KEY="a"*64
POST_KEY="b"*64
PARAMS=dict(expected_database="quota_install_test",operator_role="quota_install_operator",
            login_role="quota_login_runtime",post_role="quota_post_runtime")
TBL=installer.TABLES


def _fp(key,domain):
    return hmac.new(bytes.fromhex(key),domain,hashlib.sha256).hexdigest()


BINDING=dict(login_fingerprint=_fp(LOGIN_KEY,b"wokker-login-key-v1"),
             post_fingerprint=_fp(POST_KEY,b"wokker-post-key-v1"),post_limit=5)


@contextmanager
def connecting(dsn):
    conn=psycopg2.connect(dsn)
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture(scope="module")
def ci_database():
    if not os.getenv("QUOTA_INSTALL_TEST_DSN"):
        pytest.skip("requires disposable PG17 quota install database")
    assert os.environ["QUOTA_INSTALL_TEST_DSN"]==ADMIN_DSN
    with connecting(ADMIN_DSN) as db,db.cursor() as cur:
        assert 170000<=db.server_version<180000
        cur.execute("""CREATE ROLE quota_install_operator LOGIN PASSWORD 'ci-operator' NOSUPERUSER NOBYPASSRLS NOINHERIT;
            CREATE ROLE quota_login_runtime LOGIN PASSWORD 'ci-login' NOSUPERUSER NOBYPASSRLS NOINHERIT;
            CREATE ROLE quota_post_runtime LOGIN PASSWORD 'ci-post' NOSUPERUSER NOBYPASSRLS NOINHERIT;
            CREATE ROLE quota_default_grantee LOGIN PASSWORD 'ci-default' NOSUPERUSER NOBYPASSRLS NOINHERIT;
            CREATE ROLE quota_bypass LOGIN PASSWORD 'ci-bypass' NOSUPERUSER BYPASSRLS NOINHERIT;
            CREATE ROLE anon LOGIN PASSWORD 'ci-anon' NOSUPERUSER NOBYPASSRLS NOINHERIT;
            CREATE ROLE authenticated LOGIN PASSWORD 'ci-authenticated' NOSUPERUSER NOBYPASSRLS NOINHERIT;
            CREATE ROLE service_role LOGIN PASSWORD 'ci-service-role' NOSUPERUSER BYPASSRLS NOINHERIT;
            CREATE ROLE authenticator LOGIN PASSWORD 'ci-authenticator' NOSUPERUSER NOBYPASSRLS NOINHERIT;
            REVOKE CREATE ON SCHEMA public FROM PUBLIC;
            GRANT CREATE,USAGE ON SCHEMA public TO quota_install_operator;
            GRANT USAGE ON SCHEMA public TO quota_login_runtime,quota_post_runtime,
                quota_default_grantee,quota_bypass,anon,authenticated,service_role,authenticator;
            ALTER DEFAULT PRIVILEGES FOR ROLE quota_install_operator IN SCHEMA public
              GRANT ALL ON TABLES TO PUBLIC,anon,authenticated,service_role,authenticator,quota_default_grantee""")
        db.commit()
    yield


def _cleanup():
    # Test-only fixed disposable database, never a production rollback command.
    with connecting(ADMIN_DSN) as db,db.cursor() as cur:
        cur.execute("""DROP TABLE IF EXISTS public.wokker_login_attempts, public.wokker_login_limit_config,
                      public.wokker_post_attempts, public.wokker_post_limit_config""")
        db.commit()


@pytest.fixture(autouse=True)
def fresh(ci_database):
    _cleanup()
    try:
        yield
    finally:
        _cleanup()


def _relation_count():
    with connecting(ADMIN_DSN) as db,db.cursor() as cur:
        cur.execute("SELECT count(*) FROM unnest(%s::text[]) name WHERE to_regclass('public.'||name) IS NOT NULL",
                    (list(TBL),))
        return cur.fetchone()[0]


def _install(**kw):
    with connecting(OPERATOR_DSN) as conn:
        return installer.install_four_tables(conn,**{**PARAMS,**BINDING,"apply":True,**kw})


def _assert_denied(dsn,command):
    with connecting(dsn) as conn:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            with conn,conn.cursor() as cur:
                cur.execute(command)


def test_atomic_install_default_acl_api_denial_and_actual_runtime_reservations(monkeypatch):
    with connecting(OPERATOR_DSN) as op:
        assert installer.preflight(op,**PARAMS)=="fresh_schema_and_roles_eligible"
        with pytest.raises(installer.InstallStopped,match="explicit_apply_required"):
            installer.install_four_tables(op,**PARAMS,**BINDING)
    assert _relation_count()==0
    assert _install()=="four_tables_installed_off"
    assert _relation_count()==4
    with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
        cur.execute("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND c.relname=ANY(%s) AND c.relrowsecurity AND c.relforcerowsecurity
           AND pg_get_userbyid(c.relowner)='quota_install_operator'""",(list(TBL),))
        assert cur.fetchone()==(4,)
    # The explicitly provoked default privileges, including service_role with
    # BYPASSRLS, have no table grants after the transaction.
    for dsn in (
        "postgresql://anon:ci-anon@127.0.0.1:5432/quota_install_test",
        "postgresql://authenticated:ci-authenticated@127.0.0.1:5432/quota_install_test",
        "postgresql://service_role:ci-service-role@127.0.0.1:5432/quota_install_test",
        "postgresql://authenticator:ci-authenticator@127.0.0.1:5432/quota_install_test",
        "postgresql://quota_default_grantee:ci-default@127.0.0.1:5432/quota_install_test",
    ):
        for name in TBL: # names are fixed constants, not input
            _assert_denied(dsn,"SELECT * FROM public."+name)
    _assert_denied(LOGIN_DSN,"UPDATE public.wokker_login_limit_config SET key_fingerprint='0'")
    _assert_denied(POST_DSN,"UPDATE public.wokker_post_limit_config SET requests_per_minute=6")
    _assert_denied(LOGIN_DSN,"TRUNCATE public.wokker_login_attempts")
    _assert_denied(POST_DSN,"TRUNCATE public.wokker_post_attempts")
    _assert_denied(LOGIN_DSN,"SELECT * FROM public.wokker_post_limit_config")
    _assert_denied(POST_DSN,"SELECT * FROM public.wokker_login_attempts")
    _assert_denied(LOGIN_DSN,"ALTER TABLE public.wokker_login_attempts DISABLE ROW LEVEL SECURITY")
    _assert_denied(POST_DSN,"ALTER TABLE public.wokker_post_attempts DISABLE ROW LEVEL SECURITY")

    # Actual limiter functions, with separate real runtime PostgreSQL roles.
    # Patch only pool acquisition to synthetic connections; no runtime app change.
    from utils import login_shared_limit as login,post_shared_limit as post
    from utils import quota_scoped_pool
    @contextmanager
    def login_connection():
        with connecting(LOGIN_DSN) as conn:
            with conn:
                yield conn
    monkeypatch.setattr(login,"get_conn",login_connection)
    monkeypatch.setenv(login.FLAG,"1")
    monkeypatch.setenv(login.KEY,LOGIN_KEY)
    latest=None
    for _ in range(5):
        latest=login.reserve("192.0.2.11")
        assert latest is not None
    assert login.reserve("192.0.2.11") is None
    login.reset(latest)
    assert login.reserve("192.0.2.11") is not None

    monkeypatch.setenv(post.FLAG,"1")
    monkeypatch.setenv(post.KEY,POST_KEY)
    async def pg_post():
        async with asyncpg.create_pool(POST_DSN,min_size=1,max_size=2) as pool:
            @asynccontextmanager
            async def post_connection():
                async with pool.acquire() as con,con.transaction():
                    yield con
            monkeypatch.setattr(quota_scoped_pool,"post_connection",post_connection)
            assert [await post.admit("192.0.2.12",5) for _ in range(6)]==[(True,False)]*5+[(False,False)]
            assert await post.admit("192.0.2.12",6)==(False,True)
    asyncio.run(pg_post())


def test_same_verified_runtime_role_is_allowed_for_both_pools():
    assert _install(post_role="quota_login_runtime")=="four_tables_installed_off"
    with connecting(LOGIN_DSN) as conn,conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.wokker_login_limit_config")
        assert cur.fetchone()==(1,)
        cur.execute("SELECT count(*) FROM public.wokker_post_limit_config")
        assert cur.fetchone()==(1,)
    _assert_denied(POST_DSN,"SELECT * FROM public.wokker_post_limit_config")


@pytest.mark.parametrize("role",["quota_install_operator","service_role","quota_bypass","unknown_runtime"])
def test_preflight_rejects_privileged_api_owner_or_unknown_runtime(role):
    with connecting(OPERATOR_DSN) as conn:
        with pytest.raises(installer.InstallStopped,match="runtime_role_not_least_privilege"):
            installer.preflight(conn,**{**PARAMS,"login_role":role})
    assert _relation_count()==0


def test_preflight_rejects_other_role_membership():
    with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
        cur.execute("GRANT quota_login_runtime TO quota_default_grantee")
        admin.commit()
    try:
        with pytest.raises(installer.InstallStopped,match="runtime_role_membership_not_isolated"):
            _install()
        assert _relation_count()==0
    finally:
        with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
            cur.execute("REVOKE quota_login_runtime FROM quota_default_grantee")
            admin.commit()


def test_runtime_inherited_global_writer_rejects_effective_acl_and_rolls_back():
    with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
        cur.execute("GRANT pg_write_all_data TO quota_post_runtime WITH INHERIT TRUE")
        admin.commit()
    try:
        with pytest.raises(installer.InstallStopped,match="runtime_outgoing_membership_not_isolated"):
            _install()
        assert _relation_count()==0
    finally:
        with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
            cur.execute("REVOKE pg_write_all_data FROM quota_post_runtime")
            admin.commit()


def test_failure_after_full_security_validation_rolls_back_all_ddl(monkeypatch):
    actual=installer._verify_contract
    def injected(*args,**kwargs):
        actual(*args,**kwargs)
        raise installer.InstallStopped("synthetic_failure_after_verification")
    monkeypatch.setattr(installer,"_verify_contract",injected)
    with pytest.raises(installer.InstallStopped,match="synthetic_failure_after_verification"):
        _install()
    assert _relation_count()==0
    # Retry only in this intentionally failed disposable transaction.
    with connecting(OPERATOR_DSN) as conn:
        assert installer.preflight(conn,**PARAMS)=="fresh_schema_and_roles_eligible"


def test_existing_relation_preserved_and_no_partial_install():
    with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
        cur.execute("CREATE TABLE public.wokker_login_limit_config(marker integer)")
        cur.execute("INSERT INTO public.wokker_login_limit_config VALUES(7)")
        admin.commit()
    with pytest.raises(installer.InstallStopped,match="quota_schema_not_fresh"):
        _install()
    assert _relation_count()==1
    with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
        cur.execute("SELECT marker FROM public.wokker_login_limit_config")
        assert cur.fetchone()==(7,)


def test_binding_and_operator_identity_guard():
    with pytest.raises(installer.InstallStopped,match="invalid_config_binding"):
        _install(post_limit=True)
    with pytest.raises(installer.InstallStopped,match="invalid_config_binding"):
        _install(login_fingerprint="wrong")
    with pytest.raises(installer.InstallStopped,match="operator_identity_mismatch"):
        _install(expected_database="wrong_database")
    with pytest.raises(installer.InstallStopped,match="operator_identity_mismatch"):
        _install(operator_role="quota_admin")
    assert _relation_count()==0


@pytest.mark.parametrize("attribute", ["CREATEROLE", "CREATEDB", "REPLICATION"])
def test_direct_elevated_runtime_attributes_rejected(attribute):
    with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
        cur.execute("ALTER ROLE quota_login_runtime "+attribute)
        admin.commit()
    try:
        with pytest.raises(installer.InstallStopped,match="runtime_role_not_least_privilege"):
            _install()
        assert _relation_count()==0
    finally:
        with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
            cur.execute("ALTER ROLE quota_login_runtime NO"+attribute)
            admin.commit()


def test_noinherit_set_role_escape_is_rejected():
    with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
        cur.execute("GRANT quota_bypass TO quota_login_runtime WITH INHERIT FALSE, SET TRUE")
        admin.commit()
    try:
        # Membership need not confer inherited table privileges to be unsafe.
        with connecting(LOGIN_DSN) as db,db.cursor() as cur:
            cur.execute("SET ROLE quota_bypass")
            cur.execute("SELECT current_user")
            assert cur.fetchone()==("quota_bypass",)
        with pytest.raises(installer.InstallStopped,match="runtime_outgoing_membership_not_isolated"):
            _install()
        assert _relation_count()==0
    finally:
        with connecting(ADMIN_DSN) as admin,admin.cursor() as cur:
            cur.execute("REVOKE quota_bypass FROM quota_login_runtime")
            admin.commit()
