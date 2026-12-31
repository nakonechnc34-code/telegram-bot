"""CI-only actual Ed25519 signatures, isolated user, abrupt process death and durable state."""
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
REPO_PATH=HERE.parents[1]
sys.path.insert(0,str(HERE))
from delivery import canonical,sha,REPO,ENVIRONMENT,MODULE,PROFILE
BASE="bc66249a18d11d77fe1675309630a258ac31639f"
TARGET="synthetic-wokker-target"
UID=65534
NOW=int(time.time())
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C","PYTHONDONTWRITEBYTECODE":"1"}
INITIAL={"source_sha":BASE,"config_id":sha(b"synthetic-old-config"),"artifact_sha256":sha(b"synthetic-old-artifact")}

def check(ok,why):
    if not ok:raise AssertionError(why)
def atomic(path,data,mode=0o444):
    tmp=path.with_name(path.name+".new")
    tmp.write_bytes(data);tmp.chmod(mode);os.replace(tmp,path)

def openssl(*args):
    sp.run(["/usr/bin/openssl",*map(str,args)],env=ENV,stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True,timeout=10)

class Fixture:
    def __init__(self,root,rev):
        self.root=root;self.revision=rev
        self.code=root/"code";self.keys=root/"signing";self.trust=root/"trust";self.inbox=root/"inbox"
        for path in (self.code,self.trust,self.inbox):path.mkdir(mode=0o755);path.chmod(0o755)
        self.keys.mkdir(mode=0o700)
        for name in ("delivery.py","journal.py","worker.py"):
            shutil.copyfile(HERE/name,self.code/name);(self.code/name).chmod(0o444)
        self.pins={}
        for role in ("builder","approver","revoker"):
            key=self.keys/(role+".pem");pub=self.trust/(role+".pub")
            openssl("genpkey","-algorithm","ED25519","-out",key);key.chmod(0o600)
            openssl("pkey","-in",key,"-pubout","-out",pub);pub.chmod(0o444)
            self.pins[role]=sha(pub.read_bytes())
        atomic(self.trust/"policy.json",canonical({"schema":"synthetic-trust/v1","environment":ENVIRONMENT,
             "target":TARGET,"pins":self.pins,"initial":INITIAL}))
        self.agent=["/usr/bin/setpriv","--reuid=65534","--regid=65534","--clear-groups","--no-new-privs",
                    "--bounding-set=-all","--inh-caps=-all","--ambient-caps=-all","/usr/bin/python3","-I"]
        # Real OS permissions: the worker cannot access signer private keys,
        # write the trust/inbox, use the host Docker socket or any external interface.
        code=("import os,socket,sys; assert not os.access(sys.argv[1],os.R_OK);"
              "assert not os.access(sys.argv[2],os.W_OK);assert not os.access(sys.argv[3],os.W_OK);"
              "assert not os.access('/var/run/docker.sock',os.R_OK|os.W_OK);"
              "assert {n for _,n in socket.if_nameindex()}=={'lo'};print('LEAST_PRIVILEGE_OK')")
        out=sp.check_output(self.agent+["-c",code,str(self.keys/"builder.pem"),str(self.trust),str(self.inbox)],env=ENV,text=True,timeout=10)
        check(out.strip()=="LEAST_PRIVILEGE_OK","OS confinement");print(out.strip(),flush=True)
    def state(self,name):
        path=self.root/name;path.mkdir(mode=0o700);os.chown(path,UID,UID)
        self.run(path,"bootstrap","BOOTSTRAP_SYNTHETIC_OK");return path
    def run(self,state,action,expected,*,now=NOW):
        result=sp.run(self.agent+[str(self.code/"worker.py"),"--synthetic",action,str(self.inbox),str(self.trust),
                     str(state),str(now)],env=ENV,text=True,stdout=sp.PIPE,stderr=sp.PIPE,timeout=20)
        if expected==79:
            check(result.returncode==79 and not result.stdout,"abrupt crash checkpoint")
        else:
            check(result.returncode==0 and result.stdout.strip()==expected,
                  (action,expected,result.returncode,result.stdout.strip(),result.stderr[-300:]))
    def sign(self,name,raw,role):
        atomic(self.inbox/(name+".json"),raw)
        sig=self.keys/"temp.sig"
        openssl("pkeyutl","-sign","-inkey",self.keys/(role+".pem"),"-rawin",
                "-in",self.inbox/(name+".json"),"-out",sig)
        atomic(self.inbox/(name+".sig"),sig.read_bytes());sig.unlink()
    def rev(self,generation,ids=(),hashes=(),keys=(),*,issued=NOW-2,expires=NOW+100):
        raw=canonical({"schema":"revocations/v1","target":TARGET,"generation":generation,
             "issued_at":issued,"expires_at":expires,"approval_ids":sorted(ids),"artifact_hashes":sorted(hashes),"key_hashes":sorted(keys)})
        self.sign("revocations",raw,"revoker")
    def publish(self,seq,aid,*,previous=INITIAL,source=None,artifact=None,build_patch=None,approval_patch=None,signer="approver"):
        source=source or self.revision
        artifact=artifact or (b"SYNTHETIC_NOT_OCI\x00"+source.encode()+b"\x00fixture")
        b={"schema":"build/v1","repository":REPO,"environment":ENVIRONMENT,"module":MODULE,
           "source_sha":source,"config_id":sha(b"synthetic-config:"+source.encode()),
           "artifact_sha256":sha(artifact),"artifact_size":len(artifact),"profile":PROFILE,
           "profile_checks_sha256":sha(b"synthetic-check-receipt-not-real-CI-attestation")}
        b.update(build_patch or {})
        a={"schema":"approval/v1","repository":REPO,"environment":ENVIRONMENT,"target":TARGET,"module":MODULE,
           "action":"activate","approval_id":aid,"sequence":seq,"base_sha":previous["source_sha"],
           "base_config_id":previous["config_id"],"base_artifact_sha256":previous["artifact_sha256"],
           "source_sha":b["source_sha"],"config_id":b["config_id"],"artifact_sha256":b["artifact_sha256"],
           "build_digest":sha(canonical(b)),"issued_at":NOW-2,"expires_at":NOW+100}
        a.update(approval_patch or {})
        self.sign("build",canonical(b),"builder");self.sign("approval",canonical(a),signer)
        atomic(self.inbox/"artifact.bin",artifact)
        return b,a,artifact
    def observed(self,state):
        return json.loads((state/"synthetic-runtime.json").read_bytes())
    def assert_version(self,state,value,healthy=True):
        check(self.observed(state)=={"version":value,"healthy":healthy},"runtime identity")
    def candidate_version(self,b):
        return {k:b[k] for k in ("source_sha","config_id","artifact_sha256")}
    def attempt(self,state,seq,aid,**kwargs):
        self.publish(seq,aid,**kwargs);self.run(state,"prepare","PREPARED_OK")

