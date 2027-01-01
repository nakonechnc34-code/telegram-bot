"""OFF root-local sanitized metrics projector, fixed read-only sources only.
No HTTP, Docker socket, shell, command arguments, release/apply, or provider calls.
"""
import argparse,json,os,stat,subprocess,tempfile,time
from datetime import datetime,timezone
from pathlib import Path
import owner_management_status_donor as donor
from admin_management_metrics_schema import validate,utc,ENV_NAMES
OUT=Path("/run/wokker-admin-management-status-v1")
VERSIONS=Path("/mnt/wokker-db-secure/wokker-management-version-map-v1.json")
ENV_META=Path("/mnt/wokker-db-secure/wokker-management-env-metadata-v1.json")
GID=11009
UNITS={"portal":"wokker-employee-entry.service","sales_web":"wokker-sales-full-web.service",
 "sales_reader":"wokker-sales-full-reader-supervisor.service","core":"wokker-core-persistent-standing.service"}
def need(v):
    if not v:raise RuntimeError("HOLD management metrics")
def now():return datetime.now(timezone.utc).isoformat()
def cpu():
    def ticks():
        raw=Path("/proc/stat").read_text().splitlines()[0].split()
        need(raw[0]=="cpu" and len(raw)>=9)
        values=[int(v) for v in raw[1:9]];need(all(v>=0 for v in values))
        return sum(values),values[3]+values[4]
    a,b=ticks();time.sleep(.25);c,d=ticks();need(c>a and 0<=d-b<=c-a)
    return round(1000*((c-a)-(d-b))/(c-a))
def ram():
    values={}
    for l in Path("/proc/meminfo").read_text().splitlines():
        p=l.split()
        if p and p[0] in ("MemTotal:","MemAvailable:"):
            need(len(p)==3 and p[2]=="kB");values[p[0]]=int(p[1])*1024
    need(set(values)=={"MemTotal:","MemAvailable:"} and 0<=values["MemAvailable:"]<=values["MemTotal:"])
    return {"total":values["MemTotal:"],"used":values["MemTotal:"]-values["MemAvailable:"]}
def disk(path):
    s=os.statvfs(path);return {"total":s.f_blocks*s.f_frsize,"used":(s.f_blocks-s.f_bfree)*s.f_frsize,"available":s.f_bavail*s.f_frsize}
