"""Source-only, UI-independent provider perimeter and one-use egress ticket.
The actual root adapter must obtain fresh Docker/network/volume metadata and
root ledger claim under its existing protected authority. No provider or DB
calls or external credentials here.
"""
import hashlib,hmac,json,re
from pathlib import PurePosixPath
from datetime import datetime,timezone,timedelta
from uuid import UUID
PATHS=("/api/v2/access_token","/api/inventory/v2/organizations/tree","/api/reporting/v1/olap/columns/get","/api/reporting/v1/olap/get","/api/v2/access_token","/api/reporting/v1/olap/get")
COLLECTOR_UID=10011
def need(v):
    if not v:raise ValueError("HOLD")
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def sha(v):return hashlib.sha256(enc(v)).hexdigest()
def pin(v):need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v) and v!="0"*64);return v
def uid(v):need(type(v)is str and str(UUID(v))==v and UUID(v).int);return v
def path(v):
    need(type(v)is str);p=PurePosixPath(v);need(p.is_absolute() and str(p)==v and ".." not in p.parts);return p
def overlap(a,b):return a==b or a in b.parents or b in a.parents
def time(v):
    d=datetime.fromisoformat(v);need(d.utcoffset()==timedelta(0) and d.isoformat()==v);return d
def policy(p):
    need(type(p)is dict and set(p)=={"format","standing_policy_sha256","account","revision","credential_fingerprint","ledger_identity_sha256","protected_paths","protected_volumes","internal_networks","central","provider_calls","business_writes"}
      and p["format"]=="WOKKER_PROVIDER_PERIMETER_V1" and p["provider_calls"] is p["business_writes"] is False)
    for k in ("standing_policy_sha256","credential_fingerprint","ledger_identity_sha256"):pin(p[k])
    uid(p["account"]);uid(p["revision"])
    paths=p["protected_paths"];need(type(paths)is list and 3<=len(paths)<=64 and len(set(paths))==len(paths))
    for x in paths:need(len(path(x).parts)>=3)
    vols=p["protected_volumes"];need(type(vols)is list and 2<=len(vols)<=16 and len(set(vols))==len(vols) and all(type(x)is str and re.fullmatch("[A-Za-z0-9_.-]{1,128}",x) for x in vols))
    nets=p["internal_networks"];need(type(nets)is dict and len(nets)<=4)
    for k,v in nets.items():need(type(k)is str and re.fullmatch("wokker-[a-z0-9-]{1,80}",k) and pin(v))
    central=p["central"];need(type(central)is dict and set(central)=={"ledger","collector"})
    for c in central.values():
        need(type(c)is dict and set(c)=={"id","name","image","profile_sha256"})
        pin(c["id"]);need(type(c["name"])is str and c["name"].startswith("/wokker-") and type(c["image"])is str and c["image"].startswith("sha256:"));pin(c["image"][7:]);pin(c["profile_sha256"])
    need(central["ledger"]["id"]!=central["collector"]["id"])
    return p
def sibling(row,proof,volumes,networks):
    """No ID or name allowlist for a safe sibling. Presence/absence is harmless.
    Root adapter provides canonical paths and verified internal-network proof;
    never trust Docker labels or an application's self-asserted permission.
    """
    h=row["HostConfig"];c=row["Config"]
    need(type(row["Id"])is str and pin(row["Id"]) and type(row["Name"])is str and row["Name"].startswith("/"))
    need(h["Privileged"] is False and h["ReadonlyRootfs"] is True and not h.get("CapAdd") and {x.upper() for x in h.get("CapDrop",[])}=={"ALL"}
      and any(x in (h.get("SecurityOpt") or []) for x in ("no-new-privileges","no-new-privileges=true","no-new-privileges:true"))
      and not h.get("Devices") and not h.get("DeviceRequests") and not h.get("DeviceCgroupRules") and not h.get("VolumesFrom") and not h.get("Links")
      and not h.get("PortBindings") and not h.get("PublishAllPorts") and h.get("PidMode","") in ("","private") and h.get("IpcMode","") in ("","private","none") and h.get("UTSMode","") in ("","private"))
    ident=c["User"];need(type(ident)is str and re.fullmatch("[1-9][0-9]*:[1-9][0-9]*",ident) and COLLECTOR_UID not in tuple(map(int,ident.split(":"))))
    need(all(str(g)!=str(COLLECTOR_UID) for g in (h.get("GroupAdd") or [])))
    network=h["NetworkMode"];attached=set((row.get("NetworkSettings") or {}).get("Networks") or {})
    if network=="none":need(attached<={"none"})
    else:
        need(network in proof["internal_networks"] and attached=={network})
        q=networks[network];need(type(q)is dict and set(q)=={"internal","provider_egress_denied","firewall_sha256","driver","scope"} and q["internal"] is q["provider_egress_denied"] is True
          and q["driver"]=="bridge" and q["scope"]=="local" and q["firewall_sha256"]==proof["internal_networks"][network])
    deny=[path(x) for x in proof["protected_paths"]]+[path("/var/run/docker.sock"),path("/run/docker.sock"),path("/proc"),path("/sys"),path("/dev"),path("/var/lib/docker")]
    # Canonical resolved bind/volume-device paths, independently obtained
    # by root. Reject parents as well as children of every protected resource.
    for m in row["Mounts"]:
        t=m["Type"];need(t in ("bind","volume","tmpfs"))
        if t=="tmpfs":need(not m.get("Source"));continue
        if t=="volume":
            n=m["Name"];need(n not in proof["protected_volumes"])
            v=volumes[n];need(type(v)is dict and set(v)=={"driver","scope","device"} and v["driver"]=="local" and v["scope"]=="local")
            src=path(v["device"]) if v["device"] is not None else path(m["Source"])
            # ordinary Docker-managed volume _data is not a host-tree bind;
            # named local volumes bound to any protected path are rejected.
            check=[x for x in deny if x!=path("/var/lib/docker")] if v["device"] is None else deny
        else:src=path(m["Source"]);check=deny
        need(not any(overlap(src,x) for x in check))
        dst=path(m["Destination"]);need(not any(re.search("iiko[-_]?credential|admission|egress|docker\\.sock",s,re.I) for s in dst.parts))
    for item in c.get("Env") or []:
        name,sep,value=item.partition("=");need(sep and re.fullmatch("[A-Za-z_][A-Za-z_0-9]*",name))
        need(not re.search("IIKO|WOKKER_CORE_PROVIDER|WOKKER_CORE_LEDGER|SSLKEYLOGFILE|LD_PRELOAD",name,re.I)
          and not re.search("api-ru\\.iiko\\.services|iiko-core|iiko-admission|docker\\.sock|/egress",value,re.I))
    return True
