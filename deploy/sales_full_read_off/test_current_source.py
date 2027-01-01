import json,unittest,os,hashlib
from datetime import datetime,timedelta,timezone,date
from pathlib import Path
from unittest.mock import patch
from current_source import CurrentSource,CurrentStore,enc,sha,roster_digest,FULL
from legacy_reader import Reader,Boundary,Scope
from test_legacy_reader import SOURCE,factory,seed,owner,tu,DAY,NOW
MSK=__import__("zoneinfo").ZoneInfo("Europe/Moscow")
def make(unmapped=False,bad_payment=False):
    now=datetime.now(timezone.utc);observed=now;day=now.astimezone(MSK).date();dates=[(day-timedelta(days=1)).isoformat(),day.isoformat()]
    names={"a":"A","b":"Other Point",**{f"p{i}":f"Point {i}" for i in range(12)}}
    points=[]
    for k in sorted(names):
        for d in dates:
            if k!="a":
                points.append({"restaurant_key":k,"business_day":d,"coverage":{"revenue":"UNKNOWN_NO_ROWS","hourly_checks_discount":"UNKNOWN_NO_BASELINE","payment_checks":"UNKNOWN_NO_BASELINE"},"rows":None});continue
            h=12 if d==dates[0] else min(12,now.astimezone(MSK).hour)
            rows=[dict(sale_date=d,opening_hour=h,payment_method="cash",total_amount="100.00",iiko_hour_checks_contribution=3,iiko_hour_discount_contribution="10.00",iiko_verified_payment_checks=2),
                  dict(sale_date=d,opening_hour=h,payment_method="unmapped" if unmapped else "delivery",total_amount="50.00",iiko_hour_checks_contribution=0,iiko_hour_discount_contribution="0.00",iiko_verified_payment_checks=2 if bad_payment else 1)]
            points.append(dict(restaurant_key=k,business_day=d,coverage=dict(FULL),rows=rows))
    data=dict(format="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF",dates=dates,names=names,points=points,
      revenue_observed_not_before=now.isoformat(),metric_completion_observed_at=observed.isoformat(),completion_receipt_time=now.isoformat(),
      field_selection=dict(net="DishDiscountSumInt",checks="OrderCount",discount="DiscountSum",hour="Hour",payment="Payment",scope_mode="EXACT_NAME_AND_CODE_ECHO"),
      present_point_days=2,unknown_point_days=26,hourly_matched_point_days=2,payment_matched_point_days=2,payment_partial_point_days=0,
      all_present_metrics_matched=True,all_network_metrics_complete=False,metrics_qualified=False,publication_allowed=False,last_good_write_allowed=False,channel_mapping_qualified=False)
    projection=sha(enc(data));r=dict(version=1,action="CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY",held32_review_sha256="b"*64,scope_sha256="c"*64,candidate_sha256="d"*64,projection_sha256=projection,publication_allowed=False,metrics_qualified=False,
      **{k:data[k] for k in ("dates","revenue_observed_not_before","metric_completion_observed_at","completion_receipt_time","present_point_days","unknown_point_days","hourly_matched_point_days","payment_matched_point_days","payment_partial_point_days")})
    rb=enc(r);t=dict(version=1,action="CORE_COMBINED_METRIC_NORMALIZED_SOURCE_STAGED_OFF",source_review_sha256=sha(rb),scope_sha256="c"*64,candidate_sha256="d"*64,projection_sha256=projection,owner_approval_reference="fixture-approved",publication_allowed=False,metrics_qualified=False);tb=enc(t)
    nb=enc(dict(data,source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tb),source_candidate_sha256="d"*64,source_scope_sha256="c"*64))
    sb=enc(dict(normalized_sha256=sha(nb),transfer_receipt_sha256=sha(tb),source_review_sha256=sha(rb),publication_allowed=False))
    expected=dict(normalized_sha256=sha(nb),source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tb),stage_result_sha256=sha(sb))
    return CurrentSource.parse(nb,rb,tb,sb,expected)
class Current(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.src=make();self.store=CurrentStore(Path("/fixture-current-source"))
        self.reader=Reader(SOURCE,factory,Boundary(DAY,"a"*64),view_digest=os.environ.get("SALES_FULL_VIEW_DIGEST"),current_store=self.store)
        self.scope=Scope(tu(),("a",),("a","c"),roster_digest(self.src.names))
        self.own=Scope(owner(),tuple(sorted(self.src.names)),tuple(sorted(self.src.names)),roster_digest(self.src.names))
    def request(self,day):
        return dict(period="custom",channel="all",restaurant_key="a",date_from=day.isoformat(),date_to=day.isoformat())
    async def test_real_old_dashboard_core_cte_no_db_writes_unknown_held(self):
        y=NOW-timedelta(days=1)
        with patch.object(CurrentStore,"load",return_value=("a"*64,self.src)),patch.object(CurrentStore,"same",return_value=True):
            r=await self.reader.read("dashboard",self.request(y),self.scope)
            self.assertEqual(r.status,200,r.body);d=json.loads(r.body);o=d["data"]["overview"]
            self.assertEqual((o["total_sales"],o["checks"],o["discounts"]),(150,3,10));self.assertIsNone(o["total_profit"])
            self.assertTrue(d["current_source"]["channel_mapping_qualified_for_selected_scope"]);self.assertFalse(d["current_source"]["unknown_is_zero"])
            b=self.request(y);b.pop("restaurant_key")
            self.assertEqual((await self.reader.read("dashboard",b,self.own)).status,503)
            self.assertEqual((await self.reader.read("dashboard",self.request(NOW-timedelta(days=2)),self.scope)).status,503)
            self.assertEqual((await self.reader.read("records",dict(restaurant_key="a",date_from=y.isoformat(),date_to=y.isoformat()),self.scope)).status,503)
            old=await self.reader.read("dashboard",self.request(DAY),self.scope);self.assertEqual(old.status,200)
            self.assertNotIn("current_source",json.loads(old.body))
    async def test_mapping_and_generation_change_hold(self):
        y=NOW-timedelta(days=1);unmapped=make(unmapped=True)
        with patch.object(CurrentStore,"load",return_value=("a"*64,unmapped)),patch.object(CurrentStore,"same",return_value=True):
            r=await self.reader.read("dashboard",self.request(y),self.scope);self.assertEqual(r.status,503);self.assertEqual(json.loads(r.body)["error"],"CURRENT_CHANNEL_MAPPING_HELD")
        with patch.object(CurrentStore,"load",return_value=("a"*64,self.src)),patch.object(CurrentStore,"same",return_value=False):
            r=await self.reader.read("dashboard",self.request(y),self.scope);self.assertEqual(r.status,503);self.assertEqual(json.loads(r.body)["error"],"CURRENT_CORE_GENERATION_CHANGED")
    async def test_inconsistent_payment_source_and_roster_rejected(self):
        with self.assertRaises(RuntimeError):make(bad_payment=True)
        with self.assertRaises(RuntimeError):self.src.require(("a",),(NOW-timedelta(days=1),NOW-timedelta(days=1)),DAY,"x"*64,datetime.now(timezone.utc))
if __name__=="__main__":unittest.main()
