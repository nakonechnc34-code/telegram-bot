"""Exact old #920 fallback through real closed gate + local TLS; no live provider."""
from datetime import date,timedelta
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import socket
import ssl
import threading
import unittest

import test_qualification as q
import test_core_identity_revenue as prior
import core_identity_diagnostic_release as r
import core_identity_diagnostic_worker as w
import core_identity_map_diagnostics as diag
from utils import iiko_sales
import qualifier

@contextmanager
def local_provider(cert,key,mode):
    calls=[];bad=[]
    name="Organization";code="Organization.Code"
    cols=[x for x in q.old.COLUMNS if x["name"]!=q.old.DID]+[
        dict(name=name,displayName="Department",canGroup=True,canFilter=True),
        dict(name=code,displayName="Department code",canGroup=True,canFilter=True)]
    if mode in ("no_code","no_code_duplicate_name"):cols=[x for x in cols if x["name"]!=code]
    if mode=="bad_uid_echo":cols.append(dict(name=q.old.DID,displayName="Department ID",canGroup=True,canFilter=False))
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            status=200
            try:
                calls.append(self.path);body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path==r.FOUR[0]:
                    assert body==q.VALUES;result={"token":"fixture-token"}
                else:
                    assert self.headers["Authorization"]=="Bearer fixture-token"
                    if self.path==r.FOUR[1]:
                        assert body=={};result=[{"children":[{"type":"DEPARTMENT","name":"Fixture Point",
                            "code":"WRONG" if mode=="mismatch" else "A1","organizationId":"not-used"}]}]
                        if mode=="no_code_duplicate_name":result[0]["children"].append(dict(type="DEPARTMENT",name="fixture point",code="A2"))
                        if mode=="bad_uid_echo":result[0]["children"][0]["iikoUid"]=q.DEPT
                    elif self.path==r.FOUR[2]:
                        assert body=={"reportType":"SALES"};result=cols
                    elif self.path==r.FOUR[3]:
                        groups=[q.old.DAY,name]+([] if mode=="no_code" else [code])+([q.old.DID] if mode=="bad_uid_echo" else [])+[q.old.HOUR,q.old.PAY]
                        assert body["groupByRowFields"]==groups
                        assert body["aggregateFields"]==[q.old.NET] and body["reportType"]=="SALES" and body["buildSummary"] is False
                        filters=body["filters"];assert filters[1:]==[dict(name=name,filterType="IncludeValues",values=["Fixture Point"])]+([] if mode=="no_code" else [dict(name=code,filterType="IncludeValues",values=["A1"])])
                        first=date.fromisoformat(filters[0]["from"]);end=date.fromisoformat(filters[0]["to"])
                        assert end-first==timedelta(days=2)
                        result={"data":[{q.old.DAY:d.isoformat(),name:"Fixture Point",q.old.HOUR:12,q.old.PAY:"Synthetic cash",q.old.NET:123.4,
                            **({} if mode=="no_code" else {code:"BAD" if mode=="bad_echo" else "A1"}),
                            **({q.old.DID:"22222222-2222-4222-8222-222222222222"} if mode=="bad_uid_echo" else {})} for d in (first,first+timedelta(days=1))]}
                    else:raise ValueError
            except Exception:
                bad.append(True);status=400;result={}
            raw=json.dumps(result).encode();self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
    srv=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key);srv.socket=tls.wrap_socket(srv.socket,server_side=True)
    thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
    original=socket.create_connection
    def connect(address,*args,**kwargs):
        assert address==("api-ru.iiko.services",443)
        return original(("127.0.0.1",srv.server_port),*args,**kwargs)
    try:yield calls,bad,connect
    finally:srv.shutdown();srv.server_close();thread.join(3)

