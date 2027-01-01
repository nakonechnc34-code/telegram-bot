"""Actual disposable PG17.12 plus two closed TLS reads only."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,socket,ssl,threading,unittest
from datetime import timedelta
from uuid import uuid4
import core_held18_two_read_worker_off as d
import core_automatic_runtime_off as a
import core_network_revenue_release as r
import test_core_automatic_runtime_off as old
import test_core_network_revenue_host as host
import test_qualification as q

@contextmanager
def local_failure(cert,key):
    calls=[];bad=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            try:
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append(self.path)
                if self.path==r.FOUR[0]:assert payload==q.VALUES;status=200;result={"token":"fixture-token"}
                elif self.path==r.FOUR[1]:assert payload=={} and self.headers["Authorization"]=="Bearer fixture-token";status=503;result={"message":"fixture-private-error"}
                else:raise ValueError
            except Exception:bad.append(True);status=400;result={}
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

class Two(unittest.TestCase):
    @classmethod
    def setUpClass(cls):old.Runtime.setUpClass()
    def sql(self,s):return old.Runtime.sql(self,s)
    def _make_arm(self,*x):return old.Runtime._make_arm(self,*x)
    def raw_sql(self,s):return old.Runtime.raw_sql(self,s)
    def read(self):return old.Runtime.read(self)
    def arm(self,*x):return old.Runtime.arm(self,*x)
    def setUp(self):
        old.Runtime.setUp(self)
        for method in r.FOUR[:2]:
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
                    (self.account,str(uuid4()),str(uuid4()),method))
        self.seed=self.read()
    def release(self):
        sql=d.release_review_sql(self.commit,self.seed);review=self.raw_sql(sql)
        self.assertEqual(self.read()["snapshot"],self.seed["snapshot"])
        self.assertEqual(self.raw_sql(sql[:-len("ROLLBACK;\n")]+"COMMIT;\n"),review)
        return self.read()
    def run_case(self,mode):
        released=self.release();arm=self.arm(released)
        ctx=host.local_group(self.cert,self.key,self.cards,"full") if mode=="ok" else local_failure(self.cert,self.key)
        with a.Journal(self.state) as j,ctx as (calls,bad,connect):
            outcome,count=d.run_once(arm,dict(q.VALUES),connect,j)
            self.assertEqual(calls,list(r.FOUR[:2]));self.assertFalse(bad);self.assertEqual(count,2);self.assertFalse(j.unresolved())
        final=self.read();self.assertTrue(final["held"]);self.assertFalse(final["reserved"]);self.assertEqual(len(final["attempts"]),20)
        self.assertTrue(all(x in final["attempts"] for x in released["attempts"]))
        result=json.loads(next(self.state.glob("*.result")).read_bytes())
        self.assertIsNone(result["candidate_sha256"]);self.assertIsNone(result["provider_correlation_id"])
        self.assertFalse(result["publication_allowed"]);self.assertFalse(list(self.state.glob("*.candidate")))
        for f in self.state.iterdir():
            if f.suffix==".result":self.assertNotIn(b"fixture-private-error",f.read_bytes())
        return outcome,result
    def test_two_success_no_olap(self):
        outcome,result=self.run_case("ok");self.assertEqual(outcome,"TREE_DIAGNOSTIC_OK")
        self.assertEqual(result["tree_counts"]["EXACT_PAIR_NO_UID"],14);self.assertIsNone(result["http_status"])
    def test_explicit_503_preserves_numeric_no_retry(self):
        outcome,result=self.run_case("failure");self.assertEqual(outcome,"KNOWN_5XX")
        self.assertEqual(result["http_status"],503);self.assertEqual(result["method"],r.FOUR[1]);self.assertIsNone(result["tree_counts"])
    def test_existing_cooldown_not_shortened(self):
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '10 minutes' WHERE bucket='dictionary'")
        self.seed=self.read()
        with self.assertRaises(Exception):self.release()
        self.assertTrue(self.read()["held"]);self.assertEqual(len(self.read()["attempts"]),18)
if __name__=="__main__":unittest.main()
