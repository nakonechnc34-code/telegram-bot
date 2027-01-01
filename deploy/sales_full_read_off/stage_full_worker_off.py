#!/usr/bin/env python3
"""Stage isolated full Sales worker files/receipt only. Never Docker/HBA/LOGIN.

Run only after separate approved private reader preparation. Exact files
from the reviewed source and original legacy revision; no provider/data
query, no old portal changes, no worker start. Key never printed.
"""
import argparse,hashlib,json,os,re,secrets,stat
from pathlib import Path
UID,GID,PORTAL_UID=10008,11008,19002
STATE=Path("/mnt/wokker-db-secure/sales-full-reader-runtime-v1")
CURRENT=Path("/mnt/wokker-db-secure/sales-core-normalized-reader-v1")
SOURCE_HEAD="e15617b36c4c67f73f1ccbe2d97a7a8a15e031b1"
LEGACY_HEAD="65f2deff806eac5ce31913ce66597437baf08af8"
HISTORY_SHA="6494733ac15bfdf4a2d53b64e2bf592dcad0de8eeab4ad71164ecf94f275c0a2b"
VIEW_DIGEST="a55557ee3ac8776009d6d486228ec34a75f565341cddd144c5cca513953d5f81"
CODE={"private_reader_runtime.py":"9a05b875b00f6a2c39ace61070584b1cf5461158","legacy_reader.py":"a727d0fc09dc79738fed6d8f473bea455f40fc87","native_gateway.py":"01b0f85bc14f94cb9d8e1e5ca59ce15861adef6c","current_source.py":"304830e8b4253492c1baf7ccb4b266ba20825989"}
LEGACY={"routes/sales.py":"d29060a774063cb0bf527de81c485b2f58ceb233","routes/sales_rating_board.py":"21c9a928c0617a1fbb49bfe74964e83c57f08446","utils/sales_directory.py":"01113ef532c1aeac37f167ca8fd23f9d9deb54e5","utils/sales_check_values.py":"8b77e67de3e1742484b6c03f986487cc696c05ef","utils/sales_executive_compact.py":"c7288d80cb1b059a90aade99cf2a3b433767d146","utils/sales_hourly_plan.py":"0e4fa298e4380d461df0c5d61f44b376a89fa6de","utils/sales_restaurant_status.py":"52a2d7112f28cfcf36e423a3676f825ee8b6c28d","utils/iiko_rating_worker.py":"d101a11b50e1ce92ee366024c6d2b6c4b62932f3","utils/iiko_sales_worker.py":"9fafa8af809d14f0ad05edcd2a05696b3df97922","utils/sales_product_rating.py":"4cb1f66db16c94b592081715789182aceffd6ed4","utils/sales_monthly_plan.py":"95428c9e471db64b83cf5743fff60f25def714b1"}
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def canon(v):return (json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
def raw(p,maxsize=500000):
    p=Path(p);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_NOFOLLOW|os.O_RDONLY)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(s.st_uid==0 and stat.S_ISREG(s.st_mode) and not s.st_mode&0o022 and s.st_nlink==1 and 0<s.st_size<=maxsize)
        b=f.read(maxsize+1);need(len(b)==s.st_size);return b
def mkdir(p,group,mode):
    p.mkdir(mode=mode);os.chown(p,0,group);os.chmod(p,mode)
def write(p,b,group,mode):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno());os.fchown(w.fileno(),0,group);os.fchmod(w.fileno(),mode)
def source_files(root,pins):
    root=Path(root);need(root.is_absolute() and root.resolve()==root)
    out={}
    for name,pin in pins.items():
        b=raw(root/name);need(gitblob(b)==pin);out[name]=b
    return out
def runtime_args(image,mode):
    need(type(image)is str and re.fullmatch(r"sha256:[a-f0-9]{64}",image) and mode in ("OFF","IMMUTABLE_POINTER_V1"))
    args=["docker","run","--pull","never","--rm","--name","wokker-sales-full-reader-private","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user",f"{UID}:{GID}","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m","--memory","384m","--cpus","1","--pids-limit","32",
      "-v",str(STATE/"code")+":/worker-code:ro","-v",str(STATE/"legacy")+":/sales-legacy-source:ro","-v",str(STATE/"reader-proof")+":/run/sales-full-reader-proof:ro",
      "-v","/mnt/wokker-db-secure/socket:/mnt/wokker-db-secure/socket:ro","-v","/run/wokker-sales-full-reader:/run/wokker-sales-full-reader:rw"]
    if mode=="IMMUTABLE_POINTER_V1":args+=["-v",str(CURRENT)+":/sales-core-normalized-reader:ro"]
    return args+["--entrypoint","python",image,"-I","-B","/worker-code/private_reader_runtime.py"]
