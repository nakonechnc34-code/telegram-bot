"""OFF function-only mobile personal reader. No role provisioning or legacy DB fallback."""
import asyncio,hashlib,re
from contextlib import closing
from psycopg2.extras import RealDictCursor
ROLE="wokker_mobile_personal_reader"
FUNCTIONS=("actor(text)","active_point(text,text,text)","profile(text)","directory(text)")
PUBLIC_PROFILE={"full_name","position","phone","birth_date","hire_date","restaurant","work_restaurants"}
PUBLIC_CONTACT={"key","name","address","hours","phone","org","active"}
def need(v):
    if not v:raise RuntimeError("HOLD mobile personal source")
def pin(v):return isinstance(v,str) and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def bound(key,actor):
    need(pin(key) and type(actor)is int and actor>0)
def profile_payload(rows,actor):
    need(len(rows)==1 and set(rows[0])==PUBLIC_PROFILE|{"actor_user_id"} and rows[0]["actor_user_id"]==actor)
    p={k:rows[0][k] for k in PUBLIC_PROFILE}
    need(all(p[k] is None or isinstance(p[k],str) for k in PUBLIC_PROFILE-{"work_restaurants"}))
    need(p["work_restaurants"] is None or (type(p["work_restaurants"])is list and 0<len(p["work_restaurants"])<=100 and all(type(v)is str and v for v in p["work_restaurants"])))
    return p
def directory_payload(rows,actor):
    need(0<len(rows)<=100)
    out=[];keys=set()
    for r in rows:
        need(set(r)==PUBLIC_CONTACT|{"actor_user_id"} and r["actor_user_id"]==actor and r["active"] is True)
        need(type(r["key"])is str and r["key"] and r["key"] not in keys)
        keys.add(r["key"]);out.append({k:r[k] for k in PUBLIC_CONTACT})
    return out
class PersonalReadPeer:
    def __init__(self,factory,db_oid,pins):
        need(callable(factory) and type(db_oid)is int and db_oid>0 and type(pins)is dict and set(pins)==set(FUNCTIONS) and all(pin(v) for v in pins.values()))
        self.factory=factory;self.db_oid=db_oid;self.pins=dict(pins);self.limit=asyncio.Semaphore(2)
    def verify(self,c):
        need(c.info.host=="/mnt/wokker-db-secure/socket" and c.info.port==55432)
        with c.cursor() as q:
            q.execute("""SELECT current_user,session_user,current_database(),current_setting('transaction_read_only'),
              current_setting('server_version_num'),inet_server_addr() IS NULL AND inet_client_addr() IS NULL,
              (SELECT oid::bigint FROM pg_database WHERE datname=current_database()),current_setting('port'),
              NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit),
              NOT EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid),
              NOT has_database_privilege(current_database(),'CREATE,TEMP'),
              NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND has_schema_privilege(n.oid,'CREATE'))
              FROM pg_roles r WHERE rolname=current_user""")
            need(q.fetchone()==(ROLE,ROLE,"postgres","on","170012",True,self.db_oid,"55432",True,True,True,True))
            q.execute("""SELECT NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
              WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_'
              AND c.relkind IN ('r','p','v','m','f') AND
              (has_table_privilege(c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
               OR has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))),
              NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
              WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_'
              AND c.relkind='S' AND has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE'))""")
            need(q.fetchone()==(True,True))
            q.execute("""SELECT n.nspname,f.proname,pg_get_function_identity_arguments(f.oid),pg_get_functiondef(f.oid),
              has_function_privilege(f.oid,'EXECUTE'),f.prosecdef,
              (SELECT rolname FROM pg_roles WHERE oid=f.proowner)
              FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
              WHERE n.nspname='wokker_mobile_personal' ORDER BY f.proname""")
            rows=q.fetchall();need(len(rows)==4)
            names=set()
            for schema,name,args,definition,execute,definer,owner in rows:
                signature=name+"("+("text,text,text" if name=="active_point" else "text")+")"
                need(signature in self.pins and signature not in names and owner=="wokker_mobile_personal_owner")
                need(hashlib.sha256(definition.encode()).hexdigest()==self.pins[signature])
                need(execute is (name in {"profile","directory"}) and definer is (name!="active_point"));names.add(signature)
            need(names==set(self.pins))
            q.execute("""SELECT NOT EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
              WHERE n.nspname NOT IN ('pg_catalog','information_schema','wokker_mobile_personal') AND left(n.nspname,3)<>'pg_'
              AND f.prosecdef AND has_schema_privilege(n.oid,'USAGE') AND has_function_privilege(f.oid,'EXECUTE'))""")
            need(q.fetchone()==(True,))
    def read_sync(self,kind,key,actor):
        bound(key,actor);need(kind in ("profile","directory"))
        sql={"profile":"SELECT * FROM wokker_mobile_personal.profile(%s)","directory":"SELECT * FROM wokker_mobile_personal.directory(%s)"}[kind]
        with closing(self.factory()) as c:
            c.set_session(isolation_level="REPEATABLE READ",readonly=True,autocommit=False)
            with c:
                self.verify(c)
                with c.cursor(cursor_factory=RealDictCursor) as q:
                    q.execute(sql,(key,));rows=[dict(r) for r in q.fetchmany(101)]
                    return profile_payload(rows,actor) if kind=="profile" else directory_payload(rows,actor)
    async def read(self,kind,key,actor):
        await asyncio.wait_for(self.limit.acquire(),timeout=2)
        task=asyncio.create_task(asyncio.to_thread(self.read_sync,kind,key,actor))
        try:return await asyncio.shield(task)
        except asyncio.CancelledError:
            try:await task
            finally:raise
        finally:self.limit.release()
    async def profile(self,key,actor):return await self.read("profile",key,actor)
    async def directory(self,key,actor):return await self.read("directory",key,actor)
