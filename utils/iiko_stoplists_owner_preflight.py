"""Operator-only OFF source qualification. No provider/Telegram/scheduler.

Input must be copied from an independently checked owner selection and a
separately approved source plan. This tool verifies equality and the HMAC
grant, never asserts provider permission, restaurant identity, freshness or
activation. No secret inputs are accepted as command-line arguments.
"""
import json
import os
import sys
from datetime import datetime, timezone

from utils import iiko_shared_admission as shared
from utils import iiko_stoplists_cloud as cloud


SELECTION_ENV="WOKKER_IIKO_STOPLIST_OWNER_SELECTED_RESTAURANTS"
_GRANT_CODES=frozenset({"grant_matches","grant_inactive","grant_held","grant_busy","grant_cooldown"})
_FIXED_FAILURES=frozenset({"source_must_be_off","store_unqualified","role_unqualified","acl_unqualified",
    "account_unqualified","cloud_scope_unqualified","coordination_unavailable","readonly_unqualified"})


def _selection():
    raw=os.getenv(SELECTION_ENV,"")
    if len(raw.encode())>16000:
        raise ValueError()
    items=json.loads(raw)
    if (type(items) is not list or not 1<=len(items)<=cloud.source.MAX_ORGS
            or any(type(v) is not str or not v or len(v)>128 or v.strip()!=v
                   or any(ord(c)<32 or ord(c)==127 for c in v) for v in items)
            or len(set(items))!=len(items)):
        raise ValueError()
    return frozenset(items)


def inspect(*, verify_grant=False, clock=lambda:datetime.now(timezone.utc)):
    result={"status":"unqualified","selected_restaurants":0,"planned_groups":0,
            "local_plan_matches_selection":False,"grant_verified":False,
            "provider_permissions_verified":False,"provider_calls":0,
            "pos_freshness_proven":0,"publication_allowed":False}
    if type(verify_grant) is not bool:
        return result
    if os.getenv(cloud.FLAG,"0") not in ("0",""):
        result["status"]="source_must_be_off"
        return result
    if os.getenv(cloud.AUTH_MODE_ENV)!="v2":
        result["status"]="dedicated_v2_required"
        return result
    try:
        selected=_selection()
    except Exception:
        result["status"]="selection_unqualified"
        return result
    try:
        a,plan,authorization,fp,plan_fp=cloud._scope_config(cloud.source._aware(clock()))
        if authorization[0]!=cloud.AUTH_V2:
            raise ValueError()
    except Exception:
        result["status"]="local_scope_unqualified"
        return result
    result.update(selected_restaurants=len(selected),planned_groups=len(plan.expected_scopes))
    if selected!=frozenset(key for _,key in plan.organizations):
        result["status"]="selection_mismatch"
        return result
    if os.getenv(cloud.FLAG,"0") not in ("0",""):
        result["status"]="source_must_be_off"
        return result
    result.update(status="local_plan_matches_selection",local_plan_matches_selection=True)
    if not verify_grant:
        return result
    try:
        store=shared.Store(os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DSN",""),
            os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB",""),a,fp,cloud_plan=plan_fp)
        code=store.inspect_cloud_grant_off()
        if code not in _GRANT_CODES:
            raise ValueError()
        result.update(status=code,grant_verified=True)
    except shared.AdmissionBlocked as exc:
        # Only the fixed known codes escape; no DB error, SQL, DSN or secret.
        result["status"]=str(exc) if str(exc) in _FIXED_FAILURES else "grant_unqualified"
    except Exception:
        result["status"]="grant_unqualified"
    return result


if __name__=="__main__":
    # No argparse error echoing, no credential CLI options or arbitrary paths.
    args=sys.argv[1:]
    if args not in ([],["--verify-grant"]):
        print(json.dumps({"status":"invalid_arguments","provider_calls":0,
                          "publication_allowed":False},sort_keys=True))
        raise SystemExit(2)
    print(json.dumps(inspect(verify_grant=bool(args)),sort_keys=True))
