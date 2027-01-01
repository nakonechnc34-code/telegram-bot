"""OFF day/point index for immutable Sales generations.

Only used after root exact materializer receipt qualification. No provider,
DB or public activation. V2 reader can retain every certified day across
midnight; unknown current presence never erases earlier last-known evidence.
"""
import sys
if __name__=="__main__" and len(sys.argv)==1:
    print("CORE_SALES_DAY_INDEX_V2_OFF");raise SystemExit(0)
from datetime import datetime,timezone,timedelta
from core_sales_standing_publication_off import need,pin,utc,enc,sha,validate_pointer
FORMAT="WOKKER_SALES_CORE_DAY_INDEX_V2"
POINTER="WOKKER_SALES_CORE_GENERATION_POINTER_V2"
METRICS=("revenue","hourly_checks_discount","payment_checks")
KNOWN={"revenue":{"PRESENT"},"hourly_checks_discount":{"MATCHED_INDEPENDENT_HOURS"},"payment_checks":{"MATCHED_ALL_PAYMENT_ROWS"}}
def verify_source(p,s):
    validate_pointer(p)
    need(sha(enc(s))==p["normalized_sha256"] and s["format"]=="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF"
      and s["metrics_qualified"] is s["publication_allowed"] is s["last_good_write_allowed"] is False
      and s["channel_mapping_qualified"] is False)
    need(len(s["names"])==14 and len(s["dates"])==2 and len(s["points"])==28
      and {(x["restaurant_key"],x["business_day"]) for x in s["points"]}=={(k,d) for k in s["names"] for d in s["dates"]})
    return p["generation"],utc(s["completion_receipt_time"])
def entry(g,obs,cov):
    return dict(generation=g,observed_at=obs.isoformat(),coverage=cov)
def valid_entry(e,known=None):
    need(set(e)=={"generation","observed_at","coverage"} and pin(e["generation"]) and utc(e["observed_at"]))
    if known is not None:need(e["coverage"] in KNOWN[known])
    return e
def validate_index(index):
    need(set(index)=={"format","latest_generation","latest_completed_at","previous_index_sha256","days","publication_allowed"}
      and index["format"]==FORMAT and index["publication_allowed"] is False and pin(index["latest_generation"]) and utc(index["latest_completed_at"]))
    if index["previous_index_sha256"] is not None:pin(index["previous_index_sha256"])
    need(type(index["days"])is dict and 0<len(index["days"])<=400)
    for d,points in index["days"].items():
        need(datetime.fromisoformat(d).date().isoformat()==d and type(points)is dict and 0<len(points)<=100)
        for key,metrics in points.items():
            need(type(key)is str and 0<len(key)<=120 and set(metrics)==set(METRICS))
            for metric,ref in metrics.items():
                need(set(ref)=={"latest","last_known"});valid_entry(ref["latest"])
                if ref["last_known"] is not None:
                    valid_entry(ref["last_known"],metric)
                    need(utc(ref["last_known"]["observed_at"])<=utc(ref["latest"]["observed_at"]))
                if ref["latest"]["coverage"] in KNOWN[metric]:need(ref["last_known"]==ref["latest"])
    return index
def advance(previous,pointer,source):
    from copy import deepcopy
    generation,t=verify_source(pointer,source)
    if previous is None:
        need(pointer["previous_generation"] is None);days={};oldpin=None
    else:
        validate_index(previous);need(pointer["previous_generation"]==previous["latest_generation"] and t>utc(previous["latest_completed_at"]))
        days=deepcopy(previous["days"]);oldpin=sha(enc(previous))
    for x in source["points"]:
        date,key,cov=(x[k] for k in ("business_day","restaurant_key","coverage"))
        need(set(cov)==set(METRICS))
        if cov["revenue"]=="UNKNOWN_NO_ROWS":
            need(x["rows"] is None and cov["hourly_checks_discount"]==cov["payment_checks"]=="UNKNOWN_NO_BASELINE")
        else:need(cov["revenue"]=="PRESENT" and type(x["rows"])is list and x["rows"])
        mp=days.setdefault(date,{}).setdefault(key,{})
        for metric in METRICS:
            e=entry(generation,t,cov[metric]);prior=mp.get(metric)
            if prior is not None:need(t>utc(prior["latest"]["observed_at"]))
            # A later unknown is visible as unknown; known history retained
            # only as separate stale comparison, not silently coalesced.
            mp[metric]=dict(latest=e,last_known=e if cov[metric] in KNOWN[metric] else (prior["last_known"] if prior else None))
    result=dict(format=FORMAT,latest_generation=generation,latest_completed_at=t.isoformat(),previous_index_sha256=oldpin,days=days,publication_allowed=False)
    return validate_index(result)
