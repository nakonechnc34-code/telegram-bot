"""Actual bounded archive projection writer/read-only reader, OFF by default.

No source/portal/worker imports at runtime except pure group proof helpers.
Distinct target database, exact external approval, peer role, one-shot
writer, revoked before reader. No actual source or target provisioning.
"""
from datetime import datetime,date,timedelta,timezone
from decimal import Decimal
import os
from pathlib import Path
import stat
import sys
from zoneinfo import ZoneInfo
from dataclasses import dataclass

import psycopg2
from deploy.sales_archive_private.common import (need,digest,canonical,decode,groups_valid,valid_key,HEX,PROOF,ACTUAL,SYNTHETIC)

MSK=ZoneInfo("Europe/Moscow")
DBS={ACTUAL:"sales_archive_groups_private",SYNTHETIC:"sales_archive_groups_fixture"}
WRITER="wokker_archive_group_writer"
READER="wokker_archive_group_reader"


def pin(v):
    need(type(v) is str and HEX.fullmatch(v) and v!="0"*64);return v


def utc(v):
    d=datetime.fromisoformat(v)
    need(d.utcoffset()==timedelta(0) and d.isoformat()==v);return d


def private(path,expected,limit):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid in (0,os.getuid()) and m.st_nlink==1
             and stat.S_IMODE(m.st_mode) in (0o400,0o440,0o600) and 0<m.st_size<=limit)
        raw=f.read(limit+1)
    need(len(raw)<=limit and digest(raw)==pin(expected))
    return raw


@dataclass(frozen=True)
class Binding:
    path:Path
    sha:str
    source_sha:str
    approval_sha:str
    kind:str
    day:date
    key:str
    amount:Decimal
    group_sha:str
    revision:str
    count:int
    deadline:datetime
    database:str
    oid:int
    socket_dir:Path
    port:int
    identity:tuple

    def current(self):
        need(load(self.path,self.sha)==self)


def load(path,sha):
    m=decode(private(path,sha,16384))
    need(type(m) is dict and set(m)==set("format source_sha256 approval_sha256 source_class restaurant day amount group_sha256 revision group_count expires_at database database_oid socket_dir port device inode owner_uid".split()))
    now=datetime.now(timezone.utc);day=date.fromisoformat(m["day"]);expiry=utc(m["expires_at"])
    need(m["format"]=="PRIVATE_ARCHIVE_GROUP_BINDING_V1" and m["source_class"] in DBS
         and m["database"]==DBS[m["source_class"]] and valid_key(m["restaurant"])
         and day<now.astimezone(MSK).date() and now<expiry<=now+timedelta(minutes=30)
         and type(m["group_count"]) is int and 1<=m["group_count"]<=4096
         and type(m["amount"]) is str and Decimal(m["amount"]).is_finite() and Decimal(m["amount"])>0
         and type(m["port"]) is int and 1024<=m["port"]<=65535
         and all(type(m[k]) is int and m[k]>0 for k in ("database_oid","device","inode","owner_uid")))
    sd=Path(m["socket_dir"]);need(sd.is_absolute() and sd.resolve()==sd)
    sock=(sd/f".s.PGSQL.{m['port']}").lstat()
    ident=(m["device"],m["inode"],m["owner_uid"])
    need(stat.S_ISSOCK(sock.st_mode) and (sock.st_dev,sock.st_ino,sock.st_uid)==ident)
    return Binding(Path(path),pin(sha),pin(m["source_sha256"]),pin(m["approval_sha256"]),m["source_class"],day,
                   m["restaurant"],Decimal(m["amount"]),pin(m["group_sha256"]),pin(m["revision"]),
                   m["group_count"],expiry,m["database"],m["database_oid"],sd,m["port"],ident)


