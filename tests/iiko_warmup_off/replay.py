"""OFF synthetic immutable historical replay. No provider, claims, transport or live table."""
from datetime import date,datetime,timedelta,timezone
import hashlib
import json
import re
from uuid import UUID
from psycopg2.extras import execute_values
import psycopg2

# Exact #914 validation; never Kernel.run (uses now and live ownership).
from modular_iiko_kernel import Scope,_valid,_normalize,CLOCK,MAX_ACCOUNT_BYTES,MAX_ACCOUNT_VERSIONS

SCHEMA="iiko_replay_lab."
LIMIT=32*1024**2
MAX_SNAPSHOTS=512
ORIGIN="synthetic-single-kernel-export-v1"
ACCOUNT="11110000-0000-4000-8000-000000000001"
REVISION="22220000-0000-4000-8000-000000000001"
SCOPES={f"fixture-{n:02}":hashlib.sha256(f"synthetic-mapping-{n:02}".encode()).hexdigest() for n in range(1,19)}

class Hold(ValueError):pass

def need(ok,name):
    if not ok:raise Hold(name)

def digest(raw):return hashlib.sha256(raw).hexdigest()

def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

SCOPE_SHA=digest(canonical(SCOPES))

def strict(raw):
    def pairs(items):
        result={}
        for k,v in items:
            need(k not in result,"DUPLICATE_FIELD");result[k]=v
        return result
    try:
        value=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(Hold("NONFINITE")))
        need(type(value) is dict and canonical(value)==raw,"NONCANONICAL")
        return value
    except (ValueError,TypeError,UnicodeError,RecursionError) as e:
        if isinstance(e,Hold):raise
        raise Hold("MALFORMED") from None

def exact(value,fields):
    need(type(value) is dict and set(value)==set(fields),"FIELDS")

def utc(value):
    try:
        need(type(value) is str,"SOURCE_TIME")
        result=datetime.fromisoformat(value)
        need(result.utcoffset()==timedelta(0) and result.isoformat()==value,"SOURCE_TIME")
        return result
    except (ValueError,TypeError) as e:
        if isinstance(e,Hold):raise
        raise Hold("SOURCE_TIME") from None

def day(value):
    try:
        need(type(value) is str,"MOSCOW_DAY")
        result=date.fromisoformat(value);need(result.isoformat()==value,"MOSCOW_DAY");return result
    except (ValueError,TypeError) as e:
        if isinstance(e,Hold):raise
        raise Hold("MOSCOW_DAY") from None

def pairdays(observed):
    d=observed.astimezone(CLOCK).date()
    return {d-timedelta(days=1),d}

def validate(raw,now):
    e=strict(raw)
    need(e.get("kind")=="modular-kernel-export/v1","LEGACY_OR_UNCERTIFIED")
    exact(e,("kind","origin","account","revision","captured_at","scope_sha","snapshots"))
    need(e["origin"]==ORIGIN and e["account"]==ACCOUNT and e["revision"]==REVISION and e["scope_sha"]==SCOPE_SHA,
         "SOURCE_SCOPE")
    captured=utc(e["captured_at"]);need(captured<=now,"SOURCE_FUTURE")
    values=e["snapshots"];need(type(values) is list and 2<=len(values)<=MAX_SNAPSHOTS,"EXPORT_LIMIT")
    pairs={};records={}
    for s in values:
        exact(s,("restaurant","mapping","business_day","generation","content_observed_at","observed_at",
                 "freshness","digest","complete","rows"))
        restaurant=s["restaurant"];mapping=s["mapping"]
        need(type(restaurant) is str and SCOPES.get(restaurant)==mapping and
             _valid(Scope(UUID(ACCOUNT),UUID(REVISION),restaurant,mapping)),"MAPPING")
        d=day(s["business_day"]);content=utc(s["content_observed_at"]);observed=utc(s["observed_at"])
        need(content<=observed<=captured and d in pairdays(content) and d in pairdays(observed),"MOSCOW_PAIR_OR_TIME")
        gen=s["generation"]
        need(type(gen) is int and 1<=gen<=2048 and s["complete"] is True and
             s["freshness"] in ("fresh","refreshing","stale"),"SOURCE_VERSION")
        try:payload,h=_normalize(s["rows"])
        except (ValueError,TypeError,ArithmeticError):raise Hold("PAYLOAD") from None
        need(h==s["digest"],"SOURCE_DIGEST")
        key=(restaurant,d)
        need(key not in records,"DUPLICATE_DAY")
        pairs.setdefault((restaurant,observed),set()).add(d)
        records[key]=(mapping,gen,content,observed,s["freshness"],h,payload)
    need(all(days==pairdays(observed) for (_,observed),days in pairs.items()),"INCOMPLETE_PAIR")
    return captured,records

