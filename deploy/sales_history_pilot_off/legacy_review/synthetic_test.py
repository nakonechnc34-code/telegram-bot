"""Only synthetic local PG17 and generated XLSX; no real URI/path or values."""
from pathlib import Path
from datetime import date
from io import BytesIO
import hashlib
import sys
import os

HERE=Path(__file__).resolve().parent
OFF=HERE.parent/"offline_operator"
sys.path.insert(0,str(OFF))
import offline_preflight as fixture
from archive_group import review_archive

DAY=date(2001,1,1)
NAME="Synthetic Place"
# This is a generated fixture string, never a real path and never opened.
FAKE="/synthetic/20010102_010203_aabbccdd.xlsx"


def book(a=120.25,b=-20.15,alias=None):
    from openpyxl import Workbook
    wb=Workbook()
    ws=wb.active
    ws.append(["Учетный день","Торговое предприятие","Тип оплаты","Час открытия","Сумма со скидкой"])
    ws.append([DAY,NAME,"cash",12,a])
    ws.append([DAY,alias or NAME,"online",13,b])
    ws.append([DAY,"Other fixture","cash",12,999])
    out=BytesIO();wb.save(out);wb.close()
    return out.getvalue()


def main():
    os.environ.update(DATABASE_URL="postgresql://fixture@127.0.0.1:1/unreachable",
                      ADMIN_PASSWORD="fixture-only",PYTHON_DOTENV_DISABLED="1")
    fixture.prerequisites(synthetic=True)
    ref={"approved_name":NAME,"approved_day":DAY.isoformat(),"expected_total":"100.10",
         "expected_groups":2,"archive_at":"2001-01-03T00:00:00+03:00",
         "include_evidence":"false","expected_db_path":""}
    with fixture.Secondary() as source:
        source.psql(fixture.DB,(OFF/"synthetic.sql").read_bytes())
        def execute(sql):
            return source.psql(fixture.DB,sql.encode())
        def classify(**patch):
            params="".join("\\set "+k+" '"+str(v)+"'\n" for k,v in (ref|patch).items())
            return source.psql(fixture.DB,params.encode()+(HERE/"classify.sql").read_bytes()).decode().strip()
        execute("""UPDATE restaurants SET name='Synthetic Place' WHERE key='тест-А';
                UPDATE sales_records SET payment_method='online' WHERE id=2;
                ALTER TABLE sales_imports ADD COLUMN filename text, ADD COLUMN file_path text;
                UPDATE sales_imports SET filename='fixture.xlsx',file_path='/synthetic/20010102_010203_aabbccdd.xlsx' WHERE id=1;""")
        assert classify()=="HOLD_SNAPSHOT_PRESENT"
        # A nullable or deleted snapshot link is still snapshot PRESENT.
        execute("UPDATE sales_iiko_snapshots SET import_id=NULL,observed_at=NULL")
        assert classify()=="HOLD_SNAPSHOT_PRESENT"
        execute("DELETE FROM sales_iiko_snapshots")
        assert classify()=="HISTORICAL_MATCH_FILE_METADATA_ONLY"
        assert classify(expected_total="100.11")=="HOLD_AGGREGATE"
        assert classify(expected_groups=1)=="HOLD_AGGREGATE"
        assert classify(approved_name="Unknown")=="HOLD_DIRECTORY"
        # Multi-restaurant legacy upload has one import ID; original upload
        # target can differ, rows_count includes other points and dates.
        execute("UPDATE sales_imports SET restaurant_key='other',rows_count=5 WHERE id=1")
        assert classify()=="HISTORICAL_MATCH_FILE_METADATA_ONLY"
        for bad,undo in [
            ("UPDATE sales_records SET total_amount=NULL WHERE id=2","UPDATE sales_records SET total_amount=-20.15 WHERE id=2"),
            ("UPDATE sales_records SET import_id=NULL WHERE id=2","UPDATE sales_records SET import_id=1 WHERE id=2"),
            ("UPDATE sales_records SET extra_data='{}' WHERE id=2","UPDATE sales_records SET extra_data='{\"opening_hour\":\"13\"}' WHERE id=2"),
        ]:
            execute(bad);assert classify()=="HOLD_AGGREGATE";execute(undo)
        for bad,undo in [
            ("UPDATE sales_imports SET rows_count=1 WHERE id=1","UPDATE sales_imports SET rows_count=5 WHERE id=1"),
            ("UPDATE sales_imports SET status='replaced' WHERE id=1","UPDATE sales_imports SET status='completed' WHERE id=1"),
            ("UPDATE sales_imports SET processed_at=NULL WHERE id=1","UPDATE sales_imports SET processed_at='2001-01-02 00:01:00+03' WHERE id=1"),
            ("UPDATE sales_imports SET processed_at='2001-01-01 20:59:59+00' WHERE id=1","UPDATE sales_imports SET processed_at='2001-01-02 00:01:00+03' WHERE id=1"),
            ("UPDATE sales_imports SET filename='fake.dat',file_path='fake' WHERE id=1","UPDATE sales_imports SET filename='fixture.xlsx',file_path='/synthetic/20010102_010203_aabbccdd.xlsx' WHERE id=1"),
        ]:
            execute(bad);assert classify()=="HISTORICAL_MATCH_SOURCE_UNPROVEN";execute(undo)
        execute("UPDATE sales_imports SET filename='Автоимпорт iikoCloud',file_path='' WHERE id=1")
        assert classify()=="HISTORICAL_MATCH_UNLINKED_AUTO"
        execute("UPDATE sales_imports SET filename='fixture.xlsx',file_path='/synthetic/20010102_010203_aabbccdd.xlsx' WHERE id=1")
        # No archive claim can change the metadata classification alone.
        assert classify(include_evidence="true",expected_db_path="/wrong")=="HISTORICAL_MATCH_FILE_METADATA_ONLY"
        evidence=classify(include_evidence="true",expected_db_path=FAKE)
        assert evidence.startswith("HISTORICAL_MATCH_FILE_METADATA_ONLY|")
        original=book()
        digest=hashlib.sha256(original).hexdigest()
        def verify(body=original,sha=digest,sql=evidence,alias=NAME):
            return review_archive(body,expected_sha=sha,query_result=sql,approved_name=NAME,source_label=alias,day=DAY)
        assert verify()=="HISTORICAL_FILE_GROUP_MATCH_ONLY"
        assert verify(sha="0"*64)=="HOLD_ARCHIVE"
        assert verify(sql=classify())=="HOLD_ARCHIVE"
        assert verify(sql=classify(include_evidence="true",expected_db_path="/wrong"))=="HOLD_ARCHIVE"
        changed=book(121.25,-21.15)
        assert verify(body=changed,sha=hashlib.sha256(changed).hexdigest())=="HOLD_ARCHIVE"
        altered_alias=book(alias="Wokker - "+NAME)
        assert verify(body=altered_alias,sha=hashlib.sha256(altered_alias).hexdigest())=="HOLD_ARCHIVE"
        # Same aggregate and group count, but changed per-group values.
        execute("UPDATE sales_records SET total_amount=CASE WHEN id=1 THEN 121.25 ELSE -21.15 END WHERE import_id=1")
        assert classify()=="HISTORICAL_MATCH_FILE_METADATA_ONLY"
        assert verify(sql=classify(include_evidence="true",expected_db_path=FAKE))=="HOLD_ARCHIVE"
        execute("ALTER TABLE sales_records DROP CONSTRAINT sales_records_import_id_fkey; DELETE FROM sales_imports WHERE id=1")
        assert classify()=="HISTORICAL_MATCH_SOURCE_UNPROVEN"
    print("LEGACY_PROVENANCE_CLASSIFICATION_FIXTURE_PASS")


if __name__=="__main__":
    main()
