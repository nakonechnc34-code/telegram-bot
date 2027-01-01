"""Synthetic-only chain and fixed-query negative fixture, no real PG or VPS."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from datetime import datetime, timedelta, timezone

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("recover",ROOT/"deploy/closed_portal_owner_off/recover_historical_owner.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
assert os.geteuid()==0
now=datetime.now(timezone.utc)-timedelta(days=2)
def t(delta=0):return (now+timedelta(minutes=delta)).isoformat()
def blob(x):return json.dumps(x,sort_keys=True,separators=(",",":")).encode()
def write(d,name,b):
    f=d/name;f.write_bytes(b);f.chmod(0o600)
def hold(f):
    try:f()
    except (ValueError,TypeError,KeyError,OSError):return
    raise AssertionError("Expected HOLD")
with tempfile.TemporaryDirectory() as work:
    d=Path(work)
    owner=dict(active_staff=True,checked_at=t(),current_owner=True,method="fixture prior authority",
               principal=99,sales=True,canonical_session_own99=True)
    consent=dict(checked_at=t(),owner_approval="fixture-approval",principal=99,ready="fixture-ready",requalification="fixture-refresh",scope="fixture")
    source={k:True for k in ("approved archive_cipher_prior_and_current_equal checked_at current_schema_exact_equal data_dir ddl_lines device directory_identity note pg_version physical_control_sql_equal pid port prior_restore prior_schema_target_sha256 private_socket protected_mount public_owner_verified socket socket_identity source_acl_prior_match_except_preexisting_public_owner source_catalog_verified start_epoch system_id version").split()}
    source.update(approved="fixture-prior-review",system_id="1234567890",data_dir=p.DIR,socket=p.SOCKET,port=p.PORT)
    def create(ow=owner,co=consent,src=source,over=None):
        for name,value in (("owner2.json",ow),("consent.json",co),("source.json",src)):write(d,name,blob(value))
        m={"version":"closed-archive-owner-v1","authority":{"principal":99,"current_owner_verified":True,
           "owner_authority_receipt_sha256":p.digest(blob(ow)),"consent_receipt_sha256":p.digest(blob(co)),
           "checked_at":t(1),"expires_at":t(20)},"source":{"socket":p.SOCKET,"data_dir":p.DIR,"port":55432,
           "db":"postgres","role":"postgres","version":"170012","system_id":"1234567890","source_identity_receipt_sha256":p.digest(blob(src))},
           "proof":{"plan":"/fixture/no-read","plan_sha256":"a"*64,"zip":"/fixture/no-read","zip_sha256":"b"*64,
           "source_manifest_sha256":"c"*64,"expected_files":1,"prior_independent_catalog_verified":True}}
        if over:over(m)
        write(d,"manifest2.json",blob(m));return p.digest(blob(m))
    pin=create()
    _,actual,login=p.load_chain(d,"manifest2.json",pin,"1234567890")
    assert pin==actual and login==p.digest(b"own99")
    assert p.load_chain(d,"manifest2.json",None,"1234567890")[2]==login
    hold(lambda:p.load_chain(d,"manifest2.json","d"*64,"1234567890"))
    hold(lambda:p.load_chain(d,"manifest2.json",pin,"1234567891"))
    write(d,"owner2.json",blob(dict(owner,principal=98)))
    hold(lambda:p.load_chain(d,"manifest2.json",pin,"1234567890"))
    for ow,co,src in ((dict(owner,principal=98),consent,source),
         (dict(owner,current_owner=False),consent,source),(dict(owner,canonical_session_oth98=True),consent,source),
         (owner,dict(consent,principal=98),source),(owner,dict(consent,ready=""),source),
         (owner,consent,dict(source,physical_control_sql_equal=False)),(owner,consent,dict(source,approved=""))):
        pin=create(ow,co,src)
        hold(lambda:p.load_chain(d,"manifest2.json",pin,"1234567890"))
    pin=create(over=lambda m:m["authority"].update(checked_at=datetime.now(timezone.utc).isoformat(),
      expires_at=(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat()))
    hold(lambda:p.load_chain(d,"manifest2.json",pin,"1234567890"))
    pin=create()
    (d/"owner2.json").chmod(0o644)
    hold(lambda:p.load_chain(d,"manifest2.json",pin,"1234567890"))
    (d/"owner2.json").chmod(0o600)
    q=p.query(99,login,"1234567890",5)
    assert b"READ ONLY" in q and b"system_identifier" in q and b"OWNER_AGGREGATE_MATCH_ONLY" in q
    assert b"password" not in q and b"own99" not in q and b"web_sessions" not in q
    hold(lambda:p.query(99,login,"oops",5))
    receipt=d/"new-local-receipt.json"
    p.save_private(receipt,{"owner_uid":99,"owner_login_pin":login,"activation":"HOLD"})
    assert receipt.stat().st_mode & 0o777==0o600 and b"own99" not in receipt.read_bytes()
    hold(lambda:p.save_private(receipt,{}))
print("HISTORICAL_OWNER_CHAIN_AND_TARGET_QUERY_NEGATIVES_OFF_OK")
