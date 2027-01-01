"""Synthetic runtime receipt only. No actual source or credentials."""
import importlib.util
import json
from pathlib import Path
from datetime import datetime,timedelta,timezone
root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("private_runtime",root/"deploy/closed_portal_owner_off/private_owner_runtime.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
now=datetime.now(timezone.utc)
v={"format":"WOKKER_OWNER_PRIVATE_RUNTIME_V1","mode":"PRIVATE_OWNER_SMOKE_ONLY",
 "runtime_uid":10001,"runtime_gid":10001,"owner_uid":99,"session_secret":"0123456789abcdef"*4,
 "stage_plan_pin":"a"*64,"stage_applied_manifest_pin":"b"*64,"runtime_approval_pin":"c"*64,
 "hba_peer_review_pin":"d"*64,"source_receipt_pin":"e"*64,
 "target_system_id":"1234567890","target_db_oid":5,"pg_socket_device":7,"pg_socket_inode":88,
 "created_at":now.isoformat(),"expires_at":(now+timedelta(minutes=20)).isoformat(),
 "public_ingress":False,"module_writes":False}
def parse(x,uid=10001,gid=10001,groups=(10001,),n=now):
    return p.parse(json.dumps(x).encode(),uid,gid,groups,n)
def hold(f):
    try:f()
    except (RuntimeError,ValueError,TypeError):return
    raise AssertionError("Expected HOLD")
assert parse(v)[0]==v
for x in (dict(v,public_ingress=True),dict(v,module_writes=True),dict(v,runtime_approval_pin=v["stage_plan_pin"]),
          dict(v,session_secret="a"*64),dict(v,expires_at=(now+timedelta(minutes=31)).isoformat()),
          dict(v,expires_at=(now-timedelta(seconds=1)).isoformat()),dict(v,owner_uid=0),dict(v,extra=True)):
    hold(lambda:parse(x))
hold(lambda:parse(v,uid=0))
hold(lambda:parse(v,groups=(0,10001)))
hold(lambda:parse(v,groups=(10001,10002)))
print("PRIVATE_RUNTIME_RECEIPT_EXPIRY_NEGATIVES_OK")
