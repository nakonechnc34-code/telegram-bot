"""Private local HELD-only CORE fence materialization; no DB/provider access."""
from datetime import datetime,timezone,timedelta
import hashlib,importlib.util,json,os
from pathlib import Path
import re,stat,subprocess,sys

VAULT_SHA="06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0"
PHRASE="OWNER_CONFIRMED_SAME_TRIPLET_ALL_KNOWN_CALLERS_OFF_NO_INFLIGHT"
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C"}
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(s):
    need(type(s) is str and re.fullmatch("[a-f0-9]{64}",s));return s
def encode(o):return json.dumps(o,sort_keys=True,separators=(",",":")).encode()
def decode(raw):
    def pairs(xs):
        d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw,object_pairs_hook=pairs)
def utc(s):
    x=datetime.fromisoformat(s);need(type(s) is str and x.utcoffset()==timedelta(0));return x
def canonical(p):
    p=Path(p);need(p.is_absolute() and p.resolve()==p);return p
def private(p,expected=None,modes=(0o400,),limit=65536):
    p=canonical(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==0 and
          stat.S_IMODE(s.st_mode) in modes and s.st_nlink==1 and 0<s.st_size<=limit and s.st_dev==p.parent.stat().st_dev)
        raw=f.read(limit+1)
    need(0<len(raw)<=limit and (expected is None or sha(raw)==pin(expected)));return raw
def vault_module(p):
    p=canonical(p);s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==VAULT_SHA)
    spec=importlib.util.spec_from_file_location("vault_guard",p);v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v);return v
def historical(root,config,idx_pin):
    d=canonical(root/"iiko-corrected-auth-only-evidence");s=d.lstat()
    need(stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o700 and s.st_dev==root.stat().st_dev)
    idx=decode(private(d/"index.json",idx_pin))
    need(idx["version"]==1 and idx["classification"]=="CORRECTED_AUTH_HOLD_NO_RETRY" and
         idx["contains_no_binding_credentials_token_or_raw_provider_body"] is True)
    cutraw=private(d/"proof-cutover.json",idx["files"]["proof-cutover.json"])
    cut=decode(cutraw)
    need(cut["legacy_deploy_sha"]==config["legacy_sha"] and cut["quiet_since"]==config["quiet_since"]
         and type(cut["replica_actual"]) is int and cut["replica_actual"]==0 and
         type(cut["replica_desired"]) is int and cut["replica_desired"]==0
         and all(cut[k] is True for k in ("integration_disconnected","all_known_callers_fenced","known_inflight_zero","owner_no_known_external_callers")))
    return cut,sha(cutraw)
def docker_empty(work):
    work=canonical(work);cli=canonical(work/"cli")
    need(work.stat().st_uid==0 and cli.stat().st_uid==0 and work.parent==Path("/root"))
    cmd=["/usr/bin/docker","--config",str(cli),"--host=unix:///var/run/docker.sock","ps","-aq"]
    p=subprocess.run(cmd,env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
    need(p.returncode==0 and not p.stdout.strip());return True
def build(config,cut,cut_pin,index_pin,cfg_pin,owner_at,stop_at,owner_ref,phrase,current,docker_stopped):
    need(phrase==PHRASE and docker_stopped is True and re.fullmatch("[A-Za-z0-9_:.~-]{1,160}",owner_ref))
    owner=utc(owner_at);stop=utc(stop_at);quiet=utc(cut["quiet_since"])
    need(current.tzinfo is not None and current.utcoffset()==timedelta(0)
         and timedelta(0)<=current-owner<=timedelta(minutes=15)
         and quiet+timedelta(hours=1)<=owner<=current
         and current+timedelta(minutes=3)<=stop<=current+timedelta(hours=24)
         and cut["legacy_deploy_sha"]==config["legacy_sha"]
         and cut["quiet_since"]==config["quiet_since"] and re.fullmatch("[a-f0-9]{40}",config["legacy_sha"]))
    # The input phrase represents the operator's fresh verified owner statement.
    # Current remote dashboard is NOT independently verified; historic remote
    # zero replicas/Git disconnect plus fresh owner statement and current local
    # zero containers are the bounded HELD-only evidence. No future live release.
    actual=dict(version=1,action="CORE_HELD_ONLY_OLD_CLIENT_FENCE_PROVENANCE",checked_at=current.isoformat(),
       owner_attestation_at=owner_at,owner_attestation_reference=owner_ref,
       owner_same_logical_company_exact_new_triplet_18=True,owner_known_old_callers_remain_off=True,
       owner_known_inflight_zero=True,owner_off_until=stop_at,historical_amvera_stop_git_disconnect_reviewed=True,
       historical_cutover_sha256=pin(cut_pin),historical_prior_index_sha256=pin(index_pin),config_sha256=pin(cfg_pin),
       fresh_vps_docker_empty=True,current_amvera_dashboard_independently_verified=False,
       current_amvera_dashboard_unavailable_without_login=True,unknown_external_callers_not_ruled_out=True,
       local_apply_held_only=True,activation_allowed=False,provider_calls=0)
    fence=dict(version=1,action="owner_reviewed_existing_core_account_off_apply_fence",
       checked_at=current.isoformat(),quiet_since=cut["quiet_since"],fence_until=stop_at,
       legacy_deploy_sha=config["legacy_sha"],evidence_sha256=sha(encode(actual)),
       owner_attests_same_logical_company=True,owner_attests_same_new_triplet_as_diagnostics=True,
       all_known_callers_fenced=True,known_inflight_zero=True,integration_disconnected=True,
       no_new_provider_call=True,no_activation=True,independent_fence_reviewed=True)
    return actual,fence
def put(parent,name,raw):
    f=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400,dir_fd=parent)
    with os.fdopen(f,"wb") as w:w.write(raw);w.flush();os.fsync(w.fileno())
def materialize(helper,cfg,cfg_pin,root,luks,index_pin,owner_at,stop_at,name,owner_ref,phrase):
    need(re.fullmatch("wokker-core-fence-[a-z0-9-]+",name))
    v=vault_module(helper);v.environment();root=canonical(root);fd=v.vault_fd(root,luks);out=None
    try:
        config=decode(private(cfg,pin(cfg_pin),modes=(0o400,0o600)))
        need(canonical(config["vault"])==root)
        cut,cp=historical(root,config,pin(index_pin))
        stopped=docker_empty(config["work"])
        actual,fence=build(config,cut,cp,index_pin,cfg_pin,owner_at,stop_at,owner_ref,phrase,
                           datetime.now(timezone.utc),stopped)
        v.mount_record(Path("/dev/shm"),"tmpfs")
        out=os.open("/dev/shm",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        evidence_name=name+"-evidence.json";fence_name=name+".json"
        need(evidence_name not in os.listdir(out) and fence_name not in os.listdir(out))
        raw=encode(actual);put(out,evidence_name,raw)
        # Evidence first, no replacement; failure leaves a private incomplete
        # materialization and no usable fence until explicitly reviewed.
        os.fsync(out);body=encode(fence);put(out,fence_name,body);os.fsync(out)
        print("/dev/shm/"+evidence_name+" "+sha(raw),flush=True)
        print("/dev/shm/"+fence_name+" "+sha(body),flush=True)
    finally:
        if out is not None:os.close(out)
        os.close(fd)
if __name__=="__main__":
    try:
        need(len(sys.argv)==13 and sys.argv[1]=="--materialize")
        materialize(*sys.argv[2:])
    except BaseException:
        print("CORE_FENCE_METADATA_HOLD_NO_DATABASE_NO_PROVIDER",flush=True);raise SystemExit(78) from None
