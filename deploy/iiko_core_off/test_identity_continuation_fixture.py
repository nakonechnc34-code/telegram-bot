"""Real closed-network PG17 continuation, immutable previous attempt."""
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
import http.server
from pathlib import Path
import json
import os
import ssl
import threading
import time
import unittest
from uuid import uuid4

import test_identity_only as previous
from test_qualification import query,Q,VALUES,DEPT,SOCKET,PORT,DB,write
from contract import digest
import identity_continuation_fixture as cont
import identity_phase_diagnostics as phase
import psycopg2


def hashes():
    conn=psycopg2.connect(host=SOCKET,port=PORT,dbname=DB,user="postgres")
    try:
        conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
        with conn,conn.cursor() as cur:
            return cont.attempt_rows(cur),cont.ledger_snapshot(cur)
    finally:conn.close()


@contextmanager
def local_provider(cert,key,mode):
    calls=[]
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            calls.append((self.path,time.monotonic()))
            body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status=200
            if self.path==cont.AUTH:
                assert body==VALUES
                result={"token":"fixture-token"}
                if mode=="http400":status=400;result={"error":"fixture-private-body"}
                if mode=="limited":status=429;result={}
            else:
                assert self.path==cont.TREE and body=={} and self.headers["Authorization"]=="Bearer fixture-token"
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
    try:yield calls,server.server_port
    finally:server.shutdown();server.server_close();thread.join(3)


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        previous.Identity.setUpClass()
    def setUp(self):
        previous.Identity.setUp(self)
        self.account,self.revision=str(cont.FIX_ACCOUNT),str(cont.FIX_REVISION)
        query("TRUNCATE "+",".join(Q+x for x in ("attempt","method","account")))
        query("INSERT INTO "+Q+"account(account,revision,active,credential_fingerprint,owner_verified,shared_verified,account_seconds,bucket_seconds,lease_seconds,ledger_limit,observed_at,not_before) VALUES(%s,%s,true,%s,true,true,2,600,60,1000,clock_timestamp()-interval '11 minutes',clock_timestamp()-interval '10 minutes 58 seconds')",
            (self.account,self.revision,self.fp))
        for b in ("auth","dictionary","metadata","olap"):
            query("INSERT INTO "+Q+"method(account,bucket,not_before) VALUES(%s,%s,CASE WHEN %s='auth' THEN clock_timestamp()-interval '1 minute' ELSE '-infinity'::timestamptz END)",
                  (self.account,b,b))
        query("INSERT INTO "+Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
              (self.account,str(uuid4()),str(uuid4()),cont.AUTH))
        os.environ[cont.FIX_FLAG]="1"
        self.addCleanup(os.environ.pop,cont.FIX_FLAG,None)
    def envelope(self,consent_change=None):
        base_path,base_pin=previous.Identity.arm(self)
        rows,snapshot=hashes();prior,=rows;self.prior=prior
        common=dict(checked_at=self.now.isoformat(),expires_at=self.expiry.isoformat(),account=self.account,revision=self.revision)
        safe=dict(classification=cont.PRIOR_CLASS,account_count=1,method_count=4,attempt_count=1,
             accounts=[dict(active=True,held=False,owner_reserved=False,request_reserved=False,lease_reserved=False,
                 lease_elapsed=False,lease_until_utc=None,observed_at_utc=query("SELECT observed_at::text FROM "+Q+"account")[0][0],
                 not_before_utc=query("SELECT not_before::text FROM "+Q+"account")[0][0])],
             attempts=[dict(method=cont.AUTH,state="complete",limited_recorded=False,sales_lane=True,current_reservation=False)],
             buckets=[dict(bucket=b,not_before_utc=t) for b,t in query("SELECT bucket,not_before::text FROM "+Q+"method ORDER BY bucket")])
        diagnostic=write(self.root/"prior-safe-diagnostic.json",safe)
        prior_ref=write(self.root/"prior-review.json",dict(common,diagnostic_sha256=diagnostic["sha256"],
           prior_attempt_sha256=prior[0],initial_snapshot_sha256=snapshot,credential_fingerprint=self.fp,
           company_fingerprint=self.company_fp,binding_sha256=digest(b"a"*64),prior_method=cont.AUTH,
           prior_state="complete",prior_limited_recorded=False,immutable_existing_grant=True,no_reset=True,evidence_sha256="5"*64))
        consent=dict(common,base_sha=base_pin,prior_sha=prior_ref["sha256"],diagnostic_sha=diagnostic["sha256"],
             max_new_calls=2,approved_one_shot=True,immutable_prior=True,no_reset=True,no_retry=True,two_call_residual_risk_accepted=True,
             trusted_tty=True,no_screen_recording=True)
        if consent_change:consent[consent_change]=False
        consent=write(self.root/"continuation-consent.json",consent)
        ref=write(self.root/"continuation-arm.json",dict(version=1,mode="one_prior_auth_complete_two_new_reads",
               expires_at=self.expiry.isoformat(),base=dict(path=base_path,sha256=base_pin),
               prior=prior_ref,diagnostic=diagnostic,consent=consent))
        self.initial_snapshot=snapshot
        return ref["path"],ref["sha256"]
    def run_case(self,arm,mode,values=None,fail=None):
        with local_provider(self.cert,self.key,mode) as (calls,port):
            proof=cont.FixtureProof(port,arm.ca_pin)
            if fail:
                with self.assertRaises(phase.PhaseHold) as error:
                    cont.qualify_fixture(arm,dict(VALUES if values is None else values),proof)
                self.assertIn(fail,error.exception.markers)
                return calls
            result,marks=cont.qualify_fixture(arm,dict(VALUES),proof)
            self.assertIn("IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED",marks)
            return result,calls
    def assert_prior(self,count):
        rows,snapshot=hashes()
        self.assertIn(self.prior,rows)
        self.assertEqual(len(rows),count)
        return rows,snapshot

    def test_exact_three_prior_immutable_two_fresh_and_replay_denied(self):
        arm=cont.load(*self.envelope())
        result,calls=self.run_case(arm,"ok")
        self.assertEqual([x for x,t in calls],[cont.AUTH,cont.TREE])
        self.assertGreaterEqual(calls[1][1]-calls[0][1],1.7)
        rows,final=self.assert_prior(3)
        self.assertEqual(sorted(v[2] for v in rows),sorted([cont.AUTH,cont.AUTH,cont.TREE]))
        self.assertTrue(all(v[3:]==("complete",False) for v in rows))
        raw=(self.state/"identity-continuation.json").read_bytes()
        doc=json.loads(raw)
        self.assertEqual(result,digest(raw))
        self.assertEqual(doc["format"],"IDENTITY_CONTINUATION_NOT_PUBLISHED")
        self.assertEqual(doc["prior_attempt_sha256"],self.prior[0])
        self.assertEqual(doc["final_ledger_sha256"],final)
        self.assertEqual(doc["department"],DEPT)
        self.assertFalse(any(v.encode() in raw for v in VALUES.values()))
        self.assertTrue(query("SELECT not_before>clock_timestamp()+interval '9 minutes' FROM "+Q+"method WHERE bucket='auth'")[0][0])
        self.assertEqual(self.run_case(arm,"ok",fail="PRECLAIM_LOCAL_HOLD"),[])
        self.assert_prior(3)
        print("CONTINUATION_THREE_IMMUTABLE_PRIOR_TWO_NEW_OK",flush=True)

    def test_old_cooldown_not_bypassed(self):
        query("UPDATE "+Q+"method SET not_before=clock_timestamp()+interval '8 minutes' WHERE bucket='auth'")
        arm=cont.load(*self.envelope())
        self.assertEqual(self.run_case(arm,"ok",fail="PRECLAIM_LOCAL_HOLD"),[])
        _,snap=self.assert_prior(1);self.assertEqual(snap,self.initial_snapshot)

    def test_wrong_hmac_no_new_call(self):
        arm=cont.load(*self.envelope())
        self.assertEqual(self.run_case(arm,"ok",values=dict(VALUES,apiKey="wrong"),fail="PRECLAIM_LOCAL_HOLD"),[])
        _,snap=self.assert_prior(1);self.assertEqual(snap,self.initial_snapshot)

    def test_prior_row_mutation_rejected_before_provider(self):
        arm=cont.load(*self.envelope())
        query("UPDATE "+Q+"attempt SET limited_recorded=true")
        self.assertEqual(self.run_case(arm,"ok",fail="PRECLAIM_LOCAL_HOLD"),[])
        rows,_=hashes();self.assertEqual(len(rows),1);self.assertTrue(rows[0][4])

    def test_new_http400_exact_phase_old_attempt_unchanged(self):
        arm=cont.load(*self.envelope())
        calls=self.run_case(arm,"http400",fail="AUTH_HTTP_400")
        self.assertEqual([p for p,t in calls],[cont.AUTH])
        rows,_=self.assert_prior(2)
        self.assertTrue(all(v[3:]==("complete",False) for v in rows))
        self.assertFalse((self.state/"identity-continuation.json").exists())
        self.assertEqual(self.run_case(arm,"ok",fail="PRECLAIM_LOCAL_HOLD"),[])
        self.assert_prior(2)

    def test_new_rate_limit_retained_no_retry(self):
        arm=cont.load(*self.envelope())
        self.assertEqual([p for p,t in self.run_case(arm,"limited",fail="AUTH_HTTP_429")],[cont.AUTH])
        rows,_=self.assert_prior(2)
        self.assertIn(("limited",True),[v[3:] for v in rows])
        self.assertTrue(query("SELECT not_before>clock_timestamp()+interval '29 minutes' FROM "+Q+"account")[0][0])
        self.assertEqual(self.run_case(arm,"ok",fail="PRECLAIM_LOCAL_HOLD"),[])
        self.assert_prior(2)

    def test_prior_cooldown_rewritten_even_with_new_snapshot_pin_rejected(self):
        p,pin=self.envelope()
        query("UPDATE "+Q+"method SET not_before=clock_timestamp()-interval '2 hours' WHERE bucket='auth'")
        _,snapshot=hashes()
        doc=json.loads(Path(p).read_bytes())
        prior=json.loads(Path(doc["prior"]["path"]).read_bytes())
        prior["initial_snapshot_sha256"]=snapshot
        doc["prior"]=write(self.root/"re-pinned-prior.json",prior)
        consent=json.loads(Path(doc["consent"]["path"]).read_bytes())
        consent["prior_sha"]=doc["prior"]["sha256"]
        doc["consent"]=write(self.root/"re-pinned-consent.json",consent)
        ref=write(self.root/"re-pinned-continuation.json",doc)
        arm=cont.load(ref["path"],ref["sha256"])
        self.assertEqual(self.run_case(arm,"ok",fail="PRECLAIM_LOCAL_HOLD"),[])
        self.assert_prior(1)

    def test_independent_diagnostic_pin_tamper(self):
        p,pin=self.envelope()
        with (self.root/"prior-safe-diagnostic.json").open("ab") as file:file.write(b" ")
        with self.assertRaises(Exception):cont.load(p,pin)
        self.assert_prior(1)

    def test_no_reset_consent_is_mandatory(self):
        with self.assertRaises(Exception):cont.load(*self.envelope("no_reset"))
        self.assert_prior(1)


if __name__=="__main__":unittest.main()
