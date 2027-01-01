"""Build the OFF historical cutoff receipt from existing protected #979 outputs.

No database/provider access. A previous transfer comparison is not proof of
current business completeness. Caller must independently review continuity
(no Sales writers since that target evidence); the attestation is explicit.
"""
import argparse,hashlib,json,os,re,stat
from pathlib import Path
QUERY_BLOB="d26d43ce53ac9ad1fb727bc22fa52ce61a2906d5"
FOCUS_QUERY_BLOB="adda0171f442b7481858c7d8fbca68b7eea360d7"
FOCUS={"sales_daily_plans","sales_hall_daily_plans","sales_order_type_settings","sales_rating_product_settings","sales_rating_goal_versions"}
COUNTS={"sales_records_protected":42665,"sales_imports_protected":449,"sales_snapshots_protected":394,"sales_summary_protected":1756,"sales_replaced_records_all":73,"sales_manual_turnover_all":0,"sales_rating_facts_outside_window":759}
SHA=re.compile(r"[a-f0-9]{64}")
def need(x):
    if not x:raise RuntimeError("HOLD_SALES_HISTORICAL_BOUNDARY")
def read_protected(path,pin):
    p=Path(path);need(p.is_absolute() and p.resolve()==p and SHA.fullmatch(pin) and pin!="0"*64)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_mode&0o077==0 and 0<st.st_size<=131072)
        raw=f.read();need(hashlib.sha256(raw).hexdigest()==pin)
    return raw
def parse(raw):
    need(type(raw)is bytes and 0<len(raw)<=131072)
    rows={}
    for line in raw.decode("utf-8").splitlines():
        if line.startswith("PROTECTED|"):
            x=line.split("|");need(len(x)==4 and x[1] in COUNTS and x[1] not in rows and x[2].isdigit() and SHA.fullmatch(x[3]))
            need(int(x[2])==COUNTS[x[1]]);rows[x[1]]=(int(x[2]),x[3])
    need(set(rows)==set(COUNTS))
    return rows
def parse_focus(raw):
    need(type(raw)is bytes and 0<len(raw)<=131072)
    rows={};marker=0
    for line in raw.decode("utf-8").splitlines():
        if line.startswith("FINGERPRINT_OK|"):
            need(line.endswith("|hold=0"));marker+=1
        if line.startswith("public|"):
            x=line.split("|")
            if len(x)>1 and x[1] in FOCUS:
                need(len(x)==5 and x[2]=="r" and x[1] not in rows and x[3].isdigit() and SHA.fullmatch(x[4]))
                rows[x[1]]=(int(x[3]),x[4])
    need(marker==1 and set(rows)==FOCUS)
    return rows
def build(source,target,source_pin,target_pin,continuity_ref,source_focus,target_focus,source_focus_pin,target_focus_pin):
    need(type(continuity_ref)is str and 8<=len(continuity_ref)<=160 and re.fullmatch(r"[A-Za-z0-9_.:-]+",continuity_ref))
    need(hashlib.sha256(source).hexdigest()==source_pin and hashlib.sha256(target).hexdigest()==target_pin)
    need(parse(source)==parse(target))
    need(hashlib.sha256(source_focus).hexdigest()==source_focus_pin and hashlib.sha256(target_focus).hexdigest()==target_focus_pin)
    focus=parse_focus(source_focus);need(focus==parse_focus(target_focus))
    return {"version":1,"kind":"SALES_RESTORED_HISTORICAL_BOUNDARY_V1_OFF","source_query_git_blob":QUERY_BLOB,
        "source_protected_receipt_sha256":source_pin,"target_protected_receipt_sha256":target_pin,
        "protected_groups":7,"protected_counts":COUNTS,"focus_query_git_blob":FOCUS_QUERY_BLOB,"source_focus_receipt_sha256":source_focus_pin,"target_focus_receipt_sha256":target_focus_pin,"configuration_plan_groups":5,"configuration_plan_counts":{k:v[0] for k,v in focus.items()},"target_database":"postgres","target_database_oid":5,
        "target_system_identifier":"7725413652487463386","target_server_version":"17.12","certified_through":"2026-12-29",
        "refill_excluded_dates":["2026-12-30","2026-12-31"],"continuity_review_reference":continuity_ref,
        "historical_copy_parity_only":True,"proves_every_day_complete":False,"fresh_current_qualified":False,"publication_allowed":False}
def main():
    a=argparse.ArgumentParser();a.add_argument("--source",required=True);a.add_argument("--source-sha",required=True);a.add_argument("--target",required=True);a.add_argument("--target-sha",required=True)
    a.add_argument("--source-focus",required=True);a.add_argument("--source-focus-sha",required=True);a.add_argument("--target-focus",required=True);a.add_argument("--target-focus-sha",required=True)
    a.add_argument("--continuity-review-reference",required=True);a.add_argument("--output",required=True)
    n=a.parse_args();need(os.geteuid()==0)
    p=Path(n.output);need(p.is_absolute() and p.parent.resolve()==p.parent and p.parent.stat().st_uid==0 and p.parent.stat().st_mode&0o077==0)
    out=build(read_protected(n.source,n.source_sha),read_protected(n.target,n.target_sha),n.source_sha,n.target_sha,n.continuity_review_reference,read_protected(n.source_focus,n.source_focus_sha),read_protected(n.target_focus,n.target_focus_sha),n.source_focus_sha,n.target_focus_sha)
    b=(json.dumps(out,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as f:f.write(b);f.flush();os.fsync(f.fileno())
    print("SALES_HISTORICAL_BOUNDARY_OFF",hashlib.sha256(b).hexdigest(),"2026-12-29",7,5)
if __name__=="__main__":
    try:main()
    except Exception:raise SystemExit("HOLD_SALES_HISTORICAL_BOUNDARY") from None
