"""Offline materialization ONLY from separately reviewed, externally pinned facts.
No network, database, Docker, credentials, provider request or grant execution.
"""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4

UID=10011
ORIGIN="https://api-ru.iiko.services"
PATHS=["/api/v2/access_token","/api/inventory/v2/organizations/tree"]


def require(ok):
    if not ok:
        raise ValueError("HOLD")


def hexpin(x):
    require(type(x) is str and re.fullmatch("[a-f0-9]{64}",x))
    return x


def load_file(path, owner, pin=None):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as file:
        meta=os.fstat(file.fileno())
        require(stat.S_ISREG(meta.st_mode) and meta.st_uid==owner and meta.st_nlink==1
                and stat.S_IMODE(meta.st_mode) in (0o400,0o600) and 0<meta.st_size<=16384)
        raw=file.read(16385)
    h=sha256(raw).hexdigest()
    require(len(raw)<=16384 and (pin is None or h==hexpin(pin)))
    return raw,h


def decode(raw):
    def unique(items):
        result=dict(items); require(len(result)==len(items)); return result
    return json.loads(raw,object_pairs_hook=unique)


def keys(value, expected):
    require(type(value) is dict and set(value)==set(expected.split()))


def utc(value):
    dt=datetime.fromisoformat(value)
    require(dt.utcoffset()==timedelta(0)); return dt


