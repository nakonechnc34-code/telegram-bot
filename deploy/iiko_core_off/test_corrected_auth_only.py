"""Actual synthetic PG17 corrected same-account one AUTH, TLS, no TREE."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import http.server
import json
import os
import socket
import ssl
import threading
import time
import unittest
import test_owner_attested_correction as phase_a
import test_held401_review as base
import test_identity_only as previous
import test_identity_continuation_fixture as fixture
import test_vault_continuation as native
from test_qualification import VALUES,Q,query,write
from contract import digest
from utils import iiko_shared_admission as admission
import held401_requalification_review as held
import owner_attested_correction_off as correction
import corrected_auth_only as one
import corrected_auth_only_host as host
import private_tls_bridge as bridge
import identity_phase_diagnostics as diag
ALT=dict(VALUES,apiKey="fixture-corrected-company-key-32")
# exact printable test key 32 bytes
ALT["apiKey"]="ABCDefgh1234ijklQRSTuvwx5678YZab"

class Cases(unittest.TestCase):
    setUpClass=classmethod(base.Cases.setUpClass.__func__)
    setUp=base.Cases.setUp
    load=base.Cases.load
    run_sql=base.Cases.run_sql
    def records(self):return phase_a.Cases.records(self)
    def arm(self,change=None):
        meta,before=self.load();q,c,a=self.records()
        oldrev=self.revision;newrev=str(uuid4())
        c.update(new_credential_fingerprint=admission.credential_fingerprint(ALT,"a"*64),
            new_company_fingerprint=admission.company_key_fingerprint(ALT["apiKey"],"a"*64))
        r=dict(new_revision=newrev);sql=held.render(meta,before,c,newrev).encode();commit=correction.commit_from_review(held,q,c,r,sql)
        p=self.run_sql(commit.decode());self.assertEqual(p.returncode,0,p.stderr.decode())
        after=correction.read_after(held,native.stack,q,c,newrev)
        self.revision,self.fp,self.company_fp=newrev,c["new_credential_fingerprint"],c["new_company_fingerprint"]
        self.old_rows=self.rows
        path,h=previous.Identity.arm(self)
        m=json.loads(Path(path).read_bytes())
        def read(k):return json.loads(Path(m[k]["path"]).read_bytes())
        cut,auth,provider,gate,consent=(read(k) for k in ("cutover","authority","provider","gate","consent"))
        c.update(app_id_sha256=digest(ALT["appId"].encode()),binding_sha256=auth["binding_sha256"],revision=oldrev)
        cref=write(self.root/"corrected-candidate-receipt.json",c)
        result=dict(version=1,classification="OWNER_ATTESTED_SAME_ACCOUNT_CORRECTED_OFF_NO_PROVIDER",account=self.account,old_revision=oldrev,new_revision=newrev,
            new_credential_fingerprint=self.fp,new_company_fingerprint=self.company_fp,provider_license_unblock_independently_verified=False,
            owner_attested_current_license_unblocked=True,provider_calls=0,new_accounts=0,candidate_receipt_sha256=cref["sha256"],
            prior_attempt_sha256s=meta["prior_attempt_sha256s"],uncertain_third_attempt_sha256=meta["uncertain_third_attempt_sha256"],
            after=after,after_snapshot_sha256=after["snapshot"],before_snapshot_sha256=before["snapshot"])
        self.host_q,self.host_candidate,self.host_result=q,c,result
        aref=write(self.root/"correction-result.json",result)
        del auth["identity_scope_verified"]
        auth.update(corrected_authority_sha=aref["sha256"],candidate_sha=cref["sha256"],owner_attested_current_license_unblocked=True,independent_provider_license_unblock_verified=False)
        provider.update(exact_paths=[one.AUTH],max_calls=1,no_retry=True)
        del consent["two_call_residual_risk_accepted"]
        consent.update(single_auth_residual_risk_accepted=True,owner_attests_license_unblocked=True,independent_provider_license_unblock_verified=False,
             max_new_calls=1,no_tree=True,no_token_retention=True,no_retry=True,no_automation=True)
        sources=dict(cutover=cut,authority=auth,provider=provider,gate=gate)
        if change and change[0] in sources:sources[change[0]][change[1]]=change[2]
        m.update({k:write(self.root/("one-"+k+".json"),v) for k,v in sources.items()});m["candidate"]=cref;m["correction"]=aref
        consent.update({k+"_sha":m[k]["sha256"] for k in (*sources,"candidate","correction")})
        if change and change[0]=="consent":consent[change[1]]=change[2]
        m["consent"]=write(self.root/"one-consent.json",consent);m["mode"]="owner_attested_corrected_single_auth_only"
        ref=write(self.root/"one-arm.json",m)
        self.candidate=self.root/"candidate-credentials.json";write(self.candidate,ALT);self.candidate.chmod(0o400)
        return one.load(ref["path"],ref["sha256"])
    def invoke(self,arm,status=200,values=None):
        calls=[]
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append(self.path);assert self.path==one.AUTH and payload==ALT
                result={"token":"fixture-token-never-retained"} if status==200 else dict(error="OTHER",correlationId="01234567-89ab-4cde-8f01-23456789abcd")
                data=json.dumps(result).encode();self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(data)))
                if status==429:self.send_header("Retry-After","1800")
                self.end_headers();self.wfile.write(data)
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(self.cert,self.key)
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
        p=self.root/"one-relay.sock";lst=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);lst.bind(str(p));lst.listen(1)
        completed=[];errors=[]
        def relay():
            try:completed.append(bridge.run_tls_relay(lst,("127.0.0.1",server.server_port),time.monotonic()+15,os.getuid(),1))
            except BaseException as e:errors.append(type(e).__name__)
        rt=threading.Thread(target=relay,daemon=True);rt.start()
        try:
            v=one.bundle(arm,self.candidate,False) if values is None else values
            if status==200 and values is None:
                result,marks=one.run(arm,v,bridge.via_unix(str(p)));self.assertIn("AUTH_ONLY_TOKEN_ACCEPTED_NOT_RETAINED",marks)
            else:
                with self.assertRaises(diag.PhaseHold) as checked:one.run(arm,v,bridge.via_unix(str(p)))
                if values is None:self.assertIn("AUTH_HTTP_"+str(status),checked.exception.markers)
            if values is None:rt.join(5);self.assertEqual(calls,[one.AUTH])
            return calls
        finally:
            lst.close();p.unlink();server.shutdown();server.server_close();th.join(2)
    def test_exact_one_auth_success_three_prior_immutable_no_token_no_tree(self):
        arm=self.arm();self.invoke(arm)
        rows,final=fixture.hashes();self.assertEqual(len(rows),4)
        for old in self.old_rows:self.assertIn(old,rows)
        observed,new=host.outcome(held,native.stack,self.host_q,self.host_candidate,self.host_result);self.assertEqual(observed["snapshot"],final);self.assertEqual(len(new),1)
        data=(self.state/"auth-only.json").read_bytes()
        doc=json.loads(data);self.assertEqual(doc["final_ledger_sha256"],final);self.assertFalse(doc["token_retained"]);self.assertEqual(doc["tree_calls"],0)
        self.assertNotIn(b"fixture-token",data);self.assertTrue(all(v.encode() not in data for v in ALT.values()))
        with self.assertRaises(ValueError):one.Store(arm).preflight()
        print("CORRECTED_ONE_AUTH_ONLY_TOKEN_DISCARDED_THREE_PRIOR_IMMUTABLE_OK")
    def test_denial_no_tree_no_retry(self):
        for status in (401,403,429,400):
            with self.subTest(status=status):
                if status!=401:self.setUp()
                arm=self.arm();self.invoke(arm,status)
                rows,_=fixture.hashes();self.assertEqual(len(rows),4)
                for old in self.old_rows:self.assertIn(old,rows)
                self.assertFalse((self.state/"auth-only.json").exists())
                observed,new=host.outcome(held,native.stack,self.host_q,self.host_candidate,self.host_result);self.assertEqual(len(new),1)
                heldflag=query("SELECT held FROM "+Q+"account")[0][0]
                if status in (401,403):self.assertTrue(heldflag)
                with self.assertRaises(ValueError):one.Store(arm).preflight()
        print("CORRECTED_ONE_AUTH_DENIAL_RATE_LIMIT_ALL_STOP_NO_TREE_REPLAY_OK")
    def test_extended_scope_or_wrong_pair_rejected(self):
        arm=self.arm()
        # Correct scope is immutable; modified proof never loads.
        self.assertEqual(len(fixture.hashes()[0]),3)
        self.candidate.unlink();write(self.candidate,dict(ALT,apiKey="wrong"));self.candidate.chmod(0o400)
        with self.assertRaises(ValueError):one.bundle(arm,self.candidate,False)
        self.assertEqual(len(fixture.hashes()[0]),3)
        self.setUp()
        with self.assertRaises(ValueError):self.arm(("provider","max_calls",2))
        self.assertEqual(len(fixture.hashes()[0]),3)
        print("CORRECTED_ONE_AUTH_PROOF_NO_SCOPE_EXPANSION_OR_WRONG_KEY_OK")
