"""Pure dual-peer composition: both lanes staged or reversed independently."""
import hashlib,importlib.util,json,subprocess,tempfile
from pathlib import Path
from deploy.closed_portal_owner_off import combined_reader_peer_delta as d
from deploy.closed_portal_owner_off import control_peer_review_off as c
from deploy.closed_portal_owner_off import control_sales_combined_restart_guard as guard
ROOT=Path(__file__).resolve().parents[2]
native=b"# native 4 rules\\n";preview=b"# preview 4 rules\\n";baseline=(native+preview+b"old hba tail\\n",b"old ident\\n",c.PG_ACL_BEFORE)
# Every lane independently has 4 exact file phases; LOGIN permitted only at full.
all_bytes=set()
for a in range(4):
 for b in range(4):
  data=d.candidate(baseline,native,preview,a,b);assert data not in all_bytes;all_bytes.add(data)
  for la in (False,True):
   for lb in (False,True):
    if (la and a!=3) or (lb and b!=3):
     try:d.classify(data,baseline,native,preview,la,lb)
     except RuntimeError:pass
     else:raise AssertionError("early login accepted")
    else:assert d.classify(data,baseline,native,preview,la,lb)==("PRIVATE_LOGIN" if la else d.NAMES[a],"PRIVATE_LOGIN" if lb else d.NAMES[b])
assert len(all_bytes)==16
for bad in ((baseline[0]+b"x",baseline[1],baseline[2]),(baseline[0],baseline[1],d.acl({10008,19002})),(d.candidate(baseline,native,preview,3,3)[0],baseline[1],baseline[2])):
 try:d.classify(bad,baseline,native,preview,False,False)
 except RuntimeError:pass
 else:raise AssertionError("unreviewed mixed delta accepted")
# Compare with independently authored exact Sales candidate (not a reimplementation).
raw=subprocess.check_output(["git","show","45ab5231873850a2a3c20cf337833eca6d0dfe84:deploy/sales_full_read_off/sales_full_peer_review.py"],cwd=ROOT)
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp)/"sales.py";p.write_bytes(raw)
 spec=importlib.util.spec_from_file_location("sales_fixture",p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 only_control=c.candidate(*baseline[:2],native,preview,baseline[2])
 assert only_control==d.candidate(baseline,native,preview,3,0)
 assert m.candidate(*baseline[:2],native,preview,baseline[2],False)==d.candidate(baseline,native,preview,0,3)
 assert m.candidate(*only_control[:2],native,preview,only_control[2],True)==d.candidate(baseline,native,preview,3,3)
# Both independent reviewed plans must share exact baseline, target and current overlay.
common={k:"same" for k in ("base_ui_plan_pin","base_android_plan_pin","base_android_operator_sha256","base_android_state_sha256","base_guest_plan_pin","base_guest_operator_sha256","base_guest_state_sha256","base_image_id","caddy_sha256","target","socket_identity")}
common.update(role_nologin=True,composed_restart_operator_required=True,public_ingress=False,business_writes=False,provider_calls=False)
for k,v in zip(("hba_before","ident_before","acl_before"),baseline):common[k]=c.sha(v)
ca=d.candidate(baseline,native,preview,3,0);sa=d.candidate(baseline,native,preview,0,3)
cp=dict(common,format="WOKKER_CONTROL_PRIVATE_PEER_REVIEW_GUEST_WEB_OFF_V3",base_sales_plan_pin="preview",uid=c.UID,gid=c.GID,portal_uid=19002)
sp=dict(common,format="WOKKER_SALES_FULL_PRIVATE_PEER_REVIEW_OFF_V1",base_preview_plan_pin="preview",control_active=False,control_plan_pin=None,uid=d.SALES_UID,gid=d.SALES_GID,portal_uid=19002)
for plan,after in ((cp,ca),(sp,sa)):
 for k,v in zip(("hba_after","ident_after","acl_after"),after):plan[k]=c.sha(v)
d.validate_reviews(cp,sp,baseline,native,preview,ca,sa)
try:d.validate_reviews(cp,dict(sp,base_guest_plan_pin="changed"),baseline,native,preview,ca,sa)
except RuntimeError:pass
else:raise AssertionError("different live profile receipts accepted")
assert d.SALES_UID==10008 and 10006 not in (c.UID,d.SALES_UID) and 10007 not in (c.UID,d.SALES_UID)
# Exact Sales catalogue input and approved receipt shape.
sql=(Path(d.__file__).parent/"sales_full_private_peer_catalog.sql").read_bytes()
assert c.gitblob(sql)==d.SALES_CATALOG_BLOB
sales={"target":{"target_db_oid":5,"target_system_id":"123"},"view_digest":"a"*64}
def pg(query,variables=None):
 assert query==sql.decode() and variables==dict(expected_database_oid=5,expected_system_identifier="123",expected_view_digest="a"*64,expected_reader_login="false")
 return json.dumps(dict(kind="SALES_FULL_READ_PRIVATE_PEER_CATALOG_NO_ROWS",identity_ok=True,roles_expected=True,views_ok=True,data_acl_ok=True,capabilities_ok=True,hba_ident_syntax_ok=True,view_digest="a"*64,source_columns=82,views=14))+"\nSALES_FULL_READ_PRIVATE_PEER_CATALOG_OK"
d.verify_sales_catalog(pg,sql,sales,False)
try:d.verify_sales_catalog(lambda *a,**k:pg(*a,**k).replace('"data_acl_ok": true','"data_acl_ok": false'),sql,sales,False)
except RuntimeError:pass
else:raise AssertionError("bad Sales catalogue accepted")
print("CONTROL_SALES_TWO_LANE_EXACT_PHASE_AND_SOURCE_CONTRACT_OK")
