"""Read-only authenticated core generation for legacy Sales calculations.

Only immutable, separately approved normalized source receipts, never iiko
or legacy public.sales_* writes. UNKNOWN_NO_ROWS is never a zero/tombstone.
V1 covers its exact two days; no invented backfill for the Dec30/rollover gap.
"""
import hashlib,json,os,re,stat
from dataclasses import dataclass
from datetime import datetime,date,timedelta,timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo
MSK=ZoneInfo("Europe/Moscow")
FORMAT="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF"
POINTER="WOKKER_SALES_CORE_GENERATION_POINTER_V1"
GID=11008
KEY=re.compile(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}")
MONEY=re.compile(r"-?[0-9]{1,15}\.[0-9]{2}")
SHA=re.compile(r"[a-f0-9]{64}")
FULL={"revenue":"PRESENT","hourly_checks_discount":"MATCHED_INDEPENDENT_HOURS","payment_checks":"MATCHED_ALL_PAYMENT_ROWS"}
def need(v):
    if not v:raise RuntimeError("HOLD_CURRENT_CORE_SOURCE")
def pin(v):return type(v)is str and SHA.fullmatch(v) is not None and v!="0"*64
def enc(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def decode(raw):
    def pairs(xs):
        d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:need(False))
def utc(x):
    need(type(x)is str);d=datetime.fromisoformat(x);need(d.utcoffset()==timedelta(0) and 2026<=d.year<=2100);return d
def money(x):
    need(type(x)is str and MONEY.fullmatch(x) and abs(Decimal(x))<=Decimal("9999999999.99"));return x
