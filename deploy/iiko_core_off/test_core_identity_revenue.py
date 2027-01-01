"""Actual isolated PG17.12 release + TLS, eight immutable attempts; no real providers."""
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from types import SimpleNamespace
import copy
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_revenue_warmup_fixture as prior
import test_qualification as q
import revenue_warmup_fixture as f
import core_identity_revenue_release as r
import core_identity_revenue_worker as w
import core_identity_revenue_host as host
import core_network_revenue_plan as n
import qualifier
from utils import iiko_sales,iiko_shared_admission as admission
from scripts import check_iiko_sales_access as access

class Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):q.Qualification.setUpClass()
    def setUp(self):
        prior.Warmup.setUp(self)
        for p in r.FOUR[:2]:
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
                    (self.account,str(uuid4()),str(uuid4()),p))
        q.query("UPDATE "+q.Q+"account SET held=true")
        self.commit=dict(account=self.account,new_revision=self.revision,credential_fingerprint=self.fp,
            database_oid=q.query("SELECT oid::int8 FROM pg_database WHERE datname=current_database()")[0][0])
        base=self.sql(r.inspect_sql(self.commit));self.commit["after_snapshot_sha256"]=base["snapshot"];self.before=base
    def _make_arm(self,write,department):return prior.Warmup._make_arm(self,write,department)
    def sql(self,sql):
        prefix,select=sql.rsplit("SELECT jsonb_build_object",1);body,end=select.rsplit(";\n",2)[:2]
        conn=q.psycopg2.connect(host=q.SOCKET,port=q.PORT,dbname=q.DB,user="postgres")
        try:
            conn.autocommit=True
            with conn.cursor() as cur:
                cur.execute(prefix);cur.execute("SELECT jsonb_build_object"+body)
                result,=cur.fetchone();cur.execute(end);return result
        finally:conn.close()
    def run_closed(self,arm):
        # Actual production loop remains network-none and fixture provider
        # only; direct loopback TLS here verifies exact Boundary + GateCore.
        values=dict(q.VALUES)
        base=arm.base
        class View:
            def __getattr__(self,k):
                extra={"prior_rows":arm.prior_rows,"applied_snapshot":arm.applied_snapshot,
                    "release_snapshot":arm.applied_snapshot,"index_pin":"1"*64,"identity_index_pin":"2"*64,
                    "receipt_sha":"3"*64,"scope_pin":"4"*64}
                if k in extra:return extra[k]
                return getattr(base,k)
        a=View();store=w.Store(a)
        qualifier.check_env();qualifier.secure_local(a)
        with store.batch():
            store.preflight();boundary=f.RevenueBoundary(a,store,values)
            access._manual_fields_cache=None
            try:
                with qualifier.local_admission(boundary):
                    result=iiko_sales.fetch_card_sales_range(a.card,*a.days,opener=boundary,with_metrics=False,
                        with_channel_checks=False,stop_on_throttle=True,combined_channel_report=False)
                    assert not boundary.failed and boundary.calls==4
                    return w.stage(a,result,store.final())
            finally:admission._TOKENS.clear();access._manual_fields_cache=None;boundary.values.clear();values.clear()
    def test_exact_eight_release_four_and_rehold(self):
        r.check_rows(self.before["attempts"])
        applied=self.sql(r.release_sql(self.commit,review=True))
        self.assertEqual(self.sql(r.inspect_sql(self.commit)),self.before)
        self.assertEqual(self.sql(r.release_sql(self.commit,review=False)),applied)
        arm=self.make_arm()
        self.assertEqual(arm.applied_snapshot,applied["snapshot"])
        with q.local_provider(self.cert,self.key) as p:
            sha=self.run_closed(arm);self.assertEqual(p.calls,list(r.FOUR));self.assertFalse(p.bad_request)
        raw=(self.state/(sha+".json")).read_bytes();doc=r.decode(raw)
        self.assertEqual(doc["format"],r.FORMAT);self.assertEqual(doc["department_field"],"Department.Id")
        self.assertNotIn("organization",doc);self.assertTrue(doc["report_scope_qualified"])
        self.assertFalse(doc["publication_allowed"]);self.assertFalse(doc["metrics_qualified"])
        got=self.sql(r.inspect_sql(self.commit));self.assertEqual(len(r.check_rows(got["attempts"],self.before["attempts"])),4)
        after=self.sql(r.rehold_sql(self.commit));self.assertTrue(after["held"]);self.assertEqual(after["attempts"],got["attempts"])
        self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"method WHERE not_before>clock_timestamp()+interval '9 minutes'"),[(4,)])
    def test_cooldown_not_shortened(self):
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '600 seconds' WHERE bucket='dictionary'")
        self.commit["after_snapshot_sha256"]=self.sql(r.inspect_sql(self.commit))["snapshot"]
        with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))
        self.assertTrue(self.sql(r.inspect_sql(self.commit))["held"])
    def test_tampered_prior_zero_release(self):
        q.query("UPDATE "+q.Q+"attempt SET state='uncertain' WHERE method=%s",(r.FOUR[1],))
        with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))
        self.assertTrue(self.sql(r.inspect_sql(self.commit))["held"])
    def test_wrong_department_stops_before_olap(self):
        self.sql(r.release_sql(self.commit,review=False));arm=self.make_arm(department=str(uuid4()))
        with q.local_provider(self.cert,self.key) as p,self.assertRaises(Exception):self.run_closed(arm)
        self.assertEqual(p.calls,list(r.FOUR[:3]));self.assertEqual(list(self.state.glob("*.json")),[])
        after=self.sql(r.rehold_sql(self.commit));self.assertTrue(after["held"]);r.check_rows(after["attempts"],self.before["attempts"])
    def test_limited_is_not_replayed(self):
        self.sql(r.release_sql(self.commit,review=False));arm=self.make_arm()
        with q.local_provider(self.cert,self.key,"limited") as p,self.assertRaises(Exception):self.run_closed(arm)
        self.assertEqual(p.calls,list(r.FOUR));self.assertEqual(list(self.state.glob("*.json")),[])
        after=self.sql(r.rehold_sql(self.commit));self.assertTrue(after["held"])
        self.assertEqual(q.query("SELECT not_before>clock_timestamp()+interval '29 minutes' FROM "+q.Q+"account"),[(True,)])
        self.assertTrue(any(x["method"]==r.FOUR[-1] and x["state"]=="limited" for x in r.check_rows(after["attempts"],self.before["attempts"])))
