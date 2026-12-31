"""Actual PG17 + loopback TLS relay, synthetic only, two immutable priors."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import email.message
import http.server
import io
import json
import os
import socket
import ssl
import threading
import time
import unittest
import urllib.error

import test_identity_only as previous
import test_identity_continuation_fixture as fixture
import test_vault_continuation as prior_fixture
from test_qualification import query,Q,VALUES,DEPT,write
from contract import digest
from utils import iiko_shared_admission as admission
import identity_phase_diagnostics as phase
import private_tls_bridge as bridge
import alternative_authority_review as review
import actual_alternative_authority_amendment as amend
import post400_identity_diagnostic as diag
import alternate_two_prior as two
import alternate_request_client as worker
import alternate_request_operator as operator

ALT=dict(appId="fixture-alternate-app",clientSecret="fixture-alt-secret",apiKey=VALUES["apiKey"])
CORR="01234567-89ab-4cde-8f01-23456789abcd"

class Cases(unittest.TestCase):
    setUpClass=classmethod(fixture.Cases.setUpClass.__func__)
    setUp=fixture.Cases.setUp
    def load(self):
        old_rows,_=fixture.hashes();first,=old_rows
        query("INSERT INTO "+Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
              (self.account,str(uuid4()),str(uuid4()),two.AUTH))
        rows,before=fixture.hashes();second=next(r for r in rows if r!=first)
        oldrev,oldfp=self.revision,self.fp
        self.priors=(first,second)
        newrev=str(uuid4());altfp=admission.credential_fingerprint(ALT,"a"*64)
        oid=query("SELECT oid::int8 FROM pg_database WHERE datname=current_database()")[0][0]
        sql=review.render(self.account,oldrev,newrev,oldfp,altfp,before,first[0],second[0],oid)
        # Disposable fixture only, no production or external source.
        commit=sql[:-len("ROLLBACK;\n")]+"COMMIT;\n"
        prior_fixture.stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",self.account,"a=1",inp=commit.encode())
        self.revision,self.fp=newrev,altfp
        self.now=datetime.now(timezone.utc);self.expiry=self.now+timedelta(minutes=4)
        afterrows,after=fixture.hashes();self.assertEqual(rows,afterrows)
        facts=amend.components(prior_fixture.stack,oid)
        self.oldarm=dict(account=self.account,revision=self.revision)
        self.newfp=dict(binding_sha256=digest(b"a"*64),credential_fingerprint=altfp,company_fingerprint=self.company_fp)
        common=dict(account=self.account,revision=self.revision,checked_at=self.now.isoformat(),expires_at=self.expiry.isoformat())
        alt=dict(version=1,action="owner_one_time_alternative_app_pair_prepared_off",account=self.account,original_revision=oldrev,
             original_credential_fingerprint=oldfp,alternative_credential_fingerprint=altfp,company_fingerprint=self.company_fp,
             binding_sha256=self.newfp["binding_sha256"],same_company_key=True,owner_storage_consent=True,provider_calls=0,grants_created=0,grants_amended=0,
             post400_index_sha256="7"*64,prior_attempt_sha256=first[0],second_attempt_sha256=second[0],current_snapshot_sha256=before,
             original_app_id_sha256=digest(VALUES["appId"].encode()),alternative_app_id_sha256=digest(ALT["appId"].encode()))
        altref=write(self.root/"alt-receipt.json",alt)
        a=dict(version=1,classification="SAME_ACCOUNT_AUTHORITY_AMENDED_OFF_NO_PROVIDER",account=self.account,new_revision=newrev,
             new_credential_fingerprint=altfp,company_fingerprint=self.company_fp,binding_sha256=self.newfp["binding_sha256"],
             provider_calls=0,new_accounts=0,complete_auth_count=2,tree_count=0,alternate_receipt_sha256=altref["sha256"],
             post400_index_sha256=alt["post400_index_sha256"],prior_attempt_sha256=first[0],second_attempt_sha256=second[0],
             after_snapshot_sha256=after,before_snapshot_sha256=before,unchanged_components=facts)
        self.authority=a
        aref=write(self.root/"authority-result.json",a)
        p=write(self.root/"two-prior-review.json",dict(common,authority_result_sha=aref["sha256"],alternative_receipt_sha=altref["sha256"],
               authority_index_sha="6"*64,prior_attempt_sha256=first[0],second_attempt_sha256=second[0],current_snapshot_sha256=after,
               immutable_two_prior=True,same_company_account=True,no_reset=True,evidence_sha256="5"*64))
        bp,bh=previous.Identity.arm(self)
        op=write(self.root/"alternate-consent.json",dict(common,base_sha=bh,prior_sha=p["sha256"],authority_sha=aref["sha256"],
             alternative_sha=altref["sha256"],max_new_calls=2,owner_approved_alternative_stored_pair=True,one_shot=True,
             same_company_account=True,no_reset=True,no_retry=True,no_reports=True,no_publication=True,unknown_capacity_accepted=True,
             trusted_tty=True,no_screen_recording=True))
        ref=write(self.root/"alternate-run.json",dict(version=1,mode="alternative_two_prior_two_new_reads",expires_at=self.expiry.isoformat(),
           base=dict(path=bp,sha256=bh),prior=p,authority=aref,alternative=altref,consent=op))
        self.ori=self.root/"original-credentials.json";self.pair=self.root/"alternative-app.json"
        write(self.ori,dict(binding="a"*64,credentials=VALUES));self.ori.chmod(0o400)
        write(self.pair,dict(appId=ALT["appId"],clientSecret=ALT["clientSecret"]));self.pair.chmod(0o400)
        return two.load(ref["path"],ref["sha256"])
    def run_tls(self,arm,fail=False):
        calls=[]
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                raw=self.rfile.read(int(self.headers["Content-Length"]));body=json.loads(raw)
                calls.append((self.path,time.monotonic()))
                if self.path==two.AUTH:
                    assert body==ALT
                    data={"token":"fixture-alt-token"}
                    if fail:data=dict(error="INVALID_BODY_JSON_FORMAT",correlationId=CORR,errorDescription=ALT["clientSecret"],token="fixture-private-token")
                else:
                    assert self.path==two.TREE and self.headers["Authorization"]=="Bearer fixture-alt-token" and body=={}
                    data=[{"children":[{"type":"DEPARTMENT","name":"Fixture Point","code":"A1","iikoUid":DEPT}]}]
                b=json.dumps(data).encode()
                self.send_response(400 if fail and self.path==two.AUTH else 200)
                self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(b)));self.end_headers();self.wfile.write(b)
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(self.cert,self.key)
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        sthread=threading.Thread(target=server.serve_forever,daemon=True);sthread.start()
        p=self.root/"alternate-relay.sock";lst=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);lst.bind(str(p));lst.listen(2)
        errors=[];completed=[]
        def run():
            try:completed.append(bridge.run_tls_relay(lst,("127.0.0.1",server.server_port),time.monotonic()+15,os.getuid(),1 if fail else 2))
            except BaseException as ex:errors.append(type(ex).__name__)
        thread=threading.Thread(target=run,daemon=True);thread.start()
        try:
            values=worker.combine(arm,self.ori,self.pair,mount=False)
            self.assertEqual(values,ALT)
            if fail:
                with self.assertRaises(phase.PhaseHold) as err:worker.run_scoped(arm,values,bridge.via_unix(str(p)))
                self.assertIn("AUTH_HTTP_400",err.exception.markers);self.assertIn("AUTH_ERROR_METADATA_PRIVATE",err.exception.markers)
                result=None
            else:
                result,marks=worker.run_scoped(arm,values,bridge.via_unix(str(p)))
                self.assertIn("IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED",marks)
            values.clear();thread.join(8)
            self.assertFalse(thread.is_alive())
            if fail:self.assertTrue((not errors and completed==[1]) or (errors in (["ConnectionResetError"],["BrokenPipeError"]) and not completed))
            else:self.assertEqual(completed,[2]);self.assertFalse(errors)
            return result,calls
        finally:
            lst.close();p.unlink();server.shutdown();server.server_close();sthread.join(3)
    def test_exact_four_prior_two_preserved(self):
        arm=self.load()
        result,calls=self.run_tls(arm)
        self.assertEqual([p for p,t in calls],[two.AUTH,two.TREE]);self.assertGreaterEqual(calls[1][1]-calls[0][1],1.7)
        data=(self.state/"identity-alternative.json").read_bytes();doc=json.loads(data)
        self.assertEqual(result,digest(data))
        rows,final=fixture.hashes();self.assertEqual(len(rows),4)
        for old in self.priors:self.assertIn(old,rows)
        self.assertEqual(doc["final_ledger_sha256"],final)
        outcome=operator.outcome(prior_fixture.stack,arm.db_oid,self.oldarm,self.newfp,self.authority)
        self.assertEqual(outcome["snapshot"],final);self.assertFalse(outcome["held"])
        with self.assertRaises(ValueError):two.TwoPriorStore(arm).preflight()
        print("ALTERNATE_TWO_NEW_EXACT_FOUR_PRIOR_TWO_IMMUTABLE_COMPANY_GATE_OK")
    def test_http400_allowlist_private_correlation_no_tree(self):
        arm=self.load();_,calls=self.run_tls(arm,True)
        self.assertEqual([p for p,t in calls],[two.AUTH])
        rec=(self.state/"auth-error-metadata.json").read_bytes();obj=json.loads(rec)
        self.assertEqual(obj["machine_code"],"INVALID_BODY_JSON_FORMAT");self.assertEqual(obj["correlation_id"],CORR)
        self.assertNotIn(ALT["clientSecret"].encode(),rec);self.assertNotIn(b"fixture-private-token",rec)
        rows,_=fixture.hashes();self.assertEqual(len(rows),3)
        for old in self.priors:self.assertIn(old,rows)
        self.assertFalse((self.state/"identity-alternative.json").exists())
        print("ALTERNATE_HTTP400_PRIVATE_CODE_CORRELATION_NO_RAW_BODY_NO_TREE_OK")
    def test_wrong_alt_pair_or_prior_held_no_claim(self):
        arm=self.load();self.pair.chmod(0o600);write(self.pair,dict(appId=ALT["appId"],clientSecret="wrong"));self.pair.chmod(0o400)
        with self.assertRaises(ValueError):worker.combine(arm,self.ori,self.pair,mount=False)
        self.assertEqual(len(fixture.hashes()[0]),2)
    def test_capture_invalid_and_oversize_never_raw(self):
        def error(body):
            h=email.message.Message();h["Content-Type"]="application/json";h["Content-Length"]=str(len(body))
            return urllib.error.HTTPError("https://api-ru.iiko.services"+two.AUTH,400,"",h,io.BytesIO(body))
        for b in (b'{"error":"private-key-here","correlationId":"invalid","token":"leak"}',
                  b'{"error":"INVALID_BODY_JSON_FORMAT","error":"private-key-here"}',b"x"*(worker.CAP+1)):
            out=worker.capture(error(b),"AUTH")
            self.assertIsNone(out["correlation_id"]);self.assertNotIn("private-key-here",json.dumps(out));self.assertNotIn("leak",json.dumps(out))
        print("ALTERNATE_ERROR_CAPTURE_ALLOWLIST_BOUNDED_NO_RAW_OK")
