"""Exact prior-eight diagnostic release contract, disposable PG17.12."""
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
import copy
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_core_identity_revenue as old
import test_qualification as q
import core_identity_diagnostic_release as r

def row(i,method,state="complete",limited=False):
    return dict(digest=r.sha(str(i).encode()),method=method,lane="sales",state=state,limited_recorded=limited)
def six():
    return [row(i,r.AUTH,"uncertain" if i==1 else "complete") for i in range(5)]+[row(5,r.ORG)]
def eight():
    return six()+[row(6,r.AUTH),row(7,r.FOUR[1])]

class Prefix(unittest.TestCase):
    def test_exact_completion_classes_without_publication(self):
        prior=eight()
        for k,wanted in [(2,"TREE_DIAGNOSTIC_ONLY"),(3,"METADATA_DIAGNOSTIC_ONLY"),(4,"REPORT_DIAGNOSTIC_ONLY")]:
            new=prior+[row(i+8,p) for i,p in enumerate(r.FOUR[:k])]
            self.assertEqual(r.complete_prefix(new,prior),k)
            self.assertEqual(r.completion_kind(new,prior,False,{},["2027-01-01","2027-01-02"]),wanted)
            with self.assertRaises(Exception):r.completion_kind(new,prior,False,{"2027-01-01":{"amount":1}},["2027-01-01","2027-01-02"])
        rows=prior+[row(i+8,p) for i,p in enumerate(r.FOUR)]
        dates=["2027-01-01","2027-01-02"]
        value=[dict(hour=12,payment="Cash",amount="1.00",hour_checks=None,hour_discount=None,payment_checks=None)]
        self.assertEqual(r.completion_kind(rows,prior,True,{d:{"rows":value,"content_sha256":r.sha(r.enc(value))} for d in dates},dates),"SCOPED_REVENUE_ONLY")
        with self.assertRaises(Exception):r.completion_kind(rows,prior,True,{dates[0]:{"rows":[1]}},dates)
    def test_no_claim_uncertainty_or_skip_as_completion(self):
        prior=eight()
        cases=[prior+[row(8,r.AUTH)],prior+[row(8,r.AUTH),row(9,r.FOUR[2])],
            prior+[row(8,r.AUTH),row(9,r.FOUR[1],state="uncertain")],
            prior+[row(8,r.AUTH),row(9,r.FOUR[1],state="limited",limited=True)],
            prior+[row(8,r.AUTH),row(9,r.FOUR[1],state="claimed")]]
        for rows in cases:
            with self.assertRaises(Exception):r.complete_prefix(rows,prior)
        tampered=copy.deepcopy(prior);tampered[0]["state"]="uncertain"
        with self.assertRaises(Exception):r.complete_prefix(tampered+[row(8,r.AUTH),row(9,r.FOUR[1])],prior)

class Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):q.Qualification.setUpClass()
    def setUp(self):old.Release.setUp(self)
    def sql(self,sql):return old.Release.sql(self,sql)
    def test_gate_two_complete_reheld_no_replay(self):
        applied=self.sql(r.release_sql(self.commit,review=True))
        self.assertEqual(self.sql(r.inspect_sql(self.commit)),self.before)
        self.assertEqual(self.sql(r.release_sql(self.commit,review=False)),applied)
        for p in r.FOUR[:2]:
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
                    (self.account,str(uuid4()),str(uuid4()),p))
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '600 seconds' WHERE bucket IN ('auth','dictionary')")
        completed=self.sql(r.inspect_sql(self.commit));self.assertEqual(r.complete_prefix(completed["attempts"],self.before["attempts"]),2)
        reheld=self.sql(r.rehold_sql(self.commit));self.assertTrue(reheld["held"]);self.assertFalse(reheld["reserved"])
        self.assertEqual(reheld["attempts"],completed["attempts"])
        self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"method WHERE not_before>clock_timestamp()+interval '9 minutes'"),[(2,)])
        with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))
    def test_cooldown_not_shortened(self):
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '600 seconds' WHERE bucket='dictionary'")
        self.commit["after_snapshot_sha256"]=self.sql(r.inspect_sql(self.commit))["snapshot"]
        with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))
        self.assertTrue(self.sql(r.inspect_sql(self.commit))["held"])

