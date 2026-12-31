"""Only invoked by the synthetic init overlay after central auth seed."""
import asyncpg
from services import DB, ROLES, SOCKET, secret
from control_fixture import seed

async def main():
    admin=await asyncpg.connect(host=SOCKET,database=DB,user=ROLES["admin"],password=secret("admin"))
    try:
        # Exact synthetic DB identity. All roles and rows are local fixtures.
        assert await admin.fetchval("SELECT current_database()") == DB
        assert await admin.fetchval("SELECT current_user") == ROLES["admin"]
        await admin.execute("CREATE DATABASE control_reader_ci")
        await admin.execute("REVOKE ALL ON DATABASE control_reader_ci FROM PUBLIC")
        await admin.execute("""
            INSERT INTO users(user_id,login,position,is_super_admin,is_admin,is_fired,permissions,password_hash)
                SELECT u.id,u.login,u.position,u.owner,u.admin,false,'{"control_access":true,"control_view_all":true}'::jsonb,
                       (SELECT password_hash FROM users WHERE user_id=99)
                FROM (VALUES (1,'lab01','Администратор',true,true),(2,'lab02','HR',false,true),
                    (21,'lab21','Территориальный управляющий',false,false),
                    (25,'lab25','Специалист по стандартам',false,false),
                    (27,'lab27','Управляющий сменой',false,false)) u(id,login,position,owner,admin);
        """)
        assert not await admin.fetchval("SELECT has_database_privilege('pilot_auth','control_reader_ci','CONNECT')")
    finally:
        await admin.close()
    conn=await asyncpg.connect(host=SOCKET,database="control_reader_ci",user=ROLES["admin"],password=secret("admin"))
    try:
        await seed(conn)  # Exact #955 synthetic schema/fixtures and #939 ACL tests.
    finally:
        await conn.close()
