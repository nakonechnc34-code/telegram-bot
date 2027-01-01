"""Exact old optimized combined Sales OLAP, grouped network, source-only/OFF.
One scoped payment/hour NET+checks report, one independent hour NET+checks+discount.
No provider, DB, auth keys, retries, rate-limit edits or publication.
"""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from contract import need
from utils import iiko_sales as sales
import core_network_grouped as group
import core_network_receipt_metrics as m
import core_network_revenue_release as r

FORMAT="CORE_GROUPED_COMBINED_SALES_METRICS_PRIVATE_V1_NOT_PUBLISHABLE"
PATHS=(r.FOUR[0],r.FOUR[1],r.FOUR[2],r.FOUR[3],r.FOUR[3])
STAGES=("AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT")
def plan(tree,cards,cols,days):
    """Reuse old 65f2def combined_channel_report, but exact current 14-card scope."""
    need(len(cards)==14 and len(days)==2 and len(set(days))==2)
    counts,entries,meta,net=group.network_scope(tree,cards,cols,days)
    fields=sales._receipt_fields(cols,{*net["groupByRowFields"],sales.NET_FIELD})
    need(set(fields)=={"checks","discount"})
    payment=deepcopy(net);payment["aggregateFields"]=[sales.NET_FIELD,fields["checks"]]
    hour=deepcopy(net);hour["groupByRowFields"]=[f for f in hour["groupByRowFields"] if f!=meta["payment_field"]]
    hour["aggregateFields"]=[sales.NET_FIELD,fields["checks"],fields["discount"]]
    need(payment["filters"]==hour["filters"] and len(payment["groupByRowFields"])==len(hour["groupByRowFields"])+1
         and payment["groupByRowFields"].count(meta["payment_field"])==1 and meta["payment_field"] not in hour["groupByRowFields"])
    return dict(entries=entries,meta=meta,fields=fields,counts=counts,payment=payment,hour=hour,
        field_selection=dict(net=sales.NET_FIELD,checks=fields["checks"],discount=fields["discount"],
                             hour=meta["hour_field"],payment=meta["payment_field"],scope_mode=meta["scope_mode"]))
def stripped(value):
    rows=[dict(x,hour_checks=None,hour_discount=None,payment_checks=None) for x in value["rows"]]
    return dict(rows=rows,content_sha256=r.sha(r.enc(rows)))
def combine(payment_report,hour_report,proposal,cards,days):
    """Use only the two replies in memory. Emit validated normalized rows and coverage.
    Never copy raw rows, count payment checks as independent total, or fill missing data.
    """
    entries,meta,fields=(proposal[k] for k in ("entries","meta","fields"))
    need([{k:e[k] for k in ("key","name","code","digest")} for e in entries]==cards)
    _,pay_echo=m._partition(payment_report,entries,meta,fields,days,m.CHANNEL)
    _,hour_echo=m._partition(hour_report,entries,meta,fields,days,m.HOURLY)
    need(all(pay_echo[k]==hour_echo[k] for k in pay_echo.keys()&hour_echo.keys()))
    revenue,coverage=group.parse_network(payment_report,entries,meta,days)
    dates=[d.isoformat() for d in days]
    present=r.validate_network_days(revenue,dates,coverage,cards)
    hourly,hcov=m.apply(hour_report,entries,meta,fields,days,revenue,m.HOURLY)
    channel,ccov=m.apply(payment_report,entries,meta,fields,days,hourly,m.CHANNEL)
    final={};status={};hmatched=cmatched=partial=0
    for card in cards:
        key=card["key"];status[key]={}
        for day in dates:
            rv=coverage[key][day];hs=hcov[key][day];cs=ccov[key][day]
            status[key][day]=dict(revenue=rv,hourly_checks_discount=hs,payment_checks=cs)
            if rv=="UNKNOWN_NO_ROWS":
                need(key not in hourly or day not in hourly[key]);need(key not in channel or day not in channel[key]);continue
            base=revenue[key][day];val=base
            if key in hourly and day in hourly[key]:
                need(hs=="MATCHED_INDEPENDENT_HOURS" and stripped(hourly[key][day])==base)
                val=hourly[key][day];hmatched+=1
                if key in channel and day in channel[key]:
                    need(cs in ("MATCHED_ALL_PAYMENT_ROWS","PARTIAL_VERIFIED_HOURS") and stripped(channel[key][day])==base)
                    val=channel[key][day]
                    # Independent contributions cannot change when attaching payment checks.
                    need([dict(row,payment_checks=None) for row in val["rows"]]==hourly[key][day]["rows"])
                    cmatched+=cs=="MATCHED_ALL_PAYMENT_ROWS";partial+=cs=="PARTIAL_VERIFIED_HOURS"
            else:need(key not in channel or day not in channel[key])
            final.setdefault(key,{})[day]=val
    need(hmatched<=present and cmatched+partial<=hmatched)
    return dict(format=FORMAT,dates=dates,days=final,coverage=status,present_point_days=present,
      unknown_point_days=28-present,hourly_matched_point_days=hmatched,payment_matched_point_days=cmatched,
      payment_partial_point_days=partial,field_selection=proposal["field_selection"],
      metrics_qualified=False,publication_allowed=False,organization_mapping_qualified=False,
      all_present_metrics_matched=hmatched==cmatched==present)
def permitted_next(stage,completed,bucket_due,account_due,t,expires):
    """Pure orchestration contract, no actual claim. Durable gate remains authority.
    Two distinct OLAP ordinal intents share bucket; no shortcut or cached cooldown.
    Exact initial metadata/TREE/token can be reused in process only, never persisted.
    """
    need(type(stage)is int and 0<=stage<=5 and completed==list(STAGES[:stage]))
    need(t.utcoffset()==expires.utcoffset()==timedelta(0) and t<expires)
    if stage==5:return dict(action="DONE_NO_PUBLICATION",path=None)
    keys=("auth","dictionary","metadata","olap","olap")
    need(set(bucket_due)=={"auth","dictionary","metadata","olap"} and account_due.utcoffset()==timedelta(0)
         and all(x.utcoffset()==timedelta(0) for x in bucket_due.values()))
    due=max(account_due,bucket_due[keys[stage]])
    if due==datetime.max.replace(tzinfo=timezone.utc) or due+timedelta(seconds=30)>=expires:return dict(action="STOP_POLICY_OR_COOLDOWN",path=None)
    if due>t:return dict(action="WAIT_DURABLE_COOLDOWN",path=None,until=due.isoformat())
    return dict(action="CLAIM_NEW_ORDINAL_INTENT",stage=STAGES[stage],ordinal=stage,path=PATHS[stage])
if __name__=="__main__":print("CORE_COMBINED_SALES_METRICS_OFF_NO_PROVIDER_NO_DATABASE")
