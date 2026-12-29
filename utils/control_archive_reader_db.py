"""Dedicated pinned direct TLS for only Control archive projection views."""
from dataclasses import dataclass
from hashlib import sha256
import hmac
import logging
import os
from pathlib import Path
import re
import ssl
import stat

import asyncpg
from psycopg2.extensions import parse_dsn
from utils import direct_database_tls as direct,legacy_pool_tls as supabase
from utils.control_archive_bridge import PREFIX,READER,enabled,ERROR

DB_PREFIX=PREFIX+"DB_"
ROLE="wokker_control_archive_runtime"
OWNER="wokker_control_archive_storage"
SCHEMA="wokker_control_archive_v1"
VIEWS={"visible_checks":("id","restaurant_key","completed_at","score","guest"),
       "visible_restaurants":("key","name","opaque_group")}
# Canonical pg_get_viewdef(search_path=pg_catalog) verified on PG16 and PG17
# from the exact review-only SQL. Independently configured pins must agree.
REVIEWED_VIEW_HASHES=(
    ("visible_checks","cb3be7736c44b79889ad04fadc15690948e6136f1ffedce2f00005e955414312"),
    ("visible_restaurants","58982de217b5a76953240b44989567a69f5030d8b814ba00740e7ab057656fd5"),
)
BASE_COLUMNS={"restaurants":{"key","name","force_status","territory_manager_id"},
              "control_checks":{"id","restaurant_key","completed_at","score","guest_id","report_state","version_id"},
              "control_template_versions":{"id","definition"}}


def ca_bytes():
    p=Path(os.getenv(DB_PREFIX+"CA_FILE",""))
    expected=os.getenv(DB_PREFIX+"CA_SHA256","")
    if not p.is_absolute() or p.resolve()!=p or not re.fullmatch(r"[a-f0-9]{64}",expected):
        raise ValueError()
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        a=os.fstat(f.fileno())
        if not stat.S_ISREG(a.st_mode) or a.st_mode&0o022 or a.st_size>65536:
            raise ValueError()
        body=f.read(65537)
    if not body or len(body)>65536 or not hmac.compare_digest(sha256(body).hexdigest(),expected):
        raise ValueError()
    return str(p),body


@dataclass(frozen=True,repr=False)
class Target:
    host:str
    database:str
    password:str
    major:int
    ca_file:str
    ca_digest:str
    views:tuple
    user:str=ROLE
    port:int=5432

    def ca(self):
        path,body=ca_bytes()
        if path!=self.ca_file or not hmac.compare_digest(sha256(body).hexdigest(),self.ca_digest):
            raise ValueError()
        return body

    def kwargs(self):
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_verify_locations(cadata=self.ca().decode("ascii"))
        tls.minimum_version=ssl.TLSVersion.TLSv1_2
        return dict(host=self.host,port=self.port,database=self.database,user=self.user,password=self.password,
                    ssl=tls,timeout=3,command_timeout=5,
                    server_settings={"search_path":"pg_catalog","default_transaction_read_only":"on"})


def target():
    try:
        if (not enabled(READER) or os.getenv("RUN_MIGRATIONS")!="false" or os.getenv("DATABASE_URL")
            or os.getenv("ADMIN_PASSWORD") or os.getenv(direct.MODE) not in (None,"","0")
            or os.getenv(supabase.MODE) not in (None,"","0") or any(os.getenv(k) for k in supabase._OVERRIDES)):
            raise ValueError()
        cfg=parse_dsn(os.getenv(DB_PREFIX+"URL",""))
        host,db,major=(os.getenv(DB_PREFIX+k,"") for k in ("HOST","NAME","MAJOR"))
        if (set(cfg)-direct._ALLOWED
            or not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?",host)
            or host.endswith((".supabase.com",".supabase.co")) or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}",db)
            or major not in ("16","17") or cfg.get("host")!=host or cfg.get("dbname")!=db or cfg.get("port")!="5432"
            or cfg.get("user")!=ROLE or not cfg.get("password") or len(cfg["password"])>4096 or cfg.get("sslmode")!="verify-full"):
            raise ValueError()
        path,body=ca_bytes()
        if cfg.get("sslrootcert",path)!=path:
            raise ValueError()
        hashes=tuple((name,os.getenv(DB_PREFIX+name.upper()+"_SHA256","")) for name in sorted(VIEWS))
        if hashes!=REVIEWED_VIEW_HASHES:
            raise ValueError()
        return Target(host,db,cfg["password"],int(major),path,sha256(body).hexdigest(),hashes)
    except Exception:
        raise RuntimeError(ERROR) from None


