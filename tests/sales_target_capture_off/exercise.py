import copy
from datetime import datetime,timedelta,timezone
import json
import subprocess as sp
import sys
import unittest
from deploy.sales_warmup_off import capture as c,verify as v

NOW=datetime.now(timezone.utc)
def db(sql,args=()):
    r=sp.run(["docker","exec","-i","sales-capture-pg","psql","-XqAtw","-U","postgres","-d","postgres","-v","ON_ERROR_STOP=1",*args],
         input=sql,stdout=sp.PIPE,stderr=sp.PIPE)
    assert r.returncode==0,r.stderr.decode()
    return r.stdout
def h(s):return v.digest(s)
def fixture():
    raw=db(b"""SELECT json_build_object('db',current_database(),'db_oid',(SELECT oid FROM pg_database WHERE datname=current_database()),
      'role',current_user,'version',current_setting('server_version_num'),'port',current_setting('port'),
      'socket',current_setting('unix_socket_directories'),'data_dir',current_setting('data_directory'),
      'system_id',(SELECT system_identifier::text FROM pg_control_system()));""")
    identity=json.loads(raw)
    target=db(c.freeze_query(),c.identity_args(identity))
    source=db((c.HERE/"final_freeze_sales_protected.sql").read_bytes())
    directory,_,_=c.parse_groups(target,target=True)
    assert len(directory)==14
    company=h("company")
    auth=dict(format="SALES_INDEPENDENT_CORE_MAPPING_V1",company=company,
         account="00000000-0000-0000-0000-000000000033",revision="00000000-0000-0000-0000-000000000034",
         checked_at=(NOW-timedelta(minutes=1)).isoformat(),expires_at=(NOW+timedelta(minutes=20)).isoformat(),
         active_count=14,provider=[],approved=[],provider_receipt=h("provider"),mapping_receipt=h("map"))
    for j,d in enumerate(directory,1):
        u="00000000-0000-0000-0000-"+str(j).zfill(12)
        auth["provider"].append(dict(department=u))
        auth["approved"].append(dict(restaurant=d["restaurant"],department=u,mapping=h(d["restaurant"])))
    arm=dict(company=company,source_identity=h("source"),target_identity=h("target"),
         expires_at=(NOW+timedelta(minutes=20)).isoformat())
    return arm,auth,source,target,identity

class Capture(unittest.TestCase):
    def setUp(self):self.a,self.auth,self.s,self.t,self.i=copy.deepcopy(FIXTURE)
    def create(self):return c.create_evidence(self.a,self.auth,self.s,self.t,now=NOW)
    def test_receipt_generated_exact(self):
        m,f=self.create()
        self.assertEqual(len(m["directory"]),14);self.assertEqual(len(f["source"]),7)
        self.assertEqual(f["source"],f["target"])
        self.assertEqual(m["directory_receipt"],c.sha256(self.t).hexdigest())
        v.mapping(m["directory"],m["provider"],m["approved"],m["active_count"])
    def test_wrong_identity_skips_rows(self):
        self.i["system_id"]="1"*20
        self.assertEqual(db(c.freeze_query(),c.identity_args(self.i)).strip(),b"IDENTITY_HOLD")
    def test_missing_source_group(self):
        self.s=b"\n".join(line for line in self.s.splitlines() if not line.startswith(b"PROTECTED|sales_records_protected"))
        self.assertRaises(ValueError,self.create)
    def test_changed_protected_value(self):
        db(b"UPDATE public.sales_records SET amount=456;")
        try:
            self.t=db(c.freeze_query(),c.identity_args(self.i));self.assertRaises(ValueError,self.create)
        finally:db(b"UPDATE public.sales_records SET amount=123;")
    def test_dispatched_not_replayed(self):
        db(b"UPDATE public.sales_telegram_dispatches SET payload='changed';")
        try:
            self.t=db(c.freeze_query(),c.identity_args(self.i));self.assertRaises(ValueError,self.create)
        finally:db(b"UPDATE public.sales_telegram_dispatches SET payload='fixture';")
    def test_closed_not_admitted(self):
        db(b"UPDATE public.restaurants SET force_status='closed' WHERE key='Point_2';")
        try:
            self.t=db(c.freeze_query(),c.identity_args(self.i));self.assertRaises(ValueError,self.create)
        finally:db(b"UPDATE public.restaurants SET force_status='open' WHERE key='Point_2';")
    def test_source_has_directory_holds(self):
        self.s=self.t;self.assertRaises(ValueError,self.create)
    def test_unrelated_org_count_cannot_substitute(self):
        self.auth["active_count"]=18;self.assertRaises(ValueError,self.create)
    def test_wrong_mapping_holds(self):
        self.auth["approved"][0]["department"]=self.auth["approved"][1]["department"]
        self.assertRaises(ValueError,self.create)
if __name__=="__main__":
    FIXTURE=fixture();unittest.main(argv=[sys.argv[0]])
