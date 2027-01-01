"""PG17.12 synthetic rollback AND test-only commit exercise, never provider."""
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import subprocess as sp
import unittest
import test_identity_continuation_fixture as fixture
import test_held401_review as held_test
from test_qualification import query,Q,SOCKET,PORT,DB
import core_authority_reconciliation_review as bridge
import credential_vault_operator as vault

def evidence(t):
    m=t-timedelta(seconds=12)
    out={"manifest.json":dict(utc=bridge.stamp(m),owner_confirmed_two_diagnostics=True,
         candidate_receipt_sha="a"*64,prior_index_sha="b"*64,provider_paths=[bridge.AUTH,bridge.ORGS],
         max_calls=2,auto_retry=False,activation_allowed=False)}
    for index,(name,path,extra) in enumerate((("auth",bridge.AUTH,{"token_received":True}),
             ("organizations",bridge.ORGS,{"organizations_count":18,"unique_ids":True}))):
        a=m+timedelta(seconds=index*4+1);b=a+timedelta(seconds=1)
        out[name+"_intent.json"]=dict(utc=bridge.stamp(a),path=path,operation="one_shot",state="possible_request")
        out[name+"_result.json"]=dict(utc=bridge.stamp(b),path=path,http_status=200,correlation_id=str(uuid4()),**extra)
    out["summary.json"]=dict(utc=bridge.stamp(t),matches_18=True,prior_intact=True,runtime_off=True,ledger_reconciliation_required=True)
    return {k:bridge.enc(v) for k,v in out.items()}

class Cases(unittest.TestCase):
    setUpClass=classmethod(fixture.Cases.setUpClass.__func__)
    setUp=fixture.Cases.setUp
    def load(self):
        # Start from same dedicated qualification policy and three held rows fixture.
        x=held_test.Cases(methodName="test_exact_local_proof_and_rollback_only")
        x.account=self.account;x.revision=self.revision;x.fp=self.fp;x.company_fp=self.company_fp
        x.load()
        owner,request=str(uuid4()),str(uuid4())
        query("INSERT INTO "+Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'uncertain')",(self.account,request,owner,bridge.AUTH))
        query("UPDATE "+Q+"account SET held=true,owner=%s,request=%s,lease_until=clock_timestamp()-interval '1 minute',not_before=clock_timestamp()+interval '1 hour' WHERE account=%s",(owner,request,self.account))
        query("UPDATE "+Q+"method SET not_before=clock_timestamp()+interval '1 hour' WHERE bucket='auth'")
        rows,snapshot=fixture.hashes()
        fourth=query("SELECT encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') FROM "+Q+"attempt t WHERE request=%s",(request,))[0][0]
        reservation=query("SELECT encode(sha256(convert_to(jsonb_build_array(owner,request,lease_until)::text,'UTF8')),'hex') FROM "+Q+"account")[0][0]
        oid=query("SELECT oid::int8 FROM pg_database WHERE datname=current_database()")[0][0]
        self.old=dict(account=self.account,revision=self.revision,old_credential_fingerprint=self.fp,old_company_fingerprint=self.company_fp,
          snapshot=snapshot,prior_hashes=sorted(r[0] for r in rows),fourth=fourth,reservation_sha=reservation,database_oid=oid)
        self.new=dict(credential_fingerprint="e"*64,company_fingerprint="f"*64)
        self.rev=str(uuid4());self.t=datetime.now(timezone.utc);self.raw=evidence(self.t)
        self.steps=bridge.diagnostics(self.raw,"a"*64,"b"*64,self.t)
        self.sql=bridge.render(self.old,self.new,self.steps,self.rev)
        return rows,snapshot
    def run_sql(self,s):
        return sp.run(["psql","-XAtq","-v","ON_ERROR_STOP=1","-h",SOCKET,"-p",str(PORT),"-U","postgres","-d",DB],
                      input=s.encode(),stdout=sp.PIPE,stderr=sp.PIPE,timeout=20)
    def test_exact_vault_fingerprint_domain(self):
        values=dict(appId=str(uuid4()),apiKey="x"*32,clientSecret="fixture-only")
        binding="a"*64
        fp=bridge.fingerprint_values(values,binding)
        vault.verify(values,fp,binding)
        self.assertNotEqual(fp,bridge.fingerprint_values(dict(values,apiKey="z"*32),binding))
    def test_receipt_pair_fail_closed(self):
        t=datetime.now(timezone.utc);raw=evidence(t)
        x=bridge.diagnostics(raw,"a"*64,"b"*64,t);self.assertEqual(x,bridge.diagnostics(raw,"a"*64,"b"*64,t))
        for filename,key,value in [("auth_result.json","http_status",401),("organizations_result.json","organizations_count",17),
          ("organizations_result.json","unique_ids",False),("manifest.json","auto_retry",True),("manifest.json","prior_index_sha","c"*64),
          ("summary.json","runtime_off",False),("organizations_intent.json","path",bridge.AUTH)]:
            obj=bridge.decode(raw[filename]);obj[key]=value
            with self.assertRaises(ValueError):bridge.diagnostics(dict(raw,**{filename:bridge.enc(obj)}),"a"*64,"b"*64,t)
        with self.assertRaises(ValueError):bridge.diagnostics({k:v for k,v in raw.items() if k!="auth_intent.json"},"a"*64,"b"*64,t)
    def test_exact_rollback_and_synthetic_commit_nonreplay(self):
        baseline=self.load();self.assertTrue(self.sql.endswith("ROLLBACK;\n"))
        p=self.run_sql(self.sql);self.assertEqual(p.returncode,0,p.stderr.decode())
        self.assertIn(b"CORE_SAME_ACCOUNT_SIX_ATTEMPTS_REVIEW_HELD_ROLLBACK",p.stdout)
        self.assertEqual(fixture.hashes(),baseline)
        # Only this disposable synthetic fixture changes the terminal ROLLBACK.
        p=self.run_sql(self.sql[:-len("ROLLBACK;\n")]+"COMMIT;\n");self.assertEqual(p.returncode,0,p.stderr.decode())
        rows,_=fixture.hashes();self.assertEqual(len(rows),6);self.assertTrue(set(map(tuple,baseline[0]))<=set(map(tuple,rows)))
        account=query("SELECT revision::text,credential_fingerprint,held,owner,request,company_key_verified FROM "+Q+"account")[0]
        self.assertEqual(account,(self.rev,self.new["credential_fingerprint"],True,None,None,False))
        self.assertEqual(query("SELECT count(*) FROM "+Q+"method WHERE bucket='auth' AND not_before>clock_timestamp()+interval '59 minutes'")[0][0],1)
        self.assertEqual(query("SELECT count(*) FROM "+Q+"method WHERE bucket='dictionary' AND not_before>clock_timestamp()+interval '9 minutes'")[0][0],1)
        intact=fixture.hashes();p=self.run_sql(self.sql);self.assertNotEqual(p.returncode,0)
        self.assertEqual(fixture.hashes(),intact)
    def test_changed_history_or_live_lease_rejects(self):
        self.load()
        query("UPDATE "+Q+"method SET not_before=clock_timestamp() WHERE bucket='metadata'")
        intact=fixture.hashes();self.assertNotEqual(self.run_sql(self.sql).returncode,0);self.assertEqual(fixture.hashes(),intact)
        query("UPDATE "+Q+"account SET lease_until=clock_timestamp()+interval '1 day'")
        intact=fixture.hashes();self.assertNotEqual(self.run_sql(self.sql).returncode,0);self.assertEqual(fixture.hashes(),intact)
