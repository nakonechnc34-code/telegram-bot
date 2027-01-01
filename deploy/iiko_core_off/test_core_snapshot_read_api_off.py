import unittest,socket
from datetime import datetime,timedelta,timezone
from copy import deepcopy
import core_snapshot_read_api_off as api
from current_source import CurrentSource,IndexedSource,FULL,enc,sha,BASE_KEYS
def make(at,unknown=False,live=False):
    day=at.astimezone(api.MSK).date();days=[(day-timedelta(days=1)).isoformat(),day.isoformat()]
    names={"a":"A","b":"B",**{f"p{i}":f"Point {i}" for i in range(12)}};points=[]
    for k in sorted(names):
        for d in days:
            if k!="a" or unknown:points.append(dict(restaurant_key=k,business_day=d,coverage=dict(revenue="UNKNOWN_NO_ROWS",hourly_checks_discount="UNKNOWN_NO_BASELINE",payment_checks="UNKNOWN_NO_BASELINE"),rows=None));continue
            row=dict(sale_date=d,opening_hour=min(1,at.astimezone(api.MSK).hour),payment_method="cash",total_amount="100.00",iiko_hour_checks_contribution=3,iiko_hour_discount_contribution="10.00",iiko_verified_payment_checks=3)
            points.append(dict(restaurant_key=k,business_day=d,coverage=dict(FULL),rows=[row]))
    p=0 if unknown else 2
    data=dict(format="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF",dates=days,names=names,points=points,revenue_observed_not_before=at.isoformat(),metric_completion_observed_at=at.isoformat(),completion_receipt_time=at.isoformat(),field_selection=dict(net="DishDiscountSumInt",checks="OrderCount",discount="DiscountSum",hour="Hour",payment="Payment",scope_mode="EXACT_NAME_AND_CODE_ECHO"),present_point_days=p,unknown_point_days=28-p,hourly_matched_point_days=p,payment_matched_point_days=p,payment_partial_point_days=0,all_present_metrics_matched=True,all_network_metrics_complete=False,metrics_qualified=False,publication_allowed=False,last_good_write_allowed=False,channel_mapping_qualified=False)
    proj=sha(enc(data));common=dict(version=1,scope_sha256="c"*64,candidate_sha256="d"*64,projection_sha256=proj,publication_allowed=False,metrics_qualified=False,**{k:data[k] for k in ("present_point_days","unknown_point_days","hourly_matched_point_days","payment_matched_point_days","payment_partial_point_days")})
    if live:
        rv=dict(common,action="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY",generation_batch=0,policy_sha256="b"*64,root_live_ledger_sha256="e"*64,after_snapshot_sha256="f"*64,recorded_cycles=[dict(batch=0,intent_sha256="1"*64,result_sha256="2"*64,outcome="SUCCESS",new_attempts=6,candidate_sha256="d"*64,payment_partial_sha256="3"*64)],prior_cycles_sha256=sha(enc([])),attempts_total=62)
        action="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF"
    else:
        rv=dict(common,action="CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY",held32_review_sha256="b"*64,**{k:data[k] for k in ("dates","revenue_observed_not_before","metric_completion_observed_at","completion_receipt_time")})
        action="CORE_COMBINED_METRIC_NORMALIZED_SOURCE_STAGED_OFF"
    rb=enc(rv);tr=enc(dict(version=1,action=action,source_review_sha256=sha(rb),scope_sha256="c"*64,candidate_sha256="d"*64,projection_sha256=proj,owner_approval_reference="fixture-approved",publication_allowed=False,metrics_qualified=False))
    nb=enc(dict(data,source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tr),source_candidate_sha256="d"*64,source_scope_sha256="c"*64));stage=enc(dict(normalized_sha256=sha(nb),transfer_receipt_sha256=sha(tr),source_review_sha256=sha(rb),publication_allowed=False))
    return CurrentSource.parse(nb,rb,tr,stage,dict(normalized_sha256=sha(nb),source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tr),stage_result_sha256=sha(stage)))
def index(old,new):
    days={}
    for s in (old,new):
        for (k,d),point in s.points.items():
            dest=days.setdefault(d,{}).setdefault(k,{})
            for metric,cov in point["coverage"].items():
                ref=dict(generation=s.generation,coverage=cov,observed_at=s.completed.isoformat())
                known=ref if cov==FULL[metric] else dest.get(metric,{}).get("last_known")
                dest[metric]=dict(latest=ref,last_known=known)
    return IndexedSource(dict(format="WOKKER_SALES_CORE_DAY_INDEX_V2",latest_generation=new.generation,latest_completed_at=new.completed.isoformat(),previous_index_sha256="a"*64,days=days,publication_allowed=False),new,{old.generation:old,new.generation:new}.__getitem__)
class Store:
    def __init__(self,s,stable=True):self.s=s;self.stable=stable;self.reads=0
    def load(self):self.reads+=1;return "b"*64,self.s
    def same(self,digest):return self.stable
