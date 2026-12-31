"""Diagnose already-attempted dedicated iiko ledger, no provider/retry/grant.
Only original installed network-none ledger, read-only SQL, then clean stop.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys

REFRESH_SHA="fbd162666c6dc74423052b3779d8989be21dbc77e9dfca798b04fa7cbb80a407"
AUTH="/api/v2/access_token"
TREE="/api/inventory/v2/organizations/tree"
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}

SQL=r"""
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL TIME ZONE 'UTC';
SELECT current_database()='wokker_iiko_qualification' AND current_user='postgres'
 AND inet_server_addr() IS NULL AND current_setting('listen_addresses')=''
 AND current_setting('server_version_num')='170012'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_oid'
 AND current_setting('transaction_read_only')='on' AS qualified \gset
\if :qualified
 SELECT json_build_object(
 'account_count',(SELECT count(*) FROM wokker_iiko_admission.account),
 'method_count',(SELECT count(*) FROM wokker_iiko_admission.method),
 'attempt_count',(SELECT count(*) FROM wokker_iiko_admission.attempt),
 'accounts',(SELECT coalesce(json_agg(row_to_json(a)),'[]'::json) FROM (
   SELECT active, held, owner IS NOT NULL AS owner_reserved,
    request IS NOT NULL AS request_reserved, lease_until IS NOT NULL AS lease_reserved,
    coalesce(lease_until<=clock_timestamp(),false) AS lease_elapsed,
    lease_until::text AS lease_until_utc, observed_at::text AS observed_at_utc,
    not_before::text AS not_before_utc
   FROM wokker_iiko_admission.account LIMIT 2) a),
 'attempts',(SELECT coalesce(json_agg(row_to_json(a)),'[]'::json) FROM (
   SELECT CASE WHEN method='/api/v2/access_token' THEN '/api/v2/access_token'
            WHEN method='/api/inventory/v2/organizations/tree' THEN '/api/inventory/v2/organizations/tree'
            ELSE 'UNEXPECTED' END AS method,
    state, limited_recorded, lane='sales' AS sales_lane,
    EXISTS(SELECT 1 FROM wokker_iiko_admission.account c
      WHERE c.account=b.account AND c.owner=b.owner AND c.request=b.request) AS current_reservation
    FROM wokker_iiko_admission.attempt b ORDER BY method,state LIMIT 8) a),
 'buckets',(SELECT coalesce(json_agg(row_to_json(b)),'[]'::json) FROM (
   SELECT CASE WHEN bucket IN ('auth','dictionary','metadata','olap') THEN bucket
          ELSE 'UNEXPECTED' END AS bucket,not_before::text AS not_before_utc
   FROM wokker_iiko_admission.method ORDER BY bucket LIMIT 8) b)
 );
