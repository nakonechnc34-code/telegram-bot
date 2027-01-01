"""Disposable separate real reader login, no live target."""
import asyncio
import os
import sys
from pathlib import Path
import asyncpg
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from deploy.closed_portal_owner_off.employee_control_peer_exact_callable_reviewed_off import (
    ReaderBinding,verified_reader,execute,REGISTRY
)

async def main():
    assert os.environ["CI"]=="true" and os.environ["PGDATABASE"]=="control_projection_ci"
    dsn="postgresql://ci:ci@127.0.0.1:5432/control_projection_ci"
    admin=await asyncpg.connect(dsn)
    pool=await asyncpg.create_pool(dsn=dsn,user="wokker_control_read",password="ci-reader-only",min_size=1,max_size=2)
    binding=ReaderBinding(int(os.environ["CONTROL_CI_DB_OID"]),True,os.environ["CONTROL_CI_DIGEST"])
    async def verify(allowed):
        try:
            async with pool.acquire() as conn:
                async with conn.transaction(isolation="repeatable_read",readonly=True):
                    await verified_reader(conn,binding)
        except ValueError:
            assert not allowed
        else:
            assert allowed
    try:
        await verify(True)
        status,stamp,data=await execute(pool,binding,REGISTRY,{"user_id":1,"position":"HR","is_admin":True,"is_super_admin":False},"network",{"mode":"completed"})
        assert status==200 and len(stamp)==64 and [x["id"] for x in data["checks"]]==["1"]
        await admin.execute("CREATE OR REPLACE FUNCTION public.wokker_medbook_flagged_policy_v1() RETURNS boolean LANGUAGE sql IMMUTABLE AS 'SELECT false'")
        await verify(False)
        await admin.execute("CREATE OR REPLACE FUNCTION public.wokker_medbook_flagged_policy_v1() RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT true $$")
        await verify(True)
        await admin.execute("""CREATE FUNCTION public.private_probe() RETURNS int LANGUAGE sql STABLE AS 'SELECT 3';
          REVOKE EXECUTE ON FUNCTION public.private_probe() FROM PUBLIC;
          GRANT EXECUTE ON FUNCTION public.private_probe() TO wokker_control_read""")
        await verify(False)
        await admin.execute("DROP FUNCTION public.private_probe()")
        await verify(True)
        await admin.execute("GRANT SELECT ON public.users TO wokker_control_read")
        await verify(False)
    finally:
        await pool.close()
        await admin.close()

asyncio.run(main())
