"""Source-only exact sidecar maintenance transition for persistent iiko.
No Docker, network, PostgreSQL, provider, credentials, or publication here.
The future root host must independently verify actual profile/source and
ledger/relay evidence and atomically persist each approved transition.
"""
import hashlib,json,re
from datetime import datetime,timezone,timedelta
from pathlib import PurePosixPath
FORMAT="WOKKER_CORE_EXACT_SIDECAR_UPDATE_V1"
SIDE="/wokker-sales-full-web"
PRIMARY="/wokker-employee-public-browser"
READER="/wokker-sales-full-reader-private"
MUTABLE_RO={"/run/public_employee_full_sales_runtime.py","/run/sales-full-portal-code"}
PREFIX=PurePosixPath("/mnt/wokker-db-secure")
PHASES=("RUN","PAUSE_REQUESTED","QUIESCED","SIDECAR_SWITCH","VERIFIED","HOLD")
def need(v):
    if not v:raise ValueError("HOLD")
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def sha(v):return hashlib.sha256(enc(v)).hexdigest()
def pin(v):need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v) is not None and v!="0"*64);return v
def utc(v):
    d=datetime.fromisoformat(v);need(d.utcoffset()==timedelta(0) and d.isoformat()==v);return d
def ident(v):return pin(v)
def valid_ref(v):need(type(v)is str and re.fullmatch("[A-Za-z0-9_:.~-]{10,160}",v));return v
def path(v):
    p=PurePosixPath(v);need(type(v)is str and str(p)==v and p.is_absolute() and ".." not in p.parts);return p
def profile(p,name):
    need(type(p)is dict and set(p)=={"id","name","image","inspect_sha256","mounts_sha256"} and p["name"]==name)
    ident(p["id"]);need(type(p["image"])is str and p["image"].startswith("sha256:"));pin(p["image"][7:]);pin(p["inspect_sha256"]);pin(p["mounts_sha256"]);return p
def roster(entries):
    need(type(entries)is list and len(entries)==3)
    by={p["name"]:profile(p,p["name"]) for p in entries};need(set(by)=={SIDE,PRIMARY,READER} and len({p["id"] for p in entries})==3)
    return by
def mount_manifest(xs):
    need(type(xs)is list and len(xs)==35)
    d={}
    for v in xs:
        need(type(v)is dict and set(v)=={"type","source","destination","rw"} and v["type"]=="bind" and type(v["rw"])is bool)
        dst=str(path(v["destination"]));src=str(path(v["source"]));need(dst not in d)
        d[dst]=(src,v["rw"])
        if dst in MUTABLE_RO:need(v["rw"] is False)
        need(not any(re.search("iiko|credential|admission|egress|docker\\.sock",part,re.I) for part in path(dst).parts))
    need(MUTABLE_RO<=set(d))
    return d
def candidate(old,proposed):
    """Only exact same sidecar image/config/security/limits, replaced RO source
    slots. The actual host must separately attest immutable file bytes, path
    ownership, ACL, independently reviewed shadow, no provider environment.
    """
    fields={"name","image","config_sha256","host_sha256","mounts","source_files","source_review_sha256"}
    need(type(old)is type(proposed)is dict and set(old)==set(proposed)==fields and old["name"]==proposed["name"]==SIDE)
    for x in (old,proposed):
        need(type(x["image"])is str and x["image"].startswith("sha256:"));pin(x["image"][7:])
        pin(x["config_sha256"]);pin(x["host_sha256"]);pin(x["source_review_sha256"])
    need(all(old[k]==proposed[k] for k in ("name","image","config_sha256","host_sha256")))
    before=mount_manifest(old["mounts"]);after=mount_manifest(proposed["mounts"]);need(set(before)==set(after))
    changes={k for k in before if before[k]!=after[k]};need(1<=len(changes)<=2 and changes<=MUTABLE_RO)
    for dst in changes:
        src,rw=after[dst];q=path(src)
        need(not rw and PREFIX in q.parents and len(q.parts)>len(PREFIX.parts)+1 and q.parts[len(PREFIX.parts)].startswith("employee-sales-"))
        need(not any(re.search("iiko|credential|admission|egress|docker\\.sock",part,re.I) for part in q.parts))
    fs=proposed["source_files"];need(type(fs)is dict and 1<=len(fs)<=16)
    changed_ro=[path(after[k][0]) for k in changes]
    for f,h in fs.items():
        q=path(f);pin(h)
        need(any(q==x or x in q.parents for x in changed_ro))
    need(all(any(path(f)==x or x in path(f).parents for f in fs) for x in changed_ro))
    need(old["source_review_sha256"]!=proposed["source_review_sha256"])
    return changes
def review(old_roster,old_manifest,new_manifest,standing_policy_pin,ledger_identity_pin,approval_ref,t,expiry):
    by=roster(old_roster);changes=candidate(old_manifest,new_manifest);need(old_manifest["image"]==by[SIDE]["image"])
    need(t.tzinfo is timezone.utc and expiry.tzinfo is timezone.utc and timedelta(0)<expiry-t<=timedelta(minutes=30))
    return dict(format=FORMAT,phase="RUN",revision=0,previous_event_sha256=None,standing_policy_sha256=pin(standing_policy_pin),ledger_identity_sha256=pin(ledger_identity_pin),
      approval_reference=valid_ref(approval_ref),approved_at=t.isoformat(),expires_at=expiry.isoformat(),initial=old_roster,old_manifest=old_manifest,new_manifest=new_manifest,
      changed_slots=sorted(changes),idle=None,new_sidecar=None,provider_allowed=True)
