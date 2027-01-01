"""Closed actual PG17.12 Unix gate and live loopback TLS grouped fallback."""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone,date
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import copy
import json
import socket
import ssl
import threading
import unittest
from uuid import uuid4

import test_core_identity_revenue as old
import test_qualification as q
import core_network_revenue_release as r
import core_network_revenue_worker as w
import core_network_revenue_host as host
from utils import iiko_sales as sales

def row(i,method,state="complete"):
    return dict(digest=r.sha(str(i).encode()),method=method,lane="sales",state=state,limited_recorded=False)
def twelve():
    return [row(i,r.AUTH,"uncertain" if i==1 else "complete") for i in range(5)]+[row(5,r.ORG)]+[row(6,r.AUTH),row(7,r.FOUR[1])]+[row(i+8,p) for i,p in enumerate(r.FOUR)]
def card(i):
    c=dict(key="Point_"+str(i),name="Fixture "+str(i),code="R"+str(i))
    c["digest"]=r.sha(r.enc([c["key"],c["name"],c["code"]]));return c

@contextmanager
def local_group(cert,key,cards,mode="full"):
    calls=[];bad=[]
    name,code,hour,pay="Department","Department.Code","Fixture.Hour","Fixture.Pay"
    cols=[dict(name=sales.DAY_FIELD,displayName="Date",canFilter=True,canGroup=True),
          dict(name=name,displayName="Department",canFilter=True,canGroup=True),
          dict(name=code,displayName="Department code",canFilter=True,canGroup=True),
          dict(name=sales.NET_FIELD,displayName="Revenue",canAggregate=True),
          dict(name=hour,displayName="Opening hour",canGroup=True),dict(name=pay,displayName="Payment method",canGroup=True)]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            status=200
            try:
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append(self.path)
                if self.path==r.FOUR[0]:
                    assert payload==q.VALUES;result={"token":"fixture-token"}
                else:
                    assert self.headers["Authorization"]=="Bearer fixture-token"
                    if self.path==r.FOUR[1]:
                        assert payload=={}
                        nodes=[dict(type="DEPARTMENT",name=c["name"],code=c["code"]) for c in cards]
                        if mode=="cross":nodes.append(dict(type="DEPARTMENT",name=cards[0]["name"],code=cards[1]["code"]))
                        result=[{"children":nodes}]
                    elif self.path==r.FOUR[2]:
                        assert payload=={"reportType":"SALES"};result=cols
                    elif self.path==r.FOUR[3]:
                        assert payload["reportType"]=="SALES" and payload["buildSummary"] is False
                        assert payload["groupByRowFields"]==[sales.DAY_FIELD,name,code,hour,pay]
                        assert payload["aggregateFields"]==[sales.NET_FIELD]
                        f=payload["filters"];assert len(f)==3
                        assert f[1]==dict(name=name,filterType="IncludeValues",values=sorted(c["name"] for c in cards))
                        assert f[2]==dict(name=code,filterType="IncludeValues",values=sorted(c["code"] for c in cards))
                        start=date.fromisoformat(f[0]["from"]);end=date.fromisoformat(f[0]["to"])
                        assert end-start==timedelta(days=2)
                        result={"data":[]}
                        for j,c in enumerate(cards):
                            for i in (0,1):
                                if mode=="partial" and j==0 and i==1:continue
                                result["data"].append({sales.DAY_FIELD:(start+timedelta(days=i)).isoformat(),name:c["name"],code:c["code"],hour:12,pay:"Cash",sales.NET_FIELD:123.40})
                        if mode=="wrong_echo":result["data"][0][code]="not-authorized"
                        if mode=="limited":status=429;result={}
                    else:raise ValueError
            except Exception:
                bad.append(True);status=400;result={}
            data=json.dumps(result).encode();self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)))
            if status==429:self.send_header("Retry-After","1800")
            self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
    server.socket=tls.wrap_socket(server.socket,server_side=True)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    original=socket.create_connection
    def connect(address,*args,**kwargs):
        assert address==("api-ru.iiko.services",443)
        return original(("127.0.0.1",server.server_port),*args,**kwargs)
    try:yield calls,bad,connect
    finally:server.shutdown();server.server_close();thread.join(3)

