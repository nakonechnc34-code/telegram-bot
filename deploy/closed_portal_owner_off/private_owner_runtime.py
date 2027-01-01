"""Guarded actual private owner smoke entry; never a public server or role editor.

Root operator must independently approve/stage exact #1009, native runtime
role/peer map, source and socket identity, then issue a new root-owned
short-lived runtime-group receipt. No automatic creation, HBA edit or apply.
"""
import argparse
import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import launcher as p

PGSOCKET="/mnt/wokker-db-secure/socket"
PGFILE=Path(PGSOCKET)/".s.PGSQL.55432"
HTTPFILE=Path("/run/wokker-portal-owner-pilot/portal.sock")
LOGIN="wokker_native_pilot_login"
SESSION="wokker_native_pilot_session"
KEYS=set(("format mode runtime_uid runtime_gid owner_uid session_secret stage_plan_pin "
          "stage_applied_manifest_pin runtime_approval_pin hba_peer_review_pin source_receipt_pin "
          "target_system_id target_db_oid pg_socket_device pg_socket_inode created_at expires_at "
          "public_ingress module_writes").split())
PINS=("stage_plan_pin","stage_applied_manifest_pin","runtime_approval_pin","hba_peer_review_pin","source_receipt_pin")
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def pairs(items):
    d={}
    for k,v in items:
        need(k not in d);d[k]=v
    return d
def stamp(x):
    need(type(x) is str)
    t=datetime.fromisoformat(x)
    need(t.utcoffset() is not None)
    return t.astimezone(timezone.utc)

def parse(raw,uid,gid,groups,now=None):
    v=json.loads(raw,object_pairs_hook=pairs)
    need(type(v) is dict and set(v)==KEYS)
    need(v["format"]=="WOKKER_OWNER_PRIVATE_RUNTIME_V1" and v["mode"]=="PRIVATE_OWNER_SMOKE_ONLY")
    need(type(uid) is int and uid>0 and type(gid) is int and gid>0 and set(groups)<={gid})
    need(type(v["runtime_uid"]) is int and v["runtime_uid"]==uid and type(v["runtime_gid"]) is int and v["runtime_gid"]==gid)
    need(type(v["owner_uid"]) is int and 0<v["owner_uid"]<10**18)
    need(type(v["session_secret"]) is str and re.fullmatch(r"[a-f0-9]{64}",v["session_secret"]) is not None
         and len(set(v["session_secret"]))>=8)
    for k in PINS:need(type(v[k]) is str and re.fullmatch(r"[a-f0-9]{64}",v[k]) is not None and v[k]!="0"*64)
    need(v["runtime_approval_pin"] not in (v["stage_plan_pin"],v["stage_applied_manifest_pin"]))
    need(type(v["target_system_id"]) is str and re.fullmatch(r"[1-9][0-9]{0,19}",v["target_system_id"]) is not None)
    need(type(v["target_db_oid"]) is int and 0<v["target_db_oid"]<2**32)
    need(type(v["pg_socket_device"]) is int and v["pg_socket_device"]>0
         and type(v["pg_socket_inode"]) is int and v["pg_socket_inode"]>0)
    need(v["public_ingress"] is False and v["module_writes"] is False)
    start,end=stamp(v["created_at"]),stamp(v["expires_at"])
    now=now or datetime.now(timezone.utc)
    need(start<=now<end<=start+timedelta(minutes=30))
    return v,end

def read_receipt(path,gid):
    q=Path(path);need(q.is_absolute() and q.resolve(strict=True)==q)
    d=q.parent.stat(follow_symlinks=False)
    need(stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==gid and stat.S_IMODE(d.st_mode)==0o750)
    fd=os.open(q,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_gid==gid and stat.S_IMODE(st.st_mode)==0o440
             and 0<st.st_size<=8192)
        b=f.read(8193);after=os.fstat(f.fileno())
        need(len(b)==st.st_size and (st.st_size,st.st_mtime_ns,st.st_ctime_ns)==
             (after.st_size,after.st_mtime_ns,after.st_ctime_ns))
        return b

