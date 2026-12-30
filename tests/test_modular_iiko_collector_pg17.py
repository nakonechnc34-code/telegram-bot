"""Actual local HTTP + prior production-normalizer + actual durable GateCore.
No route can contact outside loopback, no credentials except synthetic constants.
"""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta, date
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
from urllib.request import build_opener, ProxyHandler, Request
from urllib.parse import urlsplit
from uuid import uuid4

from scripts import check_iiko_sales_access as access
from utils import iiko_sales, iiko_shared_admission as admission
from utils.iiko_shared_admission_core import Authority, GateCore, METHODS
from utils.modular_iiko_kernel import Kernel, Scope
from utils.modular_iiko_collector import (FixtureProof,mapping_digest,run_fixture_once,ENABLE)
from test_modular_iiko_kernel_pg17 import admin, writer, sales, query, SCHEMA

ENV={ENABLE:"1","WOKKER_MODULAR_IIKO_COLLECTOR_FIXTURE":"1",
     "WOKKER_IIKO_SHARED_ADMISSION_ENABLED":"1","IIKO_CLOUD_APP_ID":"fixture-app",
     "IIKO_CLOUD_CLIENT_SECRET":"fixture-secret","IIKO_CLOUD_API_KEY":"fixture-key"}
AUTH, META, OLAP, TREE=(access.CHECKS[i][0] for i in (0,2,3,4))
DEPT="11111111-2222-4333-8444-555555555555"
DAY=iiko_sales.DAY_FIELD
NET=iiko_sales.NET_FIELD
DID=iiko_sales.DEPARTMENT_ID
HOUR="OpenHour"
PAY="Payment"
CHECKS="ReceiptCount"
DISCOUNT="DiscountSum"
COLUMNS=[
    dict(name=DAY,displayName="Date",canFilter=True,canGroup=True),
    dict(name=DID,displayName="Department ID",canFilter=True,canGroup=True),
    dict(name=NET,displayName="Revenue",canAggregate=True),
    dict(name=HOUR,displayName="Opening hour",canGroup=True),
    dict(name=PAY,displayName="Payment method",canGroup=True),
    dict(name=CHECKS,displayName="Receipt count",canAggregate=True),
    dict(name=DISCOUNT,displayName="Discount sum",canAggregate=True),
]


class FixtureStore:
    limits=(0,0,20,100)
    @contextmanager
    def transaction(self):
        conn=writer()
        try:
            with conn,conn.cursor() as cur:
                yield cur
        finally:
            conn.close()


class LocalProvider:
    def __init__(self):
        self.calls=[]
        self.mode="ok"
        self.bad_request=False
        parent=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                status=200
                try:
                    path=self.path
                    raw=self.rfile.read(int(self.headers["Content-Length"]))
                    body=json.loads(raw)
                    parent.calls.append(path)
                    if path==AUTH:
                        assert body=={"appId":"fixture-app","clientSecret":"fixture-secret","apiKey":"fixture-key"}
                        result={"token":"fixture-token"}
                    else:
                        assert self.headers["Authorization"]=="Bearer fixture-token"
                        if path==TREE:
                            assert body=={}
                            result=[{"children":[{"type":"DEPARTMENT","name":"Fixture Point",
                                                 "code":"A1","iikoUid":DEPT}]}]
                        elif path==META:
                            assert body=={"reportType":"SALES"}
                            result=COLUMNS
                            if parent.mode=="meta503":status=503
                        elif path==OLAP:
                            assert body["reportType"]=="SALES" and body["buildSummary"] is False
                            filt=body["filters"]
                            assert len(filt)==2 and filt[1]==dict(name=DID,filterType="IncludeValues",values=[DEPT])
                            first=date.fromisoformat(filt[0]["from"])
                            end=date.fromisoformat(filt[0]["to"])
                            assert end-first==timedelta(days=2)
                            assert filt[0]["includeLow"] is True and filt[0]["includeHigh"] is False
                            groups=body["groupByRowFields"]
                            metrics=body["aggregateFields"]
                            assert groups in ([DAY,DID,HOUR,PAY],[DAY,DID,HOUR])
                            assert metrics in ([NET],[NET,CHECKS,DISCOUNT],[NET,CHECKS])
                            result={"data":[]}
                            for day in (first,first+timedelta(days=1)):
                                if parent.mode=="partial" and day!=first:
                                    continue
                                base={DAY:day.isoformat(),DID:DEPT,HOUR:12}
                                if parent.mode=="wrong_scope":
                                    base[DID]="22222222-2222-4222-8222-222222222222"
                                if PAY in groups:
                                    for method,amount,checks in (("Synthetic cash",103.4,2),("Synthetic card",20,1)):
                                        row=dict(base,**{PAY:method,NET:amount})
                                        if CHECKS in metrics:row[CHECKS]=checks
                                        result["data"].append(row)
                                else:
                                    result["data"].append(dict(base,**{NET:123.4,CHECKS:3,
                                                                      DISCOUNT:4.5}))
                            if parent.mode=="limited":
                                status=429
                                result={}
                            if parent.mode=="optional_bad" and PAY not in groups:
                                result["data"][0][NET]=999
                        else:
                            raise ValueError
                except Exception:
                    parent.bad_request=True
                    status=400
                    result={}
                data=json.dumps(result).encode()
                self.send_response(status)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)))
                if status==429:self.send_header("Retry-After","1800")
                self.end_headers()
                self.wfile.write(data)
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.opener=build_opener(ProxyHandler({}),access.NoRedirect())

    def open(self,request,*,timeout):
        path=urlsplit(request.full_url).path
        if request.full_url!=access.ORIGIN+path or path not in (AUTH,META,OLAP,TREE):
            raise AssertionError("not exact synthetic read path")
        url="http://127.0.0.1:"+str(self.server.server_port)+path
        safe=Request(url,request.data,dict(request.header_items()),method="POST")
        return self.opener.open(safe,timeout=timeout)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)


