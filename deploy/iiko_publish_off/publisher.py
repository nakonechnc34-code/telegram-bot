"""OFF synthetic qualified two-day candidate publisher; no acquisition or provider imports."""
from collections import Counter
from dataclasses import dataclass
from datetime import date,datetime,timedelta,timezone
import hashlib
import json
import re
from uuid import UUID

import psycopg2
from utils.modular_iiko_kernel import Scope,_valid,_normalize,CLOCK,MAX_ACCOUNT_BYTES,MAX_ACCOUNT_VERSIONS

K="wokker_iiko_kernel_lab."
P="wokker_iiko_publish_lab."
QUALIFIER="34fbc7526b108935cc09d01b1781672e1ff94bc3"
PATHS=("/api/v2/access_token","/api/inventory/v2/organizations/tree",
       "/api/reporting/v1/olap/columns/get",*(["/api/reporting/v1/olap/get"]*3))
HEX=re.compile("[a-f0-9]{64}")
MAX_RECEIPTS=8192

class Hold(ValueError):pass

def need(ok,name):
    if not ok:raise Hold(name)

def digest(raw):return hashlib.sha256(raw).hexdigest()

def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def strict(raw):
    def pairs(items):
        out={}
        for k,v in items:
            need(k not in out,"DUPLICATE_FIELD");out[k]=v
        return out
    try:
        v=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(Hold("NONFINITE")))
        need(type(v) is dict and canonical(v)==raw,"NONCANONICAL")
        return v
    except (ValueError,TypeError,UnicodeError,RecursionError) as e:
        if isinstance(e,Hold):raise
        raise Hold("MALFORMED") from None

def exact(value,fields):need(type(value) is dict and set(value)==set(fields),"FIELDS")
def hex64(value):return type(value) is str and HEX.fullmatch(value) is not None

def uuid(value):
    try:
        u=UUID(value);need(u.int>0 and str(u)==value,"UUID");return u
    except (ValueError,TypeError,AttributeError) as e:
        if isinstance(e,Hold):raise
        raise Hold("UUID") from None

def utc(value):
    try:
        need(type(value) is str,"SOURCE_TIME")
        dt=datetime.fromisoformat(value);need(dt.utcoffset()==timedelta(0) and dt.isoformat()==value,"SOURCE_TIME");return dt
    except (ValueError,TypeError) as e:
        if isinstance(e,Hold):raise
        raise Hold("SOURCE_TIME") from None

def pairdays(observed):
    d=observed.astimezone(CLOCK).date()
    return (d-timedelta(days=1),d)

@dataclass(frozen=True)
class Pins:
    candidate:str
    ledger:str
    approval:str

@dataclass(frozen=True)
class Validated:
    scope:Scope
    department:str
    observed:datetime
    finished:datetime
    arm_sha:str
    gate_sha:str
    gate_oid:int
    batch_sha:str
    normalized:dict
    approved_at:datetime
    expires_at:datetime

def bounded(candidate,ledger,approval,pins):
    need(type(pins) is Pins,"INDEPENDENT_PINS")
    for raw,expected,limit in ((candidate,pins.candidate,600000),(ledger,pins.ledger,16384),(approval,pins.approval,16384)):
        need(type(raw) is bytes and 0<len(raw)<limit and hex64(expected) and digest(raw)==expected,"PIN_OR_SIZE")

