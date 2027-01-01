"""Dedicated readonly native employee Sales directory peer (OFF).
No role provisioning here; exact local PG identity and ACL are mandatory.
"""
import asyncio
from contextlib import closing
from psycopg2.extras import RealDictCursor
ROLE="wokker_native_employee_sales_directory"
FIELDS={"key","name","force_status","territory_manager_id"}
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def verify(conn,db_oid):
    # Exact libpq native socket path plus runtime inode receipt; do not
    # grant pg_read_all_settings merely to inspect unix_socket_directories.
    need(conn.info.host=="/mnt/wokker-db-secure/socket" and conn.info.port==55432)
    with conn.cursor() as q:
        q.execute("""SELECT current_user,session_user,current_database(),current_setting('transaction_read_only'),
          current_setting('server_version_num'),inet_server_addr() IS NULL AND inet_client_addr() IS NULL,
          (SELECT oid::bigint FROM pg_database WHERE datname=current_database()),current_setting('port'),
          NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit),
          NOT EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid),
          NOT has_database_privilege(current_database(),'CREATE,TEMP'),
          NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND has_schema_privilege(n.oid,'CREATE')),
          NOT EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND f.prosecdef AND has_schema_privilege(n.oid,'USAGE') AND has_function_privilege(f.oid,'EXECUTE')),
          NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE') ELSE false END)
          FROM pg_roles r WHERE rolname=current_user""")
        need(q.fetchone()==(ROLE,ROLE,"postgres","on","170012",True,db_oid,"55432",True,True,True,True,True,True))
        q.execute("""SELECT n.nspname,c.relname,a.attname,has_column_privilege(c.oid,a.attnum,'SELECT'),
         has_table_privilege(c.oid,'SELECT'),
         has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(c.oid,'INSERT,UPDATE,REFERENCES')
         FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
         WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND c.relkind IN ('r','p','v','m','f')""")
        found=set()
        for schema,table,column,read,full,writes in q.fetchall():
            need(not full and not writes)
            if read:
                need(schema=="public" and table=="restaurants" and column in FIELDS)
                found.add(column)
        need(found==FIELDS)
class DirectoryPeer:
    def __init__(self,factory,db_oid):
        need(callable(factory) and type(db_oid)is int and db_oid>0)
        self.factory=factory;self.db_oid=db_oid;self.limit=asyncio.Semaphore(2)
    def read_sync(self):
        from utils.sales_restaurant_status import active_sql
        with closing(self.factory()) as c:
            c.set_session(isolation_level="REPEATABLE READ",readonly=True,autocommit=False)
            with c:
                verify(c,self.db_oid)
                with c.cursor(cursor_factory=RealDictCursor) as q:
                    q.execute("SELECT key,name,("+active_sql("force_status")+") AS active,territory_manager_id FROM public.restaurants ORDER BY key")
                    rows=q.fetchmany(101);need(0<len(rows)<=100)
                    return [dict(r) for r in rows]
    async def read(self):
        # No unbounded requests/connections when source is unavailable.
        await asyncio.wait_for(self.limit.acquire(),timeout=2)
        task=asyncio.create_task(asyncio.to_thread(self.read_sync))
        try:return await asyncio.shield(task)
        except asyncio.CancelledError:
            # Keep the slot until the bounded PG worker really finishes.
            try:await task
            finally:raise
        finally:self.limit.release()
