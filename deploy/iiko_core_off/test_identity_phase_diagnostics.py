"""Closed synthetic PG17/TLS: reproduce the exact AUTH-only durable signature."""
from contextlib import contextmanager
from datetime import timedelta
import http.server
import json
import socket
import ssl
import threading
import time
import unittest
from unittest.mock import patch

import test_identity_only as previous
from contract import digest
import identity_only as identity
import identity_phase_diagnostics as diag
from test_qualification import VALUES, DEPT, query, Q


@contextmanager
def provider(cert,key,mode):
    calls=[]
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            calls.append((self.path,time.monotonic()))
            body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status=200
            if self.path==identity.AUTH:
                assert body==VALUES
                result={"token":"fixture-token","correlationId":"fixture-correlation"}
                if mode=="auth400":status=400;result={"error":"fixture-private-body"}
                elif mode=="auth500":status=500;result={"error":"fixture-private-body"}
                elif mode=="auth401":status=401;result={"error":"fixture-private-body"}
                elif mode=="auth429":status=429;result={"error":"fixture-private-body"}
                elif mode=="missing":result={"correlationId":"fixture-correlation"}
                elif mode=="bad":result={"token":"invalid fixture token"}
            else:
                assert self.path==identity.TREE and body=={} and self.headers["Authorization"]=="Bearer fixture-token"
                result=[{"children":[{"type":"DEPARTMENT","name":"Fixture Point","code":"A1","iikoUid":DEPT}]}]
            raw=json.dumps(result).encode()
            self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)))
            if status==429:self.send_header("Retry-After","1800")
            self.end_headers();self.wfile.write(raw)
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
    server.socket=tls.wrap_socket(server.socket,server_side=True)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    original=socket.create_connection
    def connect(address,*args,**kwargs):
        assert address==("api-ru.iiko.services",443)
        return original(("127.0.0.1",server.server_port),*args,**kwargs)
    try:
        with patch.object(socket,"create_connection",connect):yield calls
    finally:
        server.shutdown();server.server_close();thread.join(3)


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        previous.Identity.setUpClass()
    def setUp(self):
        previous.Identity.setUp(self)
    def arm(self,*args,**kwargs):
        return previous.Identity.arm(self,*args,**kwargs)
    def attempts(self):
        return previous.Identity.attempts(self)
    def account_state(self):
        return query("SELECT held,owner IS NOT NULL FROM "+Q+"account")[0]
    def failcase(self,mode,marker,expected_state="complete",change=None):
        a=identity.load(*self.arm(change))
        with provider(self.cert,self.key,mode) as calls:
            with self.assertRaises(diag.PhaseHold) as error:
                diag.qualify_observed(a,dict(VALUES))
            marks=error.exception.markers
            self.assertIn(marker,marks)
            self.assertEqual([p for p,t in calls],[identity.AUTH])
        self.assertEqual(self.attempts(),[(identity.AUTH,expected_state)])
        self.assertFalse((self.state/"identity.json").exists())
        self.assertNotIn("fixture",json.dumps(marks))
        self.assertEqual(self.account_state(),(expected_state=="uncertain",expected_state=="uncertain"))
        return marks

    def test_valid_token_real_two_second_pacing(self):
        a=identity.load(*self.arm())
        with provider(self.cert,self.key,"valid") as calls:
            _,marks=diag.qualify_observed(a,dict(VALUES))
            self.assertEqual([p for p,t in calls],list(identity.PATHS))
            self.assertGreaterEqual(calls[1][1]-calls[0][1],1.7)
            self.assertLess(calls[1][1]-calls[0][1],3.5)
            self.assertIn("AUTH_TOKEN_BOUND",marks);self.assertIn("TREE_GATE_RETURNED",marks)
            self.assertIn("IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED",marks)
        self.assertEqual(self.attempts(),sorted((p,"complete") for p in identity.PATHS))
        print("VALID_TOKEN_REAL_PACING_TWO_CALLS_OK",flush=True)

    def test_http400_same_durable_signature(self):
        self.failcase("auth400","AUTH_HTTP_400")
        print("HTTP400_AUTH_COMPLETE_NO_TREE_REPRODUCED",flush=True)
    def test_http500_same_durable_signature(self):
        self.failcase("auth500","AUTH_HTTP_500")
        print("HTTP500_AUTH_COMPLETE_NO_TREE_REPRODUCED",flush=True)
    def test_200_missing_token_same_durable_signature(self):
        self.failcase("missing","AUTH_TOKEN_FORMAT_REJECTED")
        print("MISSING_TOKEN_AUTH_COMPLETE_NO_TREE_REPRODUCED",flush=True)
    def test_200_bad_token_same_durable_signature(self):
        self.failcase("bad","AUTH_TOKEN_FORMAT_REJECTED")
    def test_401_denied_not_complete(self):
        self.failcase("auth401","AUTH_HTTP_401","uncertain")
    def test_429_limited_not_complete(self):
        self.failcase("auth429","AUTH_HTTP_429","limited")
        self.assertTrue(query("SELECT limited_recorded FROM "+Q+"attempt")[0][0])
        self.assertTrue(query("SELECT not_before>clock_timestamp()+interval '29 minutes' FROM "+Q+"account")[0][0])
    def test_expiry_during_real_preclaim_wait(self):
        old=(self.now-timedelta(minutes=4,seconds=58.6)).isoformat()
        marks=self.failcase("valid","PROOF_INVALID_AT_DIAGNOSTIC_CHECK",change=("cutover","checked_at",old))
        self.assertIn("AUTH_TOKEN_BOUND",marks)
        print("FRESHNESS_CUTOFF_DURING_PACING_AUTH_COMPLETE_NO_TREE_REPRODUCED",flush=True)

if __name__=="__main__":unittest.main()