def validate(candidate,ledger,approval,pins,now):
    c,l,a=map(strict,(candidate,ledger,approval))
    exact(c,("format","arm_sha256","account","revision","restaurant","mapping","department","observed_at","days"))
    need(c["format"]=="STAGED_ONLY_NOT_PUBLISHED" and hex64(c["arm_sha256"]),"CANDIDATE_FORMAT")
    scope=Scope(uuid(c["account"]),uuid(c["revision"]),c["restaurant"],c["mapping"])
    need(_valid(scope),"SCOPE")
    dept=str(uuid(c["department"]));observed=utc(c["observed_at"]);days=pairdays(observed)
    need(type(c["days"]) is dict and set(c["days"])=={d.isoformat() for d in days},"MOSCOW_DAYS")
    normalized={}
    for d in days:
        value=c["days"][d.isoformat()];exact(value,("rows","sha256"))
        need(hex64(value["sha256"]),"ROW_DIGEST")
        try:payload,h=_normalize(value["rows"])
        except (ValueError,TypeError,ArithmeticError):raise Hold("INVALID_ROWS") from None
        need(h==value["sha256"] and all(r["hour_checks"] is not None and r["hour_discount"] is not None and
              r["payment_checks"] is not None for r in value["rows"]),"UNQUALIFIED_METRICS_OR_DIGEST")
        normalized[d]=(payload,h)
    exact(l,("format","qualifier_sha","arm_sha256","candidate_sha256","gate_sha256","gate_database_oid","account","revision",
             "finished_at","active","owner_released","held","attempts","custody_evidence_sha256"))
    need(l["format"]=="SYNTHETIC_INDEPENDENT_QUALIFICATION_LEDGER_V1" and l["qualifier_sha"]==QUALIFIER and
         l["arm_sha256"]==c["arm_sha256"] and l["candidate_sha256"]==pins.candidate and
         l["account"]==c["account"] and l["revision"]==c["revision"] and hex64(l["gate_sha256"]) and
         type(l["gate_database_oid"]) is int and l["gate_database_oid"]>0 and
         l["active"] is True and l["owner_released"] is True and l["held"] is False and
         hex64(l["custody_evidence_sha256"]),"LEDGER_BINDING")
    finished=utc(l["finished_at"])
    need(finished<=observed<=finished+timedelta(seconds=90),"LEDGER_OBSERVATION_TIME")
    attempts=l["attempts"];need(type(attempts) is list and len(attempts)==6,"LEDGER_COUNT")
    requests=[];owners=[];methods=[]
    for row in attempts:
        exact(row,("request","owner","lane","method","state","limited_recorded"))
        requests.append(str(uuid(row["request"])));owners.append(str(uuid(row["owner"])))
        need(type(row["method"]) is str and row["lane"]=="sales" and row["state"]=="complete" and
             row["limited_recorded"] is False,"LEDGER_COMPLETE")
        methods.append(row["method"])
    need(len(set(requests))==len(set(owners))==6 and requests==sorted(requests) and
         Counter(methods)==Counter(PATHS),"LEDGER_EXACT_METHODS")
    # Attempt rows do not encode restaurant, request body, order or response
    # hash. Only independent custody of stage+ledger can attest their linkage.
    batch=digest(canonical({"account":c["account"],"revision":c["revision"],"requests":requests}))
    exact(a,("format","qualifier_sha","candidate_sha256","ledger_sha256","arm_sha256","account","revision",
             "restaurant","mapping","department","observed_at","day_digests","approved_at","expires_at",
             "approved","one_shot","evidence_sha256"))
    need(a["format"]=="SYNTHETIC_PUBLICATION_APPROVAL_V1" and a["qualifier_sha"]==QUALIFIER and
         a["candidate_sha256"]==pins.candidate and a["ledger_sha256"]==pins.ledger and
         all(a[k]==c[k] for k in ("arm_sha256","account","revision","restaurant","mapping","department","observed_at")) and
         a["day_digests"]=={d.isoformat():normalized[d][1] for d in days} and
         a["approved"] is True and a["one_shot"] is True and hex64(a["evidence_sha256"]),"PUBLISH_APPROVAL_BINDING")
    approved=utc(a["approved_at"]);expires=utc(a["expires_at"])
    need(observed<=approved<=now<expires<=approved+timedelta(minutes=5),"PUBLISH_APPROVAL_TIME")
    need(observed<=now<=observed+timedelta(minutes=10) and days==pairdays(now),"STALE_OR_MOSCOW_DAY")
    return Validated(scope,dept,observed,finished,c["arm_sha256"],l["gate_sha256"],l["gate_database_oid"],batch,normalized,approved,expires)