def negative(f):
    state=f.state("negative")
    f.rev(1)
    f.publish(1,"approval-neg1",signer="builder");f.run(state,"prepare","HOLD_SIGNATURE")
    f.publish(1,"approval-neg1",approval_patch={"target":"other-synthetic-target"});f.run(state,"prepare","HOLD_APPROVAL_BINDING")
    f.publish(1,"approval-neg1",build_patch={"repository":"wrong/repository"});f.run(state,"prepare","HOLD_BUILD_SCOPE")
    f.publish(1,"approval-neg1",build_patch={"module":"tabell"});f.run(state,"prepare","HOLD_BUILD_SCOPE")
    f.publish(1,"approval-neg1",build_patch={"source_sha":"not-sha"});f.run(state,"prepare","HOLD_BUILD_SCOPE")
    f.publish(1,"approval-neg1",approval_patch={"source_sha":"1"*40});f.run(state,"prepare","HOLD_APPROVAL_BINDING")
    f.publish(1,"approval-neg1",approval_patch={"config_id":"1"*64});f.run(state,"prepare","HOLD_APPROVAL_BINDING")
    f.publish(1,"approval-neg1",approval_patch={"artifact_sha256":"1"*64});f.run(state,"prepare","HOLD_APPROVAL_BINDING")
    f.publish(1,"approval-neg1",approval_patch={"build_digest":"1"*64});f.run(state,"prepare","HOLD_APPROVAL_BINDING")
    f.publish(1,"approval-neg1",approval_patch={"base_config_id":"1"*64});f.run(state,"prepare","HOLD_BASE_RUNTIME_MISMATCH")
    f.publish(1,"approval-neg1",approval_patch={"issued_at":NOW-300,"expires_at":NOW-1});f.run(state,"prepare","HOLD_EXPIRED_OR_FUTURE")
    f.publish(1,"approval-neg1",approval_patch={"issued_at":NOW+1,"expires_at":NOW+100});f.run(state,"prepare","HOLD_EXPIRED_OR_FUTURE")
    b,a,artifact=f.publish(1,"approval-neg1")
    f.sign("approval",b'{"schema":"approval/v1","schema":"approval/v1"}',"approver")
    f.run(state,"prepare","HOLD_DUPLICATE_FIELD")
    f.publish(1,"approval-neg1")
    atomic(f.inbox/"artifact.bin",artifact[:-1]+b"!")
    f.run(state,"prepare","HOLD_ARTIFACT_DIGEST")
    atomic(f.inbox/"artifact.bin",artifact+b"!")
    f.run(state,"prepare","HOLD_ARTIFACT_SIZE")
    f.publish(1,"approval-neg1");(f.inbox/"artifact.bin").unlink()
    os.symlink(f.trust/"builder.pub",f.inbox/"artifact.bin")
    f.run(state,"prepare","HOLD_IO")
    (f.inbox/"artifact.bin").unlink();other=f.inbox/"other.bin";atomic(other,artifact)
    os.link(other,f.inbox/"artifact.bin");f.run(state,"prepare","HOLD_DELIVERY_FILE")
    (f.inbox/"artifact.bin").unlink();other.unlink()
    f.publish(1,"approval-neg1")
    with (state/"release.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        f.run(state,"prepare","HOLD_IO")
    f.run(state,"prepare","HOLD_CLOCK_BACKWARD",now=NOW-1)
    original=(f.trust/"builder.pub").read_bytes()
    atomic(f.trust/"builder.pub",(f.trust/"approver.pub").read_bytes())
    f.run(state,"prepare","HOLD_KEY_PIN");atomic(f.trust/"builder.pub",original)
    f.sign("revocations",canonical({"schema":"revocations/v1","target":"wrong-target","generation":2,"issued_at":NOW-2,"expires_at":NOW+100,"approval_ids":[],"artifact_hashes":[],"key_hashes":[]}),"revoker")
    f.run(state,"prepare","HOLD_REVOCATION_SCOPE")
    f.rev(1,ids=["approval-neg1"]);f.run(state,"prepare","HOLD_REVOCATION_EQUIVOCATION")
    f.rev(2,ids=["approval-neg1"]);f.run(state,"prepare","HOLD_APPROVAL_REVOKED")
    f.rev(1);f.run(state,"prepare","HOLD_REVOCATION_REPLAY")
    f.rev(3);f.run(state,"prepare","HOLD_REVOCATION_REMOVAL")
    f.rev(3,ids=["approval-neg1"],issued=NOW-120,expires=NOW-1);f.run(state,"prepare","HOLD_EXPIRED_OR_FUTURE")
    b,_,_=f.publish(1,"approval-neg2")
    f.rev(3,ids=["approval-neg1"],hashes=[b["artifact_sha256"]]);f.run(state,"prepare","HOLD_APPROVAL_REVOKED")
    f.rev(4,ids=["approval-neg1"],hashes=[b["artifact_sha256"]],keys=[f.pins["builder"]])
    f.run(state,"prepare","HOLD_KEY_REVOKED")
    f.assert_version(state,INITIAL)
    print("SIGNED_BINDING_EXPIRY_REVOCATION_NEGATIVES_OK",flush=True)

def crashes(f):
    state=f.state("crashes");f.rev(1)
    f.publish(1,"approval-crash1");f.run(state,"prepare-crash",79)
    f.run(state,"reconcile","ABORTED_OK");f.run(state,"prepare","HOLD_REPLAY")
    f.attempt(state,2,"approval-crash2");f.run(state,"switch-crash-before",79)
    f.run(state,"reconcile","ABORTED_OK");f.run(state,"prepare","HOLD_REPLAY")
    f.attempt(state,3,"approval-crash3");f.run(state,"switch-crash-after",79)
    f.run(state,"reconcile-crash-before",79);f.run(state,"reconcile-crash-after",79)
    f.run(state,"reconcile","ROLLBACK_OK");f.run(state,"prepare","HOLD_REPLAY")
    f.assert_version(state,INITIAL)
    f.attempt(state,4,"approval-crash4");f.run(state,"switch-unhealthy","SWITCHED_OK")
    f.run(state,"commit","HOLD_CANDIDATE_UNHEALTHY_OR_WRONG_ROLLBACK_OK")
    f.assert_version(state,INITIAL)
    f.attempt(state,5,"approval-crash5")
    f.rev(2,ids=["approval-crash5"])
    f.run(state,"switch","HOLD_APPROVAL_REVOKED_ABORTED_OK")
    f.attempt(state,6,"approval-crash6");f.run(state,"switch","SWITCHED_OK")
    f.rev(3,ids=["approval-crash5","approval-crash6"])
    f.run(state,"commit","HOLD_APPROVAL_REVOKED_ROLLBACK_OK")
    f.assert_version(state,INITIAL)
    b,_,artifact=f.publish(7,"approval-crash7")
    f.run(state,"prepare","PREPARED_OK");f.run(state,"switch","SWITCHED_OK")
    staged=state/("artifact-"+b["artifact_sha256"])
    staged.write_bytes(artifact[:-1]+b"!");staged.chmod(0o600);os.chown(staged,UID,UID)
    f.run(state,"commit","HOLD_STAGED_DIGEST_ROLLBACK_OK")
    f.assert_version(state,INITIAL)
    b,_,_=f.publish(8,"approval-crash8")
    f.run(state,"prepare","PREPARED_OK");f.run(state,"switch","SWITCHED_OK");f.run(state,"commit-crash",79)
    candidate=f.candidate_version(b)
    f.run(state,"reconcile","ACTIVE_OK");f.assert_version(state,candidate)
    other="a"*40 if f.revision!="a"*40 else "b"*40
    f.publish(9,"approval-crash8",previous=candidate,source=other);f.run(state,"prepare","HOLD_REPLAY")
    f.publish(8,"approval-crash9",previous=candidate,source=other);f.run(state,"prepare","HOLD_REPLAY")
    f.rev(4,ids=["approval-crash5","approval-crash6","approval-crash8"])
    f.run(state,"reconcile","HOLD_CURRENT_RELEASE_REVOKED");f.assert_version(state,candidate)
    print("PERSISTENT_CRASH_REPLAY_ROLLBACK_AND_COMMIT_OK",flush=True)

def expiry_in_flight(f):
    state=f.state("expiry-flight");f.rev(1)
    f.attempt(state,1,"approval-expiry-flight");f.run(state,"switch","SWITCHED_OK")
    f.rev(2,issued=NOW+99,expires=NOW+180)
    f.run(state,"commit","HOLD_EXPIRED_OR_FUTURE_ROLLBACK_OK",now=NOW+101)
    f.assert_version(state,INITIAL)
    print("EXPIRY_DURING_RELEASE_ROLLBACK_OK",flush=True)

def unknown(f):
    state=f.state("unknown");f.rev(1)
    f.attempt(state,1,"approval-unknown");f.run(state,"switch-crash-after",79)
    bad={"source_sha":"b"*40,"config_id":"c"*64,"artifact_sha256":"d"*64}
    path=state/"synthetic-runtime.json";atomic(path,canonical({"version":bad,"healthy":True}),0o600);os.chown(path,UID,UID)
    f.run(state,"reconcile","HOLD_UNKNOWN_RUNTIME")
    f.run(state,"reconcile","HOLD_MANUAL_RECONCILIATION");f.assert_version(state,bad)
    print("UNKNOWN_RUNTIME_FAIL_CLOSED_OK",flush=True)

def main():
    if len(sys.argv)!=3 or sys.argv[1]!="--synthetic" or os.geteuid()!=0 or not __debug__:
        raise SystemExit("OFF")
    rev=sys.argv[-1]
    check(re.fullmatch("[a-f0-9]{40}",rev) and rev!=BASE,"revision")
    check({n for _,n in socket.if_nameindex()}=={"lo"},"private network required")
    check(sp.check_output(["git","-c","safe.directory="+str(REPO_PATH),"-C",str(REPO_PATH),"rev-parse","HEAD"],
                          env=ENV,text=True).strip()==rev,"exact checkout")
    sp.run(["git","-c","safe.directory="+str(REPO_PATH),"-C",str(REPO_PATH),"merge-base","--is-ancestor",BASE,rev],
           env=ENV,check=True)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="signed-release-fixture-") as directory:
        root=Path(directory);root.chmod(0o755)
        f=Fixture(root,rev);negative(f);crashes(f);expiry_in_flight(f);unknown(f)
    print("SIGNED_PULL_JOURNAL_SYNTHETIC_OK; real owner/transport/runtime HOLD",flush=True)

if __name__=="__main__":main()