class Scope(unittest.TestCase):
    def setUp(self):
        old.Contract.setUp(self)
        for c in self.doc["cards"]:
            c["department"]=None;c["state"]="HOLD_NO_EXACT_DEPARTMENT"
        self.doc["matched_count"]=0
        self.scope["action"]="CORE_INDEPENDENT_ONE_CARD_DIAGNOSTIC_FALLBACK_REVIEW"
        self.scope["department"]=None;self.scope["independent_department_verified"]=False
        self.scope["identity_evidence_sha256"]=self.scope.pop("department_evidence_sha256")
        self.scope["fresh_remote_dashboard_evidence_sha256"]=None;self.scope["fresh_remote_dashboard_checked_at"]=None
    def test_zero_uuid_map_selected_exact_card(self):
        self.assertEqual(r.identity_candidate(self.doc,self.commit,self.ix),self.doc)
        self.assertEqual(r.scope_proof(self.scope,self.commit,self.now),self.scope)
        with self.assertRaises(Exception):r.scope_proof(dict(self.scope,department=str(uuid4())),self.commit,self.now)
        with self.assertRaises(Exception):r.scope_proof(dict(self.scope,independent_department_verified=True),self.commit,self.now)
        changed=dict(self.scope["card"],name="Other Point")
        changed["digest"]=r.sha(r.enc([changed["key"],changed["name"],changed["code"]]))
        with self.assertRaises(Exception):r.scope_proof(dict(self.scope,card=changed),self.commit,self.now)
        with self.assertRaises(Exception):r.scope_proof(dict(self.scope,identity_evidence_sha256="e"*64),self.commit,self.now)
    def test_current_remote_evidence_requires_pin_and_freshness(self):
        good=dict(self.scope,fresh_remote_dashboard_verified=True,fresh_remote_dashboard_evidence_sha256="e"*64,
                  fresh_remote_dashboard_checked_at=self.now.isoformat())
        self.assertEqual(r.scope_proof(good,self.commit,self.now),good)
        with self.assertRaises(Exception):r.scope_proof(dict(good,fresh_remote_dashboard_evidence_sha256=None),self.commit,self.now)
        with self.assertRaises(Exception):r.scope_proof(dict(good,fresh_remote_dashboard_checked_at=(self.now-timedelta(minutes=16)).isoformat()),self.commit,self.now)
    def test_complete_zero_map_chain_binds_8(self):
        p=six();after=eight()
        original=dict(commit_result_sha256=self.doc["commit_receipt_sha256"])
        c=dict(self.commit,after_snapshot_sha256="a"*64,after={"attempts":p})
        release=dict(snapshot=self.doc["release_snapshot_sha256"],attempts=p,held=False,reserved=False)
        complete=dict(same=True,snapshot=self.doc["complete_ledger_sha256"],attempts=after,held=False,reserved=False)
        reheld=dict(snapshot="b"*64,attempts=after,held=True,reserved=False)
        approval=dict(checked_at=self.now.isoformat(),scope_sha256=self.doc["scope_receipt_sha256"],
            reconciliation_index_sha256=self.doc["reconciliation_index_sha256"],phrase="1",max_calls=2,
            paths=list(r.FOUR[:2]),no_retry=True,no_publication=True,residual_unknown_external_callers_accepted=True)
        intent=dict(version=1,action="CORE_ONE_TWO_READ_IDENTITY_RELEASE_NO_RETRY",scope=self.doc["scope_receipt_sha256"],
            index=self.doc["reconciliation_index_sha256"],directory_evidence_sha256=self.doc["directory_evidence_sha256"],
            manifest_sha256=self.doc["arm_sha256"],approval=approval,held_snapshot=c["after_snapshot_sha256"],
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
          report_access_qualified=False,matched_count=0,eligible_count=14,active_count=14)
        index_pin=put("index.json",index)
        def private(path,pin,**kwargs):
            raw=files[path.name];r.need(r.sha(raw)==pin);return raw
        b=SimpleNamespace(folder=lambda p,root:p,private=private)
        with patch.object(r,"reconciliation_chain",return_value=(original,c,{},Path("/fixture/credentials.json"))):
            ix,effective,_,_=r.receipt_chain(b,Path("/fixture"),index_pin)
            self.assertEqual(effective["after"]["attempts"],after)
            self.assertEqual(effective["identity_map"]["matched_count"],0)
            self.assertEqual(effective["after_snapshot_sha256"],reheld["snapshot"])
            intent["approval"]["residual_unknown_external_callers_accepted"]=False
            index["intent_sha256"]=put("intent.json",intent)
            with self.assertRaises(Exception):r.receipt_chain(b,Path("/fixture"),put("index.json",index))
