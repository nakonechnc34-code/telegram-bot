"""Synthetic evidence contract only; no real source class or provider proof."""
import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import subprocess
import sys
import unittest

from deploy.sales_warmup_off import verify as v

NOW = datetime(2027,1,1,12,0,tzinfo=timezone.utc)
def h(s): return v.digest(str(s))
def fixture():
    # The disposable PG17 fixture is read in a single transaction with
    # read-only enabled. SQL uses exact keys and UUIDs, never names.
    rows=json.loads(subprocess.check_output([sys.argv[1], "exec", "sales-warmup-pg", "psql",
         "-XqAt", "-U","postgres","-d","postgres","-v","ON_ERROR_STOP=1",
         "-c", """BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
         SELECT json_build_object('readonly',current_setting('transaction_read_only'),
              'version',current_setting('server_version_num'),'rows',
              (SELECT json_agg(json_build_object('restaurant',d.restaurant,'department',p.department::text)
                ORDER BY d.restaurant COLLATE "C")
                FROM warmup.directory d JOIN warmup.approved a USING(restaurant)
                JOIN warmup.provider p USING(department)));
         ROLLBACK;"""],text=True))
    assert rows["readonly"]=="on" and rows["version"]=="170012"
    data=rows["rows"]; assert len(data)==14
    company=h("company")
    account="00000000-0000-0000-0000-000000000033";revision="00000000-0000-0000-0000-000000000034"
    m=dict(format="SALES_APPROVED_MAPPING_V1",company=company,account=account,revision=revision,
       checked_at=(NOW-timedelta(minutes=2)).isoformat(),expires_at=(NOW+timedelta(minutes=20)).isoformat(),
       active_count=14,directory=[dict(restaurant=r["restaurant"],active=True,office=False) for r in data],
       provider=[dict(department=r["department"]) for r in reversed(data)],
       approved=[dict(**r,mapping=h(r["restaurant"])) for r in data],directory_receipt=h("dir"),
       provider_receipt=h("provider"),mapping_receipt=h("map"))
    f={k:dict(count=i,sha256=h(k)) for i,k in enumerate(sorted(v.GROUPS))}
    p=dict(format="SALES_FROZEN_PROTECTED_V1",company=company,source_identity=h("source"),
        target_identity=h("target"),source=f,target=copy.deepcopy(f))
    c=dict(format="SALES_CURRENT_READER_COMPARISON_V1",company=company,account=account,revision=revision,
        checked_at=NOW.isoformat(),rows=[])
    for r in m["approved"]:
        for day in ("2026-12-31","2027-01-01"):
            c["rows"].append(dict(**r,day=day,generation=1,source_digest=h((r,day)),
                reader_digest=h((r,day)),source_receipt=h(("src",r,day)),reader_receipt=h(("read",r,day)),
                source_class=v.CURRENT,publisher_revision="a"*40,reader_revision=v.STAGE,
                observation_at=(NOW-timedelta(minutes=1)).isoformat()))
    a=dict(format="SALES_ARCHIVE_READER_COMPARISON_V1",company=company,source_identity=p["target_identity"],
        restaurant=data[0]["restaurant"],day="2026-12-01",source_group_sha256=h("group"),reader_group_sha256=h("group"),
        source_count=2,reader_count=2,source_class=v.HISTORICAL,historical_only=True,iiko_certified=False,
        checks=None,discounts=None,route_status=404)
    s=dict(format="SALES_OFF_STAGE_EVIDENCE_V1",stage_revision=v.STAGE,gateway_revision=v.GATEWAY,
        archive_revision=v.ARCHIVE,stage_receipt=h("s"),gateway_receipt=h("g"),current_image=h("current"),
        archive_image=h("archive"),cpu_millis=1500,memory_bytes=768*1024*1024,no_public_ports=True,
        no_provider_in_reader=True)
    return (m,p,c,a,s)

class Gate(unittest.TestCase):
    def setUp(self): self.e=copy.deepcopy(EVIDENCE)
    def good(self): return v.check(*self.e,now=NOW)
    def bad(self): self.assertRaises((ValueError,TypeError),self.good)
    def test_exact(self): self.assertEqual(self.good(),"SALES_EVIDENCE_CONSISTENT_OFF_GATEWAY_AND_HISTORY_HOLD")
    def test_provider_org_count_is_not_active_roster(self):
        self.e[0]["active_count"]=18;self.bad()
    def test_duplicate_provider(self):
        self.e[0]["provider"][1]=self.e[0]["provider"][0];self.bad()
    def test_duplicate_mapping(self):
        self.e[0]["approved"][1]["department"]=self.e[0]["approved"][0]["department"];self.bad()
    def test_closed(self):
        self.e[0]["directory"][1]["active"]=False;self.bad()
    def test_wrong_exact_key(self):
        self.e[0]["approved"][0]["restaurant"]+="x";self.bad()
    def test_stale(self):
        self.e[0]["expires_at"]=NOW.isoformat();self.bad()
    def test_frozen_same_count_changed_digest(self):
        self.e[1]["target"]["sales_records_protected"]["sha256"]=h("changed");self.bad()
    def test_missing_current(self):
        self.e[2]["rows"].pop();self.bad()
    def test_duplicate_current(self):
        self.e[2]["rows"][1]=self.e[2]["rows"][0];self.bad()
    def test_wrong_current_revision(self):
        self.e[2]["rows"][0]["reader_revision"]="b"*40;self.bad()
    def test_wrong_current_digest(self):
        self.e[2]["rows"][0]["reader_digest"]=h("wrong");self.bad()
    def test_synthetic_current(self):
        self.e[2]["rows"][0]["source_class"]="SYNTHETIC_PROJECTION_V1";self.bad()
    def test_wrong_historical_route(self):
        self.e[3]["route_status"]=200;self.bad()
    def test_archive_not_current(self):
        self.e[3]["day"]="2027-01-01";self.bad()
    def test_archive_cannot_invent_checks(self):
        self.e[3]["checks"]=0;self.bad()
    def test_archive_group_mismatch(self):
        self.e[3]["reader_group_sha256"]=h("altered");self.bad()
    def test_over_budget(self):
        self.e[4]["memory_bytes"]+=1;self.bad()
    def test_no_provider(self):
        self.e[4]["no_provider_in_reader"]=False;self.bad()
    def test_no_public_ports(self):
        self.e[4]["no_public_ports"]=False;self.bad()

if __name__=="__main__":
    EVIDENCE=fixture()
    unittest.main(argv=[sys.argv[0]])
