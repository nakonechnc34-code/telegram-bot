"""Synthetic-only link from #958's actual read-only workbook proof to a #964-shaped row.

No real inputs, credentials, archive paths or runtime entrypoint. Keeps #958's
operator and parser unchanged; no provider completeness claim.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import time
import zipfile

from synthetic_test import fixture, book, NAME
from local_runner import HEX, catalog, review, safe_read_plan
from local_runner_fixture import make_zip, must_hold

HERE=Path(__file__).resolve().parent
KEY="тест-А"
DAY=date(2001,1,1)
AMOUNT=Decimal("100.10")
PROOF="HISTORICAL_FILE_GROUP_MATCH_ONLY"
TARGET="sales_history_projection"
WRITER="sales_archive_fixture_writer"
READER="sales_history_reader"
PLAN={"reference_approved":True,"approved_name":NAME,"approved_key":KEY,
      "approved_day":DAY.isoformat(),"expected_total":str(AMOUNT),"expected_groups":2,
      "archive_at":"2001-01-03T00:00:00+03:00"}


@dataclass(frozen=True)
class ArchiveRow:
    key:str
    day:date
    turnover:Decimal
    revision:str
    proof:str


def enabled():
    return os.getenv('WOKKER_ARCHIVE_EXPORT_FIXTURE')=='1' and os.getenv('GITHUB_ACTIONS')=='true'


def sha(b):
    return hashlib.sha256(b).hexdigest()


def source_identity(source):
    raw=source.psql(fixture.DB,b"SELECT current_database(),current_user,current_setting('server_version_num'),current_setting('data_directory'),current_setting('port'),current_setting('unix_socket_directories'),system_identifier FROM pg_control_system();")
    return dict(zip(("expected_db","expected_role","expected_version","expected_data_dir","expected_port",
                     "expected_socket","expected_system_id"),raw.decode().strip().split("|"),strict=True))


def derive_fixture(source,plan_path,plan_sha,zip_bytes,zip_sha,manifest_sha,identity):
    """Reuse exact prior reviewer once; capture the evidence in memory only.

    Independent fixture receipts are computed from the generated archive/plan
    before reading PostgreSQL. Their shape is not real independent provenance.
    """
    if not enabled() or type(source) is not fixture.Secondary or source.inspect()["Id"]!=source.cid:
        raise ValueError("fixture identity")
    plan=safe_read_plan(plan_path,plan_sha)
    if plan!=PLAN or identity!=source_identity(source) or identity["expected_db"]!=fixture.DB:
        raise ValueError("fixture scope")
    if type(zip_bytes) is not bytes or len(zip_bytes)>16*1024**2 or not HEX.fullmatch(zip_sha) or sha(zip_bytes)!=zip_sha or not HEX.fullmatch(manifest_sha):
        raise ValueError("fixture archive receipt")
    captured=[]
    def execute(query):
        if captured:
            raise ValueError("repeated source read")
        out=source.psql(fixture.DB,query)
        captured.append(out)
        return out
    with zipfile.ZipFile(BytesIO(zip_bytes)) as z:
        mapping=catalog(z,1,manifest_sha)
        if review(z,mapping,plan,identity,execute)!=PROOF or len(captured)!=1:
            raise ValueError("fixture proof")
        selected,group=captured[0].decode().splitlines()
        kind,group_sha=group.split("|",1)
        if kind!="HISTORICAL_MATCH_FILE_METADATA_ONLY" or not HEX.fullmatch(group_sha) or selected not in mapping:
            raise ValueError("fixture evidence")
        _,_,member_sha=mapping[selected]
    revision=sha(json.dumps({"contract":"archive-file-groups-v1","key":KEY,"day":DAY.isoformat(),
                            "turnover":str(AMOUNT),"proof":PROOF,"plan":plan_sha,"zip":zip_sha,
                            "manifest":manifest_sha,"workbook":member_sha,"groups":group_sha,
                            "source_system":identity["expected_system_id"],"source_version":identity["expected_version"]},
                            sort_keys=True,separators=(",",":"),ensure_ascii=False).encode())
    return ArchiveRow(KEY,DAY,AMOUNT,revision,PROOF)


def target_identity(target):
    return target.psql("postgres",b"SELECT system_identifier FROM pg_control_system();").decode().strip()


def materialize_fixture(source,target,row,identity):
    if (not enabled() or type(source) is not fixture.Secondary or type(target) is not fixture.Secondary
            or source.cid==target.cid or source.inspect()["Id"]!=source.cid or target.inspect()["Id"]!=target.cid
            or source_identity(source)!=identity or target_identity(target)==identity["expected_system_id"]
            or type(row) is not ArchiveRow or row.key!=KEY or row.day!=DAY or row.turnover!=AMOUNT
            or row.proof!=PROOF or not HEX.fullmatch(row.revision)):
        raise ValueError("fixture materialization binding")
    # Independent temporary cluster; peer mappings only for its disposable OS
    # postgres process. No passwords, no local/remote network listener.
    target.psql("postgres",b"""
      CREATE ROLE sales_history_owner NOLOGIN NOINHERIT;
      CREATE ROLE sales_archive_fixture_writer LOGIN NOINHERIT;
      CREATE ROLE sales_history_reader LOGIN NOINHERIT;
      ALTER ROLE sales_history_reader SET default_transaction_read_only TO on;
      CREATE DATABASE sales_history_projection;
      REVOKE ALL ON DATABASE postgres,template1,sales_history_source_secondary,sales_history_projection FROM PUBLIC;
      GRANT CONNECT ON DATABASE sales_history_projection TO sales_archive_fixture_writer,sales_history_reader;
    """)
    target.psql(TARGET,f"""
      REVOKE ALL ON SCHEMA public FROM PUBLIC;
      CREATE SCHEMA pilot AUTHORIZATION sales_history_owner;
      SET ROLE sales_history_owner;
      CREATE TABLE pilot.snap(restaurant_key text NOT NULL,day date NOT NULL,turnover numeric NOT NULL,
           revision text NOT NULL,complete bool NOT NULL,proof_kind text NOT NULL,
           PRIMARY KEY(restaurant_key,day),
           CHECK(restaurant_key='{KEY}' AND day='{DAY}' AND turnover={AMOUNT} AND revision='{row.revision}'
                 AND complete AND proof_kind='{PROOF}'));
      CREATE VIEW pilot.daily WITH (security_barrier=true) AS
           SELECT restaurant_key,day,turnover,revision,complete FROM pilot.snap
           WHERE proof_kind='{PROOF}' AND restaurant_key='{KEY}' AND day='{DAY}'
           AND revision='{row.revision}' AND SESSION_USER='sales_history_reader';
      GRANT USAGE ON SCHEMA pilot TO sales_archive_fixture_writer,sales_history_reader;
      GRANT INSERT(restaurant_key,day,turnover,revision,complete,proof_kind) ON pilot.snap TO sales_archive_fixture_writer;
      GRANT SELECT ON pilot.daily TO sales_history_reader;
      RESET ROLE;
    """.encode())
    target.exec("sh","-ceu",
      "umask 077; { printf '%s\\n' 'local sales_history_projection sales_archive_fixture_writer,sales_history_reader peer map=archive_lab'; "
      "cat /tmp/pgdata/pg_hba.conf; } >/tmp/hba.new; mv /tmp/hba.new /tmp/pgdata/pg_hba.conf; "
      "printf '%s\\n' 'archive_lab postgres sales_archive_fixture_writer' 'archive_lab postgres sales_history_reader' >> /tmp/pgdata/pg_ident.conf; "
      "pg_ctl reload -D /tmp/pgdata >/dev/null")
    def as_role(role,sql,database=TARGET):
        return target.exec("psql","-h","/tmp","-U",role,"-d",database,"-XqAtv","ON_ERROR_STOP=1",input=sql.encode()).decode().strip()
    for _ in range(10):
        try:
            if as_role(WRITER,"SELECT session_user=current_user")=="t":
                break
        except Exception:
            time.sleep(.2)
    else:
        raise RuntimeError("fixture peer map HOLD")
    for role in (WRITER,READER):
        assert as_role(role,"SELECT session_user=current_user AND inet_server_addr() IS NULL AND current_database()='sales_history_projection'")=="t"
        must_hold(lambda:as_role(role,"SELECT 1",database=fixture.DB))
        must_hold(lambda:as_role(role,"CREATE TEMP TABLE forbidden(n int)"))
        must_hold(lambda:as_role(role,"SET ROLE sales_history_owner"))
    assert as_role(WRITER,"""SELECT NOT has_any_column_privilege('pilot.snap','SELECT,UPDATE,REFERENCES')
       AND NOT has_table_privilege('pilot.snap','DELETE,TRUNCATE,TRIGGER')
       AND has_any_column_privilege('pilot.snap','INSERT')
       AND NOT has_table_privilege('pilot.daily','SELECT')
       AND NOT has_schema_privilege('pilot','CREATE')
       AND NOT EXISTS(SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname=current_user)""")=="t"
    template=f"INSERT INTO pilot.snap VALUES ('{KEY}','{DAY}',{AMOUNT},'{row.revision}',true,'{PROOF}')"
    for sql in (template.replace(str(AMOUNT),"100.11"),
                template.replace(row.revision,"b"*64),
                template.replace(PROOF,"IIKO_CERTIFIED"),
                template.replace(KEY,"foreign"),
                "SELECT * FROM pilot.snap",
                "SELECT * FROM pilot.daily",
                "UPDATE pilot.snap SET turnover=0",
                "DELETE FROM pilot.snap"):
        must_hold(lambda:as_role(WRITER,sql))
    as_role(WRITER,template)
    must_hold(lambda:as_role(WRITER,template))
    # Disable the single-use writer before the reader is allowed to supply a row.
    target.psql(TARGET,b"REVOKE INSERT(restaurant_key,day,turnover,revision,complete,proof_kind) ON pilot.snap FROM sales_archive_fixture_writer; ALTER ROLE sales_archive_fixture_writer NOLOGIN; REVOKE CONNECT ON DATABASE sales_history_projection FROM sales_archive_fixture_writer;")
    must_hold(lambda:as_role(WRITER,"SELECT 1"))
    assert target.psql(TARGET,b"SELECT NOT has_any_column_privilege('sales_archive_fixture_writer','pilot.snap','INSERT')").strip()==b"t"
    # #952/#954 exact reader catalogue test plus explicit base/write denials.
    assert as_role(READER,(HERE.parent/"attest.sql").read_text())=="t"
    assert as_role(READER,f"SELECT count(*)=1 AND bool_and(restaurant_key='{KEY}' AND day='{DAY}' AND turnover={AMOUNT} AND revision='{row.revision}' AND complete) FROM pilot.daily")=="t"
    for query in ("SELECT * FROM pilot.snap","UPDATE pilot.snap SET turnover=0","DELETE FROM pilot.snap"):
        must_hold(lambda:as_role(READER,"BEGIN; SET LOCAL transaction_read_only=off; "+query+"; ROLLBACK;"))
    assert target.psql(TARGET,b"SELECT count(*)=1 FROM pilot.snap").strip()==b"t"
    print("SINGLE_USE_WRITER_ARCHIVE_ONLY_READER_OK",flush=True)


def main():
    if not enabled():
        raise SystemExit("OFF")
    fixture.prerequisites(synthetic=True)
    with tempfile.TemporaryDirectory(dir="/dev/shm") as d, fixture.Secondary() as source:
        plan=Path(d)/"plan";plan.write_text(json.dumps(PLAN,ensure_ascii=False));plan.chmod(0o600)
        plan_sha=sha(plan.read_bytes())
        source.psql(fixture.DB,(fixture.HERE/"synthetic.sql").read_bytes())
        source.psql(fixture.DB,b"""UPDATE restaurants SET name='Synthetic Place' WHERE key='"""+KEY.encode()+b"""';
               UPDATE sales_records SET payment_method='online' WHERE id=2;
               ALTER TABLE sales_imports ADD COLUMN filename text, ADD COLUMN file_path text;
               UPDATE sales_imports SET filename='fixture.xlsx',file_path='/data/data/uploads/sales/20010102_010203_aabbccdd.xlsx' WHERE id=1;
               DELETE FROM sales_iiko_snapshots;""")
        identity=source_identity(source)
        with make_zip(book())[0] as z:
            blob=z.fp.getvalue();manifest=sha(z.read("MANIFEST.json"))
        row=derive_fixture(source,plan,plan_sha,blob,sha(blob),manifest,identity)
        assert row.proof==PROOF and row.turnover==AMOUNT
        must_hold(lambda:derive_fixture(source,plan,"0"*64,blob,sha(blob),manifest,identity))
        must_hold(lambda:derive_fixture(source,plan,plan_sha,blob,"0"*64,manifest,identity))
        must_hold(lambda:derive_fixture(source,plan,plan_sha,blob,sha(blob),"0"*64,identity))
        must_hold(lambda:derive_fixture(source,plan,plan_sha,blob,sha(blob),manifest,identity|{"expected_system_id":"0"}))
        with make_zip(book(121.25,-21.15))[0] as z:
            altered=z.fp.getvalue();altered_manifest=sha(z.read("MANIFEST.json"))
        must_hold(lambda:derive_fixture(source,plan,plan_sha,altered,sha(altered),altered_manifest,identity))
        with fixture.Secondary() as target:
            materialize_fixture(source,target,row,identity)
    print("ARCHIVE_PROOF_TO_PROJECTION_FIXTURE_OK; no iiko",flush=True)


if __name__=="__main__":
    main()
