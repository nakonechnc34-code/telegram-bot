"""One explicitly owner-confirmed identity-only attempt; no automatic retry.
Old private evidence is preserved; only the dedicated admission ledger changes.
"""
from contextlib import redirect_stdout
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys
from uuid import UUID, uuid4

REFRESH_SHA="fbd162666c6dc74423052b3779d8989be21dbc77e9dfca798b04fa7cbb80a407"
UID=10011
PHRASE="REVIEWED_KNOWN_FENCE_SCOPE_TWO_CALLS"
ANSWER="YES TWO CALLS"
PROMPT="\u041f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0435 \u043b\u0438\u0447\u043d\u043e: \u044d\u0442\u043e \u0434\u0435\u0439\u0441\u0442\u0432\u0443\u044e\u0449\u0435\u0435 \u043f\u0440\u0438\u043b\u043e\u0436\u0435\u043d\u0438\u0435 WOKKER \u0438 \u0443 \u0432\u0430\u0441 \u0435\u0441\u0442\u044c \u043f\u0440\u0430\u0432\u043e \u043f\u043e\u043b\u0443\u0447\u0430\u0442\u044c \u0441\u043f\u0438\u0441\u043e\u043a \u0440\u0435\u0441\u0442\u043e\u0440\u0430\u043d\u043e\u0432; \u0434\u0440\u0443\u0433\u0438\u0445 \u0438\u0437\u0432\u0435\u0441\u0442\u043d\u044b\u0445 \u043f\u043e\u043b\u044c\u0437\u043e\u0432\u0430\u0442\u0435\u043b\u0435\u0439 \u043a\u043b\u044e\u0447\u0430 \u043d\u0435\u0442. \u0412\u044b \u0440\u0430\u0437\u0440\u0435\u0448\u0430\u0435\u0442\u0435 \u043e\u0434\u0438\u043d \u0442\u0435\u0445\u043d\u0438\u0447\u0435\u0441\u043a\u0438\u0439 \u0434\u043e\u043f\u0443\u0441\u043a \u0438 \u043c\u0430\u043a\u0441\u0438\u043c\u0443\u043c \u0434\u0432\u0430 \u0437\u0430\u043f\u0440\u043e\u0441\u0430 iiko (\u0430\u0432\u0442\u043e\u0440\u0438\u0437\u0430\u0446\u0438\u044f \u0438 \u0438\u0434\u0435\u043d\u0442\u0438\u0444\u0438\u043a\u0430\u0442\u043e\u0440 \u043e\u0434\u043d\u043e\u0439 \u0441\u043e\u0433\u043b\u0430\u0441\u043e\u0432\u0430\u043d\u043d\u043e\u0439 \u0442\u043e\u0447\u043a\u0438), \u043e\u0441\u0442\u0430\u0442\u043e\u043a \u043b\u0438\u043c\u0438\u0442\u0430 \u043d\u0435\u0438\u0437\u0432\u0435\u0441\u0442\u0435\u043d, \u043f\u0440\u0438 \u043e\u0448\u0438\u0431\u043a\u0435 \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u043a\u0430 \u0431\u0435\u0437 \u043f\u043e\u0432\u0442\u043e\u0440\u0430. \u041e\u0442\u0447\u0451\u0442\u044b, \u0432\u044b\u0440\u0443\u0447\u043a\u0430 \u0438 \u043f\u0443\u0431\u043b\u0438\u043a\u0430\u0446\u0438\u044f \u0437\u0430\u043f\u0440\u0435\u0449\u0435\u043d\u044b. \u0415\u0441\u043b\u0438 \u0432\u0441\u0451 \u0432\u0435\u0440\u043d\u043e, \u0432\u0432\u0435\u0434\u0438\u0442\u0435 YES TWO CALLS: "
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}

def need(ok):
    if not ok: raise ValueError("HOLD")
def sha(b):return sha256(b).hexdigest()
def hexpin(x):need(type(x) is str and re.fullmatch("[a-f0-9]{64}",x));return x
def utc(v):
    d=datetime.fromisoformat(v);need(d.utcoffset()==timedelta(0));return d
def uid(v):
    u=UUID(v);need(str(u)==v and u.int!=0);return v
def path(v):
    p=Path(v);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def file(p,owner,mode=(0o400,0o600),limit=2_000_000):
    p=path(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid==owner and stat.S_IMODE(m.st_mode) in mode and m.st_nlink==1 and 0<m.st_size<=limit)
        b=f.read(limit+1)
    need(0<len(b)<=limit);return b
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def put(p,b,owner=0,mode=0o600):
    if not isinstance(b,bytes):b=json.dumps(b,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:
        os.fchown(w.fileno(),owner,owner);os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
    return sha(b)
def module(p):
    p=path(p);m=p.stat()
    need(m.st_uid==0 and not m.st_mode&0o022 and sha(p.read_bytes())==REFRESH_SHA)
    spec=importlib.util.spec_from_file_location("verified_refresh984",p)
    r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r);return r
