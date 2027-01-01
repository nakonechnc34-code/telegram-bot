"""OFF append-only scalable attempt history design/verification.

Never remove or modify historical rows to bypass GateCore capacity. Existing
account/request uniqueness remains authoritative. Initial migration requires
held account, no reservation and exact old full digest; future event-chain
adapter must be installed transactionally with original claim/finish/late429.
"""
from hashlib import sha256
from uuid import UUID
import json,re
def need(v):
    if not v:raise ValueError("HOLD")
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def sha(v):return sha256(enc(v)).hexdigest()
def pin(v):need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v));return v
def uid(v):need(type(v)is str and str(UUID(v))==v and UUID(v).int);return v
def checkpoint(account,revision,held,reserved,old_snapshot,rows):
    need(held is True and reserved is False and pin(old_snapshot) and uid(account) and uid(revision))
    need(type(rows)is list and rows and rows==sorted(rows,key=lambda x:x["request"]) and len({uid(x["request"]) for x in rows})==len(rows))
    by={}
    for x in rows:
        need(set(x)=={"request","digest","method","lane","state","limited_recorded"} and x["state"] in ("complete","limited","uncertain") and type(x["limited_recorded"])is bool)
        pin(x["digest"]);by[x["request"]]=x
    # Preserve exact row hashes from old protected SQL snapshot, not
    # reserialize database rows in Python and not mutate old table schema.
    return dict(format="WOKKER_CORE_ATTEMPT_CHECKPOINT_V1",account=account,revision=revision,old_snapshot_sha256=old_snapshot,
      initial_attempt_count=len(rows),historical_row_index_sha256=sha(rows),latest_rows=by,event_seq=0,chain_head_sha256=sha([account,revision,old_snapshot,sha(rows),len(rows)]))
def append(c,event):
    """Pure chain verifier; actual DB must append within claim/finish txn.
    Late 429 is an event over same request/digest, not a rewrite of history.
    """
    need(c["format"]=="WOKKER_CORE_ATTEMPT_CHECKPOINT_V1")
    need(set(event)=={"account","revision","seq","kind","request","old","new","previous_event_sha256"}
      and event["account"]==c["account"] and event["revision"]==c["revision"] and event["seq"]==c["event_seq"]+1
      and event["previous_event_sha256"]==c["chain_head_sha256"] and uid(event["request"]))
    request=event["request"];old=c["latest_rows"].get(request);new=event["new"];kind=event["kind"]
    need(type(new)is dict and set(new)=={"request","digest","method","lane","state","limited_recorded"} and new["request"]==request and pin(new["digest"]) and type(new["limited_recorded"])is bool)
    need(event["old"]==(None if old is None else old["digest"]))
    if kind=="CLAIM":
        need(old is None and new["state"]=="claimed" and new["limited_recorded"] is False)
    elif kind=="FINISH":
        need(old is not None and old["state"]=="claimed" and new["state"] in ("complete","limited","uncertain"))
        need(all(old[k]==new[k] for k in ("request","method","lane")) and (not old["limited_recorded"] or new["limited_recorded"]))
    elif kind=="LIMITED_FEEDBACK":
        need(old is not None and old["state"] in ("claimed","complete","limited","uncertain") and new["state"]==old["state"] and old["limited_recorded"] is False and new["limited_recorded"] is True)
        need(all(old[k]==new[k] for k in ("request","method","lane")))
    else:raise ValueError("HOLD")
    by=dict(c["latest_rows"]);by[request]=new
    return dict(c,latest_rows=by,event_seq=event["seq"],chain_head_sha256=sha(event))
def summary(c):
    return dict(account=c["account"],revision=c["revision"],attempt_count=len(c["latest_rows"]),event_seq=c["event_seq"],chain_head_sha256=c["chain_head_sha256"],
        unsettled=sum(x["state"]=="claimed" for x in c["latest_rows"].values()),unknown=sum(x["state"]=="uncertain" for x in c["latest_rows"].values()))
if __name__=="__main__":print("CORE_ATTEMPT_HISTORY_CHECKPOINT_OFF_NO_DATABASE")
