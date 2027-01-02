"""Strict optional owner management load projection. No command/data API."""
from datetime import datetime,timezone
import re
from owner_management_status_donor import UNITS,MARKERS,need
ENV_NAMES={
 "portal":{"WOKKER_PORTAL_SESSION_SECRET":True,"WOKKER_NATIVE_EMPLOYEE_PILOT":False,"WOKKER_PORTAL_PRIMARY":False,"WOKKER_DESKTOP_VITRINE_ENABLED":False,"WOKKER_MOBILE_VITRINE_ENABLED":False},
 "sales_web":{"IIKO_SALES_FAST_ALL":False},
 "sales_reader":{},
 "core":{},
}
def utc(v):
    need(type(v)is str);x=datetime.fromisoformat(v)
    need(x.utcoffset() is not None and x.utcoffset().total_seconds()==0)
    return x
def byte_pair(v,*,disk=False):
    keys={"total","used","available"} if disk else {"total","used"}
    need(type(v)is dict and set(v)==keys and all(type(n)is int and 0<=n<=2**63-1 for n in v.values()) and v["total"]>0 and v["used"]<=v["total"])
    if disk:need(v["available"]<=v["total"] and v["used"]+v["available"]<=v["total"])
def validate(q,clock=None):
    need(type(q)is dict and set(q)=={"format","observed_at","server","modules","events","environment","github","management_write_api","provider_calls"} and q["format"]=="WOKKER_MANAGEMENT_METRICS_V2" and q["management_write_api"] is q["provider_calls"] is False)
    now=clock or datetime.now(timezone.utc);stamp=utc(q["observed_at"]);need(0<=(now-stamp).total_seconds()<=180)
    s=q["server"];need(type(s)is dict and set(s)=={"cpu_tenths","ram","disk"})
    need(type(s["cpu_tenths"])is int and 0<=s["cpu_tenths"]<=1000);byte_pair(s["ram"])
    d=s["disk"];need(type(d)is dict and set(d)=={"system","data"});byte_pair(d["system"],disk=True)
    if d["data"] is not None:byte_pair(d["data"],disk=True)
    m=q["modules"];need(type(m)is dict and set(m)==UNITS)
    for x in m.values():
        need(type(x)is dict and set(x)=={"version","verified_at","last_started_at","branch","cpu_tenths","ram_bytes"})
        if x["version"] is None:need(x["verified_at"] is None and x["branch"] is None)
        else:
            need(type(x["version"])is str and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}",x["version"]) is not None)
            need(utc(x["verified_at"])<=stamp)
        if x["branch"] is not None:need(type(x["branch"]) is str and re.fullmatch(r"main|(?:pilot|feature|fix|release|feat)/[A-Za-z0-9._/-]{1,80}",x["branch"]) is not None)
        for k,lim in (("cpu_tenths",1000),("ram_bytes",2**63-1)):need(x[k] is None or type(x[k]) is int and 0<=x[k]<=lim)
        if x["last_started_at"] is not None:need(utc(x["last_started_at"])<=stamp)
    g=q["github"];need(type(g)is dict and set(g)=={"connected","auto_deploy","ci_required"} and all(a is None or type(a)is bool for a in g.values()))
    env=q['environment'];need(type(env)is dict and set(env)==set(ENV_NAMES))
    for unit,names in ENV_NAMES.items():
        rows=env[unit];need(type(rows)is list and len(rows)==len(names))
        need({r.get('name') for r in rows if type(r)is dict}==set(names))
        for r in rows:
            need(set(r)=={'name','configured','secret'} and r['secret'] is names[r['name']] and (r['configured'] is None or type(r['configured'])is bool))
    events=q["events"]
    if events is not None:
        need(type(events)is list and len(events)<=20)
        prior=None
        for e in events:
            need(type(e)is dict and set(e)=={"unit","marker","at"} and e["unit"] in MARKERS and e["marker"] in MARKERS[e["unit"]])
            t=utc(e["at"]);need(t<=stamp and (prior is None or t<=prior));prior=t
    return q
