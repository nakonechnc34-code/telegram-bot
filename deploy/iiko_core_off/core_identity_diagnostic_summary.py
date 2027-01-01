"""Root-only, aggregate-only diagnostic receipt reader, no DB/provider access."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
REVIEW_SHA="2e162df3e8fef3d4f3a7b45717759c66562a8c0ac4ab0bfe06f490bd08512f7d"
HELPER_SHA="0c5a391b36e81b3cf2d4e629298b1102186fa808d41f9db1119870100d5fe327"
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def module(path,pin):
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and not s.st_mode&0o022 and s.st_nlink==1 and sha(p.read_bytes())==pin)
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def prior(b,r,root,index_pin,old_pin):
    ix,commit,_,_=r.receipt_chain(b,root,index_pin);doc=commit["identity_map"]
    b.old_evidence(root,b.pin(old_pin));old=b.folder(root/"iiko-corrected-auth-only-evidence",root)
    oi=r.decode(b.private(old/"index.json",old_pin))
    card=r.decode(b.private(old/"evidence-card.json",oi["files"]["evidence-card.json"]))
    present=sum(all(x[k]==card[k] for k in ("key","name","code")) for x in doc["cards"])
    need(present<=1)
    return dict(active_count=doc["active_count"],eligible_count=doc["eligible_count"],matched_uuid_count=doc["matched_count"],
       held_card_count=doc["eligible_count"]-doc["matched_count"],old_local_card_exactly_present=present==1,
       ledger_attempts=len(commit["after"]["attempts"]),raw_tree_retained=False,cause_unresolved=doc["matched_count"]<doc["eligible_count"])
def outcome(b,r,root,index_pin):
    d=b.folder(root/"iiko-core-diagnostic-fallback-evidence",root);ix=r.decode(b.private(d/"index.json",index_pin))
    need(ix["version"]==1 and ix["classification"]=="CORE_IDENTITY_DIAGNOSTIC_FALLBACK_STAGED_HELD_OFF"
         and ix["held"] is ix["ledger_stopped"] is True and ix["publication_allowed"] is ix["metrics_qualified"] is ix["organization_mapping_qualified"] is False)
    _,commit,_,_=r.receipt_chain(b,root,r.pin(ix["identity_index_sha256"]))
    before=commit["after"]["attempts"]
    end=r.decode(b.private(d/"complete-result.json",ix["complete_result_sha256"]))
    reheld=r.decode(b.private(d/"reheld-result.json",ix["reheld_result_sha256"]))
    version=r.pin(ix["result_sha256"]);doc=r.decode(b.private(d/(version+".json"),version,limit=600000))
    need(doc["format"]==r.FORMAT and doc["identity_index_sha256"]==ix["identity_index_sha256"]
         and end["attempts"]==reheld["attempts"] and reheld["held"] is True and reheld["reserved"] is False
         and doc["complete_ledger_sha256"]==end["snapshot"] and doc["provider_calls"]==ix["provider_calls"]==r.complete_prefix(end["attempts"],before)
         and doc["publication_allowed"] is doc["metrics_qualified"] is doc["organization_mapping_qualified"] is False
         and doc["kind"]==ix["kind"] and doc["report_scope_qualified"] is ix["report_scope_qualified"])
    tree=doc["tree_diagnostics"]
    # Fixed field allowlist, no provider or local strings printed.
    allowed={"root_nodes","root_department_nodes","nodes","department_nodes","non_department_nodes",
          "department_has_iikoUid","department_has_organizationId","department_has_id","department_has_name","department_has_code",
          "department_valid_iikoUid","department_invalid_iikoUid","department_missing_iikoUid","department_name_string",
          "department_code_string","department_code_integer","department_code_other","duplicate_department_uid_values",
          "duplicate_department_name_code_pairs","cards_exact_name_present","cards_exact_code_present","cards_exact_pair_present",
          "cards_unique_exact_pair","cards_casefold_name_only_diagnostic","cards_numeric_code_only_diagnostic",
          "cards_EXACT_PAIR_UID","cards_EXACT_PAIR_NO_UID","cards_HOLD_NO_EXACT_PAIR","cards_HOLD_DUPLICATE_PAIR","cards_HOLD_DUPLICATE_UID"}
    need((set(tree)==allowed and all(type(v)is int and 0<=v<=10000 for v in tree.values())) or tree=={"malformed_tree":True})
    state=doc["selected"]["state"]
    need(state in ("EXACT_PAIR_UID","EXACT_PAIR_NO_UID","HOLD_NO_EXACT_PAIR","HOLD_DUPLICATE_PAIR","HOLD_DUPLICATE_UID","HOLD_MALFORMED_TREE"))
    metadata=doc["metadata_diagnostics"]
    safe_meta=None
    if metadata is not None:
        mode=metadata["scope_mode"];need(mode in ("HOLD_METADATA","DEPARTMENT_ID_EXACT","EXACT_NAME_AND_CODE_ECHO","EXACT_UNIQUE_NAME_ECHO"))
        safe_meta=dict(scope_mode=mode,department_id_can_filter=metadata["department_id_can_filter"] is True,
            department_id_can_group=metadata["department_id_can_group"] is True,
            exact_name_field_present=metadata["exact_name_field"] is not None,exact_code_field_present=metadata["exact_code_field"] is not None)
    return dict(kind=doc["kind"],provider_calls=doc["provider_calls"],selected_state=state,tree_counts=tree,metadata=safe_meta,
                report_scope_qualified=doc["report_scope_qualified"],revenue_day_count=len(doc["days"]),ledger_attempts=len(reheld["attempts"]),raw_tree_retained=False)
if __name__=="__main__":
    if len(sys.argv)==1:print("CORE_DIAGNOSTIC_AGGREGATE_CHECK_OFF")
    else:
        try:
            need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__)
            mode,review,helper,root,index,*extra=sys.argv[1:]
            b=module(review,REVIEW_SHA);r=module(helper,HELPER_SHA);root=Path(root)
            need(root.is_absolute() and root.resolve()==root and stat.S_ISDIR(root.lstat().st_mode) and root.stat().st_uid==0)
            if mode=="--identity":need(len(extra)==1);result=prior(b,r,root,index,extra[0])
            elif mode=="--diagnostic":need(not extra);result=outcome(b,r,root,index)
            else:raise ValueError("HOLD")
            print("CORE_SAFE_DIAGNOSTIC_COUNTS "+json.dumps(result,sort_keys=True,separators=(",",":")),flush=True)
        except BaseException:print("CORE_DIAGNOSTIC_AGGREGATE_CHECK_HOLD_NO_IDENTIFIERS",flush=True);raise SystemExit(78) from None
