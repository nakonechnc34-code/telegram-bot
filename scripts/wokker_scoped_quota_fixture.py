"""Fixed disposable route-fixture roles; never a production migration."""
import hashlib
import hmac
import os
from pathlib import Path
import psycopg2
from ops.shared_quota.install import install_four_tables

def _verify_dsn(dsn):
    assert dsn in (
        "postgresql://login:ci-only@127.0.0.1:5432/login_limit_test",
        "postgresql://post:ci-only@127.0.0.1:5432/post_limit_test",
    )
    assert os.environ["DATABASE_URL"]==dsn

def role_env(dsn):
    _verify_dsn(dsn)
    database=dsn.rsplit("/",1)[1]
    result={}
    for kind in ("login","post"):
        prefix="WOKKER_"+kind.upper()+"_QUOTA_"
        role=kind+"_quota_runtime"
        result.update({prefix+"ROLE":role,prefix+"DATABASE":database,
                       prefix+"DSN":f"postgresql://{role}:ci-runtime-only@127.0.0.1:5432/{database}"})
    return result

def create_roles(dsn):
    _verify_dsn(dsn)
    with psycopg2.connect(dsn) as conn,conn.cursor() as cur:
        cur.execute("""CREATE ROLE login_quota_runtime LOGIN PASSWORD 'ci-runtime-only'
            NOSUPERUSER NOINHERIT NOBYPASSRLS NOREPLICATION;
            CREATE ROLE post_quota_runtime LOGIN PASSWORD 'ci-runtime-only'
            NOSUPERUSER NOINHERIT NOBYPASSRLS NOREPLICATION;
            REVOKE CREATE ON SCHEMA public FROM PUBLIC;
            GRANT USAGE ON SCHEMA public TO login_quota_runtime,post_quota_runtime""")

def install(dsn,kind,key):
    _verify_dsn(dsn)
    keys={"login":key if kind=="login" else "b"*64,
          "post":key if kind=="post" else "b"*64}
    fp=lambda k:hmac.new(bytes.fromhex(keys[k]),f"wokker-{k}-key-v1".encode(),hashlib.sha256).hexdigest()
    conn=psycopg2.connect(dsn)
    try:
        assert install_four_tables(conn,expected_database=dsn.rsplit("/",1)[1],
            operator_role=dsn.split("//")[1].split(":")[0],login_role="login_quota_runtime",
            post_role="post_quota_runtime",login_fingerprint=fp("login"),
            post_fingerprint=fp("post"),post_limit=5,apply=True)=="four_tables_installed_off"
    finally:
        conn.close()

def drop_all(dsn):
    _verify_dsn(dsn)
    with psycopg2.connect(dsn) as conn,conn.cursor() as cur:
        cur.execute("DROP TABLE public.wokker_login_attempts, public.wokker_login_limit_config, public.wokker_post_attempts, public.wokker_post_limit_config")
