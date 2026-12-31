"""Only synthetic source/target PG17 roles over a Unix socket. No iiko adapter."""
from datetime import date,datetime,time,timedelta,timezone
import json
import os
from pathlib import Path
import sys
import time as timer
import psycopg2
from psycopg2.extras import execute_values
from replay import Replay,ACCOUNT,REVISION,SCOPES,SCOPE_SHA,ORIGIN,LIMIT,canonical,digest
from modular_iiko_kernel import _normalize,CLOCK

SOURCE="wokker_iiko_kernel_fixture"
TARGET="wokker_iiko_replay_fixture"
SOCKET="/var/run/postgresql"
PREFIX="wokker_iiko_kernel_lab."
PRIV="iiko_replay_lab."

def key(name):
    value=(Path("/keys")/name).read_text().strip()
    assert len(value)==64 and all(c in "0123456789abcdef" for c in value)
    return value

def connect(db,user,name):
    return psycopg2.connect(host=SOCKET,dbname=db,user=user,password=key(name),connect_timeout=4)

def admin(db):return connect(db,"fixture_admin","admin")

def synthetic_rows(day_index,point_index,bump=False):
    return [{"hour":h,"payment":payment,"amount":str(100+day_index+point_index+h+(1 if bump and h==0 else 0))+".00",
             "hour_checks":None if h==0 else 1,"hour_discount":None if h==0 else "0.00",
             "payment_checks":None if h==0 else 1}
            for h in range(24) for payment in ("fixture-card","fixture-cash","fixture-app")]

def pair(index):
    first=date(2001,1,2)+timedelta(days=2*index);second=first+timedelta(days=1)
    observed=datetime.combine(second,time(0,30),tzinfo=CLOCK).astimezone(timezone.utc)
    return first,second,observed

def seed():
    with admin(TARGET) as conn,conn.cursor() as cur:
        cur.execute("SELECT current_database(),current_user, current_setting('server_version_num')::int/10000")
        assert cur.fetchone()==(TARGET,"fixture_admin",17)
    conn=admin(TARGET)
    try:
        conn.autocommit=True
        with conn.cursor() as cur:
            cur.execute("CREATE DATABASE wokker_iiko_kernel_fixture")
            cur.execute("REVOKE ALL ON DATABASE postgres,template1,wokker_iiko_kernel_fixture,wokker_iiko_replay_fixture FROM PUBLIC")
    finally:conn.close()
    with admin(SOURCE) as conn,conn.cursor() as cur:
        sql=Path("/lab/kernel.sql").read_text()
        assert sql.count("synthetic_writer_only")==sql.count("synthetic_reader_only")==1
        cur.execute(sql.replace("synthetic_writer_only",key("source-writer")).replace("synthetic_reader_only",key("source-reader")))
        cur.execute("ALTER ROLE wokker_iiko_kernel_writer NOLOGIN")
        cur.execute("GRANT CONNECT ON DATABASE wokker_iiko_kernel_fixture TO wokker_iiko_kernel_sales")
        cur.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        cur.execute("INSERT INTO "+PREFIX+"account(account,revision,active) VALUES(%s,%s,true)",(ACCOUNT,REVISION))
        execute_values(cur,"INSERT INTO "+PREFIX+"plan(account,revision,restaurant,mapping,active,state) VALUES %s",
                       [(ACCOUNT,REVISION,rest,mapping,True,"published") for rest,mapping in SCOPES.items()])
        snapshots=[];pointers=[];total=0
        for n,(rest,mapping) in enumerate(SCOPES.items()):
            for i in range(7):
                first,second,obs=pair(i)
                for d in (first,second):
                    payload,h=_normalize(synthetic_rows((d-date(2001,1,2)).days,n))
                    snapshots.append((ACCOUNT,REVISION,rest,mapping,d,1,obs,payload,h))
                    pointers.append((ACCOUNT,REVISION,rest,d,1,obs))
                    total+=len(payload.encode())
        execute_values(cur,"INSERT INTO "+PREFIX+"snapshot(account,revision,restaurant,mapping,business_day,generation,observed_at,payload,digest) VALUES %s",
            snapshots,template="(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)")
        execute_values(cur,"INSERT INTO "+PREFIX+"publication(account,revision,restaurant,business_day,generation,observed_at) VALUES %s",pointers)
        cur.execute("UPDATE "+PREFIX+"account SET logical_bytes=%s,version_count=%s WHERE account=%s",(total,len(snapshots),ACCOUNT))
    with admin(TARGET) as conn,conn.cursor() as cur:
        sql=Path("/lab/replay.sql").read_text()
        assert sql.count("__REPLAY_WRITER__")==sql.count("__REPLAY_READER__")==1
        cur.execute(sql.replace("__REPLAY_WRITER__",key("replay-writer")).replace("__REPLAY_READER__",key("replay-reader")))
        cur.execute("INSERT INTO "+PRIV+"account(account,revision,active,origin) VALUES(%s,%s,true,%s)",(ACCOUNT,REVISION,ORIGIN))
        execute_values(cur,"INSERT INTO "+PRIV+"scope(account,revision,restaurant,mapping,active) VALUES %s",
                       [(ACCOUNT,REVISION,rest,mapping,True) for rest,mapping in SCOPES.items()])
        for role,db in (("wokker_iiko_kernel_sales",TARGET),("replay_writer",SOURCE),("replay_reader",SOURCE)):
            cur.execute("SELECT has_database_privilege(%s,%s,'CONNECT')",(role,db));assert cur.fetchone()==(False,)
        cur.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname='wokker_iiko_kernel_writer'")
        assert cur.fetchone()==(False,)
    print("SYNTHETIC_SOURCE_SEEDED_NO_COLLECTOR",flush=True)

