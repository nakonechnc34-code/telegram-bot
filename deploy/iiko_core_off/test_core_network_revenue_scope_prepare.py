"""Synthetic no-provider materializer tests; never enter a real host."""
from datetime import datetime,timedelta,timezone
from uuid import uuid4
import copy
import unittest

import core_network_revenue_release as r
import core_network_revenue_scope_prepare as p

def card(i):
    c=dict(key="Point_"+str(i),name="Fixture "+str(i),code="R"+str(i))
    c["digest"]=r.sha(r.enc([c["key"],c["name"],c["code"]]))
    return c

class Scope(unittest.TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc)
        self.cards=[card(i) for i in range(1,15)]
        self.doc=dict(active_count=14,eligible_count=14,cards=copy.deepcopy(self.cards))
        self.commit=dict(account=str(uuid4()),new_revision=str(uuid4()),identity_index_sha256="1"*64,
            identity_result_sha256="2"*64,identity_map=dict(active_count=14,eligible_count=14,
            directory_evidence_sha256="3"*64,cards=[dict(x,department=None,state="HOLD_NO_EXACT_DEPARTMENT") for x in self.cards]),
            diagnostic_index_sha256="f"*64,diagnostic_result_sha256="a"*64,diagnostic_map=dict(kind="SCOPED_REVENUE_ONLY",report_scope_qualified=True,cards=[dict(x,department=None,state="EXACT_PAIR_NO_UID") for x in self.cards],selected=dict(self.cards[0],department=None,state="EXACT_PAIR_NO_UID")))
        self.intent=dict(fence_sha256="4"*64,fence=dict(legacy_deploy_sha="5"*40,evidence_sha256="6"*64,
           quiet_since=(self.now-timedelta(hours=2)).isoformat(),independent_fence_reviewed=True,all_known_callers_fenced=True,
           known_inflight_zero=True,integration_disconnected=True,owner_attests_same_logical_company=True,
           owner_attests_same_new_triplet_as_diagnostics=True))
        self.ix=dict(intent_sha256="7"*64)
        self.attest,self.policy=p.make_receipts("8"*64,self.now.isoformat(),(self.now+timedelta(hours=1)).isoformat(),
                                               "9"*64,"a"*64,self.now.isoformat(),self.now)
        self.cap=dict(local_extra_roots=False,checked_at=self.now.isoformat(),ca_sha256="b"*64)
        self.dns=dict(dns_only=True,host="api-ru.iiko.services",port=443,selected_ipv4="8.8.8.8",public_ipv4=["8.8.8.8"],checked_at=self.now.isoformat())
    def assemble(self):
        return p.assemble(r,self.commit,self.ix,self.intent,self.doc,"c"*64,self.attest,"d"*64,"e"*64,
                      self.now,"5"*40,self.cap,self.dns,self.now)
    def test_exact_prior_card_null_uuid_and_fresh_remote(self):
        s,e=self.assemble()
        self.assertEqual(s["card"],self.cards[0]);self.assertEqual(s["cards"],self.cards);self.assertEqual(s["active_count"],14);self.assertIsNone(s["department"])
        self.assertFalse(s["independent_department_verified"]);self.assertTrue(s["fresh_remote_dashboard_verified"])
        self.assertEqual(s["fresh_remote_dashboard_evidence_sha256"],"a"*64)
        self.assertEqual(s["identity_evidence_sha256"],self.commit["identity_result_sha256"])
        self.assertEqual(e["current_directory_evidence_sha256"],"c"*64)
        self.assertEqual(s["exact_paths"],list(r.FOUR))
        self.assertTrue(s["unknown_external_callers_not_ruled_out"])
        p.policy(r,self.policy,self.now)
    def test_no_remote_claim_without_pin(self):
        self.attest,self.policy=p.make_receipts("8"*64,self.now.isoformat(),(self.now+timedelta(hours=1)).isoformat(),
                                               "9"*64,"-","-",self.now)
        s,e=self.assemble();self.assertFalse(s["fresh_remote_dashboard_verified"])
        self.assertIsNone(s["fresh_remote_dashboard_evidence_sha256"])
        self.assertTrue(s["residual_risk_requires_native_confirmation"])
        self.attest["fresh_remote_dashboard_verified"]=True
        with self.assertRaises(Exception):self.assemble()
    def test_stale_or_changed_directory(self):
        self.doc["cards"][0]["name"]="Changed"
        with self.assertRaises(Exception):self.assemble()
    def test_unrelated_org_count_not_roster(self):
        self.doc["active_count"]=18
        with self.assertRaises(Exception):self.assemble()
    def test_policy_exact_one_olap(self):
        with self.assertRaises(Exception):p.policy(r,dict(self.policy,max_olap=2),self.now)
        with self.assertRaises(Exception):p.policy(r,dict(self.policy,no_retry=False),self.now)
    def test_old_local_card_not_in_exact_roster(self):
        with self.assertRaises(Exception):p.select_exact(r,dict(self.commit,diagnostic_map=dict(self.commit["diagnostic_map"],selected=dict(card(99),department=None,state="EXACT_PAIR_NO_UID"))),self.doc)
    def test_prior_diagnostic_roster_must_all_match(self):
        self.commit["diagnostic_map"]["cards"][1]["state"]="HOLD_NO_EXACT_PAIR"
        with self.assertRaises(Exception):self.assemble()
    def test_missing_current_card_holds(self):
        self.doc["cards"].pop()
        with self.assertRaises(Exception):self.assemble()
    def test_remote_evidence_stale_holds(self):
        self.attest["fresh_remote_dashboard_checked_at"]=(self.now-timedelta(minutes=16)).isoformat()
        with self.assertRaises(Exception):self.assemble()

if __name__=="__main__":unittest.main()
