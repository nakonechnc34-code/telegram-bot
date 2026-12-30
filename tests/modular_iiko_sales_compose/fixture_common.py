"""Only disposable fixture connection and fixed synthetic scope."""
import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

ACCOUNT=UUID("11111111-2222-4333-8444-555555555555")
REVISION=UUID("22222222-3333-4444-8555-666666666666")
RESTAURANT="fixture_a"
MAPPING=hashlib.sha256(json.dumps([RESTAURANT,"Fixture Point","A1"],separators=(",",":")).encode()).hexdigest()
SCHEMA="wokker_iiko_kernel_lab."
FORBIDDEN=("DATABASE_URL","SUPABASE_DB_URL","SUPABASE_SERVICE_ROLE_KEY","TELEGRAM_BOT_TOKEN",
           "IIKO_CLOUD_APP_ID","IIKO_CLOUD_CLIENT_SECRET","IIKO_CLOUD_API_KEY",
           "WOKKER_MODULAR_IIKO_COLLECTOR_ENABLED","WOKKER_SALES_READ_SERVICE_ENABLED")

def guard(uid,gid):
    if os.getenv("IW_SYNTHETIC_COMPOSE")!="1" or (os.getuid(),os.getgid())!=(uid,gid) or any(os.getenv(k) for k in FORBIDDEN):
        raise RuntimeError("fixture refused")

def connect(role,password):
    import psycopg2
    ca=Path("/fixture-ca.crt")
    if hashlib.sha256(ca.read_bytes()).hexdigest()!=CA_PIN:
        raise RuntimeError("fixture CA mismatch")
    conn=psycopg2.connect(host="pg-fixture.wokker.test",port=5432,dbname="wokker_iiko_kernel_fixture",
                          user=role,password=password,connect_timeout=3,
                          sslmode="verify-full",sslrootcert=str(ca))
    try:
        with conn,conn.cursor() as cur:
            cur.execute("""SELECT current_database(),session_user,current_user,
                current_setting('server_version_num')::int/10000,
                (SELECT ssl AND version IN ('TLSv1.2','TLSv1.3') FROM pg_stat_ssl WHERE pid=pg_backend_pid())""")
            if cur.fetchone()!=("wokker_iiko_kernel_fixture",role,role,17,True):
                raise RuntimeError("fixture identity")
        return conn
    except BaseException:
        conn.close()
        raise

def query(open_conn,sql,args=()):
    conn=open_conn()
    try:
        with conn,conn.cursor() as cur:
            cur.execute(sql,args)
            return cur.fetchall() if cur.description else None
    finally:
        conn.close()

CA_PIN=os.getenv("IW_FIXTURE_CA_SHA256","")
