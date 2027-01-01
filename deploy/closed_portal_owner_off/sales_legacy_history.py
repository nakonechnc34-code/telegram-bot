"""Exact legacy historical dashboard through a separately approved read-only peer.

No actor uses the owner-login/session roles or generic application pool.
This class never provisions grants or opens a listener. Actual binding HOLD
until independently approved protected-history and PG role/socket receipt.
"""
from contextlib import asynccontextmanager
from datetime import datetime,timedelta
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo
from aiohttp import web
MSK=ZoneInfo("Europe/Moscow")
ROLE="wokker_sales_legacy_history_reader"
LEGACY_SHA="20295129dbdbce516982e06f2becddfb3997f0beea9927a0922e5d495cafc423"
COLS={
"sales_records":{"sale_date","restaurant_key","payment_method","extra_data","total_amount","quantity","id","import_id","cost_amount","profit_amount"},
"sales_imports":{"processed_at","id","restaurant_key","upload_date","rows_count","status","filename","error_message","uploaded_by"},
"sales_iiko_snapshots":{"import_id","restaurant_key","sale_date"},
"restaurants":{"key","name","territory_manager_id"},
"users":{"position","full_name","user_id"},
"control_guest_identity_history":{"user_id"},
"sales_order_type_settings":{"id","mapping"},
"sales_daily_summary":None, # exact legacy SELECT * on aggregate summary only
}
def need(ok):
    if not ok:raise ValueError("HOLD")
def pin(s):
    import re
    need(type(s)is str and re.fullmatch("[a-f0-9]{64}",s) and s!="0"*64)
    return s
class ReadOnlyPool:
    def __init__(self,pool,db_oid):
        self.pool=pool;self.db_oid=db_oid
    @asynccontextmanager
    async def acquire(self):
        async with self.pool.acquire() as conn:
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                identity=await conn.fetchrow("""SELECT current_user,session_user,current_database(),
                 current_setting('transaction_read_only'),current_setting('server_version_num'),
                 inet_server_addr() IS NULL AND inet_client_addr() IS NULL,
                 (SELECT oid::bigint FROM pg_database WHERE datname=current_database()),
                 current_setting('port'),current_setting('unix_socket_directories'),
                 NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit),
                 NOT EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid),
                 NOT has_database_privilege(current_database(),'CREATE,TEMP'),
                 NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND has_schema_privilege(n.oid,'CREATE')),
                 NOT EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND f.prosecdef AND has_schema_privilege(n.oid,'USAGE') AND has_function_privilege(f.oid,'EXECUTE'))
                 FROM pg_roles r WHERE rolname=current_user""")
                need(tuple(identity)==(ROLE,ROLE,"postgres","on","170012",True,self.db_oid,"55432","/mnt/wokker-db-secure/socket",True,True,True,True,True))
                rows=await conn.fetch("""SELECT n.nspname,c.relname,a.attname,
                 has_column_privilege(c.oid,a.attnum,'SELECT') AS col_read,
                 has_table_privilege(c.oid,'SELECT') AS tbl_read,
                 has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(c.oid,'INSERT,UPDATE,REFERENCES') AS writes
                 FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
                 JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
                 WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND c.relkind IN ('r','p','v','m','f')""")
                found={}
                for row in rows:
                    schema,table,column,read,full,writes=tuple(row)
                    need(not writes)
                    if read or full:
                        need(schema=="public" and table in COLS)
                        columns=COLS[table]
                        need(columns is None or (not full and column in columns))
                        found.setdefault(table,set()).add(column)
                need(set(found)==set(COLS) and all(v is None or found[k]==v for k,v in COLS.items()))
                need(await conn.fetchval("""SELECT NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                 WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND c.relkind='S' AND has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE'))""") is True)
                # Scoped legacy SQL only; explicit immutable search path.
                await conn.execute("SET LOCAL search_path TO pg_catalog, public")
                class SelectOnly:
                    def check(self,query):
                        need(type(query)is str and query.lstrip().upper().startswith("SELECT"))
                    async def fetch(self,q,*a):self.check(q);return await conn.fetch(q,*a)
                    async def fetchrow(self,q,*a):self.check(q);return await conn.fetchrow(q,*a)
                    async def fetchval(self,q,*a):self.check(q);return await conn.fetchval(q,*a)
                yield SelectOnly()
class LegacyHistoryReader:
    def __init__(self,pool,*,database_oid,protected_freeze_pin,role_receipt_pin):
        need(type(database_oid)is int and database_oid>0)
        self.pool=ReadOnlyPool(pool,database_oid); self.freeze=pin(protected_freeze_pin);self.role_pin=pin(role_receipt_pin)
    async def read(self,first,last,wanted,allowed):
        need(type(wanted)is tuple and type(allowed)is tuple and 0<len(wanted)<=len(allowed) and len(set(wanted))==len(wanted) and set(wanted)<=set(allowed)
            and first<=last<=datetime.now(MSK).date()-timedelta(days=2) and (last-first).days<=30)
        from routes import sales
        need(sha256(Path(sales.__file__).read_bytes()).hexdigest()==LEGACY_SHA)
        now=datetime.now(MSK)
        result=await sales._dashboard_for_scope(self.pool,{"period":"custom","channel":"all","mobile_summary":True},
          portal=True,home_preview=False,now_moscow=now,date_from=first,date_to=last,allowed=list(allowed),scoped_keys=list(wanted),live_turnover=None)
        need(type(result)is web.Response and result.status==200 and result.content_type=="application/json" and len(result.body)<=4000000)
        return json.loads(result.body)