def proof_snapshot(p):
    p=path(p);need(p.parent==Path("/dev/shm") and p.stat().st_uid==UID and stat.S_IMODE(p.stat().st_mode)==0o700)
    owners={**{k:UID for k in ("binding","fingerprint.json","cutover.json","authority.json","provider.json","gate.json","consent.json","manifest.json")},
            **{k:0 for k in ("relay-order.json","grant-review-only.sql","provider-ca.pem")}}
    need({x.name for x in p.iterdir()}==set(owners)|{"stage"})
    stage=path(p/"stage");need(stage.is_dir() and stage.stat().st_uid==UID and stat.S_IMODE(stage.stat().st_mode)==0o700 and not any(stage.iterdir()))
    result={}
    for n,o in owners.items():
        modes=(0o444,) if n=="provider-ca.pem" else (0o400,0o600)
        result[n]=sha(file(p/n,o,modes))
    return result
def evidence_snapshot(p):
    p=path(p);need(p.parent==Path("/dev/shm") and p.stat().st_uid==0 and stat.S_IMODE(p.stat().st_mode)==0o700)
    allowed={"card.json","card-proof.json","ca-proof.json","dns-proof.json","gate-state.txt","gate-socket.txt","facts.json","reviewed.json"}
    need({x.name for x in p.iterdir()}==allowed)
    return {n:sha(file(p/n,0)) for n in sorted(allowed)}
def verify_manifest(p,arm,order,grant,require_stale):
    p=path(p)
    raw=file(p/"manifest.json",UID)
    need(sha(raw)==hexpin(arm) and sha(file(p/"relay-order.json",0))==hexpin(order) and sha(file(p/"grant-review-only.sql",0))==hexpin(grant))
    m=decode(raw);o=decode(file(p/"relay-order.json",0))
    need(m["mode"]=="single_point_identity_only" and o["arm_sha256"]==arm and o["max_connections"]==2
         and o["host"]=="api-ru.iiko.services" and o["port"]==443 and o["expires_at"]==m["expires_at"])
    rec={}
    for k in ("cutover","authority","provider","gate","consent"):
        ref=m[k];need(ref["path"]=="/qualification/"+k+".json")
        b=file(p/(k+".json"),UID);need(sha(b)==hexpin(ref["sha256"]));rec[k]=decode(b)
        need(rec[k]["account"]==m["account"] and rec[k]["revision"]==m["revision"])
    need(all(rec["consent"][k+"_sha"]==m[k]["sha256"] for k in ("cutover","authority","provider","gate")))
    fp=decode(file(p/"fingerprint.json",UID))
    need(m["binding"]["path"]=="/qualification/binding" and sha(file(p/"binding",UID))==m["binding"]["sha256"]==fp["binding_sha256"]
         and all(rec["authority"][k]==fp[k] for k in ("credential_fingerprint","company_fingerprint","binding_sha256")))
    need(rec["provider"]["max_calls"]==2 and rec["provider"]["exact_paths"]==["/api/v2/access_token","/api/inventory/v2/organizations/tree"])
    now=datetime.now(timezone.utc)
    if require_stale:
        need(now>=utc(m["expires_at"]) or any(now-utc(v["checked_at"])>timedelta(minutes=5) for v in rec.values()))
    else:
        need(now<utc(m["expires_at"]) and all(timedelta(0)<=now-utc(v["checked_at"])<=timedelta(minutes=5) for v in rec.values()))
    return m,rec,fp
def gate_zero(r,c):
    cid,g,s=r.gate_snapshot(c)
    need(cid==c["ledger_cid"] and sha(g.strip())==c["gate_state_sha"] and sha(s.strip())==c["gate_socket_sha"])
def prepare(r,c,cfg,cfgsha,out,arm,order,grant,refreshfile):
    proof=path(c["proof"]);e=path(c["fresh"])
    verify_manifest(proof,arm,order,grant,True)
    old=proof_snapshot(proof);ev=evidence_snapshot(e)
    gate_zero(r,c)
    token=uuid4().hex[:12]
    prepared=dict(config=str(path(cfg)),config_sha256=hexpin(cfgsha),refresh_script=str(path(refreshfile)),
                  old_proof=old,old_evidence=ev,old_arm=arm,old_order=order,old_grant=grant,
                  new_proof="/dev/shm/wokker-identity-proof-"+token,new_evidence="/dev/shm/wokker-identity-evidence-"+token)
    print("ONE_SHOT_PREPARED_OLD_PROOF_PRESERVED_ZERO_GRANT "+put(path(out),prepared),flush=True)