@unittest.skipUnless(os.getenv("WOKKER_IIKO_KERNEL_PG17_FIXTURE")=="1","isolated PG17 only")
class Collector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        query(admin,Path("tests/fixtures/modular_iiko_kernel_pg17.sql").read_text())
        query(admin,Path("tests/fixtures/modular_iiko_collector_gate_pg17.sql").read_text())

    def setUp(self):
        query(admin,"TRUNCATE "+",".join(SCHEMA+x for x in ("publication","snapshot","plan","account")))
        query(admin,"TRUNCATE public.iiko_shared_fixture_account,public.iiko_shared_fixture_method,public.iiko_shared_fixture_attempt")
        self.card=iiko_sales.RestaurantCard("fixture_a","Fixture Point","A1")
        self.scope=Scope(uuid4(),uuid4(),self.card.restaurant_key,mapping_digest(self.card))
        self.a=Authority(self.scope.account,self.scope.revision,True,True,True)
        a,r=str(self.scope.account),str(self.scope.revision)
        query(admin,"INSERT INTO "+SCHEMA+"account(account,revision,active) VALUES (%s,%s,true)",(a,r))
        query(admin,"INSERT INTO "+SCHEMA+"plan(account,revision,restaurant,mapping,active) VALUES (%s,%s,%s,%s,true)",
              (a,r,self.scope.restaurant,self.scope.mapping))
        query(admin,"INSERT INTO public.iiko_shared_fixture_account(account,revision,active) VALUES (%s,%s,true)",(a,r))
        for bucket in set(METHODS.values()):
            query(admin,"INSERT INTO public.iiko_shared_fixture_method(account,bucket) VALUES (%s,%s)",(a,bucket))
        self.gate=GateCore(FixtureStore(),fixture_only=True,enabled=admission.enabled)
        self.kernel=Kernel(writer,enabled=True,fixture_only=True)
        self.provider=LocalProvider()
        self.addCleanup(self.provider.close)

    def proof(self):
        return FixtureProof(self.scope,datetime.now(timezone.utc),True,True,True)

    def permit_active(self,scope,path):
        return query(writer,"""SELECT count(*) FROM public.iiko_shared_fixture_account a
            JOIN public.iiko_shared_fixture_attempt b ON a.account=b.account AND a.owner=b.owner AND a.request=b.request
            WHERE a.account=%s AND a.revision=%s AND a.active AND NOT a.held
            AND a.lease_until>clock_timestamp() AND b.lane='sales' AND b.method=%s AND b.state='claimed'""",
            (str(scope.account),str(scope.revision),path))==[(1,)]

    def prepare(self,lane,path,payload,token):
        # Only the production DSN/provisioning seam is replaced by this fixture.
        # The real sales_boundary/_claim_sync/finish/token registry still run.
        if lane!="sales" or (lane,path) not in METHODS:
            raise admission.AdmissionBlocked("unsupported")
        scope=(self.a.account,self.a.revision,"fixture-binding")
        auth=path==AUTH
        if auth:
            assert token is None and payload=={"appId":"fixture-app","clientSecret":"fixture-secret","apiKey":"fixture-key"}
        else:
            admission._bind_token(token,scope)
        return self.gate,self.a,scope,auth

    def execute(self,proof=None,env=None):
        with patch.dict(os.environ,ENV if env is None else env,clear=True), \
             patch.object(admission,"_prepare",side_effect=self.prepare), \
             patch.object(access,"_manual_fields_cache",None):
            return run_fixture_once(self.kernel,self.scope,self.card,proof or self.proof(),
                                    delegate=self.provider,permit_active=self.permit_active)

    def current(self):
        return query(sales,"SELECT business_day,generation,payload,freshness FROM "+SCHEMA+"sales_current ORDER BY business_day")

    def expire(self):
        query(admin,"UPDATE "+SCHEMA+"account SET not_before='-infinity'")
        query(admin,"UPDATE "+SCHEMA+"plan SET next_due='-infinity'")

    def test_existing_normalizer_and_every_physical_http_has_gate(self):
        self.assertEqual(self.execute(),"published")
        self.assertEqual(self.provider.calls,[AUTH,TREE,META,OLAP,OLAP,OLAP])
        self.assertFalse(self.provider.bad_request)
        self.assertEqual(query(admin,"SELECT state,count(*) FROM public.iiko_shared_fixture_attempt GROUP BY state"),[("complete",6)])
        rows=self.current()
        self.assertEqual(len(rows),2)
        for day,generation,payload,freshness in rows:
            self.assertEqual((generation,freshness),(1,"fresh"))
            self.assertEqual(sum(float(r["amount"]) for r in payload),123.4)
            self.assertEqual(sum(r["hour_checks"] for r in payload),3)
            self.assertEqual(sum(r["payment_checks"] for r in payload),3)
            self.assertEqual(sum(float(r["hour_discount"]) for r in payload),4.5)
            self.assertEqual({r["payment"]:r["payment_checks"] for r in payload},
                             {"Synthetic cash":2,"Synthetic card":1})
        self.assertEqual(self.execute(),"cooldown")
        self.assertEqual(len(self.provider.calls),6)
        self.expire()
        self.assertEqual(self.execute(),"published")
        self.assertEqual([r[1] for r in self.current()],[1,1])
        self.assertEqual(len(self.provider.calls),12)
        print("ACTUAL_LOOPBACK_HTTP=12 ADMITTED_PHYSICAL=12 TWO_BATCHES TWO_UNCHANGED_GENERATIONS=0",flush=True)

    def test_off_and_legacy_or_stale_preflight_no_http(self):
        self.assertEqual(self.execute(env={}),"disabled")
        self.assertEqual(self.execute(env={**ENV,"IIKO_SALES_ENABLE_CARD_IMPORT":"true"}),"unqualified")
        self.assertEqual(self.execute(env={**ENV,"WOKKER_IIKO_SHARED_ADMISSION_ENABLED":"0"}),"unqualified")
        old=FixtureProof(self.scope,datetime.now(timezone.utc)-timedelta(seconds=31),True,True,True)
        self.assertEqual(self.execute(proof=old),"unqualified")
        self.assertEqual(self.provider.calls,[])

    def test_partial_or_wrong_scope_or_missing_metric_keeps_old(self):
        self.assertEqual(self.execute(),"published")
        old=self.current()
        for mode in ("partial","wrong_scope","optional_bad"):
            self.expire()
            # Test operator resets only the synthetic hold between independent cases.
            query(admin,"UPDATE "+SCHEMA+"account SET held=false,owner=NULL,claimed_at=NULL")
            self.provider.mode=mode
            self.assertEqual(self.execute(),"hold")
            self.assertEqual([r[:3] for r in self.current()],[r[:3] for r in old])
            self.assertEqual([r[3] for r in self.current()],["stale","stale"])

    def test_real_gate_429_no_fallback(self):
        self.provider.mode="limited"
        self.assertEqual(self.execute(),"limited")
        self.assertEqual(self.provider.calls,[AUTH,TREE,META,OLAP])
        self.assertEqual(query(admin,"SELECT state,count(*) FROM public.iiko_shared_fixture_attempt GROUP BY state ORDER BY state"),[("complete",3),("limited",1)])
        self.assertEqual(self.execute(),"cooldown")
        self.assertEqual(len(self.provider.calls),4)

    def test_existing_metadata_retry_never_sends_duplicate_http(self):
        self.provider.mode="meta503"
        self.assertEqual(self.execute(),"hold")
        self.assertEqual(self.provider.calls,[AUTH,TREE,META])
        self.assertEqual(query(admin,"SELECT held FROM public.iiko_shared_fixture_account"),[(True,)])
        self.assertEqual(self.execute(),"hold")

    def test_gate_off_between_claim_and_http_never_contacts(self):
        def deny(*_):return False
        with patch.dict(os.environ,ENV,clear=True),patch.object(admission,"_prepare",side_effect=self.prepare):
            self.assertEqual(run_fixture_once(self.kernel,self.scope,self.card,self.proof(),
                             delegate=self.provider,permit_active=deny),"hold")
        self.assertEqual(self.provider.calls,[])

    def test_actual_process_exit_after_claim_is_not_replayed(self):
        code="""import sys
from uuid import UUID
from utils.modular_iiko_kernel import Scope,Kernel
from test_modular_iiko_kernel_pg17 import writer
s=Scope(UUID(sys.argv[1]),UUID(sys.argv[2]),sys.argv[3],sys.argv[4])
assert Kernel(writer,enabled=True,fixture_only=True)._claim(s)[0]=='claimed'
"""
        cp=subprocess.run([sys.executable,"-c",code,str(self.scope.account),str(self.scope.revision),
                           self.scope.restaurant,self.scope.mapping],
                          env={**os.environ,"PYTHONPATH":"tests:."},timeout=10,capture_output=True)
        self.assertEqual(cp.returncode,0,cp.stderr)
        self.assertEqual(self.execute(),"busy")
        query(admin,"UPDATE "+SCHEMA+"account SET claimed_at=clock_timestamp()-interval '100 seconds'")
        self.assertEqual(self.execute(),"hold")
        self.assertEqual(self.provider.calls,[])


if __name__=="__main__":
    unittest.main()
