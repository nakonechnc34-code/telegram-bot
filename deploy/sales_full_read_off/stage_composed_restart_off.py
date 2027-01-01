#!/usr/bin/env python3
"""Stage protected composed restart proof only; never edit systemd or HBA."""
import argparse,json,os,re,stat,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import sales_full_peer_review as review
import sales_full_composed_restart_guard as guard
def stage(args):
    review.need(os.geteuid()==0 and review.pin(args.approved_plan) and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",args.approval_ref))
    src=Path(args.review);review.need(src.is_absolute() and src.resolve()==src)
    r=json.loads(review.raw(src/"review.json"));review.need(set(r)=={"plan","plan_pin"} and r["plan_pin"]==args.approved_plan==review.sha(review.canon(r["plan"])))
    p=r["plan"];review.need(p["format"]=="WOKKER_SALES_FULL_PRIVATE_PEER_REVIEW_OFF_V1" and p["control_active"] is False and p["role_nologin"] is True and p["public_ingress"] is p["business_writes"] is p["provider_calls"] is False
       and p["uid"]==review.UID and p["gid"]==review.GID and p["base_android_operator_sha256"]==review.ANDROID_SHA and p["base_android_operator_blob"]==review.ANDROID_BLOB and p["base_guest_operator_sha256"]==review.GUEST_SHA and p["base_guest_operator_blob"]==review.GUEST_BLOB)
    review.need(review.sha(review.raw(review.GUEST))==review.GUEST_SHA and review.gitblob(review.raw(review.GUEST))==review.GUEST_BLOB)
    guest=review.module(review.GUEST,"sales_full_compose_baseline_guest")
    gq,android,aq,u,base=guest.get_state()
    review.need(android.raw(guard.DROP,0o644)==guest.DROP_BODY and gq["plan_pin"]==p["base_guest_plan_pin"] and review.sha(review.raw(review.GUEST.parent/"state.json"))==p["base_guest_state_sha256"]
       and aq["plan_pin"]==p["base_android_plan_pin"] and review.sha(review.raw(review.ANDROID.parent/"state.json"))==p["base_android_state_sha256"])
    guest.profile(gq,android,aq,u,base)
    s=guard.STATE.parent.lstat();review.need(guard.STATE.parent.resolve()==guard.STATE.parent and s.st_uid==0 and stat.S_ISDIR(s.st_mode) and not guard.STATE.exists())
    files={x:review.raw(HERE/x) for x in guard.FILES}
    before_after={}
    for x in ("hba","ident","acl"):
        for y in ("before","after"):
            b=review.raw(src/(x+"."+y));review.need(review.sha(b)==p[x+"_"+y]);before_after[x+"."+y]=b
    approval=review.sha(review.canon({"reference":args.approval_ref,"approved_plan":args.approved_plan,"scope":"PREPARE_COMPOSED_RESTART_SOURCE_ONLY_NO_HBA_LOGIN_OR_SERVICE_CHANGE"}))
    q=dict(format="WOKKER_SALES_FULL_COMPOSED_RESTART_GUARD_V1",review_plan_pin=args.approved_plan,approval_pin=approval,source_sha256={k:review.sha(b) for k,b in files.items()},old_drop_sha256=review.sha(guest.DROP_BODY),new_drop_sha256=review.sha(guard.DROP_BODY),public_routes_changed=False,business_writes=False,provider_calls=False)
    guard.STATE.mkdir(mode=0o700)
    try:
        for name,b in {**files,**before_after,"review.json":review.canon(r),"composed-state.json":review.canon(q),"old-drop":guest.DROP_BODY,"new-drop":guard.DROP_BODY}.items():review.write(guard.STATE/name,b)
    except BaseException:raise RuntimeError("HOLD_INCOMPLETE_PROTECTED_STAGE_DO_NOT_INSTALL") from None
    print("SALES_FULL_COMPOSED_RESTART_STATE_STAGED_OFF",review.sha(review.canon(q)),flush=True)
if __name__=="__main__":
    try:
        a=argparse.ArgumentParser();a.add_argument("--review",required=True);a.add_argument("--approved-plan",required=True);a.add_argument("--approval-ref",required=True);stage(a.parse_args())
    except BaseException:print("HOLD_SALES_FULL_COMPOSED_RESTART_STATE",flush=True);raise SystemExit(78) from None