def evaluate(p,actual_central,siblings,volumes,networks,now):
    """Actual root supplies independently validated exact central profiles.
    Sibling safe changes never modify the provider authority/profile digest.
    """
    policy(p);need(actual_central==p["central"])
    ids={v["id"] for v in actual_central.values()}
    need(type(siblings)is list and len(siblings)<=128 and len({x["Id"] for x in siblings})==len(siblings) and not ids.intersection(x["Id"] for x in siblings))
    for row in siblings:sibling(row,p,volumes,networks)
    need(now.utcoffset()==timedelta(0));return dict(account=p["account"],revision=p["revision"],standing_policy_sha256=p["standing_policy_sha256"],ledger_identity_sha256=p["ledger_identity_sha256"],perimeter_authority_sha256=sha(p),checked_at=now.isoformat(),safe=True)
def ticket(p,perimeter,claim,ordinal,nonce,now,expiry):
    """Per-stream root broker checks fresh protected perimeter and exact
    already-claimed durable ledger request. No claim creation or auto retry.
    The actual broker must atomically record nonce consumption before egress.
    """
    policy(p);need(perimeter==dict(account=p["account"],revision=p["revision"],standing_policy_sha256=p["standing_policy_sha256"],ledger_identity_sha256=p["ledger_identity_sha256"],perimeter_authority_sha256=sha(p),checked_at=perimeter["checked_at"],safe=True) and timedelta(0)<=now-time(perimeter["checked_at"])<=timedelta(seconds=2))
    need(type(ordinal)is int and 0<=ordinal<6 and type(claim)is dict and set(claim)=={"account","revision","request","owner","method","state","lease_until","limited_recorded","standing_policy_sha256"})
    need(claim["account"]==p["account"] and claim["revision"]==p["revision"] and claim["standing_policy_sha256"]==p["standing_policy_sha256"] and claim["method"]==PATHS[ordinal] and claim["state"]=="claimed" and claim["limited_recorded"] is False)
    uid(claim["request"]);uid(claim["owner"]);pin(nonce)
    need(now.utcoffset()==expiry.utcoffset()==timedelta(0) and timedelta(0)<expiry-now<=timedelta(seconds=5) and expiry<time(claim["lease_until"]))
    return dict(format="WOKKER_PROVIDER_ONE_USE_TICKET_V1",perimeter_sha256=sha(p),standing_policy_sha256=p["standing_policy_sha256"],claim_sha256=sha(claim),request=claim["request"],method=claim["method"],ordinal=ordinal,nonce=nonce,issued_at=now.isoformat(),expires_at=expiry.isoformat(),no_retry=True)
def seal_ticket(doc,key):
    need(type(key)is bytes and len(key)==32);return dict(ticket=doc,mac=hmac.new(key,enc(doc),hashlib.sha256).hexdigest())
def consume(sealed,key,seen,now,claim,method):
    need(type(key)is bytes and len(key)==32 and type(sealed)is dict and set(sealed)=={"ticket","mac"} and type(sealed["mac"])is str)
    doc=sealed["ticket"];need(hmac.compare_digest(sealed["mac"],hmac.new(key,enc(doc),hashlib.sha256).hexdigest()))
    need(type(seen)is set and doc["format"]=="WOKKER_PROVIDER_ONE_USE_TICKET_V1" and doc["no_retry"] is True and doc["claim_sha256"]==sha(claim) and doc["request"]==claim["request"] and doc["method"]==method==claim["method"]
      and doc["nonce"] not in seen and time(doc["issued_at"])<=now<time(doc["expires_at"])<time(claim["lease_until"]))
    pin(doc["nonce"]);seen.add(doc["nonce"]);return True