def owner_consent(old_arm):
    need(all(os.isatty(n) for n in (0,1,2)))
    with open("/dev/tty","r",encoding="utf-8") as reader, open("/dev/tty","w",encoding="utf-8",buffering=1) as writer:
        need(os.isatty(reader.fileno()) and os.isatty(writer.fileno()) and os.tcgetpgrp(reader.fileno())==os.getpgrp())
        writer.write(PROMPT);writer.flush()
        reply=reader.readline(128).strip()
    need(reply==ANSWER)
    now=datetime.now(timezone.utc).isoformat()
    raw=json.dumps(dict(checked_at=now,prompt_sha256=sha(PROMPT.encode()),answer=reply,prior_arm=old_arm,
                        explicit_owner_scope_and_two_call_residual_risk=True),sort_keys=True,separators=(",",":")).encode()
    return now,raw

def copy_binding(old,new):
    new.mkdir(mode=0o700);os.chown(new,UID,UID);new.chmod(0o700)
    for n in ("binding","fingerprint.json"):
        b=file(old/n,UID)
        need(put(new/n,b,UID)==sha(b))
        del b

def expected_grant(m,rec,fp):
    account,revision=uid(m["account"]),uid(m["revision"]);expiry=utc(m["expires_at"])
    gate=rec["gate"];need(type(gate["database_oid"]) is int and gate["database_oid"]>0)
    hexpin(fp["credential_fingerprint"])
    return f"""BEGIN;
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
""".encode()

def gate_psql(r,c,raw):
    _,_,cid,_,_=r.setup_gate(c)
    w=path(c["work"])
    args=["docker","--config",str(w/"cli"),"--host=unix:///var/run/docker.sock","compose","-p","wokker-iiko-off",
          "--env-file",str(w/"kit/empty.env"),"-f",str(w/"kit/compose.json"),"exec","-T","ledger","psql",
          "-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d","wokker_iiko_qualification"]
    p=sp.run(args,input=raw,stdout=sp.PIPE,stderr=sp.PIPE,env=ENV,timeout=30)
    need(p.returncode==0);return p.stdout