def pointer_v2(pointer,index):
    validate_pointer(pointer);validate_index(index);need(pointer["generation"]==index["latest_generation"])
    q=dict(pointer);q.update(format=POINTER,day_index_sha256=sha(enc(index)));return q
def build_next(previous_pointer,previous_index,previous_source,previous_review,source,review,transfer,proof,approval_ref,t,allow_live_verified=False,require_fresh=True):
    from core_sales_standing_publication_off import _proposed_pointer
    previous_v1=None
    if previous_pointer is not None:
        need(previous_index is not None and type(previous_pointer)is dict)
        validate_index(previous_index)
        if previous_pointer["format"]==POINTER:
            need(previous_pointer["day_index_sha256"]==sha(enc(previous_index)))
            previous_v1={k:v for k,v in previous_pointer.items() if k!="day_index_sha256"}
            previous_v1["format"]="WOKKER_SALES_CORE_GENERATION_POINTER_V1"
        else:previous_v1=previous_pointer
        validate_pointer(previous_v1)
        need(previous_v1["generation"]==previous_index["latest_generation"] and previous_source is not None)
        need(all(d in previous_index["days"] and set(previous_source["names"])<=set(previous_index["days"][d]) for d in previous_source["dates"]))
    else:need(previous_index is None)
    v1=_proposed_pointer(source,review,transfer,proof,previous_v1,previous_source,previous_review,approval_ref,t,True,require_fresh,allow_live_verified)
    index=advance(previous_index,v1,source)
    return pointer_v2(v1,index),index

def validate_reader_pointer(p):
    if p["format"]!=POINTER:return validate_pointer(p)
    need("day_index_sha256" in p and pin(p["day_index_sha256"]))
    q={k:v for k,v in p.items() if k!="day_index_sha256"};q["format"]="WOKKER_SALES_CORE_GENERATION_POINTER_V1";validate_pointer(q)
    return p
def atomic_pointer_v2(directory,current,proposed):
    from core_sales_standing_publication_off import _atomic_pointer
    need(proposed["format"]==POINTER)
    def extra(d,p,read):
        import json
        raw=read(d/(p["day_index_sha256"]+".index.json"));need(sha(raw)==p["day_index_sha256"])
        x=validate_index(json.loads(raw));need(x["latest_generation"]==p["generation"])
        if current is not None:
            c=json.loads(current)
            if c["format"]==POINTER:need(x["previous_index_sha256"]==c["day_index_sha256"])
            else:need(x["previous_index_sha256"] is not None)
    return _atomic_pointer(directory,current,proposed,validate_reader_pointer,extra)
def selected(index,business_day,key,metric):
    validate_index(index);need(metric in METRICS)
    ref=index["days"].get(business_day,{}).get(key,{}).get(metric)
    if ref is None:return dict(status="UNVERIFIED_HISTORY_GAP",latest=None,last_known=None)
    return dict(status="LATEST_VERIFIED_SOURCE_FOR_DATE" if ref["latest"]["coverage"] in KNOWN[metric] else "UNKNOWN_WITH_EXPLICIT_LAST_KNOWN" if ref["last_known"] else "UNKNOWN_NO_LAST_KNOWN",**ref)
if __name__=="__main__":print("CORE_SALES_DAY_INDEX_V2_OFF")