def stage(a):
    need(os.geteuid()==0 and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",a.approval_reference) and not STATE.exists() and STATE.parent.resolve()==STATE.parent and STATE.parent.is_mount() and STATE.parent.stat().st_uid==0)
    code=source_files(a.code_dir,CODE);legacy=source_files(a.legacy_dir,LEGACY);historical=raw(a.historical,65536);need(sha(historical)==HISTORY_SHA)
    proof=json.loads(historical);need(proof.get("kind")=="RESTORED_LOCAL_HISTORY_PRIOR_PARITY_REPORTED_RAW_RECEIPTS_MISSING" and proof.get("source_target_machine_verified") is proof.get("fresh_current_qualified") is proof.get("publication_allowed") is False and proof.get("certified_through")=="2026-12-29")
    if a.current_source_mode=="IMMUTABLE_POINTER_V1":
        x=CURRENT.lstat();need(CURRENT.resolve()==CURRENT and stat.S_ISDIR(x.st_mode) and x.st_uid==0 and x.st_gid==GID and stat.S_IMODE(x.st_mode)==0o750)
    args=runtime_args(a.image_id,a.current_source_mode)
    key=secrets.token_bytes(32)
    receipt={"format":"WOKKER_SALES_FULL_PRIVATE_READER_RUNTIME_V1","source_head":SOURCE_HEAD,"code_sha256":{k:sha(v) for k,v in code.items()},"historical_boundary_sha256":HISTORY_SHA,"peer_key_sha256":sha(key),"view_digest":VIEW_DIGEST,
        "reader_uid":UID,"reader_gid":GID,"portal_uid":PORTAL_UID,"database_oid":5,"target_system_identifier":"7725413652487463386","approval_reference":a.approval_reference,"provider_calls":False,"business_writes":False,"publication_allowed":False,"current_source_mode":a.current_source_mode}
    rb=canon(receipt);portal=canon({"format":"WOKKER_SALES_FULL_PORTAL_PEER_OFF_V1","source_head":SOURCE_HEAD,"runtime_receipt_sha256":sha(rb),"historical_boundary_sha256":HISTORY_SHA,"history_authority":"LOCAL_RESTORED_PRIOR_REPORT_ONLY","current_source_mode":a.current_source_mode,"peer_key_sha256":sha(key),"reader_uid":UID,"reader_gid":GID,"portal_uid":PORTAL_UID,"socket":"/run/wokker-sales-full-reader/reader.sock","provider_calls":False,"business_writes":False,"publication_allowed":False})
    plan={"format":"WOKKER_SALES_FULL_WORKER_STAGED_OFF_V1","source_head":SOURCE_HEAD,"legacy_head":LEGACY_HEAD,"image_id":a.image_id,"runtime_receipt_sha256":sha(rb),"portal_receipt_sha256":sha(portal),"historical_boundary_sha256":HISTORY_SHA,"current_source_mode":a.current_source_mode,"worker_args":args,"socket_dir_mode":"2750","socket_dir_uid":UID,"socket_dir_gid":PORTAL_UID,
        "peer_hba_login_required_separately":True,"combined_restart_guard_required":True,"worker_started":False,"public_ingress":False,"provider_calls":False,"business_writes":False}
    mkdir(STATE,0,0o700);mkdir(STATE/"code",GID,0o750);mkdir(STATE/"legacy",GID,0o750);mkdir(STATE/"reader-proof",GID,0o750);mkdir(STATE/"portal-proof",PORTAL_UID,0o750);mkdir(STATE/"portal-code",PORTAL_UID,0o750)
    for name,b in code.items():
        write(STATE/"code"/name,b,GID,0o440)
        if name!="private_reader_runtime.py":write(STATE/"portal-code"/name,b,PORTAL_UID,0o440)
    for name,b in legacy.items():
        dest=STATE/"legacy"/name
        if not dest.parent.exists():mkdir(dest.parent,GID,0o750)
        write(dest,b,GID,0o440)
    for name,b in (("runtime.json",rb),("historical-boundary.json",historical),("peer.key",key)):write(STATE/"reader-proof"/name,b,GID,0o440)
    write(STATE/"portal-proof"/"peer.json",portal,PORTAL_UID,0o440);write(STATE/"portal-proof"/"peer.key",key,PORTAL_UID,0o440)
    pb=canon(plan);write(STATE/"start-plan.json",pb,0,0o400)
    print("SALES_FULL_WORKER_SOURCE_STAGED_OFF",sha(pb),sha(rb),sha(portal),flush=True)
if __name__=="__main__":
    try:
        p=argparse.ArgumentParser();p.add_argument("--code-dir",required=True);p.add_argument("--legacy-dir",required=True);p.add_argument("--historical",required=True);p.add_argument("--image-id",required=True);p.add_argument("--current-source-mode",choices=["OFF","IMMUTABLE_POINTER_V1"],required=True);p.add_argument("--approval-reference",required=True);stage(p.parse_args())
    except Exception:print("HOLD_SALES_FULL_WORKER_SOURCE_STAGE",flush=True);raise SystemExit(78) from None
