"""Root-private historical effective-policy attestation, never activation."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import subprocess as sp
import sys

REV="65f2deff806eac5ce31913ce66597437baf08af8"
PINS={
 "utils/employee_first_login.py":"a4d5205304085836007dce097b8ffa20b6df37c0",
 "utils/employee_auth_pool.py":"b04d4dbda219969bdbd91b5572a74fdb4710bdf1",
 "utils/employee_browser_challenge.py":"1af1d070ffdcfdf69c28c9ac255aa43922efc153",
 "utils/direct_database_tls.py":"53ed7bdcb7166d86994e1ebe6cfd9171c57ec9c0",
 "utils/employee_password_preflight.py":"7b1898311a92416a37fed59b407e8a39493a9eb5",
 "config.py":"5346cc8352154d1ceaededa95de95af77817abd2",
 "Dockerfile.lean":"70dd06bc73f784ca0a644394471369ff6bc855d7",
 ".dockerignore":"12944aaf508eef55fac2e4010bc0c346c3a049ee",
 "amvera.yaml":"50b704ec776bf92f5d8d17057cd3193fc39256bb",
 ".env.example":"b9240d2a3f2a78c3ad116217f88a3480cdab3326",
 "app.py":"e5ce9878b8555146fbcda2c8ae644cfaaca24a53",
}
NAMES={"campaign":"WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN",
 "auth_pool":"WOKKER_EMPLOYEE_AUTH_POOL_ENABLED",
 "auth_direct":"WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED",
 "first_login":"WOKKER_EMPLOYEE_FIRST_LOGIN",
 "delegated_resets":"WOKKER_EMPLOYEE_DELEGATED_RESETS",
 "browser_challenge":"WOKKER_EMPLOYEE_BROWSER_CHALLENGE"}
SCOPE=(
 "I independently observed the old authoritative primary deployment configuration: exact reviewed revision, "
 "old project stopped with zero replicas, Git disconnected, four environment variable pages (50/page) "
 "reviewed completely and all six listed activation switches absent. Docker/Dockerfile.lean; build skip false, "
 "image/command/args overrides blank; persistence /data only, port 8080, singleton true, zeroDowntime false; "
 "no alternate .env or startup override. Reviewed exact pinned historical source semantics. "
 "This is configured old policy, not a live process record, and not approval for any new pilot."
)

def require(condition):
    if not condition:raise ValueError("HOLD")
def verify_checkout(path):
    # Optional additional local verification; never fetch or use working tree.
    require(Path(path).is_dir())
    env={"PATH":"/usr/bin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
         "GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0","GIT_OPTIONAL_LOCKS":"0"}
    cmd=["/usr/bin/git","-C",path]
    def run(*args):
        return sp.run(cmd+list(args),env=env,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=5)
    require(run("cat-file","-e",REV+"^{commit}").returncode==0)
    for name,pin in PINS.items():
        r=run("rev-parse","--verify",REV+":"+name)
        require(r.returncode==0 and r.stdout.decode().strip()==pin)
    require(run("cat-file","-e",REV+":.env").returncode!=0)
    return True

def receipt(attested,provider_ref=None,local_pin_check=False):
    require(attested is True and type(local_pin_check) is bool)
    require(provider_ref is None or (type(provider_ref) is str and 0<len(provider_ref)<=500 and provider_ref.isprintable()))
    return dict(format="WOKKER_NATIVE_OLD_EFFECTIVE_POLICY_V1",
      observed_at=datetime.now(timezone.utc).isoformat(),
      operator_attested=True, operator_attestation=SCOPE,
      policy_source="old authoritative provider settings and exact deployed source",
      provider_evidence_reference=provider_ref,
      deployment_revision=REV, source_blob_pins=PINS,
      optional_local_git_pin_verification=local_pin_check,
      dashboard_observed=dict(old_replicas_zero=True,git_disconnected=True,env_pages=4,env_page_size=50,
       env_pages_complete=True,environment="docker",tool="docker",dockerfile="Dockerfile.lean",
       skip_build=False,image_override_absent=True,command_override_absent=True,args_override_absent=True,
       persistence_mount="/data",container_port=8080,singleton=True,zero_downtime=False,
       alternate_dotenv_or_startup_override_absent=True),
      raw_presence={name:"ABSENT_VERIFIED_ALL_PAGES" for name in NAMES.values()},
      normalized_effective={key:0 for key in NAMES},
      evidence_basis="exact literal == '1' activation gates, campaign/pool disabled, dedicated direct lane cannot activate; "
       "browser challenge additionally needs first-login/campaign; preflight flags merely audit; root dotenv excluded from build",
      raw_explicit_zero_claim=False,actual_live_process_snapshot=False,
      fresh_owner_authority=False,approval_for_new_native_role_plan=False,activation="HOLD")

def save(path,data):
    p=Path(path);d=p.parent
    require(p.is_absolute() and p.name and d.resolve(strict=True)==d)
    dfd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        st=os.fstat(dfd)
        require(st.st_uid==0 and stat.S_IMODE(st.st_mode)&0o077==0)
        fd=os.open(p.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=dfd)
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(data,f,sort_keys=True,separators=(",",":"));f.write("\n");f.flush();os.fsync(f.fileno())
    finally:os.close(dfd)

def main():
    parser=argparse.ArgumentParser(description="Historical configured effective policy only")
    parser.add_argument("--receipt",required=True)
    parser.add_argument("--provider-evidence-ref",default=None)
    parser.add_argument("--source-git",default=None)
    parser.add_argument("--attest",action="store_true",help="operator has personally verified every stated observation")
    a=parser.parse_args()
    require(os.getuid()==os.geteuid()==0)
    os.umask(0o077)
    checked=verify_checkout(a.source_git) if a.source_git else False
    if not a.attest:
        require(sys.stdin.isatty())
        print(SCOPE)
        require(input("Enter 1 to attest these exact observations, anything else cancels: ")=="1")
    save(a.receipt,receipt(True,a.provider_evidence_ref,checked))
    print("OLD_EFFECTIVE_POLICY_RECEIPT_WRITTEN_HOLD")
if __name__=="__main__":
    try:main()
    except (OSError,ValueError,TypeError,EOFError,sp.SubprocessError):
        print("HOLD_OLD_EFFECTIVE_POLICY_RECEIPT")
        raise SystemExit(78)
