"""Standalone Sales calculation boundary over immutable common iiko snapshot projections.

Explicit disposable fixture only. No HTTP, portal, provider, app imports, worker
startup, storage writes, automatic fallback, or credentials in results.
"""
from datetime import datetime,date,timedelta,timezone
from decimal import Decimal
from dataclasses import dataclass
import hashlib
import json
from uuid import UUID
from zoneinfo import ZoneInfo
from utils.modular_iiko_kernel import _normalize

CLOCK=ZoneInfo("Europe/Moscow")
CHANNELS={"Касса","Доставка","Приложение","Киоск","Не распределено"}
SCHEMA="wokker_iiko_kernel_lab."
ROLE="wokker_iiko_kernel_sales"

@dataclass(frozen=True)
class Scope:
    account:UUID
    revision:UUID
    restaurant:str
    mapping:str

def _valid_scope(s):
    return (type(s) is Scope and type(s.account) is UUID and bool(s.account.int)
            and type(s.revision) is UUID and bool(s.revision.int)
            and type(s.restaurant) is str and 1<=len(s.restaurant)<=100
            and all(c.isascii() and (c.isalnum() or c in "_-") for c in s.restaurant)
            and type(s.mapping) is str and len(s.mapping)==64
            and all(c in "0123456789abcdef" for c in s.mapping))

def _total(rows,channels):
    turnover=sum((Decimal(x["amount"]) for x in rows),Decimal(0))
    known=all(x["hour_checks"] is not None for x in rows)
    checks=sum(x["hour_checks"] for x in rows) if known else None
    discounts=sum((Decimal(x["hour_discount"]) for x in rows),Decimal(0)) if known else None
    methods={}
    for x in rows:
        key=channels.get(x["payment"],"Не распределено")
        methods.setdefault(key,[]).append(x)
    result=[]
    for key,items in sorted(methods.items()):
        amount=sum((Decimal(x["amount"]) for x in items),Decimal(0))
        # Unattributed independent hour counts never become channel counts.
        payment_known=known and all(x["payment_checks"] is not None for x in rows)
        payment=sum(x["payment_checks"] for x in items) if payment_known else None
        if not amount and payment==0:continue
        result.append({"channel":key,"turnover":format(amount,".2f"),"checks":payment,
                       "discounts":None})
    return {"turnover":format(turnover,".2f"),"checks":checks,
            "discounts":format(discounts,".2f") if discounts is not None else None,
            "channels":result}