class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):q.Qualification.setUpClass()
    def setUp(self):
        old.Release.setUp(self)
        for p in r.FOUR:
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
                    (self.account,str(uuid4()),str(uuid4()),p))
        self.before=self.sql(r.inspect_sql(self.commit));self.commit["after_snapshot_sha256"]=self.before["snapshot"]
        anchor=dict(key=self.card.restaurant_key,name=self.card.name,code=self.card.code)
        anchor["digest"]=r.sha(r.enc([anchor["key"],anchor["name"],anchor["code"]]))
        self.cards=[anchor]+[card(i) for i in range(1,14)]
    def _make_arm(self,write,department):return old.Release._make_arm(self,write,department)
    def sql(self,sql):return old.Release.sql(self,sql)
    def run_group(self,mode):
        r.check_rows(self.before["attempts"]);review=self.sql(r.release_sql(self.commit,review=True))
        self.assertEqual(self.sql(r.inspect_sql(self.commit)),self.before)
        self.assertEqual(self.sql(r.release_sql(self.commit,review=False)),review)
        prior=self.make_arm();base=prior.base
        class View:
            def __getattr__(this,k):
                extra={"prior_rows":prior.prior_rows,"applied_snapshot":prior.applied_snapshot,
                    "release_snapshot":prior.applied_snapshot,"cards":tuple(self.cards),"department":None,
                    "index_pin":"1"*64,"identity_index_pin":"2"*64,"identity_evidence_pin":"3"*64,
                    "diagnostic_index_pin":"4"*64,"diagnostic_evidence_pin":"5"*64,
                    "receipt_sha":"6"*64,"scope_pin":"7"*64}
                if k in extra:return extra[k]
                return getattr(base,k)
        a=View();store=w.Store(a)
        with store.batch():
            store.preflight()
            with local_group(self.cert,self.key,self.cards,mode) as (calls,bad,connect):
                checked,days,coverage,kind,final,count=w.collect(a,store,dict(q.VALUES),connect)
                self.assertEqual(calls,list(r.FOUR[:count]));self.assertFalse(bad)
                version=w.stage(a,checked,days,coverage,kind,final,count)
        doc=r.decode((self.state/(version+".json")).read_bytes())
        complete=self.sql(r.inspect_sql(self.commit))
        self.assertEqual(r.completion_kind(complete["attempts"],self.before["attempts"],doc["report_access_qualified"],doc["days"],[d.isoformat() for d in a.days],doc["coverage"],self.cards),kind)
        reheld=self.sql(r.rehold_sql(self.commit));self.assertTrue(reheld["held"]);self.assertFalse(reheld["reserved"])
        self.assertEqual(reheld["attempts"],complete["attempts"])
        return doc,count
    def test_exact_14_grouped_two_dates(self):
        doc,count=self.run_group("full");self.assertEqual(count,4)
        self.assertEqual(doc["kind"],"NETWORK_SCOPED_REVENUE_ONLY")
        self.assertEqual(sum(v=="PRESENT" for ds in doc["coverage"].values() for v in ds.values()),28)
        self.assertEqual(doc["metadata_diagnostics"]["scope_mode"],"EXACT_NAME_AND_CODE_ECHO")
        self.assertFalse(doc["publication_allowed"]);self.assertFalse(doc["metrics_qualified"])
        self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"method WHERE not_before>clock_timestamp()+interval '9 minutes'"),[(4,)])
    def test_partial_coverage_unknown_no_zero(self):
        doc,count=self.run_group("partial");self.assertEqual(count,4)
        self.assertEqual(sum(v=="UNKNOWN_NO_ROWS" for ds in doc["coverage"].values() for v in ds.values()),1)
        self.assertEqual(sum(len(x) for x in doc["days"].values()),27)
    def test_cross_product_no_olap(self):
        doc,count=self.run_group("cross");self.assertEqual(count,3)
        self.assertEqual(doc["kind"],"METADATA_DIAGNOSTIC_ONLY");self.assertEqual(doc["days"],{});self.assertEqual(doc["coverage"],{})
    def test_wrong_report_echo_no_data(self):
        doc,count=self.run_group("wrong_echo");self.assertEqual(count,4);self.assertEqual(doc["kind"],"REPORT_DIAGNOSTIC_ONLY")
        self.assertEqual(doc["days"],{});self.assertEqual(doc["coverage"],{})
    def test_cooldown_not_shortened(self):
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '600 seconds' WHERE bucket='olap'")
        self.commit["after_snapshot_sha256"]=self.sql(r.inspect_sql(self.commit))["snapshot"]
        with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))
        self.assertTrue(self.sql(r.inspect_sql(self.commit))["held"])