\endif
ROLLBACK;
"""

def need(ok):
    if not ok: raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def path(v):
    p=Path(v);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def run(*a,inp=None,timeout=60):
    r=sp.run([str(x) for x in a],env=ENV,input=inp,stdout=sp.PIPE,stderr=sp.PIPE,timeout=timeout)
    need(r.returncode==0);return r.stdout
def out(*a,**kw):return run(*a,**kw).decode().strip()
def refresh_module(p):
    p=path(p);m=p.stat()
    need(m.st_uid==0 and not m.st_mode&0o022 and sha(p.read_bytes())==REFRESH_SHA)
    spec=importlib.util.spec_from_file_location("verified_refresh984",p)
    r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r);return r

def category(d):
    """Persisted evidence classification only, not inferred HTTP status."""
    if d["account_count"]!=1 or d["method_count"]!=4 or len(d["accounts"])!=1:
        return "UNEXPECTED_LEDGER_SHAPE_HOLD"
    rows=d["attempts"]
    if d["attempt_count"]!=len(rows) or len(rows)>2 or any(
        x["method"] not in (AUTH,TREE) or not x["sales_lane"] for x in rows):
        return "UNEXPECTED_ATTEMPTS_HOLD"
    if sorted(x["bucket"] for x in d["buckets"])!=["auth","dictionary","metadata","olap"]:
        return "UNEXPECTED_BUCKETS_HOLD"
    by={x["method"]:x for x in rows}
    if len(by)!=len(rows) or (TREE in by and AUTH not in by):
        return "UNEXPECTED_ATTEMPT_ORDER_HOLD"
    if not rows:return "NO_DURABLE_CLAIM_NO_GATED_PROVIDER_REQUEST"
    for meth,label in ((AUTH,"AUTH"),(TREE,"TREE")):
        if meth not in by:continue
        row=by[meth]
        if row["limited_recorded"] or row["state"]=="limited":return label+"_RATE_LIMIT_FEEDBACK_HOLD"
        if row["state"]=="uncertain":return label+"_UNCERTAIN_PROVIDER_OUTCOME_OR_FENCE_HOLD"
        if row["state"]=="claimed":return label+"_CLAIMED_FINISH_NOT_PERSISTED_HOLD"
        if row["state"]!="complete":return "UNEXPECTED_STATE_HOLD"
    if TREE not in by:return "AUTH_CLASSIFIED_COMPLETE_NO_TREE_CLAIM_HOLD"
    return "AUTH_TREE_CLASSIFIED_COMPLETE_IDENTITY_RESULT_ABSENT_OR_UNVERIFIED_HOLD"

def validate(d):
    need(type(d) is dict and set(d)=={"account_count","method_count","attempt_count","accounts","attempts","buckets"})
    for k in ("account_count","method_count","attempt_count"):need(type(d[k]) is int and d[k]>=0)
    for k in ("accounts","attempts","buckets"):need(type(d[k]) is list and len(d[k])<=8)
    for row in d["attempts"]:
        need(set(row)=={"method","state","limited_recorded","sales_lane","current_reservation"}
             and row["method"] in (AUTH,TREE,"UNEXPECTED") and row["state"] in ("claimed","complete","limited","uncertain")
             and all(type(row[x]) is bool for x in ("limited_recorded","sales_lane","current_reservation")))
    for row in d["accounts"]:
        need(set(row)=={"active","held","owner_reserved","request_reserved","lease_reserved","lease_elapsed","lease_until_utc","observed_at_utc","not_before_utc"}
             and all(type(row[x]) is bool for x in ("active","held","owner_reserved","request_reserved","lease_reserved","lease_elapsed")))
        for k in ("lease_until_utc","observed_at_utc","not_before_utc"):
            need(row[k] is None or re.fullmatch(r"[0-9 :.+-]{1,60}|-?infinity",row[k]))
    for row in d["buckets"]:
        need(set(row)=={"bucket","not_before_utc"} and row["bucket"] in ("auth","dictionary","metadata","olap","UNEXPECTED")
             and re.fullmatch(r"[0-9 :.+-]{1,60}|-?infinity",row["not_before_utc"]))
    return d

def main():
    phase="ARGUMENTS";started=False;cid=None;report=None;clean=False
    try:
        need(len(sys.argv)==6 and sys.argv[1]=="--diagnose" and os.geteuid()==0 and sys.flags.isolated and __debug__)
        refresh,cfg,cfgsha,outfile=sys.argv[2:]
        dest=path(outfile);need(not dest.exists() and dest.parent==Path("/dev/shm"))
        r=refresh_module(refresh);c=r.config(cfg,cfgsha);m=r.stage_module(c["stage_helper"]);w=path(c["work"])
        old=path(c["old"])/"gate-state.txt"
        g=r.private(old);need(sha(g.strip())==c["gate_state_sha"])
        values=g.decode().strip().split("|");need(len(values)==8 and values[:3]==["170012","t","t"] and values[4:]==["0","0","0","0"] and values[3].isdigit())
        oid=values[3]
        phase="INSTALLED"
        m.source(path(c["bridge"]),False)
        need(out("git","-C",w/"source","rev-parse","HEAD")==m.REV and
             not out("git","-C",w/"source","status","--porcelain","--untracked-files=no")
             and not (w/"kit/empty.env").read_bytes())
        def docker(*a,**kw):return run("docker","--config",w/"cli","--host=unix:///var/run/docker.sock",*a,**kw)
        def eng(*a,**kw):return docker(*a,**kw).decode().strip()
        def stack(*a,**kw):return docker("compose","-p",m.PROJECT,"--env-file",w/"kit/empty.env","-f",w/"kit/compose.json",*a,**kw)
        need(eng("version","--format","{{.Server.Version}}")=="26.1.5+dfsg1"
             and eng("compose","version","--short").removeprefix("v")=="2.26.1-4" and not eng("ps","-aq"))
        ids=json.loads((w/"kit/images.json").read_bytes())
        m.config_check(w,ids,json.loads((w/"kit/compose.json").read_bytes()),json.loads(stack("--profile","off","config","--format","json")))
        for role,ident in ids.items():need(eng("image","inspect","-f","{{.Id}}",f"{m.PROJECT}/{role}:{m.REV}")==ident)
        vault=path(c["vault"]);data=path(vault/"iiko-admission-off/ledger")
        need(data.stat().st_uid==999 and (data/"PG_VERSION").read_text().strip()=="17" and
             (data/".gate-installed").read_text().strip()=="wokker-iiko-off-v1" and data.stat().st_dev==vault.stat().st_dev)
        need(out("findmnt","-rn","--target",vault,"-o","TARGET")==str(vault) and out("findmnt","-rn","--target",vault,"-o","FSTYPE")=="ext4")
        source=Path(out("findmnt","-rn","--target",vault,"-o","SOURCE"))
        need(stat.S_ISBLK(source.stat().st_mode) and out("lsblk","-dnro","TYPE",source)=="crypt" and
             len(re.findall(r"(?m)^\s*type:\s+LUKS2\s*$",out("cryptsetup","status",source)))==1)
        vols={x["Name"]:x for x in json.loads(docker("volume","inspect",m.DATA,m.SOCKET))}
        need(all(v["Driver"]=="local" and v["Scope"]=="local" and v["Labels"]["wokker.iiko.off"]==m.REV for v in vols.values()))
        need(vols[m.DATA]["Options"]=={"type":"none","o":"bind","device":str(data)}
             and vols[m.SOCKET]["Options"]=={"type":"tmpfs","device":"tmpfs","o":"uid=999,gid=999,mode=0755,size=16m,nosuid,nodev,noexec"})
        phase="READ_ONLY_GATE"
        started=True
        stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
        fresh=dict(c);del fresh["ledger_cid"]
        _,_,cid,_,_=r.setup_gate(fresh)
        raw=stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d","wokker_iiko_qualification","-v","expected_oid="+oid,inp=SQL.encode())
        d=validate(json.loads(raw))
        report=dict(classification=category(d),**d)
        # Re-read same allowlisted state; no table mutation, no new attempt.
        raw2=stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d","wokker_iiko_qualification","-v","expected_oid="+oid,inp=SQL.encode())
        d2=validate(json.loads(raw2))
        # lease_elapsed may change solely because wall time passed.
        for a,b in zip(d["accounts"],d2["accounts"]):
            b["lease_elapsed"]=a["lease_elapsed"]
        need(d==d2)
        b=json.dumps(report,sort_keys=True,separators=(",",":")).encode()
        fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as wfile:wfile.write(b);wfile.flush();os.fsync(wfile.fileno())
        print("DURABLE_DIAGNOSTIC_READ_ONLY_NO_PROVIDER "+sha(b),flush=True)
        print(json.dumps(report,sort_keys=True),flush=True)
        phase="CLEAN_STOP"
        stack("stop","--timeout","30","ledger")
        need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0")
        stack("down")
        need(not eng("ps","-aq"))
        clean=True
        print("DEDICATED_DIAGNOSTIC_STOPPED_LEDGER_PRESERVED",flush=True)
        return 0
    except BaseException:
        print("DURABLE_DIAGNOSTIC_HOLD_"+phase,flush=True)
        return 78
    finally:
        if started and not clean:
            try:
                cid=cid or stack("ps","-q","ledger").decode().strip()
                if re.fullmatch("[a-f0-9]{64}",cid):
                    row,=json.loads(docker("inspect",cid))
                    if row["Image"]==ids["ledger"] and row["Config"]["Labels"].get("com.docker.compose.project")==m.PROJECT:
                        eng("stop","--time","30",cid)
                        print("DIAGNOSTIC_EXACT_LEDGER_STOPPED_AFTER_HOLD",flush=True)
            except BaseException:
                print("DIAGNOSTIC_CLEANUP_UNVERIFIED_HOLD",flush=True)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("DURABLE_DIAGNOSTIC_OFF")
    else:raise SystemExit(main())
