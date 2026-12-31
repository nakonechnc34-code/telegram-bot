"""Synthetic PG17 projection, exact #941 ACL functions, no production migration."""
import asyncpg
from pathlib import Path
from tabell_contract import provision,verify_acl

def secret(name):
    value=(Path("/keys")/name).read_text().strip()
    assert len(value)==64 and all(c in "0123456789abcdef" for c in value)
    return value

async def main():
    admin=await asyncpg.connect(host="/var/run/postgresql",database="sales_history_auth_fixture",user="fixture_admin",password=secret("admin"))
    try:
        assert await admin.fetchval("SELECT current_database()")=="sales_history_auth_fixture"
        assert await admin.fetchval("SELECT current_user")=="fixture_admin"
        await admin.execute("CREATE DATABASE tabell_reader_ci")
        await admin.execute("REVOKE ALL ON DATABASE tabell_reader_ci FROM PUBLIC")
        await admin.execute("""
            UPDATE users SET permissions=permissions || '{"timesheet_access":true}'::jsonb WHERE user_id IN (1,2,21,27);
            INSERT INTO users(user_id,login,position,is_super_admin,is_admin,is_fired,permissions,password_hash)
                SELECT u.id,u.login,u.position,false,u.admin,false,'{"timesheet_access":true}'::jsonb,
                 (SELECT password_hash FROM users WHERE user_id=99)
                FROM (VALUES (26,'lab26','Руководитель проекта',true),(28,'lab28','Сотрудник',false),
                     (29,'lab29','Управляющий сменой',true)) u(id,login,position,admin);
        """)
        assert not await admin.fetchval("SELECT has_database_privilege('pilot_auth','tabell_reader_ci','CONNECT')")
    finally:await admin.close()
    conn=await asyncpg.connect(host="/var/run/postgresql",database="tabell_reader_ci",user="fixture_admin",password=secret("admin"))
    try:
        await conn.execute("""
            CREATE TABLE restaurants(key text PRIMARY KEY,name text NOT NULL,territory_manager_id bigint,force_status text);
            INSERT INTO restaurants VALUES ('tabell-a','Fixture A',21,'open'),('tabell-b','Fixture B',1,'open'),
             ('closed','Fixture closed',21,'closed'),('office','Офис',21,'open'),('office-other','Офис',1,'open');
            CREATE TABLE users(user_id bigint PRIMARY KEY,internal_marker text);
            INSERT INTO users VALUES (2,'PRIVATE_FIXTURE');
        """)
        await conn.execute(Path("/lab/tabell_workspace.sql").read_text())
        await provision(conn,secret("tabell"))
        verify_acl(secret("tabell"))
        assert not await conn.fetchval("SELECT has_database_privilege('tabell_ci_reader','sales_history_auth_fixture','CONNECT')")
        assert not await conn.fetchval("SELECT has_database_privilege('tabell_ci_reader','control_reader_ci','CONNECT')")
        assert not await conn.fetchval("SELECT has_database_privilege('control_ci_reader','tabell_reader_ci','CONNECT')")
    finally:await conn.close()
