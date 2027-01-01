"""Detached schedule/OLAP contract; no provider, scheduler, DB or publication."""
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo
import json
import re
from hashlib import sha256

MSK=ZoneInfo("Europe/Moscow")
DEPT="Department.Id"
DAY="OpenDate.Typed"
NET="DishDiscountSumInt"
# Field names above are checked against the exact adapter constants in CI.
BUCKETS=("auth","dictionary","metadata","olap")
MAX_RESPONSE=1_048_576
MAX_GROUPS_PER_POINT_DAY=500
def need(v):
    if not v:raise ValueError("CORE_NETWORK_PLAN_HOLD")
def uid(s):need(type(s)is str and str(UUID(s))==s and UUID(s).int);return s
def key(s):need(type(s)is str and re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}",s) and s.casefold()!="office");return s
def utc(s):
    d=datetime.fromisoformat(s);need(d.utcoffset()==timedelta(0) and d.isoformat()==s);return d

def next_due(*, now, account_not_before, bucket_not_before, last_observed, held, reserved, uncertain, remaining_ledger, approved):
    """Eligible-not-earlier-than time; never resets or authorizes a gate.
    All flags are independent authoritative inputs, not inferred from clocks.
    """
    need(type(now)is datetime and now.utcoffset()==timedelta(0)
      and held is False and reserved is False and uncertain is False and approved is True
      and type(remaining_ledger)is int and remaining_ledger>=4
      and type(bucket_not_before)is dict and set(bucket_not_before)==set(BUCKETS))
    latest=max([now,utc(account_not_before),utc(last_observed)+timedelta(minutes=10)]+[utc(bucket_not_before[k]) for k in BUCKETS])
    return latest

def exact_scope(cards,active_count):
    need(type(active_count)is int and 1<=active_count<=50 and type(cards)is list and len(cards)==active_count)
    result={};keys=set()
    for c in cards:
        need(type(c)is dict and set(c)=={"key","name","code","digest","department","state"}
             and c["state"]=="EXACT_DEPARTMENT")
        restaurant,department=key(c["key"]),uid(c["department"])
        need(restaurant not in keys and department not in result)
        keys.add(restaurant);result[department]=restaurant
    return dict(sorted(result.items()))

def labels(columns,values):
    matches=[c.get("name") for c in columns
      if c.get("canGroup") is True and type(c.get("displayName"))is str
      and c["displayName"].strip().casefold() in values]
    need(len(matches)==1 and type(matches[0])is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,80}",matches[0]))
    return matches[0]
def payload(cards, columns, now, *, active_count):
    scope=exact_scope(cards,active_count)
    need(type(now)is datetime and now.utcoffset()==timedelta(0)
       and type(columns)is list and 0<len(columns)<=2000
       and all(type(c)is dict and type(c.get("name"))is str for c in columns))
    names={c["name"]:c for c in columns};need(len(names)==len(columns))
    need(all(names.get(f,{}).get(capability) is True for f,capability in (
       (DAY,"canFilter"),(DAY,"canGroup"),(DEPT,"canFilter"),(DEPT,"canGroup"),(NET,"canAggregate"))))
    h=labels(columns,{"час открытия","opening hour","hour of opening"})
    p=labels(columns,{"тип оплаты","типы оплат","способ оплаты","payment type","payment types","payment method"})
    need(len({DAY,DEPT,h,p,NET})==5)
    today=now.astimezone(MSK).date();start=today-timedelta(days=1);end=today+timedelta(days=1)
    query=dict(reportType="SALES",buildSummary=False,groupByRowFields=[DAY,DEPT,h,p],aggregateFields=[NET],
       filters=[dict(name=DAY,filterType="DateRange",periodType="CUSTOM",**{"from":start.isoformat(),"to":end.isoformat()},includeLow=True,includeHigh=False),
          dict(name=DEPT,filterType="IncludeValues",values=list(scope))])
    return query,scope,(start,today),(h,p)
def parse(report,scope,days,fields,*,wire_bytes):
    """Only complete grouped revenue; a missing point/day is unknown, not zero."""
    need(type(wire_bytes)is int and 0<wire_bytes<=MAX_RESPONSE)
    need(type(scope)is dict and 1<=len(scope)<=50 and len(set(scope.values()))==len(scope))
    h,p=fields;need(len({DAY,DEPT,h,p,NET})==5)
    need(type(report)is dict and type(report.get("data"))is list)
    expected={(d.isoformat(),u) for d in days for u in scope}
    seen=set();rows={k:[] for k in expected}
    data=report["data"]
    need(0<len(data)<=len(expected)*MAX_GROUPS_PER_POINT_DAY)
    for r in data:
        need(type(r)is dict and set(r)=={DAY,DEPT,h,p,NET})
        group=(r[DAY],uid(r[DEPT]));hour,payment=r[h],r[p]
        if type(hour)is str and re.fullmatch(r"[0-9]{1,2}",hour):hour=int(hour)
        need(group in expected and type(hour)is int and 0<=hour<=23
          and type(payment)is str and 0<len(payment)<=150 and payment==payment.strip() and payment.isprintable()
          and (*group,hour,payment) not in seen and len(rows[group])<MAX_GROUPS_PER_POINT_DAY
          and type(r[NET]) in (str,int,Decimal))
        seen.add((*group,hour,payment));a=Decimal(r[NET])
        need(a.is_finite() and abs(a)<=Decimal("1000000000000") and a==a.quantize(Decimal(".01")))
        rows[group].append(dict(hour=hour,payment=payment,amount=format(a,".2f"),
            hour_checks=None,hour_discount=None,payment_checks=None))
    need(all(rows.values()))
    result={}
    for (d,u),value in sorted(rows.items()):
        value.sort(key=lambda r:(r["hour"],r["payment"]))
        text=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
        need(len(text)<=256000)
        result.setdefault(scope[u],{})[d]=dict(rows=value,content_sha256=sha256(text).hexdigest())
    # No read-side consumer can mistake this for an authorized snapshot.
    return dict(format="CORE_NETWORK_REVENUE_PLAN_ONLY_NOT_PUBLISHABLE",metrics_qualified=False,
        publication_allowed=False,restaurants=result)
if __name__=="__main__":print("CORE_NETWORK_REVENUE_PLAN_OFF")