class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):q.Qualification.setUpClass()
    def setUp(self):prior.Release.setUp(self)
    def _make_arm(self,write,department):return prior.Release._make_arm(self,write,department)
    def sql(self,sql):return prior.Release.sql(self,sql)
    def run_case(self,mode,wanted,count):
        self.sql(r.release_sql(self.commit,review=False));arm=self.make_arm();base=arm.base
        card=dict(key=base.scope.restaurant,name=base.card.name,code=base.card.code,digest=base.scope.mapping)
        class View:
            def __getattr__(self,k):
                extra=dict(prior_rows=arm.prior_rows,applied_snapshot=arm.applied_snapshot,release_snapshot=arm.applied_snapshot,
                    index_pin="1"*64,identity_index_pin="2"*64,receipt_sha="3"*64,scope_pin="4"*64,
                    identity_evidence_pin="5"*64,cards=(card,),department=None)
                return extra[k] if k in extra else getattr(base,k)
        a=View();store=w.Store(a);values=dict(q.VALUES)
        qualifier.check_env();qualifier.secure_local(a)
        with local_provider(self.cert,self.key,mode) as (calls,bad,connect):
            with store.batch():
                store.preflight();checked,days,kind,final,actual=w.collect(a,store,values,connect)
                self.assertEqual((kind,actual),(wanted,count))
                sha=w.stage(a,checked,days,kind,final,actual)
            self.assertEqual(calls,list(r.FOUR[:count]));self.assertFalse(bad)
        raw=(self.state/(sha+".json")).read_bytes();doc=r.decode(raw)
        self.assertEqual(doc["format"],diag.FORMAT);self.assertFalse(doc["publication_allowed"])
        self.assertNotIn(b"fixture-token",raw);self.assertNotIn(b"not-used",raw)
        completed=self.sql(r.inspect_sql(self.commit))
        self.assertEqual(r.completion_kind(completed["attempts"],self.before["attempts"],doc["report_access_qualified"],doc["days"],[str(x) for x in a.days]),wanted)
        self.assertEqual(completed["snapshot"],final)
        after=self.sql(r.rehold_sql(self.commit));self.assertTrue(after["held"]);self.assertEqual(after["attempts"],completed["attempts"])
        self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"method WHERE not_before>clock_timestamp()+interval '9 minutes'"),[(count,)])
        return doc
    def test_exact_old_name_code_fallback_four(self):
        doc=self.run_case("ok","SCOPED_REVENUE_ONLY",4)
        self.assertEqual(doc["selected"]["state"],"EXACT_PAIR_NO_UID")
        self.assertEqual(doc["metadata_diagnostics"]["scope_mode"],"EXACT_NAME_AND_CODE_ECHO")
        self.assertTrue(doc["report_access_qualified"]);self.assertFalse(doc["metrics_qualified"])
        self.assertEqual(doc["tree_diagnostics"]["cards_unique_exact_pair"],1)
        self.assertEqual(doc["tree_diagnostics"]["department_missing_iikoUid"],1)
        self.assertTrue(all(x["rows"][0]["amount"]=="123.40" for x in doc["days"].values()))
    def test_no_pair_two_and_rehold(self):
        doc=self.run_case("mismatch","TREE_DIAGNOSTIC_ONLY",2)
        self.assertEqual(doc["selected"]["state"],"HOLD_NO_EXACT_PAIR")
        self.assertEqual(doc["tree_diagnostics"]["cards_exact_name_present"],1)
        self.assertEqual(doc["tree_diagnostics"]["cards_exact_pair_present"],0)
        self.assertEqual(doc["days"],{})
    def test_old_unique_name_fallback_when_code_unavailable(self):
        doc=self.run_case("no_code","SCOPED_REVENUE_ONLY",4)
        self.assertEqual(doc["metadata_diagnostics"]["scope_mode"],"EXACT_UNIQUE_NAME_ECHO")
        self.assertTrue(doc["selected"]["unique_name"])
        self.assertTrue(doc["report_access_qualified"])
    def test_missing_code_and_name_collision_holds_before_olap(self):
        doc=self.run_case("no_code_duplicate_name","METADATA_DIAGNOSTIC_ONLY",3)
        self.assertEqual(doc["metadata_diagnostics"]["scope_mode"],"HOLD_METADATA")
        self.assertFalse(doc["selected"]["unique_name"]);self.assertEqual(doc["days"],{})
    def test_known_uid_echo_mismatch_holds_even_exact_name_code(self):
        doc=self.run_case("bad_uid_echo","REPORT_DIAGNOSTIC_ONLY",4)
        self.assertEqual(doc["selected"]["state"],"EXACT_PAIR_UID")
        self.assertFalse(doc["report_access_qualified"]);self.assertEqual(doc["days"],{})
    def test_bad_echo_never_publishes(self):
        doc=self.run_case("bad_echo","REPORT_DIAGNOSTIC_ONLY",4)
        self.assertFalse(doc["report_access_qualified"]);self.assertEqual(doc["days"],{})

class Diagnostics(unittest.TestCase):
    def test_schema_counts_distinguish_missing_uid_name_and_numeric_code(self):
        cards=[]
        for n in range(1,4):
            card=dict(key="Point_"+str(n),name="Fixture "+str(n),code=str(n))
            card["digest"]=r.sha(r.enc([card["key"],card["name"],card["code"]]));cards.append(card)
        tree=[{"children":[{"type":"DEPARTMENT","name":"Fixture 1","code":"1"},
                           {"type":"DEPARTMENT","name":"fixture 2","code":"2","iikoUid":"invalid"},
                           {"type":"DEPARTMENT","name":"Fixture 3","code":3,"organizationId":"not-used"}]}]
        counts,rows=diag.diagnose_tree(tree,cards)
        self.assertEqual(counts["cards_unique_exact_pair"],1);self.assertEqual(counts["cards_EXACT_PAIR_NO_UID"],1)
        self.assertEqual(counts["cards_casefold_name_only_diagnostic"],1);self.assertEqual(counts["cards_numeric_code_only_diagnostic"],1)
        self.assertEqual(counts["department_invalid_iikoUid"],1);self.assertEqual(counts["department_has_organizationId"],1)
        self.assertEqual([x["state"] for x in rows],["EXACT_PAIR_NO_UID","HOLD_NO_EXACT_PAIR","HOLD_NO_EXACT_PAIR"])
        self.assertNotIn("not-used",r.enc(rows).decode())
