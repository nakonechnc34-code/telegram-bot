#!/usr/bin/env python3
"""Actual CI-only Linux peer auth + bounded private Unix socket, no host test outside runner."""
import hashlib,hmac,json,os,secrets,socket,stat,subprocess,sys,time,shutil
from pathlib import Path
from datetime import datetime,timedelta,timezone
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from deploy.closed_portal_owner_off import control_peer_review_off as review
from deploy.closed_portal_owner_off import private_control_shadow_runtime as runtime
from deploy.closed_portal_owner_off import private_employee_peer_stage as native
from deploy.closed_portal_owner_off import employee_sales_directory_peer as sales
from deploy.closed_portal_owner_off import control_composed_restart_guard as composed
assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.geteuid()==0
c,oid,sysid,routine,view,python=sys.argv[1:]
def run(cmd,input=None,ok=True):
    p=subprocess.run(cmd,input=input,capture_output=True,timeout=20,cwd='/tmp')
    if ok:assert p.returncode==0,(cmd[0],p.stderr.decode()[-1500:])
    return p
def dex(*args,input=None,ok=True):return run(["docker","exec","-i",c,*args],input,ok)
def pg(sql):return dex("psql","-X","-qAt","-v","ON_ERROR_STOP=1","-h",str(runtime.PG),"-p","55432","-U","postgres","-d","postgres",input=sql.encode()).stdout.decode().strip()
def config(name):return dex("cat","/tmp/pg/"+name).stdout
def put(name,data):dex("sh","-ec","cat > /tmp/pg/"+name,input=data)
def canon(v):return json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def write(p,b,gid):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o440)
    with os.fdopen(fd,"wb") as w:os.fchown(w.fileno(),0,gid);os.fchmod(w.fileno(),0o440);w.write(b)
def private_dir(p,gid,mode=0o750,uid=0):
    p.mkdir(mode=mode);os.chown(p,uid,gid);os.chmod(p,mode)
def as_uid(uid,gid,*cmd):
    return ["setpriv",f"--reuid={uid}",f"--regid={gid}","--clear-groups",*cmd]
assert review.PG_ACL_BEFORE==native.ACL_EXTENDED_RAW
assert not os.path.lexists(runtime.RECEIPT) and not os.path.lexists(runtime.SOCKET.parent)
baseline=native.HBA_PREFIX+sales.PREFIX+config("pg_hba.conf")
ident=config("pg_ident.conf")+native.IDENT_SUFFIX+sales.SUFFIX
put("pg_hba.conf",baseline);put("pg_ident.conf",ident)
assert pg("SELECT pg_reload_conf();")=="t"
os.setxattr(runtime.PG,native.ACL_XATTR,review.PG_ACL_BEFORE,follow_symlinks=False)
hb,ib,acl=review.candidate(baseline,ident,native.HBA_PREFIX,sales.PREFIX,review.PG_ACL_BEFORE)
assert hb.startswith(native.HBA_PREFIX+sales.PREFIX+review.HBA_DELTA) and hb.endswith(baseline[len(native.HBA_PREFIX+sales.PREFIX):])
assert ib==ident+review.IDENT_DELTA and acl==review.PG_ACL_AFTER
for wrong in (b"other hba",baseline+review.HBA_DELTA):
    try:review.candidate(wrong,ident,native.HBA_PREFIX,sales.PREFIX,review.PG_ACL_BEFORE)
    except RuntimeError:pass
    else:raise AssertionError("candidate drift accepted")
try:review.candidate(baseline,ident,native.HBA_PREFIX,sales.PREFIX,review.PG_ACL_AFTER)
except RuntimeError:pass
else:raise AssertionError("ACL drift accepted")
dex("groupadd","-g",str(review.GID),review.ACCOUNT)
dex("useradd","-u",str(review.UID),"-g",str(review.GID),"-M","-d","/nonexistent","-s","/usr/sbin/nologin",review.ACCOUNT)
before=(baseline,ident,review.PG_ACL_BEFORE);after=(hb,ib,acl)
target={"target_db_oid":int(oid),"target_system_id":sysid}
old_plan={"hba_after":review.sha(baseline),"ident_after":review.sha(ident)}
old_peer={"plan":{"identity":target,"socket_identity":runtime.socket_identity()}}
control_plan={"target":target,"socket_identity":runtime.socket_identity(),"view_digest":view,"routine_digest":routine}
class FixturePG:
    HBA="pg_hba.conf";IDENT="pg_ident.conf";SOCKET=runtime.PG;ACL_XATTR=native.ACL_XATTR;ACL_EXTENDED_RAW=review.PG_ACL_BEFORE;HBA_PREFIX=native.HBA_PREFIX
    @staticmethod
    def config(name):return config(name),None
    @staticmethod
    def pg(sql):return pg(sql)