def connect(b,role):
    b.current()
    need(role in (WRITER,READER) and not any(k.startswith(("PG","IIKO_","WOKKER_IIKO_")) or
           k in ("DATABASE_URL","WOKKER_PORTAL_SESSION_SECRET","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy")
           for k in os.environ))
    return psycopg2.connect(host=str(b.socket_dir),port=b.port,dbname=b.database,user=role,
        connect_timeout=3,passfile="/dev/null",gssencmode="disable",sslmode="disable")


def attest(cur,b,role):
    cur.execute("SET LOCAL search_path=pg_catalog")
    cur.execute("SET LOCAL statement_timeout='5s'")
    cur.execute("SET LOCAL lock_timeout='1s'")
    cur.execute("""SELECT current_database(),session_user,current_user,inet_server_addr() IS NULL,
       current_setting('listen_addresses'),current_setting('server_version_num'),current_setting('port')::int,
       (SELECT oid::int8 FROM pg_database WHERE datname=current_database()),current_setting('transaction_read_only'),
       rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication OR rolinherit)
       AND NOT has_database_privilege(current_database(),'CREATE,TEMP')
       AND NOT EXISTS(SELECT FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid)
       AND NOT EXISTS(SELECT FROM pg_database d WHERE d.datallowconn AND d.datname<>current_database()
                     AND has_database_privilege(d.oid,'CONNECT'))
       FROM pg_roles r WHERE rolname=current_user""")
    need(cur.fetchone()==(b.database,role,role,True,"","170012",b.port,b.oid,"on" if role==READER else "off",True))
    cur.execute("""SELECT NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg_%%'
       AND n.nspname<>'information_schema' AND has_schema_privilege(n.oid,'CREATE'))
       AND NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname NOT LIKE 'pg_%%' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f')
          AND (has_table_privilege(c.oid,'UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
            OR has_any_column_privilege(c.oid,'UPDATE,REFERENCES')
            OR (NOT (n.nspname='archive_private' AND c.relname='closed_groups' AND current_user='wokker_archive_group_reader')
                AND has_any_column_privilege(c.oid,'SELECT'))
            OR (NOT (n.nspname='archive_private' AND c.relname IN ('binding','groups') AND current_user='wokker_archive_group_writer')
                AND has_any_column_privilege(c.oid,'INSERT'))))""")
    need(cur.fetchone()==(True,))
    if role==READER:
        cur.execute("""SELECT has_table_privilege('archive_private.closed_groups','SELECT')
          AND NOT rolcanlogin AND NOT has_database_privilege(rolname,current_database(),'CONNECT')
          AND NOT has_any_column_privilege(rolname,'archive_private.binding','INSERT')
          AND NOT has_any_column_privilege(rolname,'archive_private.groups','INSERT')
          FROM pg_roles WHERE rolname='wokker_archive_group_writer'""")
        need(cur.fetchone()==(True,))
    else:
        cur.execute("""SELECT has_any_column_privilege('archive_private.binding','INSERT')
          AND has_any_column_privilege('archive_private.groups','INSERT')""")
        need(cur.fetchone()==(True,))


