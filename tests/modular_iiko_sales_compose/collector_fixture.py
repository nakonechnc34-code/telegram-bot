"""One actual #920 adapter on an in-container numeric loopback mock; no public endpoint."""
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta,date
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import fcntl
import json
import os
import signal
import socket
import socketserver
import stat
import sys
import threading
from unittest.mock import patch
from uuid import uuid4

from fixture_common import guard,connect,query,ACCOUNT,REVISION,RESTAURANT,MAPPING,SCHEMA
from scripts import check_iiko_sales_access as access
from utils import iiko_sales,iiko_shared_admission as admission
from utils.iiko_shared_admission_core import Authority,GateCore,METHODS
from utils.modular_iiko_kernel import Kernel,Scope,CLOCK
from utils.modular_iiko_collector import FixtureProof,mapping_digest,run_fixture_once,ENABLE

SOCKET="/tmp/collector-fixture.sock"
INSTANCE=uuid4().hex
AUTH,META,OLAP,TREE=(access.CHECKS[i][0] for i in (0,2,3,4))
DEPT="11111111-2222-4333-8444-555555555555"
DAY,NET,DID=iiko_sales.DAY_FIELD,iiko_sales.NET_FIELD,iiko_sales.DEPARTMENT_ID
HOUR,PAY,CHECKS,DISCOUNT="OpenHour","Payment","ReceiptCount","DiscountSum"
COLUMNS=[dict(name=DAY,displayName="Date",canFilter=True,canGroup=True),
         dict(name=DID,displayName="Department ID",canFilter=True,canGroup=True),
         dict(name=NET,displayName="Revenue",canAggregate=True),
         dict(name=HOUR,displayName="Opening hour",canGroup=True),
         dict(name=PAY,displayName="Payment method",canGroup=True),
         dict(name=CHECKS,displayName="Receipt count",canAggregate=True),
         dict(name=DISCOUNT,displayName="Discount sum",canAggregate=True)]
ENV={ENABLE:"1","WOKKER_MODULAR_IIKO_COLLECTOR_FIXTURE":"1",
     "WOKKER_IIKO_SHARED_ADMISSION_ENABLED":"1","IIKO_CLOUD_APP_ID":"fixture-app",
     "IIKO_CLOUD_CLIENT_SECRET":"fixture-secret","IIKO_CLOUD_API_KEY":"fixture-key"}

def writer(): return connect("wokker_iiko_kernel_writer","synthetic_writer_only")
class Store:
    limits=(0,0,20,100)
    @contextmanager
    def transaction(self):
        conn=writer()
        try:
            with conn,conn.cursor() as cur: yield cur
        finally: conn.close()

