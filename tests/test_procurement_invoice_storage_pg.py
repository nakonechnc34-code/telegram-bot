"""Dedicated loopback PostgreSQL rehearsal; never uses a live DB."""
import asyncio
import json
import os
from pathlib import Path
from datetime import datetime, date, timezone, timedelta
from urllib.parse import urlparse
from uuid import uuid4

import pytest
from utils.procurement_invoice_snapshot import Rehearsal, FixtureStorage, Denied, Conflict

@pytest.mark.skipif(not os.environ.get("PROCUREMENT_TEST_DSN"),reason="isolated PostgreSQL required")
def test_procurement_invoice_storage_rehearsal():
    import asyncpg
    dsn=os.environ["PROCUREMENT_TEST_DSN"]
    target=urlparse(dsn)
    if target.hostname not in ("127.0.0.1","localhost","::1") or target.path!="/procurement_browser_test":
        pytest.fail("explicit isolated loopback procurement_browser_test only")
    schema="procurement_invoice_test_"+uuid4().hex
    role="invoice_restricted_"+uuid4().hex[:20]
    root=Path(__file__).resolve().parents[1]
    class Clock:
        value=datetime(2026,12,27,12,0,tzinfo=timezone.utc)
        def __call__(self):return self.value
        def advance(self,seconds):self.value+=timedelta(seconds=seconds)
    clock=Clock(); store=FixtureStorage(); key=b"fixture"*8; token="c"*43
    repo=Rehearsal(store,key,token,clock)

    async def scenario():
        admin=await asyncpg.connect(dsn)
        await admin.execute(f"CREATE SCHEMA {schema}")
        try:
            async with asyncpg.create_pool(dsn,min_size=1,max_size=3,server_settings={"search_path":schema}) as pool:
                for name in ("000_create_core_tables.sql","052_admin_office_employee.sql","054_supplier_orders.sql",
                    "055_procurement_item_blocks.sql","057_procurement_dispatch.sql","058_mobile_staff_assignment.sql",
                    "059_procurement_admin_workspace.sql","060_procurement_territory_matrix.sql",
                    "061_procurement_order_cancellation.sql","062_procurement_replacement_orders.sql"):
                    await pool.execute((root/"database"/name).read_text())
                ddl=(root/"docs/sql/procurement-invoices-pilot.sql").read_text()
                await pool.execute(ddl); await pool.execute(ddl)
                await pool.execute("""INSERT INTO users(user_id,full_name,position,restaurant_key,is_super_admin)
                    VALUES (1,'Fixture TU','Территориальный управляющий','a',false),
                    (2,'Fixture TU2','Территориальный управляющий','b',false),
                    (3,'Fixture manager','Управляющий сменой','a',false),
                    (4,'Other manager','Управляющий сменой','b',false),
                    (5,'Unrelated employee','Сотрудник','a',false),
                    (6,'No grant manager','Управляющий сменой','a',false);
                    INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                    VALUES ('a','Fixture A',1,NULL),('b','Fixture B',2,NULL),('office','Офис',1,NULL),
                    ('closed','Fixture closed',1,'temporarily_closed');
                """)
                catalog=[{"sku":"A","name":"Fixture item A","unit":"кг"},{"sku":"B","name":"Fixture item B","unit":"шт"},
                         {"sku":"PRIVATE_OTHER","name":"Other scope item","unit":"шт"}]
                template=await pool.fetchval("INSERT INTO procurement_templates(name,items,layout) VALUES ($1,$2::jsonb,$3::jsonb) RETURNING id",
                    "Fixture template",json.dumps(catalog),"{}")
                supplier=await pool.fetchval("INSERT INTO procurement_suppliers(name,items,template_id) VALUES ($1,$2::jsonb,$3) RETURNING id",
                    "Fixture supplier",json.dumps(catalog),template)
                await pool.execute("INSERT INTO procurement_restaurant_suppliers(restaurant_key,template_id,supplier_id,changed_by) VALUES ('a',$1,$2,1)",template,supplier)
                snapshot={"catalog":catalog,"orders":[{"key":"a","quantities":{"A":"2.500","B":"3 к"}},
                            {"key":"b","quantities":{"PRIVATE_OTHER":"4"}}],"routing":{"b":{"phone":"OTHER_UNNEEDED"}}}
                day=date(2026,12,27)
                batch_id=await pool.fetchval("""INSERT INTO procurement_batches(territory_id,supplier_id,delivery_date,catalog,
                    revision,final_snapshot,finalized_at,shared_at)
                    VALUES (1,$1,$2,$3::jsonb,7,$4::jsonb,now(),now()) RETURNING id""",
                    supplier,day,json.dumps(catalog),json.dumps(snapshot))
                # The second row is deliberately another scope in one synthetic batch:
                # only restaurant a may emerge from its finalized snapshot.
                for rest,qty,actor in (("a",{"A":"2.500","B":"3 к"},3),("b",{"PRIVATE_OTHER":"4"},4)):
                    await pool.execute("""INSERT INTO procurement_orders(batch_id,supplier_id,delivery_date,restaurant_key,restaurant_name,submitted_by,original)
                        VALUES ($1,$2,$3,$4,$4,$5,$6::jsonb)""",batch_id,supplier,day,rest,actor,json.dumps(qty))
                batch=str(batch_id)

                async def tx(method,*args,**kwargs):
                    async with pool.acquire() as conn:
                        async with conn.transaction():
                            return await method(conn,*args,**kwargs)

                # Off by default; enable only in this test schema and explicit grants.
                with pytest.raises(Denied):await tx(repo.capture,3,batch,"a")
                await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,retention_approved_at=now()")
                await pool.execute("""INSERT INTO procurement_invoice_grants VALUES(3,'a',true),(4,'b',true),(5,'a',true)""")
                for actor,restaurant in ((3,"b"),(5,"a"),(6,"a"),(3,"office"),(3,"closed")):
                    with pytest.raises(Denied):await tx(repo.capture,actor,batch,restaurant)
                witness,h=await tx(repo.capture,3,batch,"a",7)
                assert [v["sku"] for v in witness["items"]]==["A","B"]
                assert "PRIVATE_OTHER" not in json.dumps(witness) and "OTHER_UNNEEDED" not in json.dumps(witness)
                assert witness["revision"]==7 and not witness["physical_receipt_confirmed"] and not witness["posted"]
                with pytest.raises(Conflict):await tx(repo.capture,3,batch,"a",6)
                async with pool.acquire() as conn:
                    with pytest.raises(Denied):await repo.capture(conn,3,batch,"a",7)

                req=uuid4(); obj=store.create("a")
                async def attach(**kw):
                    return await tx(repo.attach,3,"a",supplier,req,obj,batch=batch,expected_revision=7,**kw)
                # Cross-session duplicate is serialized and persisted as a single metadata record.
                first,second=await asyncio.gather(attach(partial=True),attach(partial=True))
                assert first[0]==second[0] and sorted([first[1],second[1]])==[False,True]
                did=first[0]
                fresh_repo=Rehearsal(store,key,token,clock)
                assert await tx(fresh_repo.attach,3,"a",supplier,req,obj,batch=batch,expected_revision=7,partial=True)==(did,False)
                obj_dupe=store.create("a"); dupe_req=uuid4()
                assert await tx(repo.attach,3,"a",supplier,dupe_req,obj_dupe,batch=batch,expected_revision=7,partial=True)==(did,False)
                with pytest.raises(Conflict):
                    await tx(repo.attach,3,"a",supplier,dupe_req,obj_dupe,batch=batch,expected_revision=7,partial=False)
                with pytest.raises(Conflict):
                    await tx(repo.attach,3,"a",supplier,uuid4(),obj,batch=batch,expected_revision=6)
                with pytest.raises(Denied):await tx(repo.attach,3,"b",supplier,uuid4(),obj,batch=batch,expected_revision=7)
                assert await pool.fetchval("SELECT count(*) FROM procurement_invoice_documents")==1

                with pytest.raises(Denied):await tx(repo.poll,"wrong")
                leases=await asyncio.gather(tx(repo.poll,token),tx(fresh_repo.poll,token))
                issued=[j for j in leases if j is not None];assert len(issued)==1
                job=issued[0];assert job["job_id"]==did and job["order_witness"]==witness
                assert not any(k in job for k in ("actor_id","restaurant_name","contact","token"))
                clock.advance(121)
                assert not await tx(repo.ack,token,did,job["lease"],"fields_read")
                new=await tx(fresh_repo.poll,token);assert new["lease"]!=job["lease"]
                assert await tx(repo.ack,token,did,new["lease"],"fields_read")
                assert await tx(repo.ack,token,did,new["lease"],"fields_read")
                assert not await tx(repo.ack,token,did,new["lease"],"failed")
                assert await pool.fetchval("SELECT state FROM procurement_invoice_jobs WHERE document_id=$1",did)=="read_for_review"
                assert await pool.fetchval("SELECT state FROM procurement_invoice_media WHERE document_id=$1",did)=="held_for_review"
                assert await tx(repo.deletion_pending,token)==[]
                # Closing media review does not post; only then require a trusted deletion receipt.
                assert await tx(repo.finish_review,3,"a",did)
                with pytest.raises(Conflict):await tx(repo.confirm_deleted,token,did,obj)
                store.delete(obj)
                assert await tx(repo.confirm_deleted,token,did,obj)
                assert await tx(repo.confirm_deleted,token,did,obj)   # exact deletion replay
                assert await tx(repo.attach,3,"a",supplier,req,obj,batch=batch,expected_revision=7,partial=True)==(did,False)
                media=await pool.fetchrow("SELECT object_ref,photo_sha,byte_count,state FROM procurement_invoice_media WHERE document_id=$1",did)
                assert tuple(media)==(None,None,None,"deleted")
                with pytest.raises(Denied):repo.post(did)

                # Separate delivery and append-only correction against existing delivery.
                delivery=await pool.fetchval("SELECT delivery_id FROM procurement_invoice_documents WHERE id=$1",did)
                d2,_=await tx(repo.attach,3,"a",supplier,uuid4(),store.create("b"),batch=batch,expected_revision=7,partial=True)
                assert await pool.fetchval("SELECT delivery_id FROM procurement_invoice_documents WHERE id=$1",d2)!=delivery
                d3,_=await tx(repo.attach,3,"a",supplier,uuid4(),store.create("c"),batch=batch,expected_revision=7,delivery=delivery,partial=True,correction_of=did)
                assert await pool.fetchval("SELECT correction_of FROM procurement_invoice_documents WHERE id=$1",d3)==did
                # Manual unlinked requires explicit restaurant+supplier assignment.
                man,_=await tx(repo.attach,3,"a",supplier,uuid4(),store.create("d"))
                with pytest.raises(Denied):await tx(repo.attach,4,"b",supplier,uuid4(),store.create("e"))
                m=await pool.fetchrow("SELECT batch_id,snapshot_id,delivery_id FROM procurement_invoice_documents WHERE id=$1",man)
                assert tuple(m)==(None,None,None)
                # Revise existing batch during queue: no stale order witness can be leased.
                await pool.execute("UPDATE procurement_batches SET revision=8 WHERE id=$1",batch_id)
                j=await tx(repo.poll,token);assert j["job_id"]==man and j["order_witness"] is None
                assert await tx(repo.ack,token,man,j["lease"],"fields_read")
                assert await pool.fetchval("SELECT state FROM procurement_invoice_jobs WHERE document_id=$1",man)=="manual_review"
                assert await tx(repo.poll,token) is None  # drain any stale candidates behind manual
                assert await pool.fetchval("SELECT state FROM procurement_invoice_jobs WHERE document_id=$1",d2)=="order_changed"
                # Expiry makes media due; no deletion success until independent fixture absence.
                clock.advance(700);await tx(repo.sweep,token)
                assert await pool.fetchval("SELECT state FROM procurement_invoice_media WHERE document_id=$1",man)=="delete_due"
                p1,cursor=await tx(repo.list_documents,3,"a",limit=2);assert len(p1)==2 and cursor
                p2,cursor2=await tx(repo.list_documents,3,"a",limit=2,before=cursor)
                assert len(p2)==2 and cursor2 is None and not ({r["id"] for r in p1}&{r["id"] for r in p2})

                # Cross-product staged proof: actual v0.12 adapter was run with the two
                # fixed synthetic photos + mocked WinRT. This PG test replays its
                # status-only receipts through the SAME durable queue, not another queue.
                import hashlib
                from unittest.mock import patch
                from utils.procurement_invoice_snapshot import FIXTURE_DIGESTS
                proof=json.loads((root/"tests/fixtures/procurement_invoice_ocr_v012.json").read_text())
                assert hashlib.sha256((root/"utils/procurement_invoice_snapshot.py").read_bytes()).hexdigest()==proof["snapshot_source_sha256"]
                assert proof["source_ocr_zip_sha256"]=="e0b732645cbd3c16ac699df495664b28db53714ab7d5c2507953cc099703ab0d"
                assert proof["mode"]=="mock_winrt_explicit_simulated_operator_no_posting"
                assert proof["rejected_before_ack"]==["bad_photo","edited_form","expired_lease"]
                assert all(c["ack"]=="needs_review" and c["posting_allowed"] is False for c in proof["cases"].values())
                assert proof["cases"]["partial"]["comparison_state"]=="partial_candidate"
                assert proof["cases"]["complete"]["comparison_state"]=="complete_candidate"
                assert proof["cases"]["duplicate"]["comparison_state"]=="manual_review"
                assert proof["cases"]["missing_richer_manifest"]["comparison_state"]=="manual_review"
                assert proof["cases"]["unlinked"]["comparison_state"]=="unlinked_reviewed"
                independent_catalog=proof["expected_catalog"]
                independent_qty=proof["expected_quantities"]
                expected_items=sorted((dict(sku=i["sku"],name=i["name"],unit=i["unit"],
                                            quantity_token=independent_qty[i["sku"]]) for i in independent_catalog),
                                      key=lambda i:i["sku"])
                expected_snapshot={"catalog":independent_catalog,
                                   "orders":[{"key":"a","quantities":independent_qty}]}
                proof_day=date(2026,1,15)
                proof_batch=await pool.fetchval("""INSERT INTO procurement_batches(territory_id,supplier_id,delivery_date,catalog,
                    revision,final_snapshot,finalized_at,shared_at)
                    VALUES (1,$1,$2,$3::jsonb,7,$4::jsonb,now(),now()) RETURNING id""",
                    supplier,proof_day,json.dumps(independent_catalog),json.dumps(expected_snapshot))
                await pool.execute("""INSERT INTO procurement_orders(batch_id,supplier_id,delivery_date,restaurant_key,
                    restaurant_name,submitted_by,original) VALUES ($1,$2,$3,'a','Fixture A',3,$4::jsonb)""",
                    proof_batch,supplier,proof_day,json.dumps(independent_qty))
                previous_count=await pool.fetchval("SELECT count(*) FROM procurement_invoice_documents")
                docs=[]
                with patch.dict(FIXTURE_DIGESTS,dict(zip(("ocr1","ocr2"),proof["photo_sha256"]))):
                    for case,marker,photo_sha in zip(("partial","complete"),("ocr1","ocr2"),proof["photo_sha256"]):
                        obj_fixture=store.create(marker); request_fixture=uuid4()
                        async def upload():
                            return await tx(repo.attach,3,"a",supplier,request_fixture,obj_fixture,
                                            batch=str(proof_batch),expected_revision=7,partial=True)
                        did_fixture,created=await upload();assert created
                        docs.append(did_fixture)
                        assert await upload()==(did_fixture,False)
                        job_fixture=await tx(repo.poll,token)
                        assert job_fixture["job_id"]==did_fixture and job_fixture["sha256"]==photo_sha
                        assert job_fixture["order_witness"]["items"]==expected_items
                        assert job_fixture["order_witness"]["batch"]==str(proof_batch)
                        assert job_fixture["order_witness"]["supplier"]==supplier
                        assert job_fixture["order_witness"]["revision"]==7
                        assert job_fixture["order_witness"]["posted"] is False
                        assert job_fixture["order_witness"]["physical_receipt_confirmed"] is False
                        # Receipt proves review state, not accounting, even after the
                        # synthetic worker classified the second supply complete.
                        category=proof["cases"][case]["ack"]
                        lease=job_fixture["lease"]
                        assert await tx(repo.ack,token,did_fixture,lease,category)
                        assert await tx(repo.ack,token,did_fixture,lease,category)
                        assert not await tx(repo.ack,token,did_fixture,lease,"fields_read")
                        assert await pool.fetchval("SELECT state FROM procurement_invoice_jobs WHERE document_id=$1",did_fixture)=="manual_review"
                        assert await tx(repo.poll,token) is None
                        with pytest.raises(Denied):repo.post(did_fixture)
                        assert await tx(repo.finish_review,3,"a",did_fixture)
                        with pytest.raises(Conflict):await tx(repo.confirm_deleted,token,did_fixture,obj_fixture)
                        store.delete(obj_fixture)
                        assert await tx(repo.confirm_deleted,token,did_fixture,obj_fixture)
                        assert await upload()==(did_fixture,False)
                assert len(set(docs))==2
                assert await pool.fetchval("SELECT count(*) FROM procurement_invoice_documents")==previous_count+2
                assert await pool.fetchval("SELECT count(*) FROM procurement_invoice_media WHERE document_id=ANY($1::uuid[]) AND state='deleted' AND photo_sha IS NULL AND object_ref IS NULL",docs)==2

                d4,_=await tx(repo.attach,3,"a",supplier,uuid4(),store.create("e"),batch=batch,expected_revision=8)
                active_job=await tx(repo.poll,token);assert active_job["job_id"]==d4
                await pool.execute("UPDATE procurement_invoice_grants SET enabled=false WHERE user_id=3 AND restaurant_key='a'")
                assert not await tx(repo.ack,token,d4,active_job["lease"],"fields_read")
                assert await pool.fetchval("SELECT state FROM procurement_invoice_jobs WHERE document_id=$1",d4)=="scope_changed"
                with pytest.raises(Denied):await tx(repo.list_documents,3,"a")

                # Logical immutability during retention, and default-deny roles.
                async with pool.acquire() as conn:
                    with pytest.raises(asyncpg.RaiseError):
                        async with conn.transaction():await conn.execute("UPDATE procurement_invoice_events SET code='expired'")
                    with pytest.raises(asyncpg.RaiseError):
                        async with conn.transaction():await conn.execute("UPDATE procurement_invoice_order_snapshots SET revision=9")
                await admin.execute(f"CREATE ROLE {role} NOLOGIN")
                await admin.execute(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
                await admin.execute(f"GRANT SELECT ON {schema}.procurement_invoice_documents TO {role}")
                async with pool.acquire() as conn:
                    async with conn.transaction():
                        await conn.execute(f"SET LOCAL ROLE {role}")
                        assert await conn.fetchval("SELECT count(*) FROM procurement_invoice_documents")==0
                        with pytest.raises(asyncpg.InsufficientPrivilegeError):
                            async with conn.transaction():await conn.execute("UPDATE procurement_invoice_documents SET supplier_id=999")
                assert await admin.fetchval("""SELECT count(*) FROM information_schema.columns
                    WHERE table_schema=$1 AND table_name LIKE 'procurement_invoice_%' AND data_type='bytea'""",schema)==0
        finally:
            await admin.execute(f"DROP SCHEMA {schema} CASCADE")
            await admin.execute(f"DROP ROLE IF EXISTS {role}")
            await admin.close()
    asyncio.run(scenario())
