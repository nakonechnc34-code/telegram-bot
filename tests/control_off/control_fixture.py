"""Init job only. Separate disposable database on the #951 PG17 tmpfs."""
import asyncio
import os
from pathlib import Path
import sys

import asyncpg

import contract
from services import DB, ROLES, SOCKET, secret


async def admin(database):
    return await asyncpg.connect(host=SOCKET, database=database, user=ROLES["admin"], password=secret("admin"))


async def seed(conn):
    await conn.execute("""
        CREATE TABLE users(user_id bigint PRIMARY KEY);
        INSERT INTO users VALUES (1),(21),(22);
        CREATE TABLE restaurants(key text PRIMARY KEY, name text, territory_manager_id bigint, force_status text);
        INSERT INTO restaurants VALUES ('f01','North',21,'open'), ('f04','South',1,'open'),
            ('closed','Closed',21,'closed'), ('office','Office',21,'open');
    """)
    for path in sorted(Path("database").glob("*_control_*.sql")):
        await conn.execute(path.read_text())
    await contract.provision(conn, secret("control"))
    await conn.execute("""
        INSERT INTO control_templates(title,created_by) VALUES ('Fixture',1);
        INSERT INTO control_template_versions(template_id,version,definition)
            SELECT 1,n,jsonb_build_object('title',title,'category',category,
                'sections','[{"title":"Room","questions":[{"text":"Clean","weight":5,
                     "type":"yes_no_na","required":true,"photo_required":true}]}]'::jsonb)
            FROM (VALUES (1,'Ordinary','audit'),(2,'Hidden guest','mystery_guest'),
                         (3,'Hidden unknown','other')) AS t(n,title,category) ORDER BY n;
        INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,completed_at,
                                   completed_by,answers,score,guest_id)
            SELECT point,v,1,now()+n*interval '1 minute',CASE WHEN n<>3 THEN now() END,
                CASE WHEN n<>3 THEN 1 END,'{"0:0":{"value":"yes","comment":"PRIVATE_NOTE"}}'::jsonb,
                100,guest
            FROM (VALUES (1,'f01',1,NULL),(2,'f04',1,NULL),(3,'f01',1,NULL),
                 (4,'f01',2,22),(5,'f01',3,NULL),(6,'closed',1,NULL),(7,'office',1,NULL),
                 (8,'f01',1,22)) t(n,point,v,guest) ORDER BY n;
        INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content)
            SELECT id,'0:0',coalesce(guest_id,1),'image/png',convert_to('PRIVATE_PHOTO','UTF8')
            FROM control_checks;
    """)
    reader = await asyncpg.connect(host=SOCKET, database=contract.SCHEMA, user=contract.READER,
                                   password=secret("control"))
    try:
        await contract.verify_acl(reader, [4, 5, 6, 7, 8])
        assert not await reader.fetchval("SELECT has_database_privilege(current_user,$1,'CONNECT')", DB)
        print("PG17_READER_ACL_OK guest, unknown, closed, office, raw photos, sessions, cross-db denied")
    finally:
        await reader.close()


async def main():
    if os.getuid() != 10004 or os.getenv("WOKKER_VPS_SYNTHETIC") != "1" or os.getenv("DATABASE_URL"):
        raise SystemExit("fixture refused")
    action, = sys.argv[1:]
    conn = await admin(DB)
    if action == "seed":
        await conn.execute("CREATE DATABASE control_reader_ci")
        await conn.execute("""
            REVOKE CONNECT ON DATABASE control_reader_ci,wokker_iiko_kernel_fixture,postgres,template1 FROM PUBLIC;
            GRANT CONNECT ON DATABASE wokker_iiko_kernel_fixture
                TO portal_fixture,wokker_iiko_kernel_writer,wokker_iiko_kernel_sales;
            UPDATE users SET permissions=permissions || '{"control_access":true}'::jsonb,
                login='lab'||lpad(user_id::text,2,'0'), password_hash=(SELECT password_hash FROM users WHERE user_id=1)
                WHERE user_id IN (1,2,21,25,27);
            UPDATE users SET position='Управляющий сменой',is_admin=false WHERE user_id=27;
        """)
    elif action == "revoke":
        await conn.execute("DELETE FROM web_sessions WHERE user_id=2")
        await conn.execute("UPDATE users SET position='Тайный гость' WHERE user_id=27")
    else:
        raise ValueError()
    await conn.close()
    control = await admin(contract.SCHEMA)
    if action == "seed":
        await seed(control)
    else:
        await control.execute("UPDATE restaurants SET territory_manager_id=1 WHERE key='f01'")
    await control.close()


if __name__ == "__main__":
    asyncio.run(main())
