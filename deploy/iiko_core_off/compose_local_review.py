"""Join actual private local evidence with separately reviewed facts; OFF only."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import sys
from datetime import datetime, timezone, timedelta

def need(ok):
    if not ok: raise ValueError("HOLD")
def sha(raw): return hashlib.sha256(raw).hexdigest()
def pin(v):
    need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def utc(v):
    d=datetime.fromisoformat(v);need(d.utcoffset()==timedelta(0));return d
def file(p):
    p=Path(p);need(p.resolve()==p and p.is_absolute())
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_nlink==1 and stat.S_IMODE(m.st_mode) in (0o400,0o600) and 0<m.st_size<32768)
        return f.read(32768),datetime.fromtimestamp(m.st_mtime,timezone.utc)
def decode(raw):
    def pairs(v):
        d=dict(v);need(len(d)==len(v));return d
    return json.loads(raw,object_pairs_hook=pairs)

def main():
    need(os.geteuid()==0 and len(sys.argv)==5 and sys.argv[1]=="--prepare" and sys.flags.isolated and __debug__)
    e,facts_path,facts_pin=Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4]
    need(e.parent==Path("/dev/shm") and e.resolve()==e and e.stat().st_uid==0 and stat.S_IMODE(e.stat().st_mode)==0o700)
    raw,_=file(facts_path);need(sha(raw)==pin(facts_pin));f=decode(raw)
    need(set(f)==set("""legacy_deploy_sha replica_actual replica_desired quiet_since cutover_checked_at fence_until cutover_evidence_sha256
      authority_checked_at authority_evidence_sha256 provider_checked_at provider_evidence_sha256
      consent_checked_at gate_install_evidence_sha256 all_known_callers_fenced known_inflight_zero
      integration_disconnected owner_no_known_external_callers owner_app_and_identity_scope_confirmed
      provider_policy_and_origin_verified gate_install_peer_verified two_call_residual_risk_accepted
      trusted_tty_no_recording owner_approved_one_shot""".split()))
    for k in ("all_known_callers_fenced","known_inflight_zero","integration_disconnected","owner_no_known_external_callers",
              "owner_app_and_identity_scope_confirmed","provider_policy_and_origin_verified","gate_install_peer_verified",
              "two_call_residual_risk_accepted","trusted_tty_no_recording","owner_approved_one_shot"):
        need(f[k] is True)
    need(re.fullmatch("[a-f0-9]{40}",f["legacy_deploy_sha"]) and type(f["replica_actual"]) is int and f["replica_actual"]==0 and type(f["replica_desired"]) is int and f["replica_desired"]==0)
    now=datetime.now(timezone.utc)
    need(utc(f["quiet_since"])+timedelta(hours=1)<=now)
    cardraw,_=file(e/"card.json");card=decode(cardraw)
    need(set(card)=={"key","name","code"} and all(type(v) is str and v for v in card.values()))
    cproof,_=file(e/"card-proof.json");cp=decode(cproof)
    need(cp["card_sha256"]==sha(cardraw) and all(cp[k] is True for k in ("cluster_identity_verified","local_unix_no_tcp","readonly","unique_active_nonoffice","exact_mapping_columns")))
    caproof,_=file(e/"ca-proof.json");ca=decode(caproof)
    need(ca["local_extra_roots"] is False and type(ca["packaged_enabled_roots"]) is int and ca["packaged_enabled_roots"]>0)
    capin,fp=pin(ca["ca_sha256"]),pin(ca["fingerprint_file_sha256"])
    dnraw,_=file(e/"dns-proof.json");dns=decode(dnraw)
    ip=ipaddress.IPv4Address(dns["selected_ipv4"])
    need(dns["host"]=="api-ru.iiko.services" and dns["port"]==443 and dns["dns_only"] is True
         and str(ip) in dns["public_ipv4"] and ip.is_global and not ip.is_multicast and not ip.is_reserved)
    graw,gtime=file(e/"gate-state.txt");sraw,stime=file(e/"gate-socket.txt")
    g=graw.decode().strip().split("|");s=sraw.decode().strip().split("|")
    need(len(g)==8 and g[:3]==["170012","t","t"] and g[4:]==["0","0","0","0"] and g[3].isdigit() and int(g[3])>0)
    need(len(s)==3 and s[2]=="999" and all(x.isdigit() and int(x)>0 for x in s))
    times={
      "cutover":utc(f["cutover_checked_at"]),
      "authority":min(utc(f["authority_checked_at"]),utc(cp["checked_at"])),
      "provider":min(utc(f["provider_checked_at"]),utc(ca["checked_at"]),utc(dns["checked_at"])),
      "gate":min(gtime,stime),
      "consent":utc(f["consent_checked_at"])}
    need(all(timedelta(0)<=now-v<=timedelta(minutes=5) for v in times.values()))
    expiry=min(min(times.values())+timedelta(minutes=10),utc(f["fence_until"]))
    need(now<expiry)
    def common(k):return dict(checked_at=times[k].isoformat(),expires_at=expiry.isoformat())
    def combine(k,*local):
        return sha(b"\x00".join([pin(f[k]).encode(),facts_pin.encode(),*(sha(v).encode() for v in local)]))
    doc=dict(version=1,expires_at=expiry.isoformat(),card=card,fingerprint_sha256=fp,relay_ipv4=str(ip),
      cutover=dict(common("cutover"),legacy_deploy_sha=f["legacy_deploy_sha"],replica_actual=0,replica_desired=0,
        integration_disconnected=True,all_known_callers_fenced=True,known_inflight_zero=True,
        owner_no_known_external_callers=True,unknown_external_callers_not_ruled_out=True,quiet_since=f["quiet_since"],
        max_inflight_seconds=3600,fence_until=f["fence_until"],evidence_sha256=combine("cutover_evidence_sha256")),
      authority=dict(common("authority"),mapping_frozen=True,active_not_office=True,company_owner=True,app_authorized=True,
        identity_scope_verified=True,evidence_sha256=combine("authority_evidence_sha256",cardraw,cproof)),
      provider=dict(common("provider"),official_source_verified=True,quota_policy_verified=True,remaining_capacity_unknown=True,
        ca_sha256=capin,evidence_sha256=combine("provider_evidence_sha256",caproof,dnraw)),
      gate=dict(common("gate"),dedicated_cluster=True,peer_only=True,no_tcp=True,database="wokker_iiko_qualification",
        socket_dir="/run/postgresql",port=5432,device=int(s[0]),inode=int(s[1]),owner_uid=999,database_oid=int(g[3]),
        evidence_sha256=combine("gate_install_evidence_sha256",graw,sraw)),
      consent=dict(common("consent"),one_shot=True,approved=True,trusted_tty=True,no_screen_recording=True,two_call_residual_risk_accepted=True))
    out=json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    fd=os.open(e/"reviewed.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:w.write(out);w.flush();os.fsync(w.fileno())
    print("REVIEW_INPUT_READY_OFF_NO_DB_NO_NETWORK "+sha(out),flush=True)

if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("REVIEW_INPUT_OFF")
    else:
        try:main()
        except BaseException:
            print("REVIEW_INPUT_HOLD_NO_GRANT",flush=True);raise SystemExit(78) from None