def load_once(b,proof_path,approval_path):
    b.current()
    raw=private(proof_path,b.source_sha,2*1024*1024)
    proof=decode(raw)
    need(canonical(proof)==raw and type(proof) is dict and set(proof)==set(
      "format source_class proof historical_only iiko_certified principal restaurant day amount groups group_sha256 revision arm_sha256 source_identity_receipt_sha256 expires_at".split())
      and proof["format"]=="ARCHIVE_GROUP_PROJECTION_V1" and proof["source_class"]==b.kind and proof["proof"]==PROOF
      and proof["historical_only"] is True and proof["iiko_certified"] is False
      and type(proof["principal"]) is int and proof["principal"]>0
      and (proof["restaurant"],proof["day"],Decimal(proof["amount"]),proof["group_sha256"],proof["revision"])==
          (b.key,b.day.isoformat(),b.amount,b.group_sha,b.revision)
      and b.deadline<=utc(proof["expires_at"]))
    pin(proof["arm_sha256"]);pin(proof["source_identity_receipt_sha256"])
    approval=decode(private(approval_path,b.approval_sha,16384))
    need(type(approval) is dict and set(approval)==set("format source_class source_sha256 group_sha256 revision restaurant day amount principal target_database target_database_oid approved_at expires_at actual_approved owner_authority_receipt_sha256".split()))
    actual=b.kind==ACTUAL;now=datetime.now(timezone.utc)
    checked=utc(approval["approved_at"]);due=utc(approval["expires_at"])
    need(approval["format"]==("ACTUAL_ARCHIVE_GROUP_PUBLICATION_V1" if actual else "SYNTHETIC_ARCHIVE_GROUP_PUBLICATION_V1")
         and approval["actual_approved"] is actual and approval["source_class"]==b.kind
         and (approval["source_sha256"],approval["group_sha256"],approval["revision"],approval["restaurant"],approval["day"],Decimal(approval["amount"]),approval["principal"],approval["target_database"],approval["target_database_oid"])==
              (b.source_sha,b.group_sha,b.revision,b.key,b.day.isoformat(),b.amount,proof["principal"],b.database,b.oid)
         and checked<=now<b.deadline<=due<=checked+timedelta(minutes=30))
    pin(approval["owner_authority_receipt_sha256"])
    rows=groups_valid(proof["groups"],b.group_sha,b.amount,b.count)
    conn=connect(b,WRITER)
    try:
        with conn,conn.cursor() as cur:
            attest(cur,b,WRITER)
            cur.execute("""INSERT INTO archive_private.binding
              VALUES(true,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
              (b.sha,b.source_sha,b.approval_sha,b.kind,b.key,b.day,b.amount,b.group_sha,b.revision,b.count,b.deadline))
            cur.executemany("INSERT INTO archive_private.groups VALUES(true,%s,%s,%s,%s)",
              [(r["hour"],r["payment"],r["retained_rows"],r["amount"]) for r in rows])
            b.current()
    finally:conn.close()


def read(b):
    b.current();conn=connect(b,READER)
    try:
        conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
        with conn,conn.cursor() as cur:
            attest(cur,b,READER)
            cur.execute("""SELECT binding_sha,source_sha,approval_sha,source_class,restaurant,day,total,group_sha,
               revision,group_count,expires_at,hour,payment,retained_rows,amount::text
               FROM archive_private.closed_groups
               ORDER BY hour,encode(convert_to(payment,'UTF8'),'hex') COLLATE "C" LIMIT 4097""")
            rows=cur.fetchall()
        need(len(rows)==b.count)
        wanted=(b.sha,b.source_sha,b.approval_sha,b.kind,b.key,b.day,b.amount,b.group_sha,b.revision,b.count,b.deadline)
        groups=[]
        for r in rows:
            need(r[:11]==wanted)
            groups.append(dict(hour=r[11],payment=r[12],retained_rows=r[13],amount=r[14]))
        groups_valid(groups,b.group_sha,b.amount,b.count);b.current()
        return {"source_class":b.kind,"proof":PROOF,"historical_only":True,"iiko_certified":False,
                "current":False,"restaurant":b.key,"day":b.day.isoformat(),"amount":format(b.amount,".2f"),
                "checks":None,"discounts":None,"groups":groups}
    finally:conn.close()


def main():
    if len(sys.argv)==1:print("ARCHIVE_GROUP_READER_OFF");return 0
    try:
        if len(sys.argv)==6 and sys.argv[1]=="--load-once":
            load_once(load(*sys.argv[2:4]),sys.argv[4],sys.argv[5])
            print("ARCHIVE_GROUP_INSERTED_REVOKE_WRITER_REQUIRED")
        elif len(sys.argv)==4 and sys.argv[1]=="--verify-read-only":
            read(load(*sys.argv[2:]));print("ARCHIVE_GROUP_READER_OK_HISTORICAL_ONLY")
        else:raise ValueError()
        return 0
    except BaseException:print("ARCHIVE_GROUP_HOLD");return 78


if __name__=="__main__":raise SystemExit(main())