def make_card(i):
    card=dict(key="Point_"+str(i),name="Fixture "+str(i),code="R"+str(i))
    card["digest"]=r.sha(r.enc([card["key"],card["name"],card["code"]]))
    return dict(card,department="00000000-0000-0000-0000-"+str(i).zfill(12),state="EXACT_DEPARTMENT")
class Contract(unittest.TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc);self.cards=[make_card(i) for i in range(1,15)]
        self.doc=dict(format="CORE_IDENTITY_MAP_PRIVATE_V1_NOT_REPORT_AUTHORITY",account=str(uuid4()),revision=str(uuid4()),
            reconciliation_index_sha256="1"*64,arm_sha256="2"*64,commit_receipt_sha256="3"*64,scope_receipt_sha256="4"*64,
            release_snapshot_sha256="5"*64,complete_ledger_sha256="6"*64,directory_evidence_sha256="7"*64,
            observed_at=self.now.isoformat(),publication_allowed=False,organization_mapping_qualified=False,report_access_qualified=False,
            cards=self.cards,matched_count=14,eligible_count=14,active_count=14)
        self.commit=dict(account=self.doc["account"],new_revision=self.doc["revision"],identity_index_sha256="8"*64,
                         identity_result_sha256="9"*64,identity_map=self.doc)
        self.ix=dict(reconciliation_index_sha256="1"*64)
        self.card={k:self.cards[0][k] for k in ("key","name","code","digest")}
        self.scope=dict(version=1,action="CORE_INDEPENDENT_DEPARTMENT_FOUR_READ_SCOPE_AFTER_IDENTITY",checked_at=self.now.isoformat(),
            expires_at=(self.now+timedelta(minutes=8)).isoformat(),account=self.commit["account"],revision=self.commit["new_revision"],
            card=self.card,department=self.cards[0]["department"],identity_index_sha256="8"*64,
            directory_evidence_sha256="7"*64,department_evidence_sha256="9"*64,provider_policy_sha256="a"*64,old_callers_evidence_sha256="b"*64,
            legacy_deploy_sha="c"*40,quiet_since=(self.now-timedelta(hours=2)).isoformat(),
            fence_until=(self.now+timedelta(hours=1)).isoformat(),provider_ca_path="/fixture/ca.pem",provider_ca_sha256="d"*64,
            provider_ipv4="8.8.8.8",exact_paths=list(r.FOUR),quota_policy_reviewed=True,remaining_capacity_unknown=True,
            independent_directory_verified=True,independent_department_verified=True,active_not_office=True,company_authorized=True,
            all_known_callers_fenced=True,known_inflight_zero=True,integration_disconnected=True,
            owner_attests_current_known_callers_off=True,historical_remote_stop_verified=True,current_local_container_absence_verified=True,
            fresh_remote_dashboard_verified=False,unknown_external_callers_not_ruled_out=True,residual_risk_requires_native_confirmation=True)
    def test_no_org_needed_exact_department(self):
        self.assertEqual(r.identity_candidate(self.doc,self.commit,self.ix),self.doc)
        self.assertEqual(r.scope_proof(self.scope,self.commit,self.now),self.scope)
        with self.assertRaises(Exception):r.scope_proof(dict(self.scope,organization=str(uuid4())),self.commit,self.now)
        with self.assertRaises(Exception):r.scope_proof(dict(self.scope,department=str(uuid4())),self.commit,self.now)
        with self.assertRaises(Exception):r.scope_proof(dict(self.scope,identity_index_sha256="e"*64),self.commit,self.now)
    def test_identity_only_unmatched_partial(self):
        self.doc["cards"][0]["department"]=None;self.doc["cards"][0]["state"]="HOLD_NO_EXACT_DEPARTMENT";self.doc["matched_count"]=13
        r.identity_candidate(self.doc,self.commit,self.ix)
        with self.assertRaises(Exception):r.scope_proof(self.scope,self.commit,self.now)

    def test_identity_chain_preserves_original_eight(self):
        from pathlib import Path
        def row(i,method,state="complete"):
            return dict(digest=r.sha(str(i).encode()),method=method,lane="sales",state=state,limited_recorded=False)
        prior_rows=[row(i,r.AUTH,"uncertain" if i==1 else "complete") for i in range(5)]+[row(5,r.ORG)]
        after=prior_rows+[row(6,r.AUTH),row(7,r.FOUR[1])]
        original=dict(commit_result_sha256=self.doc["commit_receipt_sha256"])
        c=dict(self.commit,after_snapshot_sha256="a"*64,after={"attempts":prior_rows})
        release=dict(snapshot=self.doc["release_snapshot_sha256"],attempts=prior_rows,held=False,reserved=False)
        complete=dict(same=True,snapshot=self.doc["complete_ledger_sha256"],attempts=after,held=False,reserved=False)
        reheld=dict(snapshot="b"*64,attempts=after,held=True,reserved=False)
        intent=dict(version=1,action="CORE_ONE_TWO_READ_IDENTITY_RELEASE_NO_RETRY",scope=self.doc["scope_receipt_sha256"],
            index=self.doc["reconciliation_index_sha256"],directory_evidence_sha256=self.doc["directory_evidence_sha256"],
            manifest_sha256=self.doc["arm_sha256"],approval=dict(checked_at=self.now.isoformat(),scope_sha256=self.doc["scope_receipt_sha256"],reconciliation_index_sha256=self.doc["reconciliation_index_sha256"],phrase="1",max_calls=2,paths=list(r.FOUR[:2]),no_retry=True,no_publication=True,residual_unknown_external_callers_accepted=True),held_snapshot=c["after_snapshot_sha256"],
            released_snapshot=release["snapshot"],release_sql_sha256="c"*64,activation_allowed_only_this_batch=True)
        files={}
        def put(name,data):
            files[name]=r.enc(data);return r.sha(files[name])
        version=r.sha(r.enc(self.doc));put(version+".json",self.doc)
        index=dict(version=1,classification="CORE_PRIVATE_IDENTITY_MAP_STAGED_HELD_OFF",
          intent_sha256=put("intent.json",intent),result_sha256=version,release_result_sha256=put("release-result.json",release),
          complete_result_sha256=put("complete-result.json",complete),reheld_result_sha256=put("reheld-result.json",reheld),
          reconciliation_index_sha256=self.doc["reconciliation_index_sha256"],scope_receipt_sha256=self.doc["scope_receipt_sha256"],
          directory_evidence_sha256=self.doc["directory_evidence_sha256"],manifest_sha256=self.doc["arm_sha256"],
          held=True,ledger_stopped=True,provider_calls=2,publication_allowed=False,organization_mapping_qualified=False,
          report_access_qualified=False,matched_count=14,eligible_count=14,active_count=14)
        index_pin=put("index.json",index)
        def private(path,pin,**kwargs):
            raw=files[path.name];r.need(r.sha(raw)==pin);return raw
        b=SimpleNamespace(folder=lambda p,root:p,private=private)
        with patch.object(r,"reconciliation_chain",return_value=(original,c,{},Path("/fixture/credentials.json"))):
            ix,effective,_,_=r.receipt_chain(b,Path("/fixture"),index_pin)
            self.assertEqual(effective["after"]["attempts"],after)
            self.assertEqual(effective["after_snapshot_sha256"],reheld["snapshot"])
            reheld["attempts"][0]=dict(reheld["attempts"][0],state="uncertain")
            index["reheld_result_sha256"]=put("reheld-result.json",reheld)
            changed=put("index.json",index)
            with self.assertRaises(Exception):r.receipt_chain(b,Path("/fixture"),changed)

    def test_native_approval_no_default(self):
        with patch.object(host.os,"isatty",return_value=False),self.assertRaises(Exception):host.approve(r,self.scope,"8"*64,"f"*64,["2026-12-31","2027-01-01"])
        host.exact_native_answer("1\n")
        for value in ("","\n","1","2\n"):
            with self.assertRaises(Exception):host.exact_native_answer(value)
    def test_exact_network_scope_and_28_groups(self):
        self.assertEqual((n.DAY,n.DEPT,n.NET,n.MAX_RESPONSE),(iiko_sales.DAY_FIELD,iiko_sales.DEPARTMENT_ID,iiko_sales.NET_FIELD,access.MAX_RESPONSE))
        cols=[dict(name=n.DAY,canFilter=True,canGroup=True),dict(name=n.DEPT,canFilter=True,canGroup=True),
             dict(name=n.NET,canAggregate=True),dict(name="Hour",displayName="opening hour",canGroup=True),
             dict(name="Payment",displayName="payment type",canGroup=True)]
        query,scope,days,fields=n.payload(self.cards,cols,self.now,active_count=14)
        self.assertEqual(len(query["filters"][1]["values"]),14)
        rows=[{n.DAY:d.isoformat(),n.DEPT:u,"Hour":12,"Payment":"Cash",n.NET:Decimal("123.40")} for d in days for u in scope]
        result=n.parse(dict(data=rows),scope,days,fields,wire_bytes=5000)
        self.assertEqual(len(result["restaurants"]),14);self.assertFalse(result["publication_allowed"])
        with self.assertRaises(Exception):n.parse(dict(data=rows[:-1]),scope,days,fields,wire_bytes=5000)
        with self.assertRaises(Exception):n.parse(dict(data=rows),scope,days,fields,wire_bytes=n.MAX_RESPONSE+1)
        cols[1]["canFilter"]=False
        with self.assertRaises(Exception):n.payload(self.cards,cols,self.now,active_count=14)
        with self.assertRaises(Exception):n.exact_scope(self.cards,18)
    def test_clock_never_shortens_bucket(self):
        then=self.now+timedelta(minutes=11)
        args=dict(now=self.now,account_not_before=self.now.isoformat(),last_observed=self.now.isoformat(),
            bucket_not_before={k:(then if k=="olap" else self.now).isoformat() for k in n.BUCKETS},
            held=False,reserved=False,uncertain=False,remaining_ledger=4,approved=True)
        self.assertEqual(n.next_due(**args),then)
        with self.assertRaises(Exception):n.next_due(**dict(args,held=True))
        with self.assertRaises(Exception):n.next_due(**dict(args,remaining_ledger=3))