fixture_state=Path("/tmp/control-compose-fixture");fixture_state.mkdir(mode=0o700)
for n in ("employee_control_public_usage_exact_callable_postverify.sql","employee_control_public_usage_exact_callable_active_catalog.sql","employee_control_public_usage_exact_callable_catalog.sql"):
    (fixture_state/n).write_bytes((HERE/n).read_bytes());(fixture_state/n).chmod(0o600)
composed.STATE=fixture_state
def verify_phase(expected):
    assert composed.verify_control(FixturePG,control_plan,before,after,old_plan,old_peer,sales)==expected
verify_phase("BASELINE")
for cur,active in (((hb,ident,review.PG_ACL_BEFORE),False),((baseline,ib,acl),False),((baseline,ident,review.PG_ACL_BEFORE),True)):
    try:composed.phase(*cur,active,before,after)
    except RuntimeError:pass
    else:raise AssertionError("partial/active before delta accepted")
put("pg_ident.conf",ib);verify_phase("IDENT_STAGED")
put("pg_hba.conf",hb);verify_phase("HBA_STAGED")
os.setxattr(runtime.PG,native.ACL_XATTR,acl,follow_symlinks=False);verify_phase("ACL_STAGED")
assert pg("SELECT pg_reload_conf();")=="t";review.verify_candidate_map(pg)
assert os.getxattr(runtime.PG,native.ACL_XATTR)==acl
run(["groupadd","-g",str(review.GID),review.ACCOUNT]);run(["useradd","-u",str(review.UID),"-g",str(review.GID),"-M","-d","/nonexistent","-s","/usr/sbin/nologin",review.ACCOUNT])
pg("ALTER ROLE wokker_control_read LOGIN CONNECTION LIMIT 2;");verify_phase("PRIVATE_LOGIN")
# Exact peer rule admits only dedicated account on target database.
for uid,dbname in ((review.UID,"template1"),(review.PORTAL_UID,"postgres")):
    p=run(["docker","exec","--user",str(uid)+":"+str(review.GID),c,"psql","-w","-X","-qAt","-h",str(runtime.PG),"-p","55432","-U",review.ROLE,"-d",dbname,"-c","SELECT 1"],ok=False)
    assert p.returncode!=0
private_dir(runtime.RECEIPT,review.GID)
private_dir(runtime.SOCKET.parent,review.PORTAL_UID,0o2710,review.UID)
portal_dir=Path("/run/wokker-control-peer-ci-client");private_dir(portal_dir,review.PORTAL_UID)
key=secrets.token_bytes(32);write(runtime.RECEIPT/"hmac.key",key,review.GID);write(portal_dir/"hmac.key",key,review.PORTAL_UID)
now=datetime.now(timezone.utc)
v={"format":"WOKKER_CONTROL_PRIVATE_SHADOW_V1","approval_pin":"a"*64,"plan_pin":"b"*64,"target_db_oid":int(oid),"target_system_id":sysid,
 "pg_socket_identity":runtime.socket_identity(),"hba_sha256":review.sha(hb),"ident_sha256":review.sha(ib),"acl_sha256":review.sha(acl),
 "public_digest":routine,"view_digest":view,"source_sha256":{n:review.sha((HERE/n).read_bytes()) for n in runtime.PIN_FILES},
 "key_sha256":review.sha(key),"created_at":now.isoformat(),"expires_at":(now+timedelta(minutes=3)).isoformat(),
 "shadow_only":True,"public_ingress":False,"business_writes":False,"provider_calls":False}