class Replay:
    def __init__(self,connect):self.connect=connect
    def load(self,raw,expected):
        # Expected digest is supplied by an independently authorized fixture
        # source witness. Computing self-hash as authorization is forbidden.
        if (type(raw) is not bytes or not 1<=len(raw)<=LIMIT or type(expected) is not str
                or re.fullmatch("[a-f0-9]{64}",expected) is None or digest(raw)!=expected):
            return "HOLD_EXPORT_DIGEST"
        conn=self.connect()
        try:
            with conn,conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout='5s'")
                cur.execute("SET LOCAL lock_timeout='3s'")
                cur.execute("SET LOCAL search_path=pg_catalog")
                cur.execute("""SELECT current_database(),session_user,current_user,rolsuper,rolcreaterole,rolcreatedb,
                    rolbypassrls,rolreplication FROM pg_roles WHERE rolname=current_user""")
                need(cur.fetchone()==("wokker_iiko_replay_fixture","replay_writer","replay_writer",False,False,False,False,False),
                     "WRITER_IDENTITY")
                cur.execute("SELECT active,origin,logical_bytes,version_count,receipt_count FROM "+SCHEMA+"account WHERE account=%s AND revision=%s FOR UPDATE",
                            (ACCOUNT,REVISION))
                a=cur.fetchone();need(a is not None and a[:2]==(True,ORIGIN),"ACCOUNT")
                cur.execute("SELECT restaurant,mapping FROM "+SCHEMA+"scope WHERE account=%s AND revision=%s AND active ORDER BY restaurant",
                            (ACCOUNT,REVISION))
                need(dict(cur.fetchall())==SCOPES,"APPROVED_MAPPING")
                cur.execute("SELECT account::text,revision::text,scope_sha,origin FROM "+SCHEMA+"receipt WHERE export_sha=%s",(expected,))
                receipt=cur.fetchone()
                if receipt is not None:
                    need(receipt==(ACCOUNT,REVISION,SCOPE_SHA,ORIGIN),"RECEIPT_SCOPE")
                    return "WARM_NOOP"
                cur.execute("SELECT clock_timestamp()");captured,records=validate(raw,cur.fetchone()[0])
                cur.execute("""SELECT p.restaurant,p.business_day,p.source_generation,s.content_observed_at,p.source_observed_at,
                         s.digest,s.mapping FROM """+SCHEMA+"""publication p JOIN """+SCHEMA+"""snapshot s
                         USING(account,revision,restaurant,business_day,source_generation)
                         WHERE p.account=%s AND p.revision=%s""",(ACCOUNT,REVISION))
                prior={(row[0],row[1]):row[2:] for row in cur.fetchall()}
                snapshots=[];published=[];added_bytes=0
                for (rest,d),(mapping,gen,content,observed,fresh,h,payload) in records.items():
                    old=prior.get((rest,d))
                    if old is not None:
                        og,oc,oo,oh,om=old
                        need(mapping==om and gen>=og and observed>=oo,"SOURCE_REGRESSION")
                        if gen==og:
                            need(content==oc and h==oh,"SOURCE_EQUIVOCATION")
                            if observed==oo:continue  # no local freshness manufacture
                        else:
                            need(gen==og+1 and observed>oo and content>oc and h!=oh,"SOURCE_GAP_OR_EQUIVOCATION")
                    if old is None or gen!=old[0]:
                        snapshots.append((ACCOUNT,REVISION,rest,mapping,d,gen,content,h,expected,payload))
                        added_bytes+=len(payload.encode())
                    published.append((ACCOUNT,REVISION,rest,d,gen,observed,fresh,expected))
                need(a[2]+added_bytes<=MAX_ACCOUNT_BYTES and a[3]+len(snapshots)<=MAX_ACCOUNT_VERSIONS and a[4]<1024,
                     "REPLAY_BUDGET")
                # One physical transaction for receipt, all versions, pointers and quota.
                cur.execute("INSERT INTO "+SCHEMA+"receipt(export_sha,account,revision,scope_sha,origin,captured_at,snapshots) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                            (expected,ACCOUNT,REVISION,SCOPE_SHA,ORIGIN,captured,len(records)))
                if snapshots:
                    execute_values(cur,"INSERT INTO "+SCHEMA+"snapshot(account,revision,restaurant,mapping,business_day,source_generation,content_observed_at,digest,content_export_sha,payload) VALUES %s",
                                   snapshots,template="(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)")
                if published:
                    execute_values(cur,"INSERT INTO "+SCHEMA+"publication(account,revision,restaurant,business_day,source_generation,source_observed_at,source_freshness,export_sha) VALUES %s "+
                    "ON CONFLICT(account,revision,restaurant,business_day) DO UPDATE SET source_generation=EXCLUDED.source_generation,source_observed_at=EXCLUDED.source_observed_at,source_freshness=EXCLUDED.source_freshness,export_sha=EXCLUDED.export_sha",published)
                cur.execute("UPDATE "+SCHEMA+"account SET logical_bytes=logical_bytes+%s,version_count=version_count+%s,receipt_count=receipt_count+1 WHERE account=%s AND revision=%s",
                            (added_bytes,len(snapshots),ACCOUNT,REVISION))
                return "HISTORICAL_LAST_GOOD_ONLY"
        except Hold as exc:return "HOLD_"+str(exc)
        except (psycopg2.Error,ValueError,TypeError):return "HOLD_DATABASE_OR_PAYLOAD"
        finally:conn.close()
