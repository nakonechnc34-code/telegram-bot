"""Closed synthetic identity map qualification; no real provider or directory."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from uuid import uuid4
from datetime import datetime,timedelta,timezone

import test_qualification as q
import test_core_revenue_release as release
import core_revenue_release as r
import core_identity_map_contract as i
import core_identity_directory as d
import core_identity_map_worker as w
import core_identity_map_host as h
import core_identity_scope_prepare as prep
import revenue_warmup_fixture as f
import qualifier
from scripts import check_iiko_sales_access as access
from utils import iiko_shared_admission as admission

def directory_cards(n):
    return [dict(key="Точка_"+str(x),name="Fixture Point "+str(x),code="A"+str(x)) for x in range(n)]

class MapContract(unittest.TestCase):
    def test_all_18_exact_one_tree_and_no_organization_alias(self):
        cards=[d.card(c) for c in directory_cards(18)]
        nodes=[dict(type="DEPARTMENT",name=c["name"],code=c["code"],iikoUid=str(uuid4()),organizationId=str(uuid4())) for c in cards]
        tree=[{"children":nodes}]
        entries=i.department_map(tree,cards)
        self.assertEqual(len(entries),18);self.assertEqual(sum(x["state"]=="EXACT_DEPARTMENT" for x in entries),18)
        self.assertEqual([x["department"] for x in entries],[x["iikoUid"] for x in nodes])
        self.assertTrue(all("organizationId" not in x for x in entries))
        # Two exact collisions and a mismatched code cannot be guessed.
        nodes[1]["iikoUid"]=nodes[0]["iikoUid"];nodes[2]["code"]="wrong"
        result=i.department_map(tree,cards)
        self.assertEqual(sum(x["state"]=="EXACT_DEPARTMENT" for x in result),15)
        self.assertTrue(all(x["department"] is None for x in result[:3]))

    def test_empty_or_malformed_tree(self):
        cards=[d.card(x) for x in directory_cards(2)]
        self.assertTrue(all(x["department"] is None for x in i.department_map([],cards)))
        for bad in ({"children":[]},[{"children":[42]}],[{"children":"bad"}]):
            with self.assertRaises(Exception):i.department_map(bad,cards)

    def test_directory_export_exact_counts_and_no_guessed_card(self):
        values=dict(active_count=18,active_keys_unique=True,cards=directory_cards(17))
        doc=d.parse(r.enc(values));self.assertEqual(doc["active_count"],18);self.assertEqual(doc["eligible_count"],17);self.assertEqual(doc["unmapped_count"],1)
        self.assertEqual(i.directory(doc,datetime.now(timezone.utc)),doc)
        for bad in [dict(values,active_keys_unique=False),dict(values,cards=values["cards"]+[values["cards"][0]]),
                    dict(values,cards=[dict(values["cards"][0],key="office")]),dict(values,cards=[dict(values["cards"][0],name=" bad")])]:
            with self.assertRaises(Exception):d.parse(r.enc(bad))

    def test_two_read_scope_requires_current_independent_directory_and_no_default(self):
        now=datetime.now(timezone.utc)
        doc=d.parse(r.enc(dict(active_count=18,active_keys_unique=True,cards=directory_cards(18))))
        commit=dict(account=str(uuid4()),new_revision=str(uuid4()))
        scope=dict(version=1,action="CORE_INDEPENDENT_ALL_ELIGIBLE_IDENTITY_TWO_READ_SCOPE_REVIEW",checked_at=now.isoformat(),
            expires_at=(now+timedelta(minutes=8)).isoformat(),account=commit["account"],revision=commit["new_revision"],
            directory_evidence_sha256="1"*64,active_count=18,eligible_count=18,provider_policy_sha256="2"*64,
            old_callers_evidence_sha256="3"*64,legacy_deploy_sha="4"*40,quiet_since=(now-timedelta(hours=2)).isoformat(),
            fence_until=(now+timedelta(hours=1)).isoformat(),provider_ca_path="/fixture/ca.pem",provider_ca_sha256="5"*64,
            provider_ipv4="8.8.8.8",exact_paths=list(i.PATHS),quota_policy_reviewed=True,remaining_capacity_unknown=True,
            independent_directory_verified=True,company_authorized=True,all_known_callers_fenced=True,known_inflight_zero=True,integration_disconnected=True,
            owner_attests_current_known_callers_off=True,historical_remote_stop_verified=True,current_local_container_absence_verified=True,
            fresh_remote_dashboard_verified=False,unknown_external_callers_not_ruled_out=True,residual_risk_requires_native_confirmation=True)
        self.assertEqual(i.scope_proof(scope,commit,doc,"1"*64,now),scope)
        for key,value in (("eligible_count",17),("independent_directory_verified",False),("exact_paths",list(r.FOUR)),
                          ("known_inflight_zero",False),("fresh_remote_dashboard_verified",True),("unknown_external_callers_not_ruled_out",False),("revision",str(uuid4()))):
            with self.assertRaises(Exception):i.scope_proof(dict(scope,**{key:value}),commit,doc,"1"*64,now)
        h.exact_native_answer("1\n")
        for bad in ("\n","01\n","1 \n","2\n"):
            with self.assertRaises(Exception):h.exact_native_answer(bad)
        with patch.object(h.os,"isatty",return_value=False),self.assertRaises(Exception):
            h.approve(r,i,scope,"1"*64,"2"*64)

class IdentityGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):q.Qualification.setUpClass()
    def setUp(self):release.Release.setUp(self)
    def _make_arm(self,write,department):return release.Release._make_arm(self,write,department)
    def sql(self,sql):return release.Release.sql(self,sql)

    def test_release_two_tls_calls_private_map_rehold_exact_eight(self):
        preview=self.sql(r.release_sql(self.commit,review=True))
        self.assertEqual(self.sql(r.inspect_sql(self.commit)),self.before)
        self.assertEqual(self.sql(r.release_sql(self.commit,review=False)),preview)
        arm=self.make_arm();cards=[dict(key=arm.scope.restaurant,name=arm.card.name,code=arm.card.code,digest=arm.scope.mapping)]
        values=dict(q.VALUES)
        with q.local_provider(self.cert,self.key) as p:
            # Actual worker Store and Boundary, only fixture arm/loopback route.
            store=w.Store(arm)
            with store.batch():
                store.preflight();boundary=w.Boundary(arm,store,values)
                try:
                    with qualifier.local_admission(boundary):
                        token=access.report_token(access.iiko_request(boundary,0,values,timeout=15))
                        tree=access.iiko_request(boundary,4,{},token,timeout=15);del token
                        rows=i.department_map(tree,cards);del tree
                        self.assertEqual(rows[0]["department"],q.DEPT)
                        final=store.final()
                finally:admission._TOKENS.clear();boundary.values.clear()
            self.assertEqual(p.calls,list(i.PATHS));self.assertFalse(p.bad_request)
        before=self.sql(r.inspect_sql(self.commit));self.assertEqual(len(before["attempts"]),8);self.assertEqual(before["snapshot"],final)
        self.assertEqual(len(r.check_rows(before["attempts"],self.before["attempts"])),2)
        proxy=SimpleNamespace(current=arm.current,scope=arm.scope,pin=arm.pin,index_pin="1"*64,receipt_sha="2"*64,
            scope_pin="3"*64,release_snapshot=preview["snapshot"],directory_pin="4"*64,state_dir=arm.state_dir,eligible_count=1,active_count=1)
        version,matched=w.stage(proxy,rows,final)
        raw=(self.state/(version+".json")).read_bytes();doc=r.decode(raw)
        self.assertEqual(matched,1);self.assertEqual(doc["format"],i.FORMAT);self.assertFalse(doc["report_access_qualified"])
        self.assertFalse(doc["organization_mapping_qualified"]);self.assertFalse(doc["publication_allowed"])
        self.assertNotIn(b"fixture-token",raw)
        held=self.sql(r.rehold_sql(self.commit));self.assertTrue(held["held"]);self.assertFalse(held["reserved"])
        self.assertEqual(held["attempts"],before["attempts"])
        self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"method WHERE not_before>clock_timestamp()+interval '9 minutes'"),[(2,)])

class ScopeMaterializer(unittest.TestCase):
    def test_owner_historical_remote_and_local_absence_are_distinct(self):
        now=datetime.now(timezone.utc);legacy="a"*40
        doc=d.parse(r.enc(dict(active_count=14,active_keys_unique=True,cards=directory_cards(14))))
        commit=dict(account=str(uuid4()),new_revision=str(uuid4()))
        attest=dict(version=1,action="CORE_OWNER_CURRENT_TWO_READ_IDENTITY_FENCE_REVIEW",owner_attested_at=(now-timedelta(minutes=20)).isoformat(),
           reviewed_at=now.isoformat(),fence_until=(now+timedelta(hours=1)).isoformat(),source_evidence_sha256="b"*64,
           owner_attests_same_logical_company=True,owner_attests_same_new_triplet_as_diagnostics=True,
           owner_attests_current_known_callers_off=True,owner_attests_known_inflight_zero=True,fresh_remote_dashboard_verified=False)
        pol=dict(version=1,action="CORE_OFFICIAL_TWO_READ_IDENTITY_POLICY_REVIEW",checked_at=now.isoformat(),
           official_urls=prep.OFFICIAL_URLS,exact_paths=list(i.PATHS),source_evidence_sha256="c"*64,
           read_only_identity_only=True,quota_policy_reviewed=True,remaining_capacity_unknown=True,
           fresh_provider_portal_verified=False,provider_license_independently_verified=False)
        self.assertEqual(prep.policy(r,pol,now),pol)
        intent=dict(fence_sha256="d"*64,fence=dict(legacy_deploy_sha=legacy,quiet_since=(now-timedelta(hours=2)).isoformat(),
           evidence_sha256="e"*64,independent_fence_reviewed=True,all_known_callers_fenced=True,known_inflight_zero=True,
           integration_disconnected=True,owner_attests_same_logical_company=True,owner_attests_same_new_triplet_as_diagnostics=True))
        ix=dict(intent_sha256="f"*64)
        cap=dict(checked_at=now.isoformat(),ca_sha256="1"*64,local_extra_roots=False)
        dns=dict(checked_at=now.isoformat(),dns_only=True,host="api-ru.iiko.services",port=443,selected_ipv4="8.8.8.8",public_ipv4=["8.8.8.8"])
        args=(r,i,commit,ix,intent,doc,"2"*64,attest,"3"*64,"4"*64,now,legacy,cap,dns,now)
        scope,evidence=prep.assemble(*args)
        self.assertEqual(scope["active_count"],14);self.assertEqual(scope["eligible_count"],14)
        self.assertFalse(scope["fresh_remote_dashboard_verified"]);self.assertTrue(scope["unknown_external_callers_not_ruled_out"])
        self.assertEqual(scope["old_callers_evidence_sha256"],r.sha(r.enc(evidence)))
        self.assertEqual(i.scope_proof(scope,commit,doc,"2"*64,now),scope)
        with self.assertRaises(Exception):prep.owner(r,dict(attest,fresh_remote_dashboard_verified=True),now)
        with self.assertRaises(Exception):prep.policy(r,dict(pol,provider_license_independently_verified=True),now)

    def test_receipt_materializer_reuses_reviewed_sources_no_claim(self):
        now=datetime.now(timezone.utc)
        a,p=prep.make_receipts("a"*64,(now-timedelta(minutes=20)).isoformat(),(now+timedelta(hours=1)).isoformat(),"b"*64,now)
        self.assertEqual(prep.owner(r,a,now),a);self.assertEqual(prep.policy(r,p,now),p)
        self.assertFalse(a["fresh_remote_dashboard_verified"]);self.assertFalse(p["provider_license_independently_verified"])
        self.assertEqual(a["source_evidence_sha256"],"a"*64)
        with self.assertRaises(Exception):prep.make_receipts("a"*64,(now-timedelta(hours=2)).isoformat(),(now+timedelta(hours=1)).isoformat(),"b"*64,now)
