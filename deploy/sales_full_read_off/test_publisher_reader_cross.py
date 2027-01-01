"""Exact #1159 publisher -> #1160 reader cross-fixture, disposable filesystem only."""
import os,tempfile,unittest,json
from pathlib import Path
from datetime import datetime,timedelta,timezone,date
from current_source import CurrentStore,CurrentSource,IndexedSource,FULL,MSK,enc,sha,roster_digest
import core_sales_standing_publication_off as pub
import core_sales_day_index_off as idx
import core_persistent_scoped_publisher_off as publisher
APPROVAL="fixture-owner-approved"
NAMES={"a":"Alpha","b":"Beta",**{f"p{i}":f"Point {i}" for i in range(12)}}
def fixture(at,present,live,attempts):
    day=at.astimezone(MSK).date();dates=[(day-timedelta(days=1)).isoformat(),day.isoformat()]
    points=[]
    for k in sorted(NAMES):
        for d in dates:
            if k!=present:points.append(dict(restaurant_key=k,business_day=d,coverage=dict(revenue="UNKNOWN_NO_ROWS",hourly_checks_discount="UNKNOWN_NO_BASELINE",payment_checks="UNKNOWN_NO_BASELINE"),rows=None));continue
            h=10 if d==dates[0] else min(10,at.astimezone(MSK).hour)
            rows=[dict(sale_date=d,opening_hour=h,payment_method="cash",total_amount="150.00",iiko_hour_checks_contribution=3,iiko_hour_discount_contribution="10.00",iiko_verified_payment_checks=3)]
            points.append(dict(restaurant_key=k,business_day=d,coverage=dict(FULL),rows=rows))
    data=dict(format="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF",dates=dates,names=NAMES,points=points,
      revenue_observed_not_before=at.isoformat(),metric_completion_observed_at=at.isoformat(),completion_receipt_time=at.isoformat(),
      field_selection=dict(net="DishDiscountSumInt",checks="OrderCount",discount="DiscountSum",hour="Hour",payment="Payment",scope_mode="EXACT_NAME_AND_CODE_ECHO"),
      present_point_days=2,unknown_point_days=26,hourly_matched_point_days=2,payment_matched_point_days=2,payment_partial_point_days=0,
      all_present_metrics_matched=True,all_network_metrics_complete=False,metrics_qualified=False,publication_allowed=False,last_good_write_allowed=False,channel_mapping_qualified=False)
    counts={k:data[k] for k in ("present_point_days","unknown_point_days","hourly_matched_point_days","payment_matched_point_days","payment_partial_point_days")}
    cp="e"*64 if live else "d"*64
    cycle=dict(batch=0,intent_sha256="1"*64,result_sha256=("2" if live else "3")*64,outcome="SUCCESS",new_attempts=6,candidate_sha256=cp,payment_partial_sha256="4"*64)
    r=dict(version=1,action="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY" if live else "CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY",
      scope_sha256="c"*64,candidate_sha256=cp,recorded_cycles=[cycle],attempts_total=attempts,projection_sha256=sha(enc(data)),publication_allowed=False,metrics_qualified=False,**counts)
    if live:r.update(generation_batch=0,policy_sha256="5"*64,root_live_ledger_sha256="6"*64,after_snapshot_sha256="7"*64,prior_cycles_sha256=sha(enc([])))
    else:r.update(held38_review_sha256="8"*64,**{k:data[k] for k in ("dates","revenue_observed_not_before","metric_completion_observed_at","completion_receipt_time")})
    rb=enc(r);t=dict(version=1,action="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF" if live else "CORE_COMBINED_METRIC_NORMALIZED_SOURCE_STAGED_OFF",
      source_review_sha256=sha(rb),scope_sha256=r["scope_sha256"],candidate_sha256=cp,projection_sha256=r["projection_sha256"],owner_approval_reference=APPROVAL,publication_allowed=False,metrics_qualified=False)
    tb=enc(t);d=dict(data,source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tb),source_candidate_sha256=cp,source_scope_sha256=r["scope_sha256"])
    nb=enc(d);z=dict(normalized_sha256=sha(nb),source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tb),publication_allowed=False)
    return d,r,t,z
