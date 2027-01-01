"""Alternate OFF local historical authority; not machine-verifiable transfer parity.

Use only when original raw source receipts cannot be recovered, with separate
owner approval and continuity review. No DB/provider/source access by this
program. Input is a protected local aggregate receipt from the pinned SQL.
"""
import argparse,hashlib,json,os,re,stat,sys
from datetime import datetime,timezone,timedelta
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from historical_boundary import read_protected,parse,COUNTS,FOCUS,SHA,need,QUERY_BLOB
KIND="RESTORED_LOCAL_HISTORY_PRIOR_PARITY_REPORTED_RAW_RECEIPTS_MISSING"
PRIOR_REPORT="Sentinel_5d1dde1ab448819187717612b305256a"
PRIOR_REPORT_AT="2026-12-31T17:57:40+00:00"
TARGET="LOCAL_HISTORY_TARGET|postgres|5|7725413652487463386|170012|true"
def digest(b):return hashlib.sha256(b).hexdigest()
def strict(raw):
    def pairs(xs):
        d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:need(False))
def local(raw):
    facts=parse(raw);settings={};identity=[]
    for line in raw.decode("utf-8").splitlines():
        if line.startswith("LOCAL_HISTORY_TARGET|"):identity.append(line)
        if line.startswith("LOCAL_CONFIG|"):
            a=line.split("|");need(len(a)==4 and a[1] in FOCUS and a[1] not in settings and a[2].isdigit() and SHA.fullmatch(a[3]))
            settings[a[1]]=(int(a[2]),a[3])
    need(identity==[TARGET] and set(settings)==FOCUS)
    return facts,settings
def build(local_raw,local_pin,continuity_raw,continuity_pin,now=None):
    need(digest(local_raw)==local_pin and digest(continuity_raw)==continuity_pin)
    facts,settings=local(local_raw);c=strict(continuity_raw)
    need(type(c)is dict and set(c)=={"kind","prior_report_id","target_system_identifier","local_target_sha256","reviewed_at","supporting_receipt_sha256","approval_reference","raw_source_receipts_missing","no_sales_business_writer_observed","no_sales_business_write_since_transfer_attested","owner_approved_restored_local_read_only","source_target_machine_verified"})
    need(c["kind"]=="SALES_LOCAL_HISTORY_CONTINUITY_REVIEW_V1" and c["prior_report_id"]==PRIOR_REPORT and c["target_system_identifier"]=="7725413652487463386" and c["local_target_sha256"]==local_pin
       and c["raw_source_receipts_missing"] is c["no_sales_business_writer_observed"] is c["no_sales_business_write_since_transfer_attested"] is c["owner_approved_restored_local_read_only"] is True
       and c["source_target_machine_verified"] is False
       and type(c["approval_reference"])is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",c["approval_reference"]) is not None
       and type(c["supporting_receipt_sha256"])is list and 2<=len(c["supporting_receipt_sha256"])<=10 and len(set(c["supporting_receipt_sha256"]))==len(c["supporting_receipt_sha256"]) and all(type(x)is str and SHA.fullmatch(x) and x!="0"*64 for x in c["supporting_receipt_sha256"]))
    t=datetime.fromisoformat(c["reviewed_at"]);n=now or datetime.now(timezone.utc)
    need(t.tzinfo is not None and datetime.fromisoformat(PRIOR_REPORT_AT)<=t<=n+timedelta(seconds=30) and n-t<=timedelta(hours=2))
    return {"version":1,"kind":KIND,"source_query_git_blob":QUERY_BLOB,"prior_report_id":PRIOR_REPORT,"prior_report_at":PRIOR_REPORT_AT,
        "local_target_receipt_sha256":local_pin,"continuity_review_sha256":continuity_pin,"owner_approval_reference":c["approval_reference"],
        "protected_groups":7,"protected_counts":COUNTS,"configuration_plan_groups":5,"configuration_plan_counts":{k:v[0] for k,v in settings.items()},
        "target_database":"postgres","target_database_oid":5,"target_system_identifier":"7725413652487463386","target_server_version":"17.12",
        "certified_through":"2026-12-29","refill_excluded_dates":["2026-12-30","2026-12-31"],
        "historical_copy_parity_only":False,"prior_parity_reported":True,"raw_source_receipts_available":False,"source_target_machine_verified":False,
        "local_target_aggregate_verified":True,"proves_every_day_complete":False,"fresh_current_qualified":False,"publication_allowed":False}
def main():
    a=argparse.ArgumentParser();a.add_argument("--local",required=True);a.add_argument("--local-sha",required=True);a.add_argument("--continuity-review",required=True);a.add_argument("--continuity-review-sha",required=True);a.add_argument("--output",required=True);n=a.parse_args()
    need(os.geteuid()==0);p=Path(n.output);need(p.is_absolute() and p.parent.resolve()==p.parent and p.parent.stat().st_uid==0 and p.parent.stat().st_mode&0o077==0)
    out=build(read_protected(n.local,n.local_sha),n.local_sha,read_protected(n.continuity_review,n.continuity_review_sha),n.continuity_review_sha)
    b=(json.dumps(out,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as f:f.write(b);f.flush();os.fsync(f.fileno())
    print("SALES_RESTORED_LOCAL_HISTORY_OFF",digest(b),"2026-12-29",7,5,"SOURCE_TARGET_MACHINE_VERIFIED_FALSE")
if __name__=="__main__":
    try:main()
    except Exception:raise SystemExit("HOLD_SALES_LOCAL_HISTORY_AUTHORITY") from None