def mutate():
    # Simulate one later already-captured batch at source only: one changed
    # content version, one identical refresh, exact two source dates.
    rest=next(iter(SCOPES));mapping=SCOPES[rest];first,second,obs=pair(0);later=obs+timedelta(hours=1)
    payload,h=_normalize(synthetic_rows(0,0,bump=True))
    with admin(SOURCE) as conn,conn.cursor() as cur:
        cur.execute("INSERT INTO "+PREFIX+"snapshot(account,revision,restaurant,mapping,business_day,generation,observed_at,payload,digest) VALUES(%s,%s,%s,%s,%s,2,%s,%s::jsonb,%s)",
                    (ACCOUNT,REVISION,rest,mapping,first,later,payload,h))
        cur.execute("UPDATE "+PREFIX+"publication SET generation=2,observed_at=%s WHERE account=%s AND revision=%s AND restaurant=%s AND business_day=%s",
                    (later,ACCOUNT,REVISION,rest,first))
        cur.execute("UPDATE "+PREFIX+"publication SET observed_at=%s WHERE account=%s AND revision=%s AND restaurant=%s AND business_day=%s",
                    (later,ACCOUNT,REVISION,rest,second))
        cur.execute("UPDATE "+PREFIX+"account SET logical_bytes=logical_bytes+%s,version_count=version_count+1 WHERE account=%s",
                    (len(payload.encode()),ACCOUNT))
    print("SYNTHETIC_SOURCE_DELTA_OK",flush=True)

def export(mode):
    # Actual #914 two Sales projections, source reader only, no target credentials.
    conn=connect(SOURCE,"wokker_iiko_kernel_sales","source-reader")
    try:
        conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
        with conn,conn.cursor() as cur:
            cur.execute("SELECT current_database(),current_user,session_user,current_setting('transaction_read_only')")
            assert cur.fetchone()==(SOURCE,"wokker_iiko_kernel_sales","wokker_iiko_kernel_sales","on")
            cur.execute("SELECT clock_timestamp()");captured=cur.fetchone()[0].astimezone(timezone.utc)
            where="WHERE c.account=%s AND c.revision=%s"
            args=[ACCOUNT,REVISION]
            if mode=="delta":
                first,second,_=pair(0);where+=" AND c.restaurant=%s AND c.business_day=ANY(%s::date[])"
                args += [next(iter(SCOPES)),[first,second]]
            cur.execute("""SELECT c.restaurant,c.mapping,c.business_day,c.generation,v.observed_at,c.observed_at,
                         c.freshness,c.digest,c.payload FROM """+PREFIX+"""sales_current c JOIN """+PREFIX+"""sales_versions v
                         USING(account,revision,restaurant,business_day,generation,digest,mapping) """+where+
                        " ORDER BY c.restaurant,c.business_day",args)
            values=[]
            for rest,mapping,d,gen,content,obs,fresh,h,payload in cur.fetchall():
                assert mapping==SCOPES[rest]
                values.append(dict(restaurant=rest,mapping=mapping,business_day=d.isoformat(),generation=gen,
                                   content_observed_at=content.astimezone(timezone.utc).isoformat(),
                                   observed_at=obs.astimezone(timezone.utc).isoformat(),freshness=fresh,digest=h,
                                   complete=True,rows=payload))
        assert len(values)==(2 if mode=="delta" else 252)
        raw=canonical(dict(kind="modular-kernel-export/v1",origin=ORIGIN,account=ACCOUNT,revision=REVISION,
                           captured_at=captured.isoformat(),scope_sha=SCOPE_SHA,snapshots=values))
        assert len(raw)<=LIMIT;sys.stdout.buffer.write(raw)
    finally:conn.close()

def importer():
    expected=sys.stdin.buffer.readline(100).decode().strip()
    raw=sys.stdin.buffer.read(LIMIT+1)
    start=timer.perf_counter()
    result=Replay(lambda:connect(TARGET,"replay_writer","replay-writer")).load(raw,expected)
    elapsed=round((timer.perf_counter()-start)*1000,3)
    print(json.dumps({"result":result,"ms":elapsed}),flush=True)

