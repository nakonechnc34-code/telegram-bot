"""Root-only exact standing owner scope materialization; no provider/DB."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import hashlib,importlib.util,json,os,re,stat,sys
SUPERVISOR_SHA="8789902ff66d86cb4a2298a8b6fc662d8454c4f1843fde99b9b7d4a95bf17627"
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p,pin,mode):
    p=Path(p);need(p.is_absolute() and p.resolve()==p and re.fullmatch("[a-f0-9]{64}",pin));fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and stat.S_IMODE(m.st_mode)==mode and m.st_nlink==1 and 0<m.st_size<1000000)
        b=f.read(1000001);need(len(b)==m.st_size and sha(b)==pin);return b
def build(m,proof,owner_ref,owner_source,owner_utc,until,live,t):
    need(proof["action"]=="CORE_STANDING_SUCCESSOR_EXACT_REVIEW_NO_PROVIDER_NO_DATABASE" and proof["provider_allowed"] is proof["publication_allowed"] is False
      and proof["previous_owner_reference"]!=owner_ref and type(live)is bool and timedelta(0)<=t-m.utc(owner_utc)<=timedelta(hours=1))
    a=dict(format=m.FORMAT,**{k:proof[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256")},owner_reference=owner_ref,owner_source_sha256=owner_source,approved_at=m.utc(owner_utc).isoformat(),
       active_until=None if until=="UNTIL_REVOKED" else m.utc(until).isoformat(),revoked=False,same_triplet=True,all_known_other_callers_fenced=True,unknown_external_callers_accepted=True,remaining_capacity_unknown=True,
       exact_stages=list(m.PATHS),limits=list(m.PACING),max_calls_per_cycle=6,max_calls_rolling_hour=24,no_provider_writes=True,no_stoplists=True,no_telegram=True,no_extra_history=True,allow_known_finite_429_new_generation=False,scoped_reader_only=True,allow_live_scoped_reader_transfer=live)
    m.current_authority(a,t);return a
def main(supervisor,proof,proof_pin,owner_ref,owner_source,owner_utc,until,live,output):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and live in ("0","1") and len(Path("/proc/swaps").read_text().splitlines())==1)
    read(supervisor,SUPERVISOR_SHA,0o644);spec=importlib.util.spec_from_file_location("standing_authority",supervisor);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    d=json.loads(read(proof,proof_pin,0o400));a=build(m,d,owner_ref,owner_source,owner_utc,until,live=="1",datetime.now(timezone.utc))
    p=Path(output);need(p.parent==Path("/dev/shm"));b=m.enc(a);fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
    print("CORE_PERSISTENT_OWNER_AUTHORITY_PREPARED_OFF",sha(b),flush=True)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_PERSISTENT_OWNER_AUTHORITY_MINT_OFF")
    else:
        try:need(len(sys.argv)==10);main(*sys.argv[1:])
        except BaseException:print("CORE_PERSISTENT_OWNER_AUTHORITY_HOLD_NO_PROVIDER",flush=True);raise SystemExit(78) from None