class Contract(unittest.TestCase):
    def test_prior12_prefix_and_scope(self):
        from datetime import timezone
        prior=twelve()
        for k,wanted in [(2,"TREE_DIAGNOSTIC_ONLY"),(3,"METADATA_DIAGNOSTIC_ONLY"),(4,"REPORT_DIAGNOSTIC_ONLY")]:
            new=prior+[row(i+12,p) for i,p in enumerate(r.FOUR[:k])]
            self.assertEqual(r.completion_kind(new,prior,False,{},[],{},[]),wanted)
        # Existing attempt mutation and skipped method cannot masquerade as an exact prefix.
        changed=copy.deepcopy(prior);changed[0]["state"]="uncertain"
        with self.assertRaises(Exception):r.complete_prefix(changed+[row(12,r.AUTH),row(13,r.FOUR[1])],prior)
        with self.assertRaises(Exception):r.complete_prefix(prior+[row(12,r.AUTH),row(13,r.FOUR[2])],prior)
        with self.assertRaises(Exception):host.exact_native_answer("\n")

    def test_exact_prior_diagnostic_chain_and_network_scope(self):
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from zoneinfo import ZoneInfo
        now=datetime.now(timezone.utc);cards=[card(i) for i in range(1,15)]
        identity=dict(active_count=14,eligible_count=14,observed_at=(now-timedelta(minutes=11)).isoformat(),directory_evidence_sha256="1"*64,
            cards=[dict(c,department=None,state="HOLD_NO_EXACT_DEPARTMENT") for c in cards])
        commit=dict(account=str(uuid4()),new_revision=str(uuid4()),identity_index_sha256="2"*64,identity_result_sha256="3"*64,
            identity_map=identity,after_snapshot_sha256="4"*64,after={"attempts":twelve()[:8]})
        identity_ix=dict(reconciliation_index_sha256="5"*64,commit_result_sha256="6"*64)
        entries=[dict(c,department=None,state="EXACT_PAIR_NO_UID",unique_name=True,exact_name_count=1,exact_code_count=1,exact_pair_count=1) for c in cards]
        today=now.astimezone(ZoneInfo("Europe/Moscow")).date()
        dates=[(today-timedelta(days=1)).isoformat(),today.isoformat()]
        value=[dict(hour=12,payment="Cash",amount="1.00",hour_checks=None,hour_discount=None,payment_checks=None)]
        days={d:dict(rows=value,content_sha256=r.sha(r.enc(value))) for d in dates}
        result=dict(format="CORE_DIAGNOSTIC_FALLBACK_PRIVATE_V1_NOT_PUBLISHABLE",account=commit["account"],revision=commit["new_revision"],
            restaurant=cards[0]["key"],mapping=cards[0]["digest"],department=None,identity_index_sha256=commit["identity_index_sha256"],
            identity_evidence_sha256=commit["identity_result_sha256"],arm_sha256="7"*64,reconciliation_index_sha256=identity_ix["reconciliation_index_sha256"],
            commit_receipt_sha256=identity_ix["commit_result_sha256"],scope_receipt_sha256="8"*64,release_snapshot_sha256="9"*64,complete_ledger_sha256="a"*64,
            observed_at=now.isoformat(),kind="SCOPED_REVENUE_ONLY",provider_calls=4,tree_diagnostics={},cards=entries,selected=entries[0],
            metadata_diagnostics=dict(scope_mode="EXACT_NAME_AND_CODE_ECHO",day_can_group_filter=True,net_can_aggregate=True),
            report_access_qualified=True,report_scope_qualified=True,organization_mapping_qualified=False,metrics_qualified=False,publication_allowed=False,days=days)
        approval=dict(checked_at=(now-timedelta(seconds=2)).isoformat(),scope_sha256=result["scope_receipt_sha256"],
            identity_index_sha256=commit["identity_index_sha256"],phrase="1",max_calls=4,paths=list(r.FOUR),no_retry=True,no_publication=True,residual_unknown_external_callers_accepted=True)
        intent=dict(version=1,action="CORE_ONE_DIAGNOSTIC_FALLBACK_AFTER_IDENTITY_RELEASE_NO_RETRY",scope=result["scope_receipt_sha256"],index=commit["identity_index_sha256"],
            manifest_sha256=result["arm_sha256"],identity_evidence_sha256=result["identity_evidence_sha256"],approval=approval,held_snapshot=commit["after_snapshot_sha256"],
            released_snapshot=result["release_snapshot_sha256"],release_sql_sha256="b"*64,activation_allowed_only_this_batch=True)
        release=dict(snapshot=result["release_snapshot_sha256"],attempts=twelve()[:8],held=False,reserved=False)
        complete=dict(same=True,snapshot=result["complete_ledger_sha256"],attempts=twelve(),held=False,reserved=False)
        reheld=dict(snapshot="c"*64,attempts=twelve(),held=True,reserved=False)
        files={}
        def put(name,data):files[name]=r.enc(data);return r.sha(files[name])
        version=r.sha(r.enc(result));put(version+".json",result)
        index=dict(version=1,classification="CORE_IDENTITY_DIAGNOSTIC_FALLBACK_STAGED_HELD_OFF",intent_sha256=put("intent.json",intent),result_sha256=version,
            identity_index_sha256=commit["identity_index_sha256"],reconciliation_index_sha256=identity_ix["reconciliation_index_sha256"],release_result_sha256=put("release-result.json",release),
            complete_result_sha256=put("complete-result.json",complete),reheld_result_sha256=put("reheld-result.json",reheld),held=True,ledger_stopped=True,
            provider_calls=4,publication_allowed=False,kind="SCOPED_REVENUE_ONLY",report_scope_qualified=True,metrics_qualified=False,organization_mapping_qualified=False)
        pin=put("index.json",index)
        def private(path,digest,**kwargs):raw=files[path.name];r.need(r.sha(raw)==digest);return raw
        b=SimpleNamespace(folder=lambda p,root:p,private=private)
        with patch.object(r,"identity_chain",return_value=(identity_ix,commit,{},Path("/fixture/credentials.json"))):
            ix,effective,_,_=r.receipt_chain(b,Path("/fixture"),pin)
        self.assertEqual(effective["after"]["attempts"],twelve())
        self.assertEqual(effective["after_snapshot_sha256"],reheld["snapshot"])
        scope=dict(version=1,action="CORE_INDEPENDENT_ALL_ACTIVE_GROUPED_REVENUE_REVIEW",checked_at=now.isoformat(),expires_at=(now+timedelta(minutes=8)).isoformat(),
            account=commit["account"],revision=commit["new_revision"],card=cards[0],department=None,cards=cards,active_count=14,
            identity_index_sha256=commit["identity_index_sha256"],identity_evidence_sha256=commit["identity_result_sha256"],diagnostic_index_sha256=pin,diagnostic_evidence_sha256=version,
            directory_evidence_sha256=identity["directory_evidence_sha256"],current_directory_evidence_sha256="d"*64,provider_policy_sha256="e"*64,old_callers_evidence_sha256="f"*64,
            legacy_deploy_sha="1"*40,quiet_since=(now-timedelta(hours=2)).isoformat(),fence_until=(now+timedelta(hours=1)).isoformat(),
            provider_ca_path="/fixture/ca.pem",provider_ca_sha256="1"*64,provider_ipv4="8.8.8.8",quota_policy_reviewed=True,remaining_capacity_unknown=True,
            exact_paths=list(r.FOUR),independent_directory_verified=True,independent_department_verified=False,active_not_office=True,company_authorized=True,
            all_known_callers_fenced=True,known_inflight_zero=True,integration_disconnected=True,owner_attests_current_known_callers_off=True,
            historical_remote_stop_verified=True,current_local_container_absence_verified=True,fresh_remote_dashboard_verified=True,
            fresh_remote_dashboard_evidence_sha256="2"*64,fresh_remote_dashboard_checked_at=now.isoformat(),
            unknown_external_callers_not_ruled_out=True,residual_risk_requires_native_confirmation=True)
        self.assertEqual(r.scope_proof(scope,effective,now),scope)
        with self.assertRaises(Exception):r.scope_proof(dict(scope,active_count=18),effective,now)
        with self.assertRaises(Exception):r.scope_proof(dict(scope,cards=cards[:-1]),effective,now)