def stable(doc):
    by=roster(doc["initial"]);need(doc["format"]==FORMAT and doc["phase"] in PHASES and type(doc["revision"])is int and doc["revision"]>=0)
    pin(doc["standing_policy_sha256"]);pin(doc["ledger_identity_sha256"]);valid_ref(doc["approval_reference"])
    need(utc(doc["approved_at"])<utc(doc["expires_at"])<=utc(doc["approved_at"])+timedelta(minutes=30))
    need(sorted(candidate(doc["old_manifest"],doc["new_manifest"]))==doc["changed_slots"])
    need(doc["provider_allowed"] is (doc["phase"] in ("RUN","PAUSE_REQUESTED")))
    return by
def event(old,phase,**kwargs):
    need(phase in PHASES);return dict(old,phase=phase,revision=old["revision"]+1,previous_event_sha256=sha(old),provider_allowed=phase in ("RUN","PAUSE_REQUESTED"),**kwargs)
def request_pause(doc,t):
    stable(doc);need(doc["phase"]=="RUN" and utc(doc["approved_at"])<=t<utc(doc["expires_at"]) and doc["new_sidecar"] is None)
    # While pause is requested, existing trusted sidecar stays unchanged.
    # A cycle racing with the request may finish; no sidecar change yet.
    return event(doc,"PAUSE_REQUESTED")
def quiesce(doc,idle,t):
    stable(doc);need(doc["phase"]=="PAUSE_REQUESTED" and t<utc(doc["expires_at"]))
    fields={"standing_policy_sha256","ledger_identity_sha256","ledger_snapshot_sha256","history_sha256","attempts_total","unresolved","reserved","held","worker_idle","relay_idle","relay_completed_streams","seen_request_sha256"}
    need(type(idle)is dict and set(idle)==fields and idle["standing_policy_sha256"]==doc["standing_policy_sha256"] and idle["ledger_identity_sha256"]==doc["ledger_identity_sha256"] and idle["seen_request_sha256"]==sha(doc))
    pin(idle["ledger_snapshot_sha256"]);pin(idle["history_sha256"])
    need(type(idle["attempts_total"])is int and 0<idle["attempts_total"]<=1000 and idle["unresolved"]==0 and idle["reserved"] is False and idle["held"] is False and idle["worker_idle"] is idle["relay_idle"] is True)
    need(type(idle["relay_completed_streams"])is int and idle["relay_completed_streams"]>=0 and idle["relay_completed_streams"]%6==0)
    return event(doc,"QUIESCED",idle=idle)
def begin_switch(doc,t):
    stable(doc);need(doc["phase"]=="QUIESCED" and t<utc(doc["expires_at"]) and doc["idle"] is not None)
    return event(doc,"SIDECAR_SWITCH")
def observe(doc,actual,t,actual_side_manifest=None):
    """Root guard's exact admission envelope. No other caller may change."""
    by=stable(doc);need(utc(doc["approved_at"])<=t)
    if t>=utc(doc["expires_at"]) and doc["phase"]!="RUN":return event(doc,"HOLD")
    names={q["name"]:profile(q,q["name"]) for q in actual};need(len(names)==len(actual) and set(names)<={SIDE,PRIMARY,READER})
    need(names.get(PRIMARY)==by[PRIMARY] and names.get(READER)==by[READER])
    s=names.get(SIDE)
    if doc["phase"] in ("RUN","PAUSE_REQUESTED","QUIESCED"):need(s==(doc["new_sidecar"] or by[SIDE]))
    elif doc["phase"]=="SIDECAR_SWITCH":
        if s is not None and s!=by[SIDE]:
            need(s["id"]!=by[SIDE]["id"] and s["image"]==by[SIDE]["image"] and actual_side_manifest==doc["new_manifest"])
            candidate(doc["old_manifest"],actual_side_manifest) # paused, not provider-authorized
    elif doc["phase"]=="VERIFIED":need(s==doc["new_sidecar"])
    else:need(doc["phase"]=="HOLD")
    return doc
def verify_new(doc,actual,new_manifest,idle_now,t):
    by=stable(doc);need(doc["phase"]=="SIDECAR_SWITCH" and t<utc(doc["expires_at"]) and idle_now==doc["idle"])
    after=roster(actual);need(after[PRIMARY]==by[PRIMARY] and after[READER]==by[READER])
    side=after[SIDE];need(side["id"]!=by[SIDE]["id"] and side["image"]==by[SIDE]["image"])
    need(new_manifest==doc["new_manifest"]);candidate(doc["old_manifest"],new_manifest)
    # Root independently computes exact descriptor and source hashes; caller
    # cannot authorize a different image, privileges, mounts or substitute.
    return event(doc,"VERIFIED",new_sidecar=side)
def resume(doc,actual,idle_now,t):
    stable(doc);need(doc["phase"]=="VERIFIED" and t<utc(doc["expires_at"]) and idle_now==doc["idle"])
    observe(doc,actual,t);return event(doc,"RUN")
def provider_gate(doc,ordinal,t):
    stable(doc);need(type(ordinal)is int and 0<=ordinal<6 and t.tzinfo is timezone.utc)
    return doc["phase"]=="RUN" or doc["phase"]=="PAUSE_REQUESTED" and t<utc(doc["expires_at"])
def hold(doc):stable(doc);return event(doc,"HOLD")