def started(unit):
    need(unit in UNITS.values())
    try:
        p=subprocess.run(["/usr/bin/systemctl","show","--property=ExecMainStartTimestamp","--value",unit],capture_output=True,timeout=3,env={"PATH":"/usr/bin:/bin","LANG":"C","TZ":"UTC"},check=False)
        need(p.returncode==0 and len(p.stdout)<=100)
        t=datetime.strptime(p.stdout.decode("ascii").strip(),"%a %Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
        return t.isoformat()
    except Exception:return None
def versions():
    result={k:{"version":None,"verified_at":None,"last_started_at":None} for k in UNITS}
    if not os.path.lexists(VERSIONS):return result
    fd=os.open(VERSIONS,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(VERSIONS.resolve()==VERSIONS and s.st_uid==s.st_gid==0 and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and 0<s.st_size<=10000)
        q=json.loads(f.read(10001),object_pairs_hook=donor.pairs)
    need(type(q)is dict and set(q)=={"format","modules"} and q["format"]=="WOKKER_MANAGEMENT_VERIFIED_VERSIONS_V1" and type(q["modules"])is dict and set(q["modules"])<=UNITS.keys())
    for k,v in q["modules"].items():
        need(type(v)is dict and set(v)=={"version","verified_at","release_receipt_sha256"})
        import re
        need(type(v["release_receipt_sha256"])is str and re.fullmatch(r"[a-f0-9]{64}",v["release_receipt_sha256"]) is not None and v["release_receipt_sha256"]!="0"*64)
        result[k].update(version=v["version"],verified_at=v["verified_at"])
    return result
def environment_metadata():
    # NEVER inspect process environ or systemctl Environment, never read
    # credentials. The root-reviewed source is names + booleans only.
    states={}
    if os.path.lexists(ENV_META):
        fd=os.open(ENV_META,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno());need(ENV_META.resolve()==ENV_META and s.st_uid==s.st_gid==0 and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and 0<s.st_size<=10000)
            q=json.loads(f.read(10001),object_pairs_hook=donor.pairs)
        need(type(q)is dict and set(q)=={"format","modules"} and q["format"]=="WOKKER_MANAGEMENT_ENV_METADATA_V1" and type(q["modules"])is dict and set(q["modules"])<=set(ENV_NAMES))
        for unit,rows in q["modules"].items():
            need(type(rows)is dict and set(rows)<=set(ENV_NAMES[unit]) and all(type(v)is bool for v in rows.values()));states[unit]=rows
    return {unit:[{"name":name,"configured":states.get(unit,{}).get(name),"secret":secret} for name,secret in names.items()] for unit,names in ENV_NAMES.items()}
def recent_events():
    out=[];ok=0
    for key,allowed in donor.MARKERS.items():
        try:
            p=subprocess.run(["/usr/bin/journalctl","--no-pager","--output=json","--lines=100","--unit="+UNITS[key]],capture_output=True,timeout=5,env={"PATH":"/usr/bin:/bin","LANG":"C"},check=False)
            need(p.returncode==0 and len(p.stdout)<=400000)
            for raw in p.stdout.splitlines():
                x=json.loads(raw);m=x.get("MESSAGE");stamp=x.get("__REALTIME_TIMESTAMP")
                if type(m)is not str or type(stamp)is not str or not stamp.isdecimal() or len(stamp)>20:continue
                match=next((a for a in allowed if m==a or m.startswith(a+" ")),None)
                if match:
                    t=datetime.fromtimestamp(int(stamp)/1000000,tz=timezone.utc)
                    out.append({"unit":key,"marker":match,"at":t.isoformat()})
            ok+=1
        except Exception:continue
    return sorted(out,key=lambda e:e["at"],reverse=True)[:20] if ok==len(donor.MARKERS) else None
def projection():
    status=donor.read()
    m=versions()
    for k in m:m[k]["last_started_at"]=started(UNITS[k])
    events=recent_events();server={"cpu_tenths":cpu(),"ram":ram(),"disk":{"system":disk("/"),"data":disk("/mnt/wokker-db-secure") if os.path.ismount("/mnt/wokker-db-secure") else None}}
    result={"format":"WOKKER_MANAGEMENT_METRICS_V2","observed_at":now(),"server":server,"modules":m,"events":events,"environment":environment_metadata(),"management_write_api":False,"provider_calls":False}
    return status,validate(result)
def atomic(name,value):
    need(name in ("status.json","metrics.json"))
    d=OUT.lstat();need(OUT.resolve()==OUT and d.st_uid==0 and d.st_gid==GID and stat.S_ISDIR(d.st_mode) and stat.S_IMODE(d.st_mode)==0o750)
    target=OUT/name
    if os.path.lexists(target):
        s=target.lstat();need(s.st_uid==0 and s.st_gid==GID and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o440 and s.st_nlink==1)
    raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    need(0<len(raw)<=16000)
    fd,tmp=tempfile.mkstemp(prefix=".status-",dir=OUT)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchown(f.fileno(),0,GID);os.fchmod(f.fileno(),0o440);f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,target);dirfd=os.open(OUT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(dirfd)
        finally:os.close(dirfd)
    finally:
        if os.path.lexists(tmp):os.unlink(tmp)
def main():
    a=argparse.ArgumentParser();a.add_argument("--check-only",action="store_true");a.add_argument("--approved-export",action="store_true");v=a.parse_args()
    need(os.geteuid()==0 and v.check_only!=v.approved_export)
    status,metrics=projection()
    if v.approved_export:atomic("status.json",status);atomic("metrics.json",metrics)
    print("ADMIN_MANAGEMENT_METRICS_PROJECTED_RO" if v.approved_export else "ADMIN_MANAGEMENT_METRICS_CHECK_OK_NO_WRITE",flush=True)
if __name__=="__main__":
    try:main()
    except Exception:print("HOLD_ADMIN_MANAGEMENT_METRICS",flush=True);raise SystemExit(78) from None