class Provider:
    def __init__(self):
        self.mode="ok"
        self.hour=min(12,datetime.now(CLOCK).hour)
        self.calls=[]
        self.bad=False
        self.entered=threading.Event()
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                status=200
                try:
                    path=self.path
                    size=int(self.headers["Content-Length"])
                    assert 0<size<=65536
                    body=json.loads(self.rfile.read(size))
                    outer.calls.append(path)
                    if path==AUTH:
                        assert body=={"appId":"fixture-app","clientSecret":"fixture-secret","apiKey":"fixture-key"}
                        if outer.mode=="pause":
                            outer.entered.set()
                            threading.Event().wait(25)
                        result={"token":"fixture-token"}
                    else:
                        assert self.headers["Authorization"]=="Bearer fixture-token"
                        if path==TREE:
                            assert body=={}
                            result=[{"children":[{"type":"DEPARTMENT","name":"Fixture Point","code":"A1","iikoUid":DEPT}]}]
                        elif path==META:
                            assert body=={"reportType":"SALES"}; result=COLUMNS
                        elif path==OLAP:
                            assert body["reportType"]=="SALES" and body["buildSummary"] is False
                            filt=body["filters"]
                            assert len(filt)==2 and filt[1]==dict(name=DID,filterType="IncludeValues",values=[DEPT])
                            first=date.fromisoformat(filt[0]["from"]); end=date.fromisoformat(filt[0]["to"])
                            assert end-first==timedelta(days=2) and filt[0]["includeLow"] is True and filt[0]["includeHigh"] is False
                            groups=body["groupByRowFields"]; metrics=body["aggregateFields"]
                            assert groups in ([DAY,DID,HOUR,PAY],[DAY,DID,HOUR])
                            assert metrics in ([NET],[NET,CHECKS,DISCOUNT],[NET,CHECKS])
                            result={"data":[]}
                            # Current-day hour cannot exceed the actual Moscow clock (unlike a fixed 12:00 example).
                            hour=min(12,datetime.now(CLOCK).hour)
                            cash=130 if outer.mode=="changed" else 103.4
                            for day in (first,first+timedelta(days=1)):
                                if outer.mode=="partial" and day!=first: continue
                                base={DAY:day.isoformat(),DID:DEPT,HOUR:hour}
                                if PAY in groups:
                                    for method,amount,checks in (("Synthetic cash",cash,2),("Synthetic card",20,1)):
                                        row=dict(base,**{PAY:method,NET:amount})
                                        if CHECKS in metrics: row[CHECKS]=checks
                                        result["data"].append(row)
                                else:
                                    result["data"].append(dict(base,**{NET:cash+20,CHECKS:3,DISCOUNT:4.5}))
                        else: raise ValueError
                except Exception:
                    outer.bad=True; status=400; result={}
                data=json.dumps(result).encode()
                self.send_response(status); self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data))); self.end_headers()
                try: self.wfile.write(data)
                except OSError: pass
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
        self.port=self.server.server_port
    def close(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(3)

class Collector:
    def __init__(self):
        self.card=iiko_sales.RestaurantCard(RESTAURANT,"Fixture Point","A1")
        self.scope=Scope(ACCOUNT,REVISION,RESTAURANT,mapping_digest(self.card))
        if self.scope.mapping!=MAPPING: raise RuntimeError("mapping mismatch")
        self.authority=Authority(ACCOUNT,REVISION,True,True,True)
        self.gate=GateCore(Store(),fixture_only=True,enabled=admission.enabled)
        self.kernel=Kernel(writer,enabled=True,fixture_only=True)
        self.provider=Provider(); self.lock=threading.Lock(); self.state="idle"; self.busy=False
    def permit_active(self,scope,path):
        return query(writer,"""SELECT count(*) FROM public.iiko_shared_fixture_account a
          JOIN public.iiko_shared_fixture_attempt b ON a.account=b.account AND a.owner=b.owner AND a.request=b.request
          WHERE a.account=%s AND a.revision=%s AND a.active AND NOT a.held
          AND a.lease_until>clock_timestamp() AND b.lane='sales' AND b.method=%s AND b.state='claimed'""",
          (str(scope.account),str(scope.revision),path))==[(1,)]
    def prepare(self,lane,path,payload,token):
        # Identical synthetic seam as #920, never production Store or credential.
        if lane!="sales" or (lane,path) not in METHODS:
            raise admission.AdmissionBlocked("unsupported")
        pin=(ACCOUNT,REVISION,"fixture-binding")
        auth=path==AUTH
        if auth:
            assert token is None and payload=={"appId":"fixture-app","clientSecret":"fixture-secret","apiKey":"fixture-key"}
        else: admission._bind_token(token,pin)
        return self.gate,self.authority,pin,auth
    def execute(self,mode):
        if not self.lock.acquire(False): return "local_busy"
        self.busy=True; self.state="running"; self.provider.mode=mode; self.provider.entered.clear()
        try:
            proof=FixtureProof(self.scope,datetime.now(timezone.utc),True,True,True)
            with patch.dict(os.environ,ENV,clear=True),patch.object(admission,"_prepare",side_effect=self.prepare),patch.object(access,"_manual_fields_cache",None):
                self.state=run_fixture_once(self.kernel,self.scope,self.card,proof,
                    port=self.provider.port,permit_active=self.permit_active)
            return self.state
        except Exception:
            self.state="fixture_error"; return self.state
        finally:
            self.busy=False; self.lock.release()
    def status(self):
        return {"instance":INSTANCE,"state":self.state,"busy":self.busy,"paused":self.provider.entered.is_set(),
                "calls":len(self.provider.calls),"bad":self.provider.bad}

class UnixServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads=True

def serve():
    guard(10001,10001)
    # Container-local lock; durable account ownership still independently enforced in PG17.
    lock=open("/tmp/collector-fixture.lock","x")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if query(writer,"SELECT count(*) FROM "+SCHEMA+"account")!=[(1,)]: raise RuntimeError("fixture seed")
    c=Collector()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_GET(self):
            if self.path!="/status": self.send_error(404); return
            self.reply(c.status())
        def do_POST(self):
            if self.headers.get("Content-Length") not in (None,"0"):
                self.send_error(400); return
            mode=self.path.removeprefix("/run/")
            if self.path!="/run/"+mode or mode not in ("ok","changed","partial","pause"):
                self.send_error(404); return
            if mode=="pause":
                if c.busy: self.reply({"result":"local_busy"}); return
                threading.Thread(target=c.execute,args=(mode,),daemon=True).start()
                self.reply({"result":"started"})
            else: self.reply({"result":c.execute(mode)})
        def reply(self,obj):
            data=json.dumps(obj).encode(); self.send_response(200); self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)
    if os.path.lexists(SOCKET): raise RuntimeError("socket already exists")
    os.umask(0o177)
    server=UnixServer(SOCKET,Handler)
    if stat.S_IMODE(os.lstat(SOCKET).st_mode)!=0o600: raise RuntimeError("socket mode")
    stop=threading.Event()
    def halt(*_): stop.set()
    signal.signal(signal.SIGTERM,halt); signal.signal(signal.SIGINT,halt)
    server.timeout=.25
    try:
        while not stop.is_set(): server.handle_request()
    finally:
        server.server_close(); c.provider.close()
        os.unlink(SOCKET); lock.close(); os.unlink("/tmp/collector-fixture.lock")

def client(args):
    import http.client
    class Conn(http.client.HTTPConnection):
        def connect(self): self.sock=socket.socket(socket.AF_UNIX); self.sock.settimeout(30); self.sock.connect(SOCKET)
    c=Conn("collector-fixture",timeout=30)
    path="/status" if args==["status"] else "/run/"+args[0]
    c.request("GET" if path=="/status" else "POST",path,body=b"")
    r=c.getresponse(); result=r.read(4096); c.close()
    if r.status!=200: raise RuntimeError("fixture control refused")
    print(result.decode())

if __name__=="__main__":
    if sys.argv[1:]==["serve"]: serve()
    elif len(sys.argv)==2 and sys.argv[1] in ("status","ok","changed","partial","pause"): client(sys.argv[1:])
    else: raise RuntimeError("fixture only")