class Kernel:
    def __init__(self,connect,*,scopes,channel_mapping,enabled=False,fixture_only=False):
        self.connect=connect
        self.enabled=enabled is True and fixture_only is True
        if (type(scopes) not in (list,tuple) or not 1<=len(scopes)<=100
            or any(not _valid_scope(s) for s in scopes) or len({s.restaurant for s in scopes})!=len(scopes)
            or type(channel_mapping) is not dict or len(channel_mapping)>500
            or any(type(k) is not str or not k or len(k)>150 or v not in CHANNELS for k,v in channel_mapping.items())):
            raise ValueError("unqualified fixture scope")
        self.scopes={s.restaurant:s for s in scopes}
        self.channels=dict(channel_mapping)

    def read(self,requested,authorized,days):
        if not self.enabled:return {"state":"disabled"}
        # Authorization comes from the already authenticated central service,
        # not a raw public request. This fixture has no public entry point.
        if (type(requested) is not list or type(authorized) not in (list,tuple)
            or not 1<=len(requested)<=100 or any(type(x) is not str for x in requested)
            or len(set(requested))!=len(requested) or not set(requested)<=set(authorized)
            or not set(requested)<=self.scopes.keys()
            or type(days) is not list or not 1<=len(days)<=2
            or any(type(d) is not date for d in days) or len(set(days))!=len(days)):
            raise ValueError("unqualified calculation request")
        conn=self.connect()
        try:
            with conn,conn.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cur.execute("SET LOCAL statement_timeout='5s'")
                cur.execute("SET LOCAL search_path=pg_catalog")
                cur.execute("SET LOCAL timezone='UTC'")
                cur.execute("""SELECT current_database(),session_user,current_user,
                    rolcanlogin,rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication
                    FROM pg_roles WHERE rolname=current_user""")
                if cur.fetchone()!=("wokker_iiko_kernel_fixture",ROLE,ROLE,True,False,False,False,False,False):
                    raise ValueError("unqualified fixture identity")
                cur.execute("""SELECT NOT has_schema_privilege('wokker_iiko_kernel_lab','CREATE')
                   AND NOT has_database_privilege(current_database(),'CREATE')
                   AND NOT EXISTS(SELECT FROM pg_auth_members m
                      WHERE m.member=(SELECT oid FROM pg_roles WHERE rolname=current_user)
                         OR m.roleid=(SELECT oid FROM pg_roles WHERE rolname=current_user))
                   AND NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                      WHERE n.nspname='wokker_iiko_kernel_lab' AND c.relkind IN ('r','v','p','m','f')
                      AND (has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                        OR (c.relname NOT IN ('sales_current','sales_versions') AND has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))))
                   AND has_table_privilege('wokker_iiko_kernel_lab.sales_current','SELECT')
                   AND has_table_privilege('wokker_iiko_kernel_lab.sales_versions','SELECT')""")
                if cur.fetchone()!=(True,):raise ValueError("unqualified fixture ACL")
                cur.execute("SELECT clock_timestamp()")
                now=cur.fetchone()[0]
                today=now.astimezone(CLOCK).date()
                if not set(days)<={today,today-timedelta(days=1)}:
                    raise ValueError("unqualified business dates")
                scopes=[self.scopes[k] for k in requested]
                cur.execute("""SELECT v.account::text,v.revision::text,v.restaurant,v.mapping,
                    v.business_day,v.generation,v.observed_at,v.payload,v.digest,v.freshness
                    FROM """+SCHEMA+"""sales_current v
                    JOIN unnest(%s::uuid[],%s::uuid[],%s::text[],%s::text[])
                        AS pin(account,revision,restaurant,mapping)
                      USING(account,revision,restaurant,mapping)
                    WHERE business_day=ANY(%s::date[])""",
                    ([str(s.account) for s in scopes],[str(s.revision) for s in scopes],
                    [s.restaurant for s in scopes],[s.mapping for s in scopes],days))
                rows=cur.fetchall()
                if len(rows)>len(requested)*len(days):raise ValueError("duplicate snapshot")
        finally:conn.close()
        values={}
        for account,revision,key,mapping,day,generation,observed,payload,digest,freshness in rows:
            scope=self.scopes[key]
            if ((account,revision,mapping)!=(str(scope.account),str(scope.revision),scope.mapping)
                or day not in days or key not in requested or (key,day) in values
                or type(generation) is not int or not 1<=generation<=2048
                or type(observed) is not datetime or observed.utcoffset()!=timedelta(0)
                or freshness not in ("fresh","refreshing","stale")):
                raise ValueError("snapshot identity")
            canonical,actual=_normalize(payload)
            if actual!=digest:raise ValueError("snapshot digest")
            if freshness=="fresh" and (observed>now or now-observed>timedelta(minutes=10)):
                freshness="stale"
            normalized=json.loads(canonical)
            if day==today and any(r["hour"]>now.astimezone(CLOCK).hour for r in normalized):
                raise ValueError("future current-day hour")
            values[key,day]=(freshness,generation,observed,normalized)
        result=[]
        for day in sorted(days):
            points=[]
            for key in requested:
                value=values.get((key,day))
                if value is None:
                    points.append({"restaurant":key,"freshness":"unknown","generation":None,
                                   "observed_at":None,"live":None,"closed":None,"last_good":None})
                    continue
                state,generation,observed,payload=value
                metrics=_total(payload,self.channels)
                cutoff=now.astimezone(CLOCK).hour if day==today else None
                closed=[x for x in payload if cutoff is None or x["hour"]<cutoff]
                points.append({"restaurant":key,"freshness":state,"generation":generation,
                               "observed_at":observed.isoformat(),"live":metrics if state=="fresh" else None,
                               "closed":_total(closed,self.channels) if state=="fresh" and closed else None,
                               "last_good":metrics})
            all_good=all(p["freshness"]!="unknown" for p in points)
            all_fresh=all(p["freshness"]=="fresh" for p in points)
            combined=[row for key in requested for row in values.get((key,day),(None,None,None,[]))[3]]
            cutoff=now.astimezone(CLOCK).hour if day==today else None
            closed=[x for x in combined if cutoff is None or x["hour"]<cutoff]
            result.append({"business_day":day.isoformat(),"cutoff_hour":cutoff,
                           "state":"fresh" if all_fresh else "stale" if all_good else "incomplete",
                           "live":_total(combined,self.channels) if all_fresh else None,
                           "closed":_total(closed,self.channels) if all_fresh and closed else None,
                           "last_good":_total(combined,self.channels) if all_good else None,"restaurants":points})
        return {"state":"qualified","days":result}