def manifest_precheck(r,c,arm):
    m,ids,_,_,_=r.setup_gate(c);w=path(c["work"])
    # No DB connection in this container; load checks actual socket identity
    # and all receipt hashes/TTL before committing the dedicated grant.
    cmd=["docker","--config",str(w/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","--pull","never",
         "--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
         "--user","10011:10011","--cpus","1","--memory","512m","--memory-swap","512m","--pids-limit","64",
         "--ulimit","core=0:0","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
         "--mount",f"type=bind,src={c['proof']},dst=/qualification","--mount",f"type=bind,src={c['bridge']},dst=/bridge,readonly",
         "--entrypoint","python",ids["collector"],"-I","-B","-c",
         "import sys; sys.path[:0]=['/bridge','/opt/core']; import identity_only,qualifier; qualifier.check_env(); a=identity_only.load('/qualification/manifest.json',sys.argv[1]); qualifier.secure_local(a); print('MANIFEST_ONLY_OK')",arm]
    p=sp.run(cmd,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,env=ENV,timeout=30)
    need(p.returncode==0 and p.stdout.strip()==b"MANIFEST_ONLY_OK")
def stop_gate(r,c):
    m,ids,cid,docker,stack=r.setup_gate(c)
    stack("stop","--timeout","30","ledger")
    need(docker("inspect","-f","{{.State.ExitCode}}",cid).strip()==b"0")
    stack("down")
    need(not docker("ps","-aq").strip())
    print("DEDICATED_GATE_STOPPED_DURABLE_EVIDENCE_RETAINED",flush=True)
def stable_old(c,p):
    need(proof_snapshot(path(c["proof"]))==p["old_proof"] and evidence_snapshot(path(c["fresh"]))==p["old_evidence"])
def execute(r,c,p,cut,cut_sha,provider,provider_sha,phrase):
    need(phrase==PHRASE);r.fresh_times(cut,provider,provider)
    for v in (cut_sha,provider_sha):hexpin(v)
    stable_old(c,p);verify_manifest(path(c["proof"]),p["old_arm"],p["old_order"],p["old_grant"],True)
    gate_zero(r,c)
    new=dict(c,proof=p["new_proof"],fresh=p["new_evidence"])
    proof,e=path(new["proof"]),path(new["fresh"])
    need(not proof.exists() and not e.exists())
    checked,consent=owner_consent(p["old_arm"])
    r.fresh_times(cut,provider,checked)
    owner_sha=put(e.with_name(e.name+"-owner-consent.json"),consent)
    print("OWNER_EXPLICIT_TTY_CONSENT_RECORDED",flush=True)
    copy_binding(path(c["proof"]),proof)
    attempted=False
    try:
        # External review facts are supplied by the operator. Owner scope and
        # residual consent are newly recorded actual native TTY input.
        output=io.StringIO()
        with redirect_stdout(output):
            r.refresh(new,cut,cut_sha,provider,provider_sha,checked,owner_sha,PHRASE)
        matches=re.findall(r"(?m)^REVIEW_INPUT_READY_OFF_NO_DB_NO_NETWORK ([a-f0-9]{64})$",output.getvalue())
        need(len(matches)==1 and sha(file(e/"reviewed.json",0))==matches[0])
        print("FRESH_REVIEW_PIN_MATCH_NO_GRANT",flush=True)
        output=io.StringIO()
        with redirect_stdout(output):r.materialize(new,matches[0])
        pins=dict(re.findall(r"(?m)^(ARM|ORDER|GRANT)_SHA=([a-f0-9]{64})$",output.getvalue()))
        need(set(pins)=={"ARM","ORDER","GRANT"})
        manifest,rec,fp=verify_manifest(proof,pins["ARM"],pins["ORDER"],pins["GRANT"],False)
        raw=file(proof/"grant-review-only.sql",0,(0o400,))
        need(raw==expected_grant(manifest,rec,fp))
        stable_old(c,p)
        manifest_precheck(r,new,pins["ARM"])
        gate_zero(r,new)
        r.fresh_times(cut,provider,checked)
        print("MANIFEST_AND_EXACT_FIXED_SQL_PIN_OK_ZERO_GRANT",flush=True)
        attempted=True
        need(not gate_psql(r,new,raw).strip())
        print("ONE_DEDICATED_GRANT_COMMITTED_NO_PROVIDER",flush=True)
        need(r.collector(new,"--preflight",pins["ARM"])==0)
        # Exact owner-only native hidden credentials; no auto resend/retry.
        r.arm(new,pins["ARM"],pins["ORDER"])
        final=gate_psql(r,new,b"""BEGIN READ ONLY;
SELECT count(*)=2 AND count(DISTINCT method)=2 AND bool_and(state='complete' AND NOT limited_recorded AND lane='sales'
 AND method IN ('/api/v2/access_token','/api/inventory/v2/organizations/tree')) FROM wokker_iiko_admission.attempt;
SELECT count(*)=1 AND bool_and(active AND owner IS NULL AND NOT held) FROM wokker_iiko_admission.account;
ROLLBACK;
""")
        need(final.decode().split()==["t","t"])
        b=file(proof/"stage/identity.json",UID);identity=decode(b)
        need(identity["format"]=="IDENTITY_ONLY_NOT_PUBLISHED" and identity["arm_sha256"]==pins["ARM"]
             and identity["mapping"]==manifest["card"]["digest"] and uid(identity["department"]))
        stable_old(c,p)
        print("IDENTITY_FINAL_TWO_COMPLETE_MATCH_NO_REPORT "+sha(b),flush=True)
    finally:
        if attempted:
            try:stop_gate(r,new)
            except BaseException:print("DEDICATED_GATE_CLEANUP_HOLD_RETAIN_EVIDENCE",flush=True)
        # No deletion of old/new receipts, no lease resets, no retry.
def main():
    need(os.geteuid()==0 and sys.flags.isolated and __debug__ and len(Path("/proc/swaps").read_text().splitlines())==1)
    mode=sys.argv[1]
    if mode=="--prepare" and len(sys.argv)==9:
        refresh,cfg,cfgsha,out,arm,order,grant=sys.argv[2:]
        r=module(refresh);c=r.config(cfg,cfgsha)
        prepare(r,c,cfg,cfgsha,out,arm,order,grant,refresh);return
    if mode=="--execute" and len(sys.argv)==9:
        prepared,prepared_sha,cut,cut_sha,provider,provider_sha,phrase=sys.argv[2:]
        b=file(prepared,0);need(sha(b)==hexpin(prepared_sha));p=decode(b)
        r=module(p["refresh_script"]);c=r.config(p["config"],p["config_sha256"])
        execute(r,c,p,cut,cut_sha,provider,provider_sha,phrase);return
    raise ValueError("HOLD")
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("OWNER_IDENTITY_ONE_SHOT_OFF")
    else:
        try:main()
        except BaseException:
            print("OWNER_IDENTITY_ONE_SHOT_HOLD_NO_RETRY_RETAIN_EVIDENCE",flush=True);raise SystemExit(78) from None