def verify_pg_socket(v):
    need(PGFILE.resolve(strict=True)==PGFILE)
    f=PGFILE.stat(follow_symlinks=False)
    need(stat.S_ISSOCK(f.st_mode) and f.st_dev==v["pg_socket_device"] and f.st_ino==v["pg_socket_inode"])

def verify_role_acl(factory,role,owner_uid,db_oid=None):
    # SELECT only metadata or stable UID from already staged owner views.
    # This never selects the verifier or writes/extends a session.
    with closing(factory()) as c,c,c.cursor() as q:
        q.execute("""SELECT NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname NOT IN ('pg_catalog','information_schema','central_pilot') AND left(n.nspname,3)<>'pg_'
             AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN
                   (has_table_privilege(c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                    OR has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))
                 ELSE false END),
           has_schema_privilege('central_pilot','USAGE') AND NOT has_schema_privilege('central_pilot','CREATE'),
           NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
             WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_'
             AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE') ELSE false END),
           NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema')
             AND left(n.nspname,3)<>'pg_' AND has_schema_privilege(n.oid,'CREATE')),
           NOT EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
             WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_'
             AND f.prosecdef AND has_schema_privilege(n.oid,'USAGE') AND has_function_privilege(f.oid,'EXECUTE'))""")
        need(q.fetchone()==(True,True,True,True,True))
        if db_oid is not None:
            # Protected GUCs (listen/socket configuration) are root-reviewed
            # before issuing the receipt. A restricted runtime role must not
            # receive pg_read_all_settings simply to re-read them. Its fixed
            # connection factory uses the exact Unix socket directory and
            # port; verify_pg_socket binds the exact socket device/inode.
            q.execute("""SELECT oid::bigint,current_setting('server_version_num'),
                inet_server_addr() IS NULL AND inet_client_addr() IS NULL
                FROM pg_database WHERE datname=current_database()""")
            need(q.fetchone()==(db_oid,"170012",True))
        if role==LOGIN:
            q.execute("""SELECT
              has_column_privilege('central_pilot.auth_owner','user_id','SELECT')
              AND has_column_privilege('central_pilot.auth_owner','login','SELECT')
              AND has_column_privilege('central_pilot.auth_owner','password_hash','SELECT')
              AND has_column_privilege('central_pilot.auth_owner','lock_sentinel','UPDATE')
              AND NOT has_column_privilege('central_pilot.auth_owner','password_hash','UPDATE')
              AND NOT has_column_privilege('central_pilot.auth_owner','user_id','UPDATE')
              AND NOT has_column_privilege('central_pilot.auth_owner','login','UPDATE')
              AND NOT has_table_privilege('central_pilot.auth_owner','SELECT,INSERT,DELETE,TRUNCATE,REFERENCES,TRIGGER')
              AND NOT has_any_column_privilege('central_pilot.auth_owner','INSERT,REFERENCES')
              AND NOT has_any_column_privilege('central_pilot.session_owner','SELECT,INSERT,UPDATE,REFERENCES')
              AND NOT has_table_privilege('central_pilot.session_owner','DELETE,TRUNCATE,TRIGGER')
              AND has_column_privilege('central_pilot.web_sessions','token','SELECT')
              AND NOT has_column_privilege('central_pilot.web_sessions','user_id','SELECT')
              AND NOT has_column_privilege('central_pilot.web_sessions','last_used_at','SELECT')
              AND has_column_privilege('central_pilot.web_sessions','token','INSERT')
              AND has_column_privilege('central_pilot.web_sessions','user_id','INSERT')
              AND has_column_privilege('central_pilot.web_sessions','last_used_at','INSERT')
              AND has_table_privilege('central_pilot.web_sessions','DELETE')
              AND NOT has_any_column_privilege('central_pilot.web_sessions','UPDATE,REFERENCES')
              AND NOT has_table_privilege('central_pilot.web_sessions','TRUNCATE,TRIGGER')""")
            need(q.fetchone()==(True,))
            q.execute("SELECT user_id FROM central_pilot.auth_owner")
            need(q.fetchall()==[(owner_uid,)])
        elif role==SESSION:
            q.execute("""SELECT
              NOT has_any_column_privilege('central_pilot.auth_owner','SELECT,INSERT,UPDATE,REFERENCES')
              AND NOT has_table_privilege('central_pilot.auth_owner','DELETE,TRUNCATE,TRIGGER')
              AND has_table_privilege('central_pilot.session_owner','SELECT')
              AND NOT has_any_column_privilege('central_pilot.session_owner','INSERT,UPDATE,REFERENCES')
              AND NOT has_table_privilege('central_pilot.session_owner','DELETE,TRUNCATE,TRIGGER')
              AND has_table_privilege('central_pilot.web_sessions','SELECT')
              AND has_table_privilege('central_pilot.web_sessions','DELETE')
              AND has_column_privilege('central_pilot.web_sessions','last_used_at','UPDATE')
              AND NOT has_column_privilege('central_pilot.web_sessions','token','UPDATE')
              AND NOT has_column_privilege('central_pilot.web_sessions','user_id','UPDATE')
              AND NOT has_any_column_privilege('central_pilot.web_sessions','INSERT,REFERENCES')
              AND NOT has_table_privilege('central_pilot.web_sessions','TRUNCATE,TRIGGER')""")
            need(q.fetchone()==(True,))
            q.execute("SELECT user_id,is_super_admin,is_fired,is_blocked,position FROM central_pilot.session_owner")
            rows=q.fetchall()
            need(len(rows)==1 and rows[0][:4]==(owner_uid,True,False,False)
                 and isinstance(rows[0][4],str) and rows[0][4].strip() and rows[0][4].strip().casefold()!="тайный гость")
            q.execute("SELECT count(*) FROM central_pilot.web_sessions")
            need(q.fetchone()==(0,))
        else:raise RuntimeError("HOLD")

