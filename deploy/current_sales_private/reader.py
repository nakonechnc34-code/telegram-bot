"""Explicit armed private projection reader. Default OFF, no provider or auth."""
import asyncio
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
import socket
import signal
import stat
import struct
import sys

import psycopg2
from utils.modular_iiko_kernel import CLOCK,_normalize
from utils.modular_sales_kernel import _total
from deploy.current_sales_private.contract import (need,decode,canonical,digest,load_reader,request_for,
    PORTAL_UID,READER_UID,READER_ROLE,SOCK,SOURCE_SYNTHETIC,signed,verify_signed)


def clean_env():
    need(not any(k.startswith(("PG","IIKO_","WOKKER_IIKO_","WOKKER_MODULAR_IIKO_"))
                 or k in ("DATABASE_URL","WOKKER_PORTAL_SESSION_SECRET","SSLKEYLOGFILE",
                          "HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy")
                 for k in os.environ))


def peer(sock):
    need(sock and sock.family==socket.AF_UNIX)
    return struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]


def connect(b):
    b.current()
    return psycopg2.connect(host=str(b.socket_dir),port=b.port,dbname=b.database,user=READER_ROLE,
        connect_timeout=3,passfile="/dev/null",gssencmode="disable",sslmode="disable")


def attest(cur,b):
    cur.execute("SET LOCAL search_path=pg_catalog")
    cur.execute("SET LOCAL statement_timeout='2s'")
    cur.execute("SET LOCAL lock_timeout='500ms'")
    cur.execute("""SELECT current_database(),session_user,current_user,inet_server_addr() IS NULL,
       current_setting('listen_addresses'),current_setting('server_version_num'),
       current_setting('port')::int,(SELECT oid::int8 FROM pg_database WHERE datname=current_database()),
       current_setting('transaction_read_only'),current_setting('transaction_isolation')""")
    need(cur.fetchone()==(b.database,READER_ROLE,READER_ROLE,True,"","170012",b.port,b.db_oid,"on","repeatable read"))
    cur.execute("""SELECT NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication)
      AND rolcanlogin AND NOT rolinherit
      AND NOT has_database_privilege(current_database(),'CREATE,TEMP')
      AND NOT EXISTS(SELECT FROM pg_database d WHERE d.datallowconn AND d.datname<>current_database()
                     AND has_database_privilege(d.oid,'CONNECT'))
      AND NOT EXISTS(SELECT FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid)
      AND NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg_%%'
                     AND n.nspname<>'information_schema' AND has_schema_privilege(n.oid,'CREATE'))
      AND NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname NOT LIKE 'pg_%%' AND n.nspname<>'information_schema'
            AND c.relkind IN ('r','p','v','m','f') AND
            (has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
             OR has_any_column_privilege(c.oid,'INSERT,UPDATE,REFERENCES')
             OR (NOT (n.nspname='wokker_sales_private' AND c.relname='current_rows')
                 AND has_any_column_privilege(c.oid,'SELECT'))))
      AND has_table_privilege('wokker_sales_private.current_rows','SELECT')
      FROM pg_roles r WHERE rolname=current_user""")
    need(cur.fetchone()==(True,))
    cur.execute("""SELECT pg_get_viewdef(c.oid,true),c.reloptions,r.rolname,r.rolcanlogin
        FROM pg_class c JOIN pg_roles r ON r.oid=c.relowner
        WHERE c.oid='wokker_sales_private.current_rows'::regclass AND c.relkind='v'""")
    view=cur.fetchone()
    need(view is not None and digest(view[0].encode())==b.view_pin
         and view[1]==["security_barrier=true"] and view[2:]==("wokker_iiko_kernel_owner",False))