async def attest(conn,cfg):
    phase="identity"
    try:
        cfg.ca()
        await conn.execute("SET LOCAL statement_timeout='2s'")
        await conn.execute("SET LOCAL lock_timeout='1s'")
        await conn.execute("SET LOCAL search_path=pg_catalog")
        if not direct._identity(cfg,await conn.fetchrow(direct._QUERY)):
            raise ValueError()
        phase="owner"
        owner=await conn.fetchrow("""SELECT r.oid,r.rolcanlogin,r.rolsuper,r.rolcreaterole,r.rolcreatedb,r.rolreplication,r.rolbypassrls,
            NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid),
            d.datdba<>r.oid AND NOT has_database_privilege(r.oid,d.oid,'CREATE')
            FROM pg_roles r JOIN pg_database d ON d.datname=current_database() WHERE r.rolname=$1""",OWNER)
        if owner is None or tuple(owner)[1:]!=(False,False,False,False,False,False,True,True):
            raise ValueError()
        owner_oid=owner[0]
        phase="schema_acl"
        if not await conn.fetchval("""SELECT NOT has_database_privilege(current_database(),'TEMP')
            AND NOT EXISTS(SELECT FROM pg_namespace n WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                AND (n.nspowner=(SELECT oid FROM pg_roles WHERE rolname=current_user) OR has_schema_privilege(n.oid,'CREATE')))
            AND NOT EXISTS(SELECT FROM pg_namespace n WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                AND n.nspname<>$2 AND (n.nspowner=$1 OR has_schema_privilege($1,n.oid,'CREATE')))
            AND EXISTS(SELECT FROM pg_namespace n WHERE n.nspname=$2 AND n.nspowner=$1 AND has_schema_privilege(n.oid,'USAGE'))
            AND NOT EXISTS(SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
                AND (p.proowner IN ($1,(SELECT oid FROM pg_roles WHERE rolname=current_user))
                     OR has_function_privilege(p.oid,'EXECUTE') OR has_function_privilege($1,p.oid,'EXECUTE')))""",owner_oid,SCHEMA):
            raise ValueError()
        phase="view_acl"
        rows=await conn.fetch("""SELECT c.oid,n.nspname,c.relname,c.relkind::text AS relkind,c.relowner,c.reloptions,
            has_table_privilege(c.oid,'SELECT') AS read,
            has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') AS write
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
            AND c.relkind IN ('r','p','v','m','f')""")
        expected={(SCHEMA,name) for name in VIEWS}
        actual={(r["nspname"],r["relname"]) for r in rows if r["read"]}
        own_objects={(r["nspname"],r["relname"]) for r in rows if r["relowner"]==owner_oid}
        if actual!=expected or own_objects!=expected or any(r["write"] for r in rows):
            raise ValueError()
        phase="view_definition"
        hashes=dict(cfg.views)
        for r in rows:
            if (r["nspname"],r["relname"]) not in expected:
                continue
            phase="view_kind_options"
            if r["relkind"]!="v" or r["relowner"]!=owner_oid or (r["reloptions"] or [])!=["security_barrier=true"]:
                raise ValueError()
            phase="view_columns"
            cols=await conn.fetch("""SELECT attname,has_column_privilege(attrelid,attnum,'SELECT') AS read,has_column_privilege(attrelid,attnum,'INSERT,UPDATE,REFERENCES') AS write FROM pg_attribute WHERE attrelid=$1 AND attnum>0 AND NOT attisdropped ORDER BY attnum""",r["oid"])
            if tuple(c["attname"] for c in cols)!=VIEWS[r["relname"]] or any(not c["read"] or c["write"] for c in cols):
                raise ValueError()
            phase="view_hash"
            definition=await conn.fetchval("SELECT pg_get_viewdef($1::oid,false)",r["oid"])
            if not hmac.compare_digest(sha256(definition.encode()).hexdigest(),hashes[r["relname"]]):
                raise ValueError()
        phase="base_columns"
        cols=await conn.fetch("""SELECT n.nspname,c.relname,a.attname,
            has_column_privilege(c.oid,a.attnum,'SELECT') AS read,
            has_column_privilege(c.oid,a.attnum,'INSERT,UPDATE,REFERENCES') AS write,
            has_column_privilege($1::oid,c.oid,a.attnum,'SELECT') AS owner_read,
            has_column_privilege($1::oid,c.oid,a.attnum,'INSERT,UPDATE,REFERENCES') AS owner_write
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f')
            AND NOT (n.nspname=$2 AND c.relowner=$1::oid)""",owner_oid,SCHEMA)
        if any(r["read"] or r["write"] or r["owner_write"] for r in cols):
            raise ValueError()
        if {(r["nspname"],r["relname"],r["attname"]) for r in cols if r["owner_read"]}!={("public",t,c) for t,cs in BASE_COLUMNS.items() for c in cs}:
            raise ValueError()
        phase="broad_acl"
        if not await conn.fetchval("""SELECT NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
            AND ((c.relkind='S' AND (has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE') OR has_sequence_privilege($1::oid,c.oid,'USAGE,SELECT,UPDATE')))
             OR (c.relkind IN ('r','p','v','m','f') AND NOT (n.nspname=$2 AND c.relowner=$1::oid)
                 AND has_table_privilege($1::oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
             OR c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)))""",owner_oid,SCHEMA):
            raise ValueError()
    except Exception as exc:
        state=getattr(exc,"sqlstate",None)
        logging.getLogger(__name__).warning("Control archive attestation refused: phase=%s sqlstate=%s",phase,state if state in {"42501","42883","42804","42P01","42703","55P03","57014","22023","42P08"} else "unverified")
        raise RuntimeError(ERROR) from None


async def open_pool(cfg):
    try:
        async def verify(conn):
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                await attest(conn,cfg)
        return await asyncpg.create_pool(**cfg.kwargs(),min_size=1,max_size=2,statement_cache_size=0,init=verify)
    except Exception:
        raise RuntimeError(ERROR) from None