class Projection(unittest.TestCase):
    def test_partial_does_not_create_company_total_or_live(self):
        import core_network_sales_projection as p
        from zoneinfo import ZoneInfo
        now=datetime.now(timezone.utc);today=now.astimezone(ZoneInfo("Europe/Moscow")).date()
        dates=[(today-timedelta(days=1)).isoformat(),today.isoformat()]
        cards=[card(i) for i in range(1,15)];entries=[dict(c,state="EXACT_PAIR_NO_UID",exact_pair_count=1) for c in cards]
        value=[dict(hour=0,payment="Cash",amount="10.00",hour_checks=None,hour_discount=None,payment_checks=None)]
        days={c["key"]:{d:dict(rows=value,content_sha256=r.sha(r.enc(value))) for d in dates} for c in cards}
        coverage={c["key"]:{d:"PRESENT" for d in dates} for c in cards}
        key=cards[0]["key"];days[key].pop(dates[0]);coverage[key][dates[0]]="UNKNOWN_NO_ROWS"
        doc=dict(format=r.FORMAT,kind="NETWORK_SCOPED_REVENUE_ONLY",provider_calls=4,report_access_qualified=True,
            report_scope_qualified=True,publication_allowed=False,metrics_qualified=False,organization_mapping_qualified=False,
            diagnostic_index_sha256="1"*64,identity_index_sha256="2"*64,reconciliation_index_sha256="3"*64,
            observed_at=now.isoformat(),cards=entries,days=days,coverage=coverage)
        raw=r.enc(doc);pin=r.sha(raw)
        ix=dict(classification="CORE_NETWORK_GROUPED_REVENUE_PRIVATE_HELD_OFF",result_sha256=pin,held=True,ledger_stopped=True,
            report_scope_qualified=True,publication_allowed=False,metrics_qualified=False,organization_mapping_qualified=False,
            provider_calls=4,kind=doc["kind"],diagnostic_index_sha256=doc["diagnostic_index_sha256"],
            identity_index_sha256=doc["identity_index_sha256"],reconciliation_index_sha256=doc["reconciliation_index_sha256"],
            active_count=14,present_point_days=27,unknown_point_days=1)
        ixraw=r.enc(ix);ixpin=r.sha(ixraw);keys=[c["key"] for c in cards]
        result=p.map_private(raw,pin,ixraw,ixpin,approved_cards=cards,authorized_keys=keys,requested_keys=keys,channel_mapping={"Cash":"Касса"},now=now)
        self.assertFalse(result["publication_allowed"]);self.assertFalse(result["current_reader_compatible"])
        self.assertIsNone(result["days"][0]["preview_total"]);self.assertEqual(result["days"][0]["present_count"],13)
        self.assertEqual(result["days"][1]["preview_total"]["turnover"],"140.00")
        self.assertIsNone(result["days"][1]["live"]);self.assertIsNone(result["days"][1]["preview_total"]["checks"])
        with self.assertRaises(Exception):p.map_private(raw,pin,ixraw,ixpin,approved_cards=cards,authorized_keys=keys[1:],requested_keys=keys,channel_mapping={},now=now)
        with self.assertRaises(Exception):p.map_private(raw,"a"*64,ixraw,ixpin,approved_cards=cards,authorized_keys=keys,requested_keys=keys,channel_mapping={},now=now)
