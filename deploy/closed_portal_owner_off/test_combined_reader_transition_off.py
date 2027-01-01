"""Offline exact lane ordering, optional approvals and operator source bundle."""
import hashlib,json
from pathlib import Path
from deploy.closed_portal_owner_off import combined_reader_transition_off as t
from deploy.closed_portal_owner_off import combined_reader_peer_delta as d
from deploy.closed_portal_owner_off import control_peer_review_off as c
from deploy.closed_portal_owner_off import control_sales_combined_restart_guard as g
native=b"native\n";preview=b"preview\n";base=(native+preview+b"old\n",b"old ident\n",c.PG_ACL_BEFORE)
for index in (0,1):
 for other in range(4):
  for initial in range(4):
   pair=(initial,other) if index==0 else (other,initial)
   for target in (0,3):
    curr=pair;out=t.steps(pair,index,target)
    for field,old,new in out:
     assert old==curr and old[1-index]==new[1-index]==other
     x=d.candidate(base,native,preview,*old);y=d.candidate(base,native,preview,*new)
     assert [i for i in range(3) if x[i]!=y[i]]==[{"hba":0,"ident":1,"acl":2}[field]]
     curr=new
    assert curr[index]==target and curr[1-index]==other
assert [x[0] for x in t.steps((0,0),1,3)]==["ident","hba","acl"]
assert [x[0] for x in t.steps((3,3),1,0)]==["acl","hba","ident"]
assert t.approval_pin("sales","1"*64,"2"*64)!=t.approval_pin("control","1"*64,"2"*64)
for lane in (0,1):
 for cp in d.NAMES+("PRIVATE_LOGIN",):
  for sp in d.NAMES+("PRIVATE_LOGIN",):
   q={"control_approval_pin":None,"sales_approval_pin":None};q[("control","sales")[lane]+"_approval_pin"]="a"*64
   phase=(cp,sp)
   try:g.approved_phases(q,phase)
   except RuntimeError:assert phase[1-lane]!="BASELINE"
   else:assert phase[1-lane]=="BASELINE"
files={f:hashlib.sha256((Path(t.__file__).parent/f).read_bytes()).hexdigest() for f in t.BOOTFILES}
print("COMBINED_READER_SOURCE_BUNDLE_SHA256",hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest())
print("COMBINED_READER_OPTIONAL_LANE_EXACT_TRANSITION_REVERSE_OK")