write(runtime.RECEIPT/"receipt.json",canon(v),review.GID)
env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","HOME":"/nonexistent"}
# Runner's home is private; materialize only tracked Python library/reader
# source into a disposable traversable root-owned fixture, never chmod home.
lab=Path("/tmp/control-peer-ci-src");lab.mkdir(mode=0o755)
for name in ("config.py","db.py"):shutil.copyfile(ROOT/name,lab/name)
for name in ("routes","utils","middleware"):
    shutil.copytree(ROOT/name,lab/name,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
lab_here=lab/"deploy/closed_portal_owner_off";lab_here.mkdir(parents=True,mode=0o755)
for name in runtime.PIN_FILES:shutil.copyfile(HERE/name,lab_here/name)
for path in lab.rglob("*"):
    if path.is_dir():path.chmod(0o755)
    elif path.is_file():path.chmod(0o644)
child=subprocess.Popen(as_uid(review.UID,review.GID,python,"-I","-B",str(lab_here/"private_control_shadow_runtime.py"),"--approved-private-shadow"),
 stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,cwd=lab)
client=r"""
import json,socket,hmac,hashlib
from pathlib import Path
def enc(v):return json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
key=Path('/run/wokker-control-peer-ci-client/hmac.key').read_bytes()
def req(path,actor,scope,body,wrong=False):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(8);s.connect('/ctrl/read.sock');f=s.makefile('rb')
        nonce=f.read(32).decode()
        raw=enc([actor,scope,body])
        message=json.dumps(['POST',path,'',nonce,hashlib.sha256(raw).hexdigest()],ensure_ascii=True,separators=(',',':')).encode()
        sig=hmac.new(b'x'*32 if wrong else key,message,hashlib.sha256).hexdigest()
        s.sendall(enc([path,nonce+'.'+sig])+b'\n'+raw+b'\n')
        return json.loads(f.readline())
owner={'user_id':1,'position':'HR','is_admin':True,'is_super_admin':False}
tu={'user_id':1,'position':'Территориальный управляющий','is_admin':False,'is_super_admin':False}
registry='/api/portal/control/registry';report='/api/portal/control/report'
a=req(registry,owner,'network',{'mode':'completed'});assert a[0]==200 and [x['id'] for x in a[2]['checks']]==['1']
b=req(report,tu,'territory',{'id':'1'});assert b[0]==200 and b[2]['sections'][0]['passed']==1
assert req(registry,tu,'network',{'mode':'completed'})[0]!=200
assert req(registry,{**tu,'user_id':99},'territory',{'mode':'completed'})[2]['checks']==[]
assert req(report,tu,'territory',{'id':'2'})[0]==404
assert req(registry,owner,'network',{'mode':'completed'},wrong=True)[0]!=200
print('CONTROL_PRIVATE_PEER_SCOPE_HMAC_OK')
"""
try:
    for _ in range(120):
        if child.poll() is not None:raise AssertionError(child.communicate()[0].decode()+" "+child.communicate()[1].decode())
        if runtime.SOCKET.exists() and stat.S_IMODE(runtime.SOCKET.stat().st_mode)==0o660:break
        time.sleep(.1)
    else:raise AssertionError("socket not ready")
    assert runtime.SOCKET.stat().st_uid==review.UID and runtime.SOCKET.stat().st_gid==review.PORTAL_UID
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(5);s.connect(str(runtime.SOCKET));assert json.loads(s.makefile("rb").readline())==[403,None,{}]
    good=run(as_uid(review.PORTAL_UID,review.PORTAL_UID,python,"-I","-B","-c",client))
    assert b"CONTROL_PRIVATE_PEER_SCOPE_HMAC_OK" in good.stdout
    print(good.stdout.decode().strip(),flush=True)
finally:
    if child.poll() is None:child.terminate()
    out,err=child.communicate(timeout=15)
    assert child.returncode==0,(out.decode(),err.decode()[-1500:])
    assert not runtime.SOCKET.exists()
    assert b"CONTROL_PRIVATE_SHADOW_PEER_READY_NO_PUBLIC" in out
    pg("ALTER ROLE wokker_control_read NOLOGIN CONNECTION LIMIT 0;")
    assert pg("SELECT count(*) FROM pg_stat_activity WHERE usename='wokker_control_read';")=="0"
    verify_phase("ACL_STAGED")
    os.setxattr(runtime.PG,native.ACL_XATTR,review.PG_ACL_BEFORE,follow_symlinks=False);verify_phase("HBA_STAGED")
    put("pg_hba.conf",baseline);verify_phase("IDENT_STAGED")
    put("pg_ident.conf",ident);verify_phase("BASELINE")
    assert pg("SELECT pg_reload_conf();")=="t"
    assert config("pg_hba.conf")==baseline and config("pg_ident.conf")==ident and os.getxattr(runtime.PG,native.ACL_XATTR)==review.PG_ACL_BEFORE
print("CONTROL_PRIVATE_SHADOW_ACTUAL_PEER_AUTH_AND_ADDITIVE_DELTA_OK")
print("CONTROL_COMPOSED_EXACT_DELTA_TRANSITION_AND_REVERSE_OK")
