"""Explicit narrow directory peer binding. Synthetic qualification only.

No public/general connection pool, credentials, source DB, or default
fallback. Actual directory authority and its scoped role are still HOLD.
"""
from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
from pathlib import Path
import os
import stat

import asyncpg
from deploy.current_sales_private import contract as c
from routes import sales
from utils.sales_directory import scope_query

ROLE="wokker_sales_gateway_directory_reader"
DB="sales_current_auth_fixture"
SCHEMA="sales_gateway_directory"
FORMAT="SYNTHETIC_SALES_DIRECTORY_V1"
UID=10003
SOCKET=Path("/run/postgresql")
VIEW=SCHEMA+".restaurants"


@dataclass(frozen=True)
class DirectoryBinding:
    file:Path
    sha:str
    company:str
    principal:int
    restaurant:str
    portal_sha:str
    view_sha:str
    expires:datetime
    oid:int
    port:int
    socket_identity:tuple

    def current(self,portal):
        c.need(load(self.file,self.sha,portal)==self)


def load(path,pin,portal):
    # No actual-class enable flag in this revision. A synthetic directory
    # cannot authorize a real source, even with a matching key or copied pin.
    c.need(type(portal) is c.PortalBinding and portal.kind==c.SOURCE_SYNTHETIC)
    m=c.decode(c.private(path,pin))
    c.exact(m,"format company_binding_sha256 principal restaurant portal_binding_sha256 directory_evidence_sha256 view_sha256 expires_at database database_oid socket_dir port device inode owner_uid")
    until=c.utc(m["expires_at"]);now=datetime.now(timezone.utc)
    c.need(m["format"]==FORMAT and m["database"]==DB
           and m["company_binding_sha256"]==portal.company and m["principal"]==portal.principal
           and type(m["principal"]) is int and m["restaurant"]==portal.key
           and m["portal_binding_sha256"]==portal.sha and now<until<=portal.expires<=now+timedelta(minutes=30)
           and m["socket_dir"]==str(SOCKET) and type(m["port"]) is int and 1024<=m["port"]<=65535
           and all(type(m[k]) is int and m[k]>0 for k in ("database_oid","device","inode","owner_uid")))
    c.pin(m["directory_evidence_sha256"])
    meta=(SOCKET/f".s.PGSQL.{m['port']}").lstat()
    ident=(m["device"],m["inode"],m["owner_uid"])
    c.need(stat.S_ISSOCK(meta.st_mode) and ident==(meta.st_dev,meta.st_ino,meta.st_uid))
    return DirectoryBinding(c.path(str(path)),c.pin(pin),portal.company,portal.principal,portal.key,portal.sha,
          c.pin(m["view_sha256"]),until,m["database_oid"],m["port"],ident)


async def open_directory(binding):
    c.need(os.getuid()==os.geteuid()==UID and not any(k.startswith("PG") for k in os.environ))
    return await asyncpg.connect(host=str(SOCKET),port=binding.port,database=DB,user=ROLE,
        passfile="/dev/null",ssl=False,timeout=3,command_timeout=5,statement_cache_size=0)


async def attest(conn,b):
    await conn.execute("SET LOCAL search_path=sales_gateway_directory,pg_catalog")
    await conn.execute("SET LOCAL statement_timeout='5s'")
    await conn.execute("SET LOCAL lock_timeout='1s'")
    row=await conn.fetchrow("""SELECT current_database(),session_user,current_user,
       current_setting('server_version_num'),current_setting('listen_addresses'),
       current_setting('port')::int,inet_client_addr() IS NULL AND inet_server_addr() IS NULL,
       current_setting('transaction_read_only'),(SELECT oid::int8 FROM pg_database WHERE datname=current_database()),
       rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication OR rolinherit)
       AND NOT has_database_privilege(current_database(),'CREATE,TEMP')
       AND NOT EXISTS(SELECT FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid)
       AND NOT EXISTS(SELECT FROM pg_database d WHERE d.datallowconn AND d.datname<>current_database()
                     AND has_database_privilege(d.oid,'CONNECT'))
       FROM pg_roles r WHERE rolname=current_user""")
    c.need(tuple(row)==(DB,ROLE,ROLE,"170012","",b.port,True,"on",b.oid,True))
    good=await conn.fetchval("""SELECT NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg_%'
       AND n.nspname<>'information_schema' AND has_schema_privilege(n.oid,'CREATE'))
       AND NOT EXISTS(SELECT FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
          WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND t.relkind IN ('r','p','v','m','f')
          AND (has_table_privilege(t.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
            OR has_any_column_privilege(t.oid,'INSERT,UPDATE,REFERENCES')
            OR (NOT (n.nspname='sales_gateway_directory' AND t.relname='restaurants') AND has_any_column_privilege(t.oid,'SELECT'))))""")
    c.need(good is True)
    row=await conn.fetchrow("""SELECT pg_get_viewdef(t.oid,true),t.relkind='v' AND 'security_barrier=true'=ANY(t.reloptions),
      has_table_privilege(t.oid,'SELECT')
      FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
      WHERE n.nspname='sales_gateway_directory' AND t.relname='restaurants'""")
    c.need(row and row[1] is True and row[2] is True and c.digest(row[0].encode())==b.view_sha)
    cols=await conn.fetch("SELECT attname,format_type(atttypid,atttypmod) FROM pg_attribute WHERE attrelid=to_regclass($1::text) AND attnum>0 AND NOT attisdropped ORDER BY attnum",VIEW)
    c.need([tuple(x) for x in cols]==[("key","text"),("name","text"),("force_status","text")])


class OnlyScope:
    """Only let the existing shared directory predicate issue its one query."""
    def __init__(self,conn):self.conn=conn
    async def fetch(self,query,*args):
        exact,params=scope_query(active_only=True)
        c.need(query==exact and list(args)==params==[])
        rows=await self.conn.fetch(query,*args)
        c.need(len(rows)<=1)
        return rows


@dataclass(frozen=True)
class DirectoryScope:
    binding:DirectoryBinding

    async def permits(self,request,user,portal):
        b=self.binding;b.current(portal)
        c.need(user["user_id"]==b.principal and user.get("is_super_admin") is True
               and not sales._is_tu(user))
        conn=await open_directory(b)
        try:
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                await attest(conn,b)
                allowed=await sales._sales_restaurant_scope(request,conn=OnlyScope(conn),
                        user=user,active_only=True,portal_read=True)
                c.need(type(allowed) is list and all(x==b.restaurant for x in allowed))
        finally:await conn.close()
        b.current(portal)
        return allowed==[b.restaurant]
