"""Exact local token renewal between the two same-bucket old Sales reports.
Pinned admission token registry is 300s, durable OLAP floor 600s; no TTL change.
"""
from datetime import datetime,timedelta,timezone
from contract import need
import core_network_revenue_release as r
import core_combined_sales_metrics_off as combined
PATHS=(r.FOUR[0],r.FOUR[1],r.FOUR[2],r.FOUR[3],r.FOUR[0],r.FOUR[3])
STAGES=("AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","AUTH_REFRESH","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT")
def permitted_next(stage,completed,bucket_due,account_due,t,expires):
    need(type(stage)is int and 0<=stage<=6 and completed==list(STAGES[:stage]))
    need(t.utcoffset()==expires.utcoffset()==timedelta(0) and t<expires)
    if stage==6:return dict(action="DONE_NO_PUBLICATION",path=None)
    keys=("auth","dictionary","metadata","olap","auth","olap")
    need(set(bucket_due)=={"auth","dictionary","metadata","olap"} and account_due.utcoffset()==timedelta(0)
         and all(x.utcoffset()==timedelta(0) for x in bucket_due.values()))
    due=max(account_due,bucket_due[keys[stage]])
    if stage==4:due=max(due,bucket_due["olap"])
    if due==datetime.max.replace(tzinfo=timezone.utc) or due+timedelta(seconds=30)>=expires:return dict(action="STOP_POLICY_OR_COOLDOWN",path=None)
    if due>t:return dict(action="WAIT_DURABLE_COOLDOWN",path=None,until=due.isoformat())
    return dict(action="CLAIM_NEW_ORDINAL_INTENT",stage=STAGES[stage],ordinal=stage,path=PATHS[stage])
def payment_revenue_only(payment,proposal,cards,days):
    combined.m._partition(payment,proposal["entries"],proposal["meta"],proposal["fields"],days,combined.m.CHANNEL)
    revenue,coverage=combined.group.parse_network(payment,proposal["entries"],proposal["meta"],days)
    dates=[d.isoformat() for d in days];present=r.validate_network_days(revenue,dates,coverage,cards)
    return dict(format="CORE_COMBINED_PAYMENT_REVENUE_PARTIAL_PRIVATE_V1_NOT_PUBLISHABLE",dates=dates,days=revenue,coverage=coverage,
      present_point_days=present,unknown_point_days=len(cards)*2-present,field_selection=proposal["field_selection"],metrics_qualified=False,publication_allowed=False)
