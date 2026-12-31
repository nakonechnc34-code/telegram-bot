"""Fixture-only actual PG17 durable two-AUTH failure and read-only digest."""
import unittest
import http.server
import json
import socket
import ssl
import threading
import urllib.request
from unittest.mock import patch
from scripts import check_iiko_sales_access as access
from test_qualification import VALUES
import test_vault_continuation as prev
from test_qualification import query,Q
from contract import digest
import post400_identity_diagnostic as d

class Cases(unittest.TestCase):
    setUpClass=classmethod(prev.Cases.setUpClass.__func__)
    setUp=prev.Cases.setUp
    envelope=prev.Cases.envelope
    assert_prior=prev.Cases.assert_prior
    load=prev.Cases.load
    run_tls=prev.Cases.run_tls
    def test_exact_two_auth_post400_snapshot_unchanged(self):
        arm=self.load()
        _,calls=self.run_tls(arm,"http400","AUTH_HTTP_400")
        self.assertEqual([x for x,t in calls],[d.AUTH])
        rows,before=self.assert_prior(2)
        q=d.read_two_auth(prev.stack,arm.db_oid,self.old,self.fpfields,arm.prior_digest)
        self.assertEqual(q["snapshot"],before)
        self.assertEqual(q["new"],next(r[0] for r in rows if r[0]!=arm.prior_digest))
        self.assertEqual(q,d.read_two_auth(prev.stack,arm.db_oid,self.old,self.fpfields,arm.prior_digest))
        self.assertEqual(self.assert_prior(2)[1],before)
        with self.assertRaises(ValueError):d.read_two_auth(prev.stack,arm.db_oid,self.old,self.fpfields,"f"*64)
        self.assertEqual(self.assert_prior(2)[1],before)
        print("POST400_TWO_AUTH_NO_TREE_PRIOR_UNCHANGED_READONLY_OK",flush=True)

    def test_exact_old_direct_vs_new_urllib_auth_wire(self):
        requests=[]
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                raw=self.rfile.read(int(self.headers["Content-Length"]))
                requests.append((self.command,self.path,self.request_version,
                                 {k.lower():v for k,v in self.headers.items()},raw))
                data=b'{"token":"fixture-token"}'
                self.send_response(200);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(self.cert,self.key)
        server.socket=tls.wrap_socket(server.socket,server_side=True)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        previous=socket.create_connection
        def route(address,timeout=socket._GLOBAL_DEFAULT_TIMEOUT,source_address=None,*,all_errors=False):
            self.assertEqual(address,("api-ru.iiko.services",443))
            self.assertIsNone(source_address)
            return previous(("127.0.0.1",server.server_port),timeout)
        ctx=ssl.create_default_context(cafile=str(self.cert))
        try:
            with patch.object(socket,"create_connection",route),patch.object(ssl,"create_default_context",return_value=ctx):
                old=access._ManualHTTPSession(access.ORIGIN)
                try:self.assertEqual(access.report_token(access._iiko_request_legacy(old,0,dict(VALUES))),"fixture-token")
                finally:old.close()
                newer=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ctx),access.NoRedirect())
                self.assertEqual(access.report_token(access._iiko_request_legacy(newer,0,dict(VALUES))),"fixture-token")
        finally:server.shutdown();server.server_close();thread.join(3)
        self.assertEqual(len(requests),2)
        old,new=requests
        self.assertEqual(old[:3],new[:3]);self.assertEqual(old[:3],("POST",d.AUTH,"HTTP/1.1"))
        self.assertEqual(old[4],new[4]);self.assertEqual(json.loads(old[4]),VALUES)
        for k in ("host","content-type","accept","content-length","user-agent","accept-encoding"):
            self.assertEqual(old[3][k],new[3][k])
        self.assertEqual(old[3]["host"],"api-ru.iiko.services")
        self.assertEqual(old[3]["content-type"],"application/json")
        self.assertNotIn("authorization",old[3]);self.assertNotIn("authorization",new[3])
        self.assertEqual(set(old[3])^set(new[3]),{"connection"})
        self.assertEqual(new[3]["connection"],"close")
        print("AUTH_OLD_DIRECT_NEW_URLLIB_EXACT_METHOD_HOST_JSON_AND_HEADERS_CONNECTION_CLOSE_ONLY_OK",flush=True)
