"""Source-only ordinary Control peer handler; no listener, DB factory or DDL.

Runs only inside separately attested fixture binding. The physical #1021
read images remain guarded OFF; the live projection role is not provisioned.
"""
import asyncio
from hashlib import sha256
import hmac
import json
import secrets
import socket
import struct
from dataclasses import dataclass

from routes import portal_control as api
from utils.portal_policy import Scope
from .employee_control_mount import (PEER_PATHS,SCOPE,REGISTRY,REPORT,ACTOR,LIMIT,
    encode,decode,proof,validate_body,response_shape,need)

PORTAL_UID=19002
ROLE="wokker_control_read"
SCHEMA="wokker_control_read_views"

@dataclass(frozen=True)
class ReaderBinding:
    db_oid:int
    fixture_only:bool=False

async def verified_reader(conn,binding):
    """No ACL changes; fail closed if PUBLIC schema or other data is reachable."""
    need(type(binding)is ReaderBinding and binding.fixture_only is True
         and type(binding.db_oid)is int and binding.db_oid>0)
    row=await conn.fetchrow("""
      SELECT current_user::text AS role,session_user::text AS session,
       (SELECT oid::int8 FROM pg_database WHERE datname=current_database()) AS db_oid,
       NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls OR r.rolinherit) AND r.rolcanlogin AS least_role,
       NOT EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid) AS no_membership,
       NOT has_schema_privilege(current_user,'public','USAGE') AS no_public,
       NOT has_schema_privilege(current_user,$1,'CREATE') AS no_create,
       NOT has_database_privilege(current_user,current_database(),'TEMP,CREATE') AS no_db_create
      FROM pg_roles r WHERE r.rolname=current_user
    """,SCHEMA)
    need(row is not None and row["role"]==row["session"]==ROLE and row["db_oid"]==binding.db_oid
         and all(row[k] is True for k in ("least_role","no_membership","no_public","no_create","no_db_create")))
    need(await conn.fetchval("SHOW search_path")==SCHEMA+", pg_catalog"
         and await conn.fetchval("SHOW default_transaction_read_only")=="on"
         and await conn.fetchval("SHOW transaction_read_only")=="on")
    schemas=await conn.fetch("""SELECT nspname FROM pg_namespace
      WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema'
      AND has_schema_privilege(current_user,oid,'USAGE')""")
    need({r["nspname"] for r in schemas}=={SCHEMA})
    # Exact four ordinary projections and no broader schema-visible relations;
    # all raw relation privileges must be denied independently.
    rels=await conn.fetch("""SELECT n.nspname,c.relname,c.relkind::text,
       has_table_privilege(current_user,c.oid,'SELECT') AS read,
       has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES') AS write
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
      AND c.relkind IN ('r','p','v','m','f')
      AND (has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
       OR has_any_column_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))""")
    expected={"restaurants","control_checks","control_template_versions","control_check_photos"}
    need({r["relname"] for r in rels}==expected and len(rels)==4
         and all(r["nspname"]==SCHEMA and r["relkind"]=="v" and r["read"] is True and r["write"] is False for r in rels))
    cols=await conn.fetch("""SELECT column_name FROM information_schema.columns
      WHERE table_schema=$1 AND table_name='control_check_photos'""",SCHEMA)
    need({r["column_name"] for r in cols}=={"check_id","question_key"})

async def scope_digest(conn,who,scope):
    rows=await conn.fetch("""SELECT key,territory_manager_id FROM restaurants
         WHERE ($1::bigint IS NULL OR territory_manager_id=$1) ORDER BY key LIMIT 501""",
         who["user_id"] if scope is Scope.TERRITORY else None)
    need(len(rows)<=500 and len({r["key"] for r in rows})==len(rows))
    return sha256(encode([[r["key"],r["territory_manager_id"]] for r in rows])).hexdigest()

async def execute(pool,binding,path,who,raw_scope,body):
    need(path in PEER_PATHS and type(who)is dict and set(who)==set(ACTOR)
         and type(who["user_id"])is int and who["user_id"]>0
         and type(who["position"])is str and len(who["position"])<=128
         and type(who["is_admin"])is bool and type(who["is_super_admin"])is bool
         and who["position"].strip().casefold()!="тайный гость"
         and raw_scope in ("network","territory"))
    validate_body(path,body)
    scope=Scope(raw_scope)
    async with pool.acquire() as conn:
        async with conn.transaction(isolation="repeatable_read",readonly=True):
            await verified_reader(conn,binding)
            stamp=await scope_digest(conn,who,scope)
            if path==SCOPE:return 200,stamp,{}
            result=await (api.registry if path==REGISTRY else api.report)(conn,who,scope,body)
            if result.status==404:return 404,None,{}
            need(result.status==200)
            data=json.loads(result.body);need(response_shape(path,data))
            return 200,stamp,data

async def handle(pool,binding,key,reader,writer):
    """One nonce per Unix connection. No authorization from headers/cookies."""
    try:
        async with asyncio.timeout(5):
            sock=writer.get_extra_info("socket")
            if struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=PORTAL_UID:
                writer.write(encode([403,None,{}])+b"\n");await writer.drain();return
            nonce=secrets.token_hex(16);writer.write(nonce.encode());await writer.drain()
            frame=await reader.readline();payload=await reader.readline()
            need(frame.endswith(b"\n") and payload.endswith(b"\n") and len(frame)<1024 and len(payload)<8192+2048)
            path,signature=decode(frame);raw=payload[:-1]
            need(path in PEER_PATHS and type(signature)is str
                 and hmac.compare_digest(signature,proof(key,nonce,path,raw)))
            who,scope,body=decode(raw)
            result=await execute(pool,binding,path,who,scope,body)
            writer.write(encode(result)+b"\n");await writer.drain()
    except Exception:
        try:writer.write(encode([503,None,{}])+b"\n");await writer.drain()
        except Exception:pass
    finally:
        writer.close()
        try:await writer.wait_closed()
        except Exception:pass


if __name__=="__main__":
    print("HOLD_CONTROL_EMPLOYEE_READER_RUNTIME")
    raise SystemExit(78)