def verify():
    conn=connect(TARGET,"replay_reader","replay-reader")
    try:
        conn.set_session(readonly=True)
        with conn,conn.cursor() as cur:
            cur.execute("""SELECT count(*),sum(source_generation)::bigint,count(DISTINCT restaurant),
                 count(*) FILTER(WHERE replay_status='historical_last_good_only' AND source_freshness='stale'),
                 count(*) FILTER(WHERE content_export_sha<>observed_export_sha),
                 md5(string_agg(restaurant||business_day::text||source_generation::text||digest||source_observed_at::text,'|' ORDER BY restaurant,business_day))
                 FROM """+PRIV+"historical_last_good")
            rows,gen,points,stale,separate,h=cur.fetchone()
            cur.execute("SELECT count(*) FROM "+PRIV+"historical_last_good WHERE payload->0->'hour_checks'='null'::jsonb")
            unknown=cur.fetchone()[0]
            print(json.dumps(dict(rows=rows,gen=gen,points=points,stale=stale,separate=separate,digest=h,unknown=unknown)),flush=True)
    finally:conn.close()

def acl(role):
    db,user,password={"source":(SOURCE,"wokker_iiko_kernel_sales","source-reader"),
        "writer":(TARGET,"replay_writer","replay-writer"),"reader":(TARGET,"replay_reader","replay-reader")}[role]
    conn=connect(db,user,password)
    try:
        conn.autocommit=True
        with conn.cursor() as cur:
            cur.execute("SET default_transaction_read_only=off")
            sql={"source":["SELECT * FROM "+PREFIX+"snapshot","UPDATE "+PREFIX+"account SET held=true","SET ROLE wokker_iiko_kernel_owner"],
                 "writer":["UPDATE "+PRIV+"scope SET active=false","DELETE FROM "+PRIV+"snapshot","SET ROLE replay_owner"],
                 "reader":["SELECT * FROM "+PRIV+"snapshot","UPDATE "+PRIV+"publication SET source_generation=1","SET ROLE replay_owner"]}[role]
            for statement in sql:
                try:cur.execute(statement)
                except psycopg2.errors.InsufficientPrivilege:pass
                else:raise AssertionError("unexpected ACL")
            if role!="source":
                try:cur.execute("CREATE TEMP TABLE forbidden_tmp(x int)")
                except psycopg2.errors.InsufficientPrivilege:pass
                else:raise AssertionError("TEMP granted")
    finally:conn.close()
    print("ACL_OK",flush=True)

def budget(value):
    n=int(value);assert 0<=n<=67108864
    with admin(TARGET) as conn,conn.cursor() as cur:
        cur.execute("UPDATE "+PRIV+"account SET logical_bytes=%s WHERE account=%s",(n,ACCOUNT))
    print("FIXTURE_BUDGET_SET",flush=True)

def inventory():
    with admin(TARGET) as conn,conn.cursor() as cur:
        cur.execute("SELECT version_count,logical_bytes,receipt_count FROM "+PRIV+"account");counts=cur.fetchone()
        cur.execute("SELECT count(*),md5(string_agg(xmin::text||digest,'|' ORDER BY restaurant,business_day,source_generation)) FROM "+PRIV+"snapshot")
        snapshots,h=cur.fetchone()
        cur.execute("SELECT md5(string_agg(xmin::text||export_sha,'|' ORDER BY restaurant,business_day)) FROM "+PRIV+"publication");pub=cur.fetchone()[0]
        print(json.dumps(dict(counts=counts,snapshots=snapshots,content_hash=h,publication_hash=pub)),flush=True)

if __name__=="__main__":
    assert __debug__ and os.getenv("WARMUP_FIXTURE")=="1"
    assert not any(os.getenv(k) for k in ("DATABASE_URL","IIKO_CLOUD_API_KEY","BOT_TOKEN","TELEGRAM_BOT_TOKEN"))
    args=sys.argv[1:]
    if args in (["seed"],["mutate"],["inventory"]) and os.getuid()==10004:
        {"seed":seed,"mutate":mutate,"inventory":inventory}[args[0]]()
    elif len(args)==2 and args[0]=="budget" and os.getuid()==10004:
        budget(args[1])
    elif args in (["export","all"],["export","delta"],["acl","source"]) and os.getuid()==10005:
        export(args[1]) if args[0]=="export" else acl("source")
    elif args in (["import"],["acl","writer"]) and os.getuid()==10006:
        importer() if args[0]=="import" else acl("writer")
    elif args in (["verify"],["acl","reader"]) and os.getuid()==10007:
        verify() if args[0]=="verify" else acl("reader")
    else:raise SystemExit("OFF")
