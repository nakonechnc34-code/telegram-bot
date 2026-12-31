"""Disposable PG17 state classification, no actual provider/source."""
import json
from pathlib import Path
import subprocess as sp
import sys
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parent))
import diagnose_identity_ledger as d

name=sys.argv[1]
def db(sql,args=()):
    r=sp.run(["docker","exec","-i",name,"psql","-XAtq","-U","postgres","-d","wokker_iiko_qualification","-v","ON_ERROR_STOP=1",*args],
             input=sql.encode(),capture_output=True,check=True)
    return r.stdout
oid=db("SELECT oid::text FROM pg_database WHERE datname=current_database()").decode().strip()
a,rev,owner,req,owner2,req2=[str(uuid4()) for _ in range(6)]
fp="f"*64
db(f"""INSERT INTO wokker_iiko_admission.account(account,revision,active,credential_fingerprint,owner_verified,shared_verified,account_seconds,bucket_seconds,lease_seconds,ledger_limit)
 VALUES('{a}','{rev}',true,'{fp}',true,true,2,600,60,1000);
 INSERT INTO wokker_iiko_admission.method SELECT account,bucket FROM wokker_iiko_admission.account CROSS JOIN unnest(ARRAY['auth','dictionary','metadata','olap']) AS bucket;""")
def check(category,attempts):
    raw=db(d.SQL,("-v","expected_oid="+oid))
    assert not any(v.encode() in raw for v in (a,rev,owner,req,owner2,req2,fp))
    report=d.validate(json.loads(raw))
    assert report["attempt_count"]==attempts and d.category(report)==category,(report,d.category(report))
    return report
assert db(d.SQL,("-v","expected_oid=999999"))==b""
check("NO_DURABLE_CLAIM_NO_GATED_PROVIDER_REQUEST",0)
db(f"""UPDATE wokker_iiko_admission.account SET owner='{owner}',request='{req}',lease_until=clock_timestamp()+interval '60 seconds',observed_at=clock_timestamp();
INSERT INTO wokker_iiko_admission.attempt(account,request,owner,lane,method,state)VALUES('{a}','{req}','{owner}','sales','{d.AUTH}','claimed')""")
r=check("AUTH_CLAIMED_FINISH_NOT_PERSISTED_HOLD",1)
assert r["accounts"][0]["owner_reserved"] and r["attempts"][0]["current_reservation"]
db("UPDATE wokker_iiko_admission.attempt SET state='uncertain'; UPDATE wokker_iiko_admission.account SET held=true")
check("AUTH_UNCERTAIN_PROVIDER_OUTCOME_OR_FENCE_HOLD",1)
db("UPDATE wokker_iiko_admission.attempt SET state='complete'; UPDATE wokker_iiko_admission.account SET held=false,owner=NULL,request=NULL,lease_until=NULL")
check("AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD",1)
db(f"INSERT INTO wokker_iiko_admission.attempt(account,request,owner,lane,method,state)VALUES('{a}','{req2}','{owner2}','sales','{d.TREE}','complete')")
check("AUTH_TREE_CLASSIFIED_COMPLETE_IDENTITY_RESULT_ABSENT_OR_UNVERIFIED_HOLD",2)
db(f"UPDATE wokker_iiko_admission.attempt SET state='limited',limited_recorded=true WHERE method='{d.TREE}'")
check("TREE_RATE_LIMIT_FEEDBACK_HOLD",2)
db(f"UPDATE wokker_iiko_admission.attempt SET method='DO_NOT_DISCLOSE' WHERE method='{d.TREE}'")
raw=db(d.SQL,("-v","expected_oid="+oid))
assert b"DO_NOT_DISCLOSE" not in raw
check("UNEXPECTED_ATTEMPTS_HOLD",2)
print("DURABLE_PG17_READ_ONLY_STATE_CLASSIFICATION_NO_PRIVATE_VALUES_OK")