async def run_private(app,deadline):
    seconds=(deadline-datetime.now(timezone.utc)).total_seconds()
    need(seconds>0)
    try:await asyncio.wait_for(p.serve(app,HTTPFILE),timeout=seconds)
    except asyncio.TimeoutError:print("PRIVATE_OWNER_SMOKE_WINDOW_EXPIRED",flush=True)

def main():
    a=argparse.ArgumentParser(description="approved private owner Unix smoke only")
    a.add_argument("--receipt",required=True)
    opt=a.parse_args()
    uid,gid=os.getuid(),os.getgid()
    need(uid==os.geteuid()>0 and gid==os.getegid()>0)
    v,end=parse(read_receipt(opt.receipt,gid),uid,gid,os.getgroups())
    verify_pg_socket(v)
    p.prepare(v["session_secret"])
    # The receipt binds the independently checked protected system ID/socket;
    # runtime roles deliberately cannot read pg_control_system themselves.
    l=p.checked_factory(LOGIN,PGSOCKET,55432,"postgres")
    s=p.checked_factory(SESSION,PGSOCKET,55432,"postgres")
    verify_role_acl(l,LOGIN,v["owner_uid"],v["target_db_oid"])
    verify_role_acl(s,SESSION,v["owner_uid"],v["target_db_oid"])
    verify_pg_socket(v)
    app=p.build_app(p.owner_backend(l,s,v["owner_uid"]))
    print("PRIVATE_OWNER_RUNTIME_ACL_AND_IDENTITY_PRECHECK_OK",flush=True)
    asyncio.run(run_private(app,end))
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:
        print("HOLD_PRIVATE_OWNER_RUNTIME_PRECHECK")
        raise SystemExit(78)
