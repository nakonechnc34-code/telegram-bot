"""Root-only, no-network metadata check of the historical #1015 card evidence.

Does not read application database, credential vault, provider data or print
any card name/key/code, UUID, raw records or private hashes. A positive local
card result is not proof of provider department/organization lineage.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
from datetime import datetime,timezone

REVIEW_SHA="2e162df3e8fef3d4f3a7b45717759c66562a8c0ac4ab0bfe06f490bd08512f7d"
NAMES=("evidence-card.json","evidence-card-proof.json","proof-manifest.json","proof-authority.json","proof-provider.json")
FLAGS=("cluster_identity_verified","local_unix_no_tcp","readonly","unique_active_nonoffice","exact_mapping_columns")
AUTH="/api/v2/access_token"

def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(data):return hashlib.sha256(data).hexdigest()
def decode(raw):
    def pairs(xs):d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw,object_pairs_hook=pairs)

def inspect_records(files):
    need(set(files)==set(NAMES))
    card=decode(files[NAMES[0]]);proof=decode(files[NAMES[1]])
    manifest,authority,provider=(decode(files[n]) for n in NAMES[2:])
    need(set(card)=={"key","name","code"} and re.fullmatch(r"[A-Za-z0-9_-]{1,100}",card["key"])
         and all(type(card[k])is str and 0<len(card[k])<=lim and card[k]==card[k].strip() and card[k].isprintable()
                 for k,lim in (("name",150),("code",40))))
    need(set(proof)==set(FLAGS)|{"checked_at","card_sha256","pg_version"} and proof["pg_version"]=="17.12"
         and proof["card_sha256"]==sha(files[NAMES[0]]) and all(proof[k] is True for k in FLAGS))
    checked=datetime.fromisoformat(proof["checked_at"])
    need(checked.utcoffset()==timezone.utc.utcoffset(None) and checked<=datetime.now(timezone.utc))
    mapping=sha(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode())
    need(manifest["mode"]=="owner_attested_corrected_single_auth_only"
         and manifest["card"]==dict(card,digest=mapping) and authority["mapping"]==mapping
         and all(authority[k] is True for k in ("mapping_frozen","active_not_office","company_owner","app_authorized"))
         and manifest["account"]==authority["account"]==provider["account"]
         and manifest["revision"]==authority["revision"]==provider["revision"]
         and provider["exact_paths"]==[AUTH] and provider["max_calls"]==1)
    # #984 exact local SQL output has only key/name/code and card proof has
    # only these flags. #1015 AUTH-only phase does not request TREE. Any
    # unfamiliar department/organization fields here are not trusted evidence.
    keys={"department","department_uuid","department_id","organization","organization_uuid","organization_id"}
    need(not any(keys.intersection(x) for x in (card,proof,manifest,authority,provider)))
    return "CORE_PRIOR_ARCHIVE_LOCAL_CARD_OK_DEPARTMENT_ORGANIZATION_UNPROVEN"

def check(review_script,root,index_pin):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__)
    p=Path(review_script);st=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0
         and not st.st_mode&0o022 and st.st_nlink==1 and sha(p.read_bytes())==REVIEW_SHA)
    spec=importlib.util.spec_from_file_location(p.stem,p);b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
    root=Path(root);st=root.lstat()
    need(root.is_absolute() and root.resolve()==root and stat.S_ISDIR(st.st_mode) and st.st_uid==0)
    # Exact trusted #1032 private historical archive verifier; does not open
    # any provider, app database, credential vault or network. Result stays in RAM.
    b.old_evidence(root,b.pin(index_pin))
    archive=b.folder(root/"iiko-corrected-auth-only-evidence",root)
    idx=decode(b.private(archive/"index.json",index_pin))
    need(all(n in idx["files"] for n in NAMES))
    return inspect_records({n:b.private(archive/n,idx["files"][n]) for n in NAMES})

if __name__=="__main__":
    if len(sys.argv)==1:print("CORE_PRIOR_ARCHIVE_SCOPE_CHECK_OFF")
    else:
        try:
            need(len(sys.argv)==5 and sys.argv[1]=="--check")
            print(check(*sys.argv[2:]),flush=True)
        except BaseException:print("CORE_PRIOR_ARCHIVE_SCOPE_CHECK_HOLD_NO_IDENTIFIERS",flush=True);raise SystemExit(78) from None