def count(x):return type(x)is int and 0<=x<=2147483647
def roster_digest(names):return sha(enc(sorted(names)))
BASE_KEYS=set("format dates names points revenue_observed_not_before metric_completion_observed_at completion_receipt_time field_selection present_point_days unknown_point_days hourly_matched_point_days payment_matched_point_days payment_partial_point_days all_present_metrics_matched all_network_metrics_complete metrics_qualified publication_allowed last_good_write_allowed channel_mapping_qualified".split())
LINK_KEYS={"source_review_sha256","transfer_receipt_sha256","source_candidate_sha256","source_scope_sha256"}
@dataclass(frozen=True)
class CurrentSource:
    document:dict
    generation:str
    points:dict
    names:dict
    dates:tuple
    started:datetime
    observed:datetime
    completed:datetime
    authority:str="CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY"
    @classmethod
    def parse(cls,normalized,review,transfer,stage,expected):
        need(type(expected)is dict and set(expected)=={"normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256"} and all(pin(v) for v in expected.values()))
        for k,b in zip(("normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256"),(normalized,review,transfer,stage)):need(sha(b)==expected[k])
        d,r,t,z=(decode(x) for x in (normalized,review,transfer,stage))
        need(type(d)is dict and set(d)==BASE_KEYS|LINK_KEYS and d["format"]==FORMAT and d["metrics_qualified"] is d["publication_allowed"] is d["last_good_write_allowed"] is d["channel_mapping_qualified"] is False)
        need(d["source_review_sha256"]==expected["source_review_sha256"] and d["transfer_receipt_sha256"]==expected["transfer_receipt_sha256"] and pin(d["source_candidate_sha256"]) and pin(d["source_scope_sha256"]))
        need(type(z)is dict and z=={"normalized_sha256":expected["normalized_sha256"],"transfer_receipt_sha256":expected["transfer_receipt_sha256"],"source_review_sha256":expected["source_review_sha256"],"publication_allowed":False})
        projection=sha(enc({k:d[k] for k in BASE_KEYS}))
        need(type(r)is dict and r.get("version")==1 and r.get("projection_sha256")==projection and r.get("candidate_sha256")==d["source_candidate_sha256"] and r.get("scope_sha256")==d["source_scope_sha256"] and r.get("publication_allowed") is r.get("metrics_qualified") is False)
        live=r.get("action")=="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY"
        if live:
            # Distinct exact live-ledger handoff, not a closed run receipt.
            # Root publisher independently verified the isolated ledger and
            # immutable candidate; reader sees only pinned minimized receipts.
            need(set(r)==set("version action generation_batch policy_sha256 scope_sha256 root_live_ledger_sha256 after_snapshot_sha256 candidate_sha256 recorded_cycles prior_cycles_sha256 attempts_total present_point_days unknown_point_days hourly_matched_point_days payment_matched_point_days payment_partial_point_days projection_sha256 publication_allowed metrics_qualified".split()))
            batch=r["generation_batch"];attempts=r["attempts_total"]
            need(type(batch)is int and 0<=batch<=165 and type(attempts)is int and 38+6*(batch+1)<=attempts<=1000
              and all(pin(r[k]) for k in ("policy_sha256","root_live_ledger_sha256","after_snapshot_sha256","prior_cycles_sha256")))
            need((batch==0)==(r["prior_cycles_sha256"]==sha(enc([]))))
            cycles=r["recorded_cycles"];need(type(cycles)is list and len(cycles)==1 and type(cycles[0])is dict)
            c=cycles[0];need(set(c)=={"batch","intent_sha256","result_sha256","outcome","new_attempts","candidate_sha256","payment_partial_sha256"}
                 and c["batch"]==batch and type(c["batch"])is int and c["outcome"]=="SUCCESS" and c["new_attempts"]==6 and type(c["new_attempts"])is int
                 and c["candidate_sha256"]==r["candidate_sha256"] and all(pin(c[k]) for k in ("intent_sha256","result_sha256","candidate_sha256","payment_partial_sha256")))
            transfer_action="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF"
        else:
            need(r.get("action")=="CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY" and any(pin(r.get(k)) for k in ("held38_review_sha256","held32_review_sha256","held28_review_sha256")))
            transfer_action="CORE_COMBINED_METRIC_NORMALIZED_SOURCE_STAGED_OFF"
        need(type(t)is dict and set(t)=={"version","action","source_review_sha256","scope_sha256","candidate_sha256","projection_sha256","owner_approval_reference","publication_allowed","metrics_qualified"} and t["version"]==1 and t["action"]==transfer_action
            and t["source_review_sha256"]==expected["source_review_sha256"] and t["scope_sha256"]==d["source_scope_sha256"] and t["candidate_sha256"]==d["source_candidate_sha256"] and t["projection_sha256"]==projection and t["publication_allowed"] is t["metrics_qualified"] is False
            and type(t["owner_approval_reference"])is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",t["owner_approval_reference"]))
        started,observed,completed=(utc(d[k]) for k in ("revenue_observed_not_before","metric_completion_observed_at","completion_receipt_time"))
        need(started<=observed<=completed and completed-started<=timedelta(hours=1))
        dates=d["dates"];day=observed.astimezone(MSK).date();need(type(dates)is list and dates==[(day-timedelta(days=1)).isoformat(),day.isoformat()])
        names=d["names"];need(type(names)is dict and len(names)==14 and all(type(k)is str and KEY.fullmatch(k) and k.casefold()!="office" and type(v)is str and 0<len(v)<=150 and v.isprintable() and v.strip().casefold()!="офис" for k,v in names.items()))
        f=d["field_selection"];need(type(f)is dict and set(f)=={"net","checks","discount","hour","payment","scope_mode"} and f["net"]=="DishDiscountSumInt" and f["scope_mode"] in ("DEPARTMENT_ID_EXACT","EXACT_NAME_AND_CODE_ECHO","EXACT_UNIQUE_NAME_ECHO")
          and all(type(f[k])is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,80}",f[k]) for k in ("net","checks","discount","hour","payment")) and len({f[k] for k in ("net","checks","discount","hour","payment")})==5)
        points={};present=hm=pc=part=0
        need(type(d["points"])is list and len(d["points"])==28)
        for x in d["points"]:
            need(type(x)is dict and set(x)=={"restaurant_key","business_day","coverage","rows"})
            key,daystr,c,rows=(x[k] for k in ("restaurant_key","business_day","coverage","rows"))
            need(key in names and daystr in dates and (key,daystr) not in points and type(c)is dict and set(c)==set(FULL))
            points[key,daystr]=x
            rv,hs,cs=(c[k] for k in ("revenue","hourly_checks_discount","payment_checks"))
            if rv=="UNKNOWN_NO_ROWS":
                need(rows is None and hs==cs=="UNKNOWN_NO_BASELINE");continue
            need(rv=="PRESENT" and type(rows)is list and 0<len(rows)<=500 and len(enc(rows))<=256000);present+=1
            grouped={};ids=[]
            for row in rows:
                need(type(row)is dict and set(row)=={"sale_date","opening_hour","payment_method","total_amount","iiko_hour_checks_contribution","iiko_hour_discount_contribution","iiko_verified_payment_checks"} and row["sale_date"]==daystr
                   and type(row["opening_hour"])is int and 0<=row["opening_hour"]<=23 and type(row["payment_method"])is str and 0<len(row["payment_method"])<=150 and row["payment_method"]==row["payment_method"].strip() and row["payment_method"].isprintable())
                money(row["total_amount"]);h=row["opening_hour"]
                if daystr==dates[1]:need(h<=observed.astimezone(MSK).hour)
                ids.append((h,row["payment_method"]));grouped.setdefault(h,[]).append(row)
            need(ids==sorted(set(ids)))
            if hs=="UNKNOWN_HOUR_REVENUE_MISMATCH_OR_MISSING":
                need(cs=="UNKNOWN_NO_BASELINE" and all(row["iiko_hour_checks_contribution"] is row["iiko_hour_discount_contribution"] is row["iiko_verified_payment_checks"] is None for row in rows));continue
            need(hs=="MATCHED_INDEPENDENT_HOURS");hm+=1;verified=0
            for group in grouped.values():
                for j,row in enumerate(group):
                    hc,hd=row["iiko_hour_checks_contribution"],money(row["iiko_hour_discount_contribution"])
                    need(count(hc) and (j==0 or hc==0 and Decimal(hd)==0))
                checks=[row["iiko_verified_payment_checks"] for row in group]
                if not all(v is None for v in checks):
                    need(all(count(v) for v in checks) and sum(checks)==sum(row["iiko_hour_checks_contribution"] for row in group));verified+=1
            if cs=="MATCHED_ALL_PAYMENT_ROWS":need(verified==len(grouped));pc+=1
            elif cs=="PARTIAL_VERIFIED_HOURS":need(0<verified<len(grouped));part+=1
            else:need(cs=="UNKNOWN_PAYMENT_OR_CHECK_MISMATCH" and verified==0)
        need(set(points)=={(k,x) for k in names for x in dates})
        counts={"present_point_days":present,"unknown_point_days":28-present,"hourly_matched_point_days":hm,"payment_matched_point_days":pc,"payment_partial_point_days":part}
        need(all(type(d[k])is int and d[k]==v and r.get(k)==v for k,v in counts.items()) and d["all_present_metrics_matched"] is (hm==pc==present) and d["all_network_metrics_complete"] is (hm==pc==28)
             and (live or all(r.get(k)==d[k] for k in ("dates","revenue_observed_not_before","metric_completion_observed_at","completion_receipt_time"))))
        return cls(d,expected["normalized_sha256"],points,names,tuple(dates),started,observed,completed,r["action"])
    def require(self,keys,period,cutoff,roster_pin,now):
        need(type(keys)is tuple and 0<len(keys)<=14 and len(set(keys))==len(keys) and set(keys)<=set(self.names) and roster_pin==roster_digest(self.names))
        start,end=period;d=max(start,cutoff+timedelta(days=1))
        while d<=end:
            ds=d.isoformat();need(ds in self.dates and all(self.points[k,ds]["coverage"]==FULL for k in keys))
            if d==now.astimezone(MSK).date():
                need(now>=self.completed and now-self.completed<=timedelta(minutes=10) and self.observed.astimezone(MSK).date()==d
                   and self.started.astimezone(MSK).hour==self.observed.astimezone(MSK).hour==now.astimezone(MSK).hour and self.started.astimezone(MSK).date()==d)
            d+=timedelta(days=1)
    def rows(self,keys,cutoff,dates):
        out=[]
        for k in keys:
            for day in self.dates:
                point=self.points[k,day]
                if day not in dates or date.fromisoformat(day)<=cutoff or point["coverage"]!=FULL:continue
                for r in point["rows"]:
                    out.append({"restaurant_key":k,"sale_date":day,"payment_method":r["payment_method"],"total_amount":r["total_amount"],
                        "extra_data":{"opening_hour":r["opening_hour"],"check_count":r["iiko_verified_payment_checks"],"iiko_hour_checks_contribution":r["iiko_hour_checks_contribution"],"iiko_hour_discount_contribution":r["iiko_hour_discount_contribution"]}})
        need(len(enc(out))<=4*1024*1024);return out
    def meta(self,keys=None,dates=None):
        d=self.document
        return {"kind":"CORE_NORMALIZED_CURRENT_QUALIFIED_SELECTED_SCOPE_ONLY","source_authority":self.authority,"generation":self.generation,"dates":list(self.dates),
          "revenue_observed_not_before":d["revenue_observed_not_before"],"metric_completion_observed_at":d["metric_completion_observed_at"],"completion_receipt_time":d["completion_receipt_time"],
          "source_present_point_days":d["present_point_days"],"source_unknown_point_days":d["unknown_point_days"],"source_all_network_metrics_complete":d["all_network_metrics_complete"],"unknown_is_zero":False,"direct_provider":False}
def protected(p,maxsize):
    p=Path(p);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(s.st_uid==0 and s.st_gid==GID and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o440 and s.st_nlink==1 and 0<s.st_size<=maxsize)
        b=f.read(maxsize+1);a=os.fstat(f.fileno());need(len(b)==s.st_size and (s.st_ino,s.st_dev,s.st_mtime_ns,s.st_ctime_ns,s.st_size)==(a.st_ino,a.st_dev,a.st_mtime_ns,a.st_ctime_ns,a.st_size));return b
def directory(p):
    s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==GID and stat.S_IMODE(s.st_mode)==0o750)
class IndexedSource:
    """V2 projection; every reference used is checked against its exact immutable receipt.
    No implicit last-known fallback; audit mode is separate and contains no business rows."""
    def __init__(self,index,latest,loader):
        need(type(index)is dict and set(index)=={"format","latest_generation","latest_completed_at","previous_index_sha256","days","publication_allowed"}
             and index["format"]=="WOKKER_SALES_CORE_DAY_INDEX_V2" and index["publication_allowed"] is False
             and index["latest_generation"]==latest.generation and utc(index["latest_completed_at"])==latest.completed
             and (index["previous_index_sha256"] is None or pin(index["previous_index_sha256"])))
        self.index=index;self.latest=latest;self.loader=loader;self.names=latest.names
        self.generation=latest.generation;self.completed=latest.completed
        days=index["days"];need(type(days)is dict and 0<len(days)<=400)
        for day,points in days.items():
            need(date.fromisoformat(day).isoformat()==day and type(points)is dict and 0<len(points)<=100)
            for k,metrics in points.items():
                need(type(k)is str and KEY.fullmatch(k) and type(metrics)is dict and set(metrics)==set(FULL))
                for metric,ref in metrics.items():
                    need(type(ref)is dict and set(ref)=={"latest","last_known"})
                    self.ref(ref["latest"],metric)
                    if ref["last_known"] is not None:
                        self.ref(ref["last_known"],metric);need(ref["last_known"]["coverage"]==FULL[metric] and utc(ref["last_known"]["observed_at"])<=utc(ref["latest"]["observed_at"]))
                    if ref["latest"]["coverage"]==FULL[metric]:need(ref["latest"]==ref["last_known"])
        self.dates=tuple(sorted(days))
        for day in latest.dates:
            for k in latest.names:
                for metric,cov in latest.points[k,day]["coverage"].items():
                    r=days[day][k][metric]["latest"]
                    need(r["generation"]==latest.generation and utc(r["observed_at"])==latest.completed and r["coverage"]==cov)
    @staticmethod
    def ref(ref,metric):
        allowed={"revenue":{"PRESENT","UNKNOWN_NO_ROWS"},"hourly_checks_discount":{"MATCHED_INDEPENDENT_HOURS","UNKNOWN_NO_BASELINE","UNKNOWN_HOUR_REVENUE_MISMATCH_OR_MISSING"},"payment_checks":{"MATCHED_ALL_PAYMENT_ROWS","UNKNOWN_NO_BASELINE","PARTIAL_VERIFIED_HOURS","UNKNOWN_PAYMENT_OR_CHECK_MISMATCH"}}
        need(type(ref)is dict and set(ref)=={"generation","observed_at","coverage"} and pin(ref["generation"]) and ref["coverage"] in allowed[metric]);utc(ref["observed_at"])
    def source_for(self,key,day,kind="latest"):
        refs=self.index["days"][day][key];cells=[refs[m][kind] for m in FULL]
        need(all(c is not None and c["coverage"]==FULL[m] for m,c in zip(FULL,cells)))
        need(len({c["generation"] for c in cells})==1)
        source=self.loader(cells[0]["generation"])
        need(source.names==self.names and (key,day) in source.points and source.points[key,day]["coverage"]==FULL
             and all(utc(c["observed_at"])==source.completed for c in cells))
        return source
    def require(self,keys,period,cutoff,roster_pin,now):
        need(type(keys)is tuple and 0<len(keys)<=14 and len(set(keys))==len(keys) and set(keys)<=set(self.names) and roster_pin==roster_digest(self.names))
        start,end=period;d=max(start,cutoff+timedelta(days=1));need((end-d).days<=366);generations=set()
        while d<=end:
            for k in keys:
                src=self.source_for(k,d.isoformat());generations.add(src.generation);need(len(generations)<=64);src.require((k,),(d,d),cutoff,roster_pin,now)
            d+=timedelta(days=1)
    def rows(self,keys,cutoff,dates):
        out=[]
        for d in sorted(dates):
            if date.fromisoformat(d)<=cutoff:continue
            for k in keys:out.extend(self.source_for(k,d).rows((k,),cutoff,{d}))
        need(len(enc(out))<=4*1024*1024);return out
    def meta(self,keys=None,dates=None):
        need(keys is not None and dates is not None)
        sources={s.generation:s for d in dates for k in keys for s in (self.source_for(k,d),)}
        need(0<len(sources)<=64)
        return {"kind":"CORE_NORMALIZED_V2_LATEST_SELECTED_SCOPE_ONLY","generation":self.generation,"dates":sorted(dates),"index_days":len(self.dates),"selected_generations":[{"generation":s.generation,"source_authority":s.authority,"revenue_observed_not_before":s.started.isoformat(),"metric_completion_observed_at":s.observed.isoformat(),"completion_receipt_time":s.completed.isoformat()} for s in sorted(sources.values(),key=lambda x:x.completed)],"last_known_implicitly_used":False,"unknown_is_zero":False,"direct_provider":False}
    def last_known_status(self,key,day):
        """For an explicit, separately labelled status only; never used by rows()."""
        try:
            src=self.source_for(key,day,"last_known")
            return {"status":"LAST_KNOWN_NOT_LIVE","generation":src.generation,"observed_at":src.completed.isoformat(),"latest_complete":all(self.index["days"][day][key][m]["latest"]==self.index["days"][day][key][m]["last_known"] for m in FULL)}
        except (RuntimeError,ValueError,TypeError,KeyError):return {"status":"UNKNOWN_NO_COMPLETE_LAST_KNOWN"}

class CurrentStore:
    def __init__(self,root):
        self.root=Path(root);need(self.root.is_absolute());self.cache=None
    def generation(self,generation,expected=None):
        need(pin(generation));gen=self.root/generation;directory(gen)
        need({x.name for x in gen.iterdir()}=={"combined-metrics.json","source-review.json","transfer-receipt.json","stage-result.json"})
        files=[protected(gen/n,4*1024*1024 if n=="combined-metrics.json" else 65536) for n in ("combined-metrics.json","source-review.json","transfer-receipt.json","stage-result.json")]
        actual={k:sha(b) for k,b in zip(("normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256"),files)}
        need(actual["normalized_sha256"]==generation and (expected is None or actual==expected))
        return CurrentSource.parse(*files,actual)
    def load(self):
        directory(self.root);p=self.root/"current.json";raw=protected(p,65536);pointer=decode(raw);digest=sha(raw)
        fields={"format","generation","normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256","previous_generation","activation_approved_ref","publication_allowed"}
        v2=pointer.get("format")=="WOKKER_SALES_CORE_GENERATION_POINTER_V2"
        need(type(pointer)is dict and set(pointer)==fields|({"day_index_sha256"} if v2 else set()) and (v2 or pointer["format"]==POINTER) and pointer["publication_allowed"] is False
             and pin(pointer["generation"]) and pointer["generation"]==pointer["normalized_sha256"] and (pointer["previous_generation"] is None or pin(pointer["previous_generation"]) and pointer["previous_generation"]!=pointer["generation"]) and type(pointer["activation_approved_ref"])is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",pointer["activation_approved_ref"]))
        if self.cache is not None and self.cache[0]==digest:return self.cache
        latest=self.generation(pointer["generation"],{k:pointer[k] for k in ("normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256")})
        source=latest
        if v2:
            indexpin=pointer["day_index_sha256"];need(pin(indexpin));raw=protected(self.root/(indexpin+".index.json"),16*1024*1024);need(sha(raw)==indexpin)
            from functools import lru_cache
            @lru_cache(maxsize=16)
            def load_generation(g):
                return latest if g==latest.generation else self.generation(g)
            source=IndexedSource(decode(raw),latest,load_generation)
        need(self.same(digest));self.cache=(digest,source);return self.cache
    def same(self,digest):
        try:return sha(protected(self.root/"current.json",65536))==digest
        except Exception:return False
