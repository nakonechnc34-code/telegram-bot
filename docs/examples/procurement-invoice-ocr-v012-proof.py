#!/usr/bin/env python3
"""Replay only the fixed public-to-this-project DEMO fixtures, never invoices from a folder.

Usage: python proof.py OCR-v0.12.zip utils/procurement_invoice_snapshot.py
Writes synthetic status evidence to stdout; no OCR text, invoice bytes, credentials or URLs.
No DB, upload, external calls or actual WinRT invocation. The matching PG test replays these
exact status receipts against the existing isolated queue.
"""
import copy
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib, importlib, json, pathlib, sys, tempfile, zipfile

ARCHIVE_SHA="e0b732645cbd3c16ac699df495664b28db53714ab7d5c2507953cc099703ab0d"
Q_SHA="33b5cc99faa28f8804d48172c0e6a77f0af1c485"
QUEUE_SOURCE_SHA="3b2c7a237a3b828e52497fbbebf163f0623b3444036cec8677008515c89dd0bb"
def digest(data):
    return hashlib.sha256(data).hexdigest()

def run(archive,snapshot_path):
    if sys.flags.optimize:raise RuntimeError("Run without -O: assertions enforce fixture-only replay")
    assert digest(archive.read_bytes())==ARCHIVE_SHA, "use exact 0.12 package"
    assert digest(snapshot_path.read_bytes())==QUEUE_SOURCE_SHA, "use exact queue source"
    # Archive identity ensures these are the two fixed fixtures, not arbitrary business photos.
    with tempfile.TemporaryDirectory() as td:
        target=pathlib.Path(td)
        with zipfile.ZipFile(archive) as z:
            assert z.testzip() is None
            for name in z.namelist():
                assert not pathlib.PurePosixPath(name).is_absolute() and ".." not in pathlib.PurePosixPath(name).parts
            z.extractall(target)
        sources=list(target.rglob("integration_adapter.py"))
        assert len(sources)==1
        sys.path.insert(0,str(sources[0].parent))
        sys.path.insert(0,str(snapshot_path.parent))
        from procurement_invoice_snapshot import compose_witness
        from integration_adapter import from_winrt_reply, confirm, normalize_sheet, assert_current_review, compare_order
        from order_match import Order, Item, Link, History
        from demo_fixture import fixture, mock_reply
        # Independently authored DEMO order, not derived from OCR, includes richer
        # facts absent from the current real WOKKER order witness.
        items=(Item("DEMO-001","Рис ДЕМО","Без фасовки","кг",Decimal("5"),Decimal("12.34")),
               Item("DEMO-002","Масло ДЕМО","Без фасовки","л",Decimal("2"),Decimal("9.99")))
        order=Order("1:a","1","Поставщик ДЕМО","Склад ДЕМО",items)
        catalog=[{"sku":"DEMO-001","name":"Рис ДЕМО","unit":"кг"},
                 {"sku":"DEMO-002","name":"Масло ДЕМО","unit":"л"},
                 {"sku":"OTHER","name":"Another restaurant","unit":"кг"}]
        quantities={"DEMO-001":"5","DEMO-002":"2"}
        now=datetime(2026,1,15,tzinfo=timezone.utc)
        row=dict(batch_id=1,restaurant_key="a",supplier_id=1,delivery_date=date(2026,1,15),revision=7,
                 cancelled_at=None,finalized_at=now,shared_at=now,sent_at=None,
                 final_snapshot=json.dumps({"catalog":catalog,"orders":[{"key":"a","quantities":quantities},
                                                                      {"key":"b","quantities":{"OTHER":"6"}}]}))
        witness,witness_sha=compose_witness(row,7)
        expected=[dict(sku=i.sku,name=i.name,unit=i.unit,quantity_token=str(i.ordered)) for i in items]
        assert witness["items"]==expected and witness["supplier"]==1 and not witness["posted"]
        assert not witness["physical_receipt_confirmed"] and "OTHER" not in str(witness)
        # In a real pilot this alias, pack/price and warehouse evidence has to
        # come from another independently validated source, not a reconstruction.
        def operator(second=False):
            f,size=fixture(second=second)
            review=from_winrt_reply(f["sha256"],mock_reply(f,size,conflict=True,boxes=True),size)
            assert review.view()["confirmed_fields"]=={} and review.view()["posting_allowed"] is False
            form=dict(header=copy.deepcopy(f["header"]),rows=copy.deepcopy(f["rows"]))
            confirmed=confirm(review,form,tuple(normalize_sheet(form["header"],form["rows"])),True,True)
            # Simulated separate manually checked DocsInBox reference, not a real API observation.
            link=Link(order.id,order.supplier_id,f["mock_docs"]["number"],f["mock_docs"]["date"],
                      f["mock_docs"]["warehouse"],True)
            return f,review,form,confirmed,link
        def receipt(leased,review,form,confirmed,*,manifest=(),link=None,history=(),prior=()):
            assert 0<leased["expires_in"]<=120 and leased["sha256"]==review.photo_digest
            assert assert_current_review(confirmed,review,form)
            if leased["link_status"]=="manual_required":
                assert leased["order_witness"] is None
                result=compare_order(confirmed,"unlinked",prior_photo_digests=prior)
            elif leased["link_status"]=="linked":
                # Never derive richer evidence from an incomplete order snapshot.
                current=leased["order_witness"]
                if not manifest or current!=witness:
                    return {"comparison_state":"manual_review","ack":"needs_review","posting_allowed":False}
                result=compare_order(confirmed,"linked",order.id,manifest,history,link,prior_photo_digests=prior)
            else: raise AssertionError("invalid linkage")
            assert result.manual_required is True and result.posting_allowed is False
            return {"comparison_state":result.state,"ack":"needs_review","posting_allowed":False}
        def job(f,linked=True):
            return {"sha256":f["sha256"],"expires_in":120,"link_status":"linked" if linked else "manual_required",
                    "order_witness":witness if linked else None}
        f,r,form,c,link=operator()
        f2,r2,form2,c2,link2=operator(True)
        partial=receipt(job(f),r,form,c,manifest=(order,),link=link)
        history=(History(order.id,order.supplier_id,"DEMO-701","2026-01-15","Склад ДЕМО",
                         (("DEMO-001",Decimal("2.5")),("DEMO-002",Decimal("1")))),)
        complete=receipt(job(f2),r2,form2,c2,manifest=(order,),link=link2,history=history,prior=(f["sha256"],))
        duplicate=receipt(job(f),r,form,c,manifest=(order,),link=link,history=history,prior=(f["sha256"],))
        no_link=receipt(job(f),r,form,c,manifest=(order,))
        no_catalog=receipt(job(f),r,form,c)
        unlinked=receipt(job(f,False),r,form,c)
        assert [x["comparison_state"] for x in (partial,complete,duplicate,no_link,no_catalog,unlinked)]==[
            "partial_candidate","complete_candidate","manual_review","manual_review","manual_review","unlinked_reviewed"]
        rejected=[]
        for label,jobx,formx in (("bad_photo",dict(job(f),sha256="0"*64),form),
                                ("edited_form",job(f),dict(form,header=dict(form["header"],number="CHANGED"))),
                                ("expired_lease",dict(job(f),expires_in=0),form)):
            try:receipt(jobx,r,formx,c,manifest=(order,),link=link)
            except (AssertionError,ValueError):rejected.append(label)
            else:raise AssertionError(label+" not rejected")
        return {"source_queue_commit":Q_SHA,"source_ocr_zip_sha256":ARCHIVE_SHA,
                "mode":"mock_winrt_explicit_simulated_operator_no_posting",
                "snapshot_source_sha256":digest(snapshot_path.read_bytes()),
                "expected_catalog":catalog[:2],"expected_quantities":quantities,
                "photo_sha256":[f["sha256"],f2["sha256"]],"witness_sha256":witness_sha,
                "cases":dict(partial=partial,complete=complete,duplicate=duplicate,
                             missing_link=no_link,missing_richer_manifest=no_catalog,unlinked=unlinked),
                "rejected_before_ack":rejected}
if __name__=="__main__":
    if len(sys.argv)!=3:raise SystemExit(__doc__)
    print(json.dumps(run(pathlib.Path(sys.argv[1]).resolve(),pathlib.Path(sys.argv[2]).resolve()),ensure_ascii=False,indent=2,sort_keys=True))
