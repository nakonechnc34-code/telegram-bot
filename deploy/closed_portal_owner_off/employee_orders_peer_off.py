"""Orders private reader: original business operation and exact ten projections.

No pg factory, no credentials, no live socket startup, no SQL write or migration.
A separately reviewed host/peer binding is still required for production.
"""
import asyncio,hashlib,hmac,re,secrets,socket,struct
from dataclasses import dataclass
from routes import procurement
from orders_read_contract import (PROJECTIONS,PATHS,PEER_PATHS,SCOPE,PREFIX,LIMIT,BODY_LIMIT,PORTAL_UID,
    encode,decode,proof,validate,response_shape,need)

@dataclass(frozen=True)
class ReaderBinding:
    db_oid:int
    fixture_only:bool=False

async def verified_reader(conn,binding):
    need(type(binding)is ReaderBinding and binding.fixture_only is True and type(binding.db_oid)is int and binding.db_oid>0)
    schema="orders_reader_ci";role="orders_ci_reader"
    r=await conn.fetchrow("""SELECT current_user::text AS role,session_user::text AS session,
       (SELECT oid::int8 FROM pg_database WHERE datname=current_database()) AS db_oid,
       NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls OR r.rolinherit) AND r.rolcanlogin AS least_role,
       NOT EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid) AS no_membership,
       NOT has_schema_privilege(current_user,'public','USAGE') AS no_public,
       NOT has_schema_privilege(current_user,$1,'CREATE') AS no_create,
       NOT has_database_privilege(current_user,current_database(),'TEMP,CREATE') AS no_db_create
       FROM pg_roles r WHERE r.rolname=current_user""",schema)
    need(r is not None and r["role"]==r["session"]==role and r["db_oid"]==binding.db_oid
       and all(r[k] is True for k in ("least_role","no_membership","no_public","no_create","no_db_create")))
    need(await conn.fetchval("SHOW search_path")==schema+", pg_catalog"
       and await conn.fetchval("SHOW default_transaction_read_only")=="on"
       and await conn.fetchval("SHOW transaction_read_only")=="on")
    schemas=await conn.fetch("""SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg_%'
      AND nspname<>'information_schema' AND has_schema_privilege(current_user,oid,'USAGE')""")
    need({x["nspname"] for x in schemas}=={schema})
    rels=await conn.fetch("""SELECT n.nspname,c.relname,c.relkind::text,
       has_table_privilege(current_user,c.oid,'SELECT') AS read,
       has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES') AS write
       FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f')
       AND (has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
       OR has_any_column_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))""")
    need(len(rels)==len(PROJECTIONS) and {x["relname"] for x in rels}==set(PROJECTIONS)
       and all(x["nspname"]==schema and x["relkind"]=="v" and x["read"] is True and x["write"] is False for x in rels))
    cols=await conn.fetch("""SELECT table_name,column_name FROM information_schema.columns WHERE table_schema=$1""",schema)
    need({(x["table_name"],x["column_name"]) for x in cols}=={(t,c) for t,v in PROJECTIONS.items() for c in v.split(",")})

async def scope_digest(conn,uid):
    who=await conn.fetchrow("""SELECT user_id,position,restaurant_key,additional_restaurant_keys,is_super_admin,is_fired
        FROM users WHERE user_id=$1""",uid)
    if who is None:raise procurement.denied()
    configure,territory,own=await procurement.access(conn,uid,from_portal=True)
    if not (configure or territory or own):raise procurement.denied()
    network=[]
    if configure:
        network=[list(x) for x in await conn.fetch(f"""SELECT r.key,r.name,r.territory_manager_id FROM restaurants r
          WHERE {procurement.ACTIVE} ORDER BY r.key LIMIT 501""")]
    need(len(network)<=500 and len(territory)<=500 and len(own)<=500)
    return hashlib.sha256(encode([dict(who),configure,[dict(x) for x in territory],[dict(x) for x in own],network])).hexdigest()

def error(status):return status,None,{"error":"Заказы недоступны." if status==503 else "Доступ или запрос не подтверждены."}
async def execute(pool,binding,path,uid,body):
    try:
        need(type(uid)is int and 0<uid<2**63)
        validate(path,body)
    except (ValueError,TypeError,RecursionError):return error(400)
    try:
        async with pool.acquire() as conn:
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                await verified_reader(conn,binding)
                stamp=await scope_digest(conn,uid)
                if path==SCOPE:return 200,stamp,{}
                try:
                    action=path.removeprefix(PREFIX)
                    if action=="configure":
                        # Legacy operation() takes FOR SHARE for every configure
                        # action, including its two read-only branches. Preserve
                        # exact owner check and exact _configure read function,
                        # without granting writes/locks to the reader.
                        owner,_,_=await procurement.access(conn,uid,from_portal=True)
                        if owner is not True:raise procurement.denied()
                        data={"data":await procurement._configure(conn,uid,body)}
                    else:
                        data={"data":await procurement.operation(conn,uid,action,body,from_portal=True)}
                except (ValueError,KeyError,TypeError,UnicodeError,RecursionError):return error(400)
                need(response_shape(path,data))
                return 200,stamp,data
    except procurement.OrderError as e:
        return error(e.status if e.status in (400,403,404,409) else 503)
    except Exception:return error(503)

async def handle(pool,binding,key,reader,writer):
    try:
        async with asyncio.timeout(5):
            need(type(key)is bytes and len(key)==32 and len(set(key))>=8)
            sock=writer.get_extra_info("socket")
            if struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=PORTAL_UID:
                writer.write(encode(error(403))+b"\n");await writer.drain();return
            nonce=secrets.token_hex(16);writer.write(nonce.encode());await writer.drain()
            frame=await reader.readline();payload=await reader.readline()
            need(frame.endswith(b"\n") and payload.endswith(b"\n") and len(frame)<1024 and len(payload)<BODY_LIMIT+128)
            path,signature=decode(frame);raw=payload[:-1]
            need(path in PEER_PATHS and type(signature)is str and hmac.compare_digest(signature,proof(key,nonce,path,raw)))
            uid,body=decode(raw)
            result=await execute(pool,binding,path,uid,body)
            writer.write(encode(result)+b"\n");await writer.drain()
    except Exception:
        try:writer.write(encode(error(503))+b"\n");await writer.drain()
        except Exception:pass
    finally:
        writer.close()
        try:await writer.wait_closed()
        except Exception:pass
if __name__=="__main__":
    print("HOLD_ORDERS_PRIVATE_READER_RUNTIME_OFF")
    raise SystemExit(78)
