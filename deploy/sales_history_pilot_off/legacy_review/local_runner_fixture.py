"""Synthetic only: actual PG17 + exact ZIP manifest shape + real no-network parser."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import zipfile

from synthetic_test import fixture, book, NAME
from local_runner import FOLDER, PREFIX, catalog, review, safe_read_plan

MEMBER="20010102_010203_aabbccdd.xlsx"


def make_zip(data,folder=FOLDER,member=MEMBER,manifest_member=MEMBER,bad_sha=False):
    m={"folder":folder,"files":{manifest_member:{"size":len(data),
        "sha256":"a"*64 if bad_sha else hashlib.sha256(data).hexdigest()}}}
    raw=json.dumps(m,separators=(",",":")).encode()
    stream=BytesIO()
    with zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("MANIFEST.json",raw);z.writestr(member,data)
    return zipfile.ZipFile(BytesIO(stream.getvalue())),hashlib.sha256(raw).hexdigest()


def must_hold(fn):
    try:
        fn()
    except Exception:
        return
    raise AssertionError("not held")


def main():
    fixture.prerequisites(synthetic=True)
    plan={"reference_approved":True,"approved_name":NAME,"approved_day":"2001-01-01",
          "expected_total":"100.10","expected_groups":2,"archive_at":"2001-01-03T00:00:00+03:00"}
    with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
        path=Path(d)/"plan";path.write_text(json.dumps(plan));path.chmod(0o600)
        assert safe_read_plan(path,hashlib.sha256(path.read_bytes()).hexdigest())==plan
        must_hold(lambda:safe_read_plan(path,"b"*64))
    with fixture.Secondary() as source:
        source.psql(fixture.DB,(fixture.HERE/"synthetic.sql").read_bytes())
        def execute(sql):
            return source.psql(fixture.DB,sql)
        execute("""UPDATE restaurants SET name='Synthetic Place' WHERE key='тест-А';
                UPDATE sales_records SET payment_method='online' WHERE id=2;
                ALTER TABLE sales_imports ADD COLUMN filename text, ADD COLUMN file_path text;
                UPDATE sales_imports SET filename='fixture.xlsx',file_path='/data/data/uploads/sales/20010102_010203_aabbccdd.xlsx' WHERE id=1;
                DELETE FROM sales_iiko_snapshots;""".encode())
        ident=execute(b"SELECT current_database(),current_user,current_setting('server_version_num'),current_setting('data_directory'),current_setting('port'),current_setting('unix_socket_directories'),system_identifier FROM pg_control_system();").decode().strip().split("|")
        identity=dict(zip(("expected_db","expected_role","expected_version","expected_data_dir","expected_port","expected_socket","expected_system_id"),ident))
        data=book()
        with make_zip(data)[0] as z:
            msha=hashlib.sha256(z.read("MANIFEST.json")).hexdigest()
            mapping=catalog(z,1,msha)
            assert review(z,mapping,plan,identity,execute)=="HISTORICAL_FILE_GROUP_MATCH_ONLY"
            must_hold(lambda:catalog(z,1,"b"*64))
            must_hold(lambda:catalog(z,2))
            must_hold(lambda:review(z,mapping,plan,identity|{"expected_system_id":"0"},execute))
            must_hold(lambda:review(z,mapping,plan|{"approved_key":"wrong"},identity,execute))
            must_hold(lambda:review(z,{PREFIX+"20010102_010203_deadbeef.xlsx":mapping[PREFIX+MEMBER]},plan,identity,execute))
        for kw in ({"folder":"other"},{"member":"dir/"+MEMBER},{"manifest_member":"other.xlsx"}):
            with make_zip(data,**kw)[0] as z:
                must_hold(lambda:catalog(z,1))
        with make_zip(data,bad_sha=True)[0] as z:
            must_hold(lambda:review(z,catalog(z,1),plan,identity,execute))
        with make_zip(book(121.25,-21.15))[0] as z:
            must_hold(lambda:review(z,catalog(z,1),plan,identity,execute))
    print("LOCAL_ARCHIVE_RUNNER_FIXTURE_PASS")


if __name__=="__main__":
    main()