def read(b):
    b.current()
    conn=connect(b)
    try:
        conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
        with conn,conn.cursor() as cur:
            attest(cur,b)
            cur.execute("SELECT clock_timestamp()")
            now=cur.fetchone()[0]
            cur.execute("""SELECT binding_sha,company_sha,source_proof_sha,source_kind,expires_at,
              account::text,revision::text,restaurant,mapping,department::text,business_day,generation,
              observed_at,payload,digest,freshness,observation_candidate_sha,content_candidate_sha,
              arm_sha,ledger_sha,approval_sha,gate_sha,source_finished_at,qualifier_sha
              FROM wokker_sales_private.current_rows ORDER BY business_day LIMIT 3""")
            values=cur.fetchall()
        need(len(values)==2)
        out=[]
        for row,(day,h,generation,content) in zip(values,b.day_pins,strict=True):
            need(row[:13]==(b.sha,b.company,b.source_proof,b.kind,b.expires,b.account,b.revision,b.key,
                b.mapping,b.department,day,generation,b.observed)
                and row[14]==h and row[15] in ("fresh","refreshing","stale")
                and row[16:22]==(b.candidate,content,b.arm,b.ledger,b.approval,b.gate)
                and row[22]==b.source_finished and row[23]==b.qualifier
                and timedelta(0)<=b.observed-row[22]<=timedelta(seconds=90))
            payload,actual=_normalize(row[13])
            need(actual==h)
            normalized=json.loads(payload)
            need(all(all(r[k] is not None for k in ("hour_checks","hour_discount","payment_checks")) for r in normalized))
            is_today=day==now.astimezone(CLOCK).date()
            hour=now.astimezone(CLOCK).hour
            need(not is_today or not any(r["hour"]>hour for r in normalized))
            state=row[15]
            if now<b.observed or now-b.observed>timedelta(minutes=10):state="stale"
            metrics=_total(normalized,dict(b.channels))
            completed=[r for r in normalized if not is_today or r["hour"]<hour]
            closed=_total(completed,dict(b.channels)) if completed and state=="fresh" else None
            # A synthetic publication must NEVER be handed out as live or as
            # a real last-good. Use separate, unmistakable rehearsal fields.
            simulation=b.kind==SOURCE_SYNTHETIC
            out.append({"day":day.isoformat(),"generation":generation,"observed_at":b.observed.isoformat(),
                "freshness":state,"live":metrics if state=="fresh" and not simulation else None,
                "completed_hours":closed if not simulation else None,
                "last_good":metrics if not simulation else None,
                "rehearsal":metrics if simulation else None,
                "rehearsal_completed_hours":closed if simulation else None})
        b.current()
        return {"binding_sha256":b.sha,"company_binding_sha256":b.company,"source_proof_sha256":b.source_proof,
                "source_kind":b.kind,"restaurant":b.key,"computed_at":now.isoformat(),"days":out}
    finally:conn.close()


async def serve(b):
    clean_env();need(os.getuid()==READER_UID)
    # Start only with an already qualified projection and actual read ACL.
    await asyncio.to_thread(read,b)
    p=Path(SOCK);need(not p.exists() and not p.is_symlink())
    meta=p.parent.lstat()
    need(stat.S_ISDIR(meta.st_mode) and meta.st_uid==READER_UID and not meta.st_mode&0o007)
    limit=asyncio.Semaphore(4)
    used={}
    async def handle(r,w):
        try:
            if peer(w.get_extra_info("socket"))!=PORTAL_UID:return
            async with asyncio.timeout(5),limit:
                raw=await r.readline()
                need(0<len(raw)<=1024 and raw.endswith(b"\n"))
                body,nonce,_=verify_signed(decode(raw),b)
                now=datetime.now(timezone.utc)
                for key in list(used):
                    if used[key]<=now:del used[key]
                need(body==request_for(b,b.sha) and nonce not in used and len(used)<256)
                used[nonce]=now+timedelta(seconds=20)
                result=await asyncio.to_thread(read,b)
                response=canonical(signed(result,b,nonce))+b"\n"
                need(len(response)<=65536)
                w.write(response);await w.drain()
        except Exception:return
        finally:
            w.close()
            try:await w.wait_closed()
            except Exception:pass
    os.umask(0o117)
    server=await asyncio.start_unix_server(handle,SOCK,limit=1024)
    os.chmod(SOCK,0o660);ident=p.lstat()
    print("PRIVATE_CURRENT_READER_READY",flush=True)
    stopped=asyncio.Event()
    loop=asyncio.get_running_loop()
    for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,stopped.set)
    try:
        async with server:
            try:await asyncio.wait_for(stopped.wait(),max(0,(b.expires-datetime.now(timezone.utc)).total_seconds()))
            except asyncio.TimeoutError:pass
    finally:
        for sig in (signal.SIGTERM,signal.SIGINT):loop.remove_signal_handler(sig)
        try:
            actual=p.lstat()
            if stat.S_ISSOCK(actual.st_mode) and (actual.st_dev,actual.st_ino)==(ident.st_dev,ident.st_ino):p.unlink()
        except FileNotFoundError:pass


def main():
    if len(sys.argv)==1:
        print("PRIVATE_CURRENT_READER_OFF_NO_DATABASE_NO_PROVIDER");return 0
    try:
        need(len(sys.argv)==4 and sys.argv[1]=="--armed-read-only")
        asyncio.run(serve(load_reader(sys.argv[2],sys.argv[3])))
        return 0
    except BaseException:
        print("PRIVATE_CURRENT_READER_HOLD",flush=True);return 78


if __name__=="__main__":raise SystemExit(main())