def write(directory,name,raw,owner,mode=0o600):
    if not isinstance(raw,bytes):
        raw=json.dumps(raw,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    fd=os.open(directory/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as file:
        os.fchown(file.fileno(),owner,owner); os.fchmod(file.fileno(),mode)
        file.write(raw); file.flush(); os.fsync(file.fileno())
    return sha256(raw).hexdigest()


def assemble(proof,reviewed,pin):
    require(os.geteuid()==0 and len(Path("/proc/swaps").read_text().splitlines())==1)
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from private_tls_bridge import safe_ip
    require(any(l.split()[1:3]==["/dev/shm","tmpfs"] for l in Path("/proc/mounts").read_text().splitlines()))
    proof=Path(proof)
    require(proof.parent==Path("/dev/shm") and proof.resolve()==proof and proof.stat().st_uid==UID
            and stat.S_IMODE(proof.stat().st_mode)==0o700)
    require({p.name for p in proof.iterdir()}=={"binding","fingerprint.json","provider-ca.pem","stage"})
    stage=proof/"stage"
    require(stage.resolve()==stage and stage.is_dir() and stage.stat().st_uid==UID
            and stat.S_IMODE(stage.stat().st_mode)==0o700 and not any(stage.iterdir()))
    raw,_=load_file(reviewed,0,pin)
    doc=decode(raw)
    keys(doc,"version expires_at card fingerprint_sha256 relay_ipv4 cutover authority provider gate consent")
    now=datetime.now(timezone.utc); expiry=utc(doc["expires_at"])
    require(doc["version"]==1 and now<expiry<=now+timedelta(minutes=10))
    ip=safe_ip(doc["relay_ipv4"])
    card=doc["card"]; keys(card,"key name code")
    require(re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",card["key"]) and
           all(type(card[k]) is str and 0<len(card[k])<=n and card[k].strip()==card[k] and card[k].isprintable()
               for k,n in (("name",150),("code",40))))
    mapping=sha256(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
    fpraw,_=load_file(proof/"fingerprint.json",UID,doc["fingerprint_sha256"])
    fp=decode(fpraw); keys(fp,"credential_fingerprint company_fingerprint binding_sha256")
    for value in fp.values(): hexpin(value)
    binding_raw,binding_pin=load_file(proof/"binding",UID,fp["binding_sha256"])
    require(re.fullmatch(rb"[a-f0-9]{64}",binding_raw))
    del binding_raw
    common="checked_at expires_at"
    cut=doc["cutover"]; keys(cut,common+" legacy_deploy_sha replica_actual replica_desired integration_disconnected all_known_callers_fenced known_inflight_zero owner_no_known_external_callers unknown_external_callers_not_ruled_out quiet_since max_inflight_seconds fence_until evidence_sha256")
    require(re.fullmatch("[a-f0-9]{40}",cut["legacy_deploy_sha"]) and
            type(cut["replica_actual"]) is int and cut["replica_actual"]==0 and
            type(cut["replica_desired"]) is int and cut["replica_desired"]==0 and
            all(cut[k] is True for k in ("integration_disconnected","all_known_callers_fenced","known_inflight_zero","owner_no_known_external_callers","unknown_external_callers_not_ruled_out")) and
            cut["max_inflight_seconds"]==3600 and utc(cut["quiet_since"])+timedelta(hours=1)<=now and utc(cut["fence_until"])>=expiry)
    auth=doc["authority"]; keys(auth,common+" mapping_frozen active_not_office company_owner app_authorized identity_scope_verified evidence_sha256")
    require(all(auth[k] is True for k in ("mapping_frozen","active_not_office","company_owner","app_authorized","identity_scope_verified")))
    provider=doc["provider"]; keys(provider,common+" official_source_verified quota_policy_verified remaining_capacity_unknown ca_sha256 evidence_sha256")
    require(all(provider[k] is True for k in ("official_source_verified","quota_policy_verified","remaining_capacity_unknown")))
    ca=proof/"provider-ca.pem"
    meta=ca.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid==0 and not meta.st_mode&0o022 and 0<meta.st_size<=2_000_000
            and sha256(ca.read_bytes()).hexdigest()==hexpin(provider["ca_sha256"]))
    gate=doc["gate"]; keys(gate,common+" dedicated_cluster peer_only no_tcp database socket_dir port device inode owner_uid database_oid evidence_sha256")
    require(all(gate[k] is True for k in ("dedicated_cluster","peer_only","no_tcp")) and
            gate["database"]=="wokker_iiko_qualification" and gate["socket_dir"]=="/run/postgresql"
            and gate["port"]==5432 and gate["owner_uid"]==999
            and all(type(gate[k]) is int and gate[k]>0 for k in ("device","inode","database_oid")))
    consent=doc["consent"]; keys(consent,common+" one_shot approved trusted_tty no_screen_recording two_call_residual_risk_accepted")
    require(all(consent[k] is True for k in ("one_shot","approved","trusted_tty","no_screen_recording","two_call_residual_risk_accepted")))
    for record in (cut,auth,provider,gate,consent):
        seen,until=utc(record["checked_at"]),utc(record["expires_at"])
        require(timedelta(0)<=now-seen<=timedelta(minutes=5) and now<expiry<=until<=seen+timedelta(minutes=10))
        if record is not consent: hexpin(record["evidence_sha256"])
    # All facts above are supplied and externally reviewed; the materializer
    # never fabricates them, refreshes dates or treats a digest as authority.
    account,revision=str(uuid4()),str(uuid4())
    shared=dict(account=account,revision=revision)
    auth.update(mapping=mapping,**fp)
    provider.update(origin=ORIGIN,exact_paths=PATHS,max_calls=2,account_seconds=2,bucket_seconds=600,
                    lease_seconds=60,ledger_limit=1000,ca_path="/qualification/provider-ca.pem")
    refs={}
    for name,value in (("cutover",cut),("authority",auth),("provider",provider),("gate",gate)):
        filename=name+".json"
        refs[name]=dict(path="/qualification/"+filename,sha256=write(proof,filename,dict(shared,**value),UID))
    consent.update({name+"_sha":ref["sha256"] for name,ref in refs.items()})
    refs["consent"]=dict(path="/qualification/consent.json",sha256=write(proof,"consent.json",dict(shared,**consent),UID))
    manifest=dict(shared,version=1,mode="single_point_identity_only",card=dict(card,digest=mapping),
                  expires_at=doc["expires_at"],**refs,binding=dict(path="/qualification/binding",sha256=binding_pin),
                  state_dir="/qualification/stage")
    arm=write(proof,"manifest.json",manifest,UID)
    order=dict(version=1,host="api-ru.iiko.services",port=443,ipv4=ip,arm_sha256=arm,
                expires_at=doc["expires_at"],max_connections=2)
    orderpin=write(proof,"relay-order.json",order,0,0o400)
    # This file is NOT executed. A separate privileged review of the exact
    # SHA is necessary, against ONLY the installed dedicated cluster. Values
    # are generated UUIDs and independently checked hex, never arbitrary SQL.
    grant=f"""BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='1s';
LOCK TABLE wokker_iiko_admission.account,wokker_iiko_admission.method,wokker_iiko_admission.attempt IN EXCLUSIVE MODE;
DO $$BEGIN
 IF current_database() <> 'wokker_iiko_qualification' OR current_user <> 'postgres'
 OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses') <> ''
 OR current_setting('server_version_num') <> '170012'
 OR EXISTS (SELECT 1 FROM wokker_iiko_admission.account)
 OR EXISTS (SELECT 1 FROM wokker_iiko_admission.method)
 OR EXISTS (SELECT 1 FROM wokker_iiko_admission.attempt)
 OR (SELECT oid::int8 FROM pg_database WHERE datname=current_database()) <> {gate['database_oid']}
 OR clock_timestamp() >= '{expiry.isoformat()}'::timestamptz
 THEN RAISE EXCEPTION 'metadata grant HOLD'; END IF;
END$$;
INSERT INTO wokker_iiko_admission.account(account,revision,active,credential_fingerprint,owner_verified,shared_verified,account_seconds,bucket_seconds,lease_seconds,ledger_limit)
 VALUES('{account}','{revision}',true,'{fp['credential_fingerprint']}',true,true,2,600,60,1000);
INSERT INTO wokker_iiko_admission.method
 SELECT account,bucket FROM wokker_iiko_admission.account CROSS JOIN unnest(ARRAY['auth','dictionary','metadata','olap']) AS bucket;
COMMIT;
"""
    grantpin=write(proof,"grant-review-only.sql",grant.encode(),0,0o400)
    print("IDENTITY_MATERIALIZED_OFF_NO_DB_NO_NETWORK",flush=True)
    print("ARM_SHA="+arm,flush=True)
    print("ORDER_SHA="+orderpin,flush=True)
    print("GRANT_SHA="+grantpin,flush=True)


if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:
        print("IDENTITY_MATERIALIZER_OFF")
    else:
        try:
            require(len(sys.argv)==5 and sys.argv[1]=="--assemble" and sys.flags.isolated and __debug__)
            assemble(*sys.argv[2:])
        except BaseException:
            print("IDENTITY_MATERIALIZER_HOLD_NO_GRANT_EXECUTED",flush=True)
            raise SystemExit(78) from None
