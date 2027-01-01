import copy
import unittest
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
import core_network_revenue_release as r
import core_sales_private_transfer as t

class Transfer(unittest.TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc);now=self.now
        p=lambda b:b*64
        cards=[{"key":str(i),"name":"Restaurant "+str(i),"code":str(i),"digest":r.sha(r.enc([str(i),"Restaurant "+str(i),str(i)]))} for i in range(14)]
        today=now.astimezone(ZoneInfo("Europe/Moscow")).date()
        dates=[(today-timedelta(days=1)).isoformat(),today.isoformat()]
        values=[dict(hour=0,payment="Cash",amount="10.00",hour_checks=None,hour_discount=None,payment_checks=None)]
        days={c["key"]:{d:dict(rows=values,content_sha256=r.sha(r.enc(values))) for d in dates} for c in cards}
        coverage={c["key"]:{d:"PRESENT" for d in dates} for c in cards}
        for c in cards[:6]:
            key=c["key"];days[key].pop(dates[0]);coverage[key][dates[0]]="UNKNOWN_NO_ROWS"
        def attempt(i,method):return dict(digest=r.sha(str(i).encode()),method=method,lane="sales",state="complete",limited_recorded=False)
        prior=[attempt(i,m) for i,m in enumerate([r.AUTH]*7+[r.ORG,r.FOUR[1],r.FOUR[1],r.FOUR[2],r.FOUR[3]])]
        after=prior+[attempt(i+12,m) for i,m in enumerate(r.FOUR)]
        self.files={}
        def put(group,name,data):
            raw=r.enc(data);self.files[group,name]=raw;return r.sha(raw)
        def record(group,name,rows,held,snapshot):
            return put(group,name,dict(held=held,reserved=False,attempts=rows,snapshot=snapshot))
        diagprior=record(t.DIAGNOSTIC,"reheld-result.json",prior,True,p("a"))
        diag=dict(classification="CORE_IDENTITY_DIAGNOSTIC_FALLBACK_STAGED_HELD_OFF",held=True,ledger_stopped=True,
          report_scope_qualified=True,kind="SCOPED_REVENUE_ONLY",provider_calls=4,result_sha256=p("b"),identity_index_sha256=p("c"),reconciliation_index_sha256=p("d"),reheld_result_sha256=diagprior)
        diagpin=put(t.DIAGNOSTIC,"index.json",diag)
        scope=dict(version=1,action="CORE_INDEPENDENT_ALL_ACTIVE_GROUPED_REVENUE_REVIEW",checked_at=(now-timedelta(minutes=20)).isoformat(),expires_at=(now-timedelta(minutes=10)).isoformat(),
          account="fixture",revision="revision",company_authorized=True,independent_directory_verified=True,active_not_office=True,
          diagnostic_index_sha256=diagpin,diagnostic_evidence_sha256=diag["result_sha256"],identity_index_sha256=diag["identity_index_sha256"],identity_evidence_sha256=p("e"),
          active_count=14,cards=cards,current_directory_evidence_sha256=p("f"),exact_paths=list(r.FOUR))
        self.scopepin=put("scope","scope.json",scope)
        approval=dict(checked_at=(now-timedelta(minutes=19)).isoformat(),scope_sha256=self.scopepin,diagnostic_index_sha256=diagpin,phrase="1",max_calls=4,paths=list(r.FOUR),no_retry=True,no_publication=True,residual_unknown_external_callers_accepted=True)
        intent=dict(action="CORE_NETWORK_GROUPED_AFTER_DIAGNOSTIC_RELEASE_NO_RETRY",scope=self.scopepin,index=diagpin,approval=approval,manifest_sha256=p("1"),held_snapshot=p("a"),released_snapshot=p("2"),activation_allowed_only_this_batch=True)
        intentpin=put(t.NETWORK,"intent.json",intent)
        relpin=record(t.NETWORK,"release-result.json",prior,False,p("2"))
        completepin=record(t.NETWORK,"complete-result.json",after,False,p("3"))
        reheldpin=record(t.NETWORK,"reheld-result.json",after,True,p("4"))
        doc=dict(format=r.FORMAT,kind="NETWORK_SCOPED_REVENUE_ONLY",provider_calls=4,report_access_qualified=True,report_scope_qualified=True,publication_allowed=False,metrics_qualified=False,organization_mapping_qualified=False,
          diagnostic_index_sha256=diagpin,identity_index_sha256=diag["identity_index_sha256"],reconciliation_index_sha256=diag["reconciliation_index_sha256"],
          diagnostic_evidence_sha256=diag["result_sha256"],identity_evidence_sha256=scope["identity_evidence_sha256"],scope_receipt_sha256=self.scopepin,account=scope["account"],revision=scope["revision"],
          arm_sha256=intent["manifest_sha256"],release_snapshot_sha256=p("2"),complete_ledger_sha256=p("3"),
          observed_at=(now-timedelta(minutes=18)).isoformat() if now.astimezone(ZoneInfo("Europe/Moscow")).hour>0 else now.isoformat(),
          cards=[dict(c,state="EXACT_PAIR_NO_UID",exact_pair_count=1) for c in cards],days=days,coverage=coverage)
        # Keep test deterministic even around Moscow midnight.
        if now.astimezone(ZoneInfo("Europe/Moscow")).hour==0:
            scope["checked_at"]=now.isoformat();scope["expires_at"]=(now+timedelta(minutes=8)).isoformat()
            self.scopepin=put("scope","scope.json",scope);approval["checked_at"]=now.isoformat();approval["scope_sha256"]=self.scopepin;intent["scope"]=self.scopepin;intentpin=put(t.NETWORK,"intent.json",intent);doc["scope_receipt_sha256"]=self.scopepin
        cpin=r.sha(r.enc(doc));put(t.NETWORK,cpin+".json",doc)
        ix=dict(version=1,classification="CORE_NETWORK_GROUPED_REVENUE_PRIVATE_HELD_OFF",result_sha256=cpin,held=True,ledger_stopped=True,
          report_scope_qualified=True,publication_allowed=False,metrics_qualified=False,organization_mapping_qualified=False,provider_calls=4,kind=doc["kind"],
          diagnostic_index_sha256=doc["diagnostic_index_sha256"],identity_index_sha256=doc["identity_index_sha256"],reconciliation_index_sha256=doc["reconciliation_index_sha256"],
          intent_sha256=intentpin,release_result_sha256=relpin,complete_result_sha256=completepin,reheld_result_sha256=reheldpin,active_count=14,present_point_days=22,unknown_point_days=6)
        self.indexpin=put(t.NETWORK,"index.json",ix)
    def read(self,group,name,digest,maximum):
        raw=self.files[group,name];self.assertEqual(r.sha(raw),digest);self.assertLessEqual(len(raw),maximum);return raw
    def run_verify(self):return t.verify(self.read,self.indexpin,self.scopepin,self.now)
    def test_22_present_six_unknown_preserve_last_good(self):
        out=self.run_verify()
        self.assertEqual((out["active_count"],out["present_point_days"],out["unknown_point_days"],out["ledger_attempts"]),(14,22,6,16))
        self.assertTrue(out["last_good_unchanged"]);self.assertFalse(out["publication_allowed"]);self.assertFalse(out["database_access"]);self.assertEqual(out["provider_calls"],0)
        self.assertNotIn("Restaurant",str(out));self.assertNotIn("10.00",str(out))
    def test_tampered_prior_held(self):
        self.files[t.DIAGNOSTIC,"reheld-result.json"]+=b" "
        with self.assertRaises(Exception):self.run_verify()
    def test_tampered_candidate(self):
        ix=r.decode(self.files[t.NETWORK,"index.json"])
        self.files[t.NETWORK,ix["result_sha256"]+".json"]+=b" "
        with self.assertRaises(Exception):self.run_verify()
    def test_scope_pin_mismatch(self):
        self.scopepin="a"*64
        with self.assertRaises(Exception):self.run_verify()
if __name__=="__main__":unittest.main()