class API(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2027,1,1,22,30,tzinfo=timezone.utc);self.src=make(self.now-timedelta(minutes=2),live=True);self.today=self.src.dates[-1]
        self.policy=api.scope(dict(format="WOKKER_CORE_READ_SCOPE_V1",source_root=str(api.SOURCE_ROOT),adapter_sha256=api.ADAPTER_SHA,approval_reference="owner-approved",provider_calls=False,business_writes=False,modules=[dict(module="sales",uid=10008,gid=11008,keys=["a","b"],metrics=list(api.FULL),max_days=2,max_cells=12,allow_stale=True,max_current_age_seconds=600)]))
        self.peer=(10008,11008);self.q=dict(version=1,operation="READ_SNAPSHOT",request_id="fixture-request",restaurant_keys=["a","b"],dates=[self.today],metrics=["revenue"],allow_stale=False)
    def ask(self,s=None,q=None,peer=None,stable=True):
        return api.handle(Store(s or self.src,stable),api.enc(q or self.q),self.policy,peer or self.peer,self.now)
    def test_exact_live_parser_and_minimized_scope_no_unknown_zero(self):
        x=self.ask();self.assertEqual(x["status"],"OK");a,b=x["cells"]
        self.assertEqual(a["status"],"FRESH");self.assertEqual(a["completion_receipt_time"],self.src.completed.isoformat());self.assertEqual(a["source_authority"],self.src.authority);self.assertEqual(a["rows"],[dict(opening_hour=1,payment_method="cash",total_amount="100.00")])
        self.assertEqual(b["status"],"UNAVAILABLE");self.assertIsNone(b["rows"]);self.assertFalse(x["provider_calls"]);self.assertFalse(x["unknown_is_zero"])
        y=self.ask(q=dict(self.q,restaurant_keys=["a"],metrics=["hourly_checks_discount"]))
        self.assertNotIn("total_amount",y["cells"][0]["rows"][0]);self.assertEqual(y["cells"][0]["rows"][0]["iiko_hour_checks_contribution"],3)
    def test_runtime_uid_reserved_without_admin_collision(self):
        self.assertEqual((api.API_UID,api.IPC_GID,api.READER_GID),(10010,11010,11008))
        q=dict(format="WOKKER_CORE_READ_SCOPE_V1",source_root=str(api.SOURCE_ROOT),adapter_sha256=api.ADAPTER_SHA,approval_reference="owner-approved",provider_calls=False,business_writes=False,modules=[dict(self.policy[self.peer],module="admin",uid=10009,gid=11009)])
        self.assertIn((10009,11009),api.scope(q))
        q["modules"][0]["uid"]=api.API_UID
        with self.assertRaises(ValueError):api.scope(q)
    def test_denies_other_uid_keys_write_and_scope_expansion(self):
        for q,peer in ((self.q,(19002,19002)),(dict(self.q,restaurant_keys=["p0"]),self.peer),(dict(self.q,operation="REFRESH_IIKO"),self.peer),(dict(self.q,dates=[self.today,"2027-01-01","2026-12-31"]),self.peer),(dict(self.q,sql="SELECT data"),self.peer)):
            self.assertEqual(self.ask(q=q,peer=peer)["status"],"DENIED")
    def test_stale_is_explicit_and_never_implicit_fallback(self):
        old=make(self.now-timedelta(minutes=25));new=make(self.now-timedelta(minutes=2),unknown=True,live=True);view=index(old,new)
        q=dict(self.q,restaurant_keys=["a"])
        x=self.ask(view,q)["cells"][0];self.assertEqual(x["status"],"UNAVAILABLE");self.assertIsNone(x["rows"])
        y=self.ask(view,dict(q,allow_stale=True))["cells"][0];self.assertEqual(y["status"],"STALE_LAST_KNOWN");self.assertTrue(y["last_known_used"]);self.assertEqual(y["coverage"],"UNKNOWN_NO_ROWS");self.assertEqual(y["source_coverage"],"PRESENT")
        self.assertEqual(self.ask(old,q)["cells"][0]["status"],"STALE_UNAVAILABLE")
        self.assertEqual(self.ask(old,dict(q,allow_stale=True))["cells"][0]["status"],"STALE")
        self.assertEqual(self.ask(old,dict(q,dates=[old.dates[0]]))["cells"][0]["status"],"ARCHIVED")
    def test_pointer_race_local_only_unavailable(self):
        x=self.ask(stable=False);self.assertEqual(x["status"],"UNAVAILABLE_SNAPSHOT_CHANGED");self.assertEqual(x["cells"],[])
    def test_socket_frame_rejects_multiple_requests(self):
        a,b=socket.socketpair()
        try:b.sendall(b"{}\n{}\n");self.assertRaises(ValueError,api.recv_request,a)
        finally:a.close();b.close()
if __name__=="__main__":unittest.main()