class Publisher:
    def __init__(self,connect,*,fixture_only=False,enabled=False):
        self.connect=connect;self.enabled=fixture_only is True and enabled is True
    def publish(self,candidate,ledger,approval,pins):
        if not self.enabled:return "OFF"
        try:bounded(candidate,ledger,approval,pins)
        except Hold as exc:return "HOLD_"+str(exc)
        conn=None
        try:
            conn=self.connect()
            with conn,conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout='5s'")
                cur.execute("SET LOCAL lock_timeout='3s'")
                cur.execute("SET LOCAL search_path=pg_catalog")
                cur.execute("""SELECT current_database(),session_user,current_user,inet_server_addr() IS NULL,
                    current_setting('server_version_num')::int/10000,rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication
                    FROM pg_roles WHERE rolname=current_user""")
                need(cur.fetchone()==("wokker_iiko_kernel_fixture","wokker_iiko_qualification_publisher",
                                      "wokker_iiko_qualification_publisher",True,17,False,False,False,False,False),"WRITER_IDENTITY")
                # Exact previously validated bytes: duplicate is a no-op, never
                # a refresh/new approval, even after expiry or later source HOLD.
                cur.execute("SELECT ledger_sha,approval_sha FROM "+P+"receipt WHERE candidate_sha=%s",(pins.candidate,))
                receipt=cur.fetchone()
                if receipt is not None:
                    need(receipt==(pins.ledger,pins.approval),"REPLAY_BINDING")
                    return "DUPLICATE_NOOP_NOT_REFRESHED"
                cur.execute("SELECT clock_timestamp()");v=validate(candidate,ledger,approval,pins,cur.fetchone()[0])
                s=v.scope;identity=(str(s.account),str(s.revision),s.restaurant,s.mapping)
                cur.execute("SELECT active,owner,claimed_at,held,logical_bytes,version_count FROM "+K+"account WHERE account=%s AND revision=%s FOR UPDATE",identity[:2])
                account=cur.fetchone()
                need(account is not None and account[:4]==(True,None,None,False),"ACCOUNT_BUSY_OR_HELD")
                # A concurrent identical publisher may have committed while acquiring
                # the account lock; recheck exact durable receipt before writing.
                cur.execute("SELECT ledger_sha,approval_sha FROM "+P+"receipt WHERE candidate_sha=%s",(pins.candidate,))
                receipt=cur.fetchone()
                if receipt is not None:
                    need(receipt==(pins.ledger,pins.approval),"REPLAY_BINDING")
                    return "DUPLICATE_NOOP_NOT_REFRESHED"
                cur.execute("SELECT active,state,mapping FROM "+K+"plan WHERE account=%s AND revision=%s AND restaurant=%s FOR UPDATE",identity[:3])
                plan=cur.fetchone();need(plan is not None and plan[0] and plan[1] in ("pending","published") and plan[2]==s.mapping,"PLAN_HOLD_OR_MAPPING")
                cur.execute("SELECT department::text,active FROM "+P+"approved_scope WHERE account=%s AND revision=%s AND restaurant=%s AND mapping=%s",identity)
                need(cur.fetchone()==(v.department,True),"APPROVED_SCOPE")
                cur.execute("SELECT count(*) FROM "+P+"receipt WHERE arm_sha=%s OR batch_sha=%s OR approval_sha=%s",
                            (v.arm_sha,v.batch_sha,pins.approval))
                need(cur.fetchone()==(0,),"SOURCE_BATCH_REPLAY")
                cur.execute("SELECT count(*) FROM "+P+"receipt WHERE account=%s AND revision=%s",identity[:2])
                need(cur.fetchone()[0]<MAX_RECEIPTS,"RECEIPT_BUDGET")
                new={};added_bytes=added_versions=0
                for d,(payload,h) in v.normalized.items():
                    cur.execute("""SELECT l.generation,x.digest,x.mapping,l.observed_at,p.candidate_sha,o.generation,o.digest,o.source_observed_at,
                         c.candidate_sha,co.digest,co.mapping,co.source_observed_at,x.observed_at
                         FROM """+K+"""publication l JOIN """+K+"""snapshot x USING(account,revision,restaurant,business_day,generation)
                         LEFT JOIN """+P+"""current_provenance p USING(account,revision,restaurant,business_day,generation)
                         LEFT JOIN """+P+"""observation o ON o.candidate_sha=p.candidate_sha AND o.business_day=l.business_day
                         LEFT JOIN """+P+"""content_provenance c ON
                           (c.account,c.revision,c.restaurant,c.business_day,c.generation)=(l.account,l.revision,l.restaurant,l.business_day,l.generation)
                         LEFT JOIN """+P+"""observation co ON co.candidate_sha=c.candidate_sha AND co.business_day=l.business_day
                         WHERE l.account=%s AND l.revision=%s AND l.restaurant=%s AND l.business_day=%s""",(*identity[:3],d))
                    old=cur.fetchone()
                    if old is not None:
                        need(old[2]==s.mapping and old[4] is not None and old[5:8]==(old[0],old[1],old[3]) and
                             old[8] is not None and old[9:12]==(old[1],s.mapping,old[12]),"PRIOR_PROVENANCE")
                        need(v.observed>old[3],"SOURCE_REGRESSION")
                    else:
                        cur.execute("SELECT count(*) FROM "+K+"snapshot WHERE account=%s AND revision=%s AND restaurant=%s AND business_day=%s",
                                    (*identity[:3],d))
                        need(cur.fetchone()==(0,),"ORPHAN_CONTENT")
                    changed=old is None or old[1]!=h
                    generation=1 if old is None else old[0]+int(changed)
                    need(1<=generation<=2048,"GENERATION_LIMIT")
                    new[d]=(generation,changed)
                    if changed:added_bytes+=len(payload.encode());added_versions+=1
                need(account[4]+added_bytes<=MAX_ACCOUNT_BYTES and account[5]+added_versions<=MAX_ACCOUNT_VERSIONS,"ACCOUNT_BUDGET")
                # Recheck source age and approval under the lock immediately before
                # the one atomic publication. No provider claim, owner or cooldown write.
                cur.execute("SELECT clock_timestamp()");now=cur.fetchone()[0]
                need(v.approved_at<=now<v.expires_at and now<=v.observed+timedelta(minutes=10)
                     and pairdays(v.observed)==pairdays(now),"EXPIRED_BEFORE_PUBLISH")
                cur.execute("INSERT INTO "+P+"receipt(candidate_sha,arm_sha,ledger_sha,batch_sha,approval_sha,gate_sha,gate_db_oid,qualifier_sha,account,revision,restaurant,mapping,department,source_finished_at,source_observed_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                            (pins.candidate,v.arm_sha,pins.ledger,v.batch_sha,pins.approval,v.gate_sha,v.gate_oid,QUALIFIER,*identity,v.department,v.finished,v.observed))
                for d,(payload,h) in v.normalized.items():
                    generation,changed=new[d]
                    if changed:
                        cur.execute("INSERT INTO "+K+"snapshot(account,revision,restaurant,mapping,business_day,generation,observed_at,payload,digest) VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)",
                                    (*identity,d,generation,v.observed,payload,h))
                    cur.execute("INSERT INTO "+P+"observation(candidate_sha,business_day,account,revision,restaurant,mapping,generation,digest,source_observed_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                                (pins.candidate,d,*identity,generation,h,v.observed))
                    if changed:
                        cur.execute("INSERT INTO "+P+"content_provenance(account,revision,restaurant,business_day,generation,candidate_sha) VALUES(%s,%s,%s,%s,%s,%s)",
                                    (*identity[:3],d,generation,pins.candidate))
                    cur.execute("INSERT INTO "+K+"publication(account,revision,restaurant,business_day,generation,observed_at) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(account,revision,restaurant,business_day) DO UPDATE SET generation=EXCLUDED.generation, observed_at=EXCLUDED.observed_at",
                                (*identity[:3],d,generation,v.observed))
                    cur.execute("INSERT INTO "+P+"current_provenance(account,revision,restaurant,business_day,candidate_sha,generation) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(account,revision,restaurant,business_day) DO UPDATE SET candidate_sha=EXCLUDED.candidate_sha,generation=EXCLUDED.generation",
                                (*identity[:3],d,pins.candidate,generation))
                cur.execute("UPDATE "+K+"account SET logical_bytes=logical_bytes+%s,version_count=version_count+%s WHERE account=%s AND revision=%s",(added_bytes,added_versions,*identity[:2]))
                cur.execute("UPDATE "+K+"plan SET state='published' WHERE account=%s AND revision=%s AND restaurant=%s",identity[:3])
                return "QUALIFIED_FIXTURE_PUBLISHED"
        except Hold as exc:return "HOLD_"+str(exc)
        except (psycopg2.Error,ValueError,TypeError):return "HOLD_DATABASE_OR_PAYLOAD"
        finally:
            if conn is not None:conn.close()

if __name__=="__main__":
    print("PUBLICATION_OFF_NO_DATABASE_NO_PROVIDER")