def directory(p,gid,mode):
    p.mkdir(mode=mode);os.chown(p,0,gid);os.chmod(p,mode)
def four(p,vals,gid,mode):
    directory(p,gid,0o700 if gid==0 else 0o750)
    for n,v in zip(publisher.FILES,vals):publisher.write(p/n,enc(v),gid,mode)
class Cross(unittest.TestCase):
    def test_exact_publisher_v1_to_v2_cas_and_reader_no_unknown_fallback(self):
        self.assertEqual(os.geteuid(),0)
        now=datetime.now(timezone.utc);old=fixture(now-timedelta(days=1),"a",False,44);new=fixture(now,"b",True,50)
        with tempfile.TemporaryDirectory(prefix="sales-core-cross-fixture-") as tmp:
            root=Path(tmp);target=root/"sales-core-normalized-reader-v1";directory(target,11008,0o750)
            pointer=pub.proposed_pointer(*old,None,None,None,APPROVAL,now-timedelta(days=1))
            olddir=target/pointer["generation"];four(olddir,old,11008,0o440);publisher.write(target/"current.json",enc(pointer),11008,0o440)
            oldbytes={n:(olddir/n).read_bytes() for n in publisher.FILES}
            store=CurrentStore(target);digest0,oldsource=store.load();self.assertIsInstance(oldsource,CurrentSource)
            self.assertEqual(oldsource.authority,"CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY")
            source=root/"new-private-live";four(source,new,0,0o400)
            receipt=dict(normalized_sha256=new[3]["normalized_sha256"],source_review_sha256=new[3]["source_review_sha256"],stage_result_sha256=sha(enc(new[3])),result_sha256=new[1]["recorded_cycles"][0]["result_sha256"],publication_allowed=False)
            authority=dict(allow_live_scoped_reader_transfer=True,scoped_reader_only=True,owner_reference=APPROVAL)
            result=publisher.publish(pub,idx,root,source,receipt,authority,now)
            self.assertEqual({n:(olddir/n).read_bytes() for n in publisher.FILES},oldbytes)
            current=(target/"current.json").read_bytes();p=json.loads(current)
            self.assertEqual(p["format"],idx.POINTER);self.assertEqual(p["previous_generation"],pointer["generation"]);self.assertEqual(result["day_index_sha256"],p["day_index_sha256"])
            self.assertFalse(store.same(digest0));digest,view=store.load();self.assertIsInstance(view,IndexedSource)
            self.assertTrue(store.same(digest));self.assertEqual(view.latest.authority,"CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY")
            archived=old[0]["dates"][0];overlap=old[0]["dates"][1];cutoff=date.fromisoformat(archived)-timedelta(days=1)
            view.require(("a",),(date.fromisoformat(archived),date.fromisoformat(archived)),cutoff,roster_digest(NAMES),now)
            self.assertEqual(view.rows(("a",),cutoff,{archived})[0]["total_amount"],"150.00")
            self.assertEqual(view.meta(("a",),{archived})["selected_generations"][0]["source_authority"],oldsource.authority)
            self.assertEqual(view.last_known_status("a",overlap)["status"],"LAST_KNOWN_NOT_LIVE")
            with self.assertRaises(RuntimeError):view.rows(("a",),cutoff,{overlap})
            view.require(("b",),(date.fromisoformat(overlap),date.fromisoformat(overlap)),cutoff,roster_digest(NAMES),now)
            self.assertEqual(view.meta(("b",),{overlap})["selected_generations"][0]["source_authority"],view.latest.authority)
            with self.assertRaises(ValueError):publisher.publish(pub,idx,root,source,receipt,authority,now)
            self.assertEqual((target/"current.json").read_bytes(),current)
if __name__=="__main__":unittest.main()
