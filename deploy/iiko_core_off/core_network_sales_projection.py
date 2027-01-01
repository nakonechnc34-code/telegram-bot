"""Private revenue-only Sales projection mapping; not a current reader or publisher.

The exact current Sales reader (#1007) demands qualified receipt/hour/payment
metrics and a qualified actual publisher. Grouped source evidence has null
metrics and remains nonpublishable. This adapter cannot set live/last-good,
change the app, call iiko, write DB, or mint authorization.
"""
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
import core_network_revenue_release as r

MSK=ZoneInfo("Europe/Moscow")
# Exact revenue-only behavior of #1002 modular_sales_kernel._total;
# unavailable check/discount counters deliberately stay None.
CHANNELS={"Касса","Доставка","Приложение","Киоск","Не распределено"}
def _total(rows,channels):
    groups={}
    for row in rows:
        k=channels.get(row["payment"],"Не распределено")
        groups[k]=groups.get(k,Decimal(0))+Decimal(row["amount"])
    turnover=sum(groups.values(),Decimal(0))
    return dict(turnover=format(turnover,".2f"),checks=None,discounts=None,channels=[dict(channel=k,turnover=format(v,".2f"),checks=None,discounts=None) for k,v in sorted(groups.items())])
def map_private(candidate_raw,candidate_pin,index_raw,index_pin,*,approved_cards,authorized_keys,requested_keys,channel_mapping,now):
    # Independent protected receipt pins from the separately authorized host.
    # This function checks consistency only, not owner/source authorization.
    r.need(type(candidate_raw)is bytes and 0<len(candidate_raw)<8000000 and r.sha(candidate_raw)==r.pin(candidate_pin))
    r.need(type(index_raw)is bytes and 0<len(index_raw)<16384 and r.sha(index_raw)==r.pin(index_pin))
    doc=r.decode(candidate_raw);ix=r.decode(index_raw)
    r.need(ix["classification"]=="CORE_NETWORK_GROUPED_REVENUE_PRIVATE_HELD_OFF" and ix["result_sha256"]==candidate_pin
      and ix["held"] is ix["ledger_stopped"] is ix["report_scope_qualified"] is True
      and ix["publication_allowed"] is ix["metrics_qualified"] is ix["organization_mapping_qualified"] is False
      and type(ix["provider_calls"])is int and ix["provider_calls"]==4 and ix["kind"]=="NETWORK_SCOPED_REVENUE_ONLY"
      and doc["format"]==r.FORMAT and doc["kind"]==ix["kind"] and doc["provider_calls"]==4
      and doc["report_access_qualified"] is doc["report_scope_qualified"] is True
      and doc["publication_allowed"] is doc["metrics_qualified"] is doc["organization_mapping_qualified"] is False
      and all(doc[k]==ix[k] for k in ("diagnostic_index_sha256","identity_index_sha256","reconciliation_index_sha256")))
    # Validate canonical local mapping from independently current scope, not
    # from arbitrary client or provider response keys.
    cards=doc["cards"];fields=("key","name","code","digest")
    r.need(type(approved_cards)is list and 1<=len(approved_cards)==ix["active_count"]<=50
      and type(cards)is list and [{k:x[k] for k in fields} for x in cards]==approved_cards)
    for c in approved_cards:r.mapping_digest(c)
    keys={c["key"] for c in approved_cards}
    r.need(len(keys)==len(cards) and all(c["state"] in ("EXACT_PAIR_UID","EXACT_PAIR_NO_UID") and c["exact_pair_count"]==1 for c in cards))
    r.need(type(authorized_keys)is list and type(requested_keys)is list and 0<len(requested_keys)<=len(keys)
      and all(type(k)is str for k in authorized_keys+requested_keys) and len(set(requested_keys))==len(requested_keys)
      and set(requested_keys)<=set(authorized_keys)<=keys)
    r.need(type(channel_mapping)is dict and len(channel_mapping)<=500
      and all(type(k)is str and 0<len(k)<=150 and k==k.strip() and k.isprintable() and v in CHANNELS for k,v in channel_mapping.items()))
    observed=r.utc(doc["observed_at"]);r.need(type(now)is datetime and now.utcoffset()==timedelta(0) and observed<=now)
    today=now.astimezone(MSK).date()
    r.need(observed.astimezone(MSK).date()==today)
    dates=[(today-timedelta(days=1)).isoformat(),today.isoformat()]
    present=r.validate_network_days(doc["days"],dates,doc["coverage"],approved_cards)
    r.need(ix["present_point_days"]==present and ix["unknown_point_days"]==len(cards)*2-present)
    state="PRIVATE_FRESH_REVENUE_ONLY" if now-observed<=timedelta(minutes=10) else "PRIVATE_STALE_REVENUE_ONLY"
    result=[]
    for day in dates:
        points=[];all_rows=[];known=0
        for key in requested_keys:
            status=doc["coverage"][key][day];data=None
            if status=="PRESENT":
                rows=doc["days"][key][day]["rows"]
                if day==today.isoformat():r.need(all(x["hour"]<=observed.astimezone(MSK).hour for x in rows))
                data=_total(rows,channel_mapping);all_rows.extend(rows);known+=1
                r.need(data["checks"] is data["discounts"] is None)
            points.append(dict(restaurant=key,coverage=status,preview=data,live=None,last_good=None))
        # Never pass a partial sum as company/day total.
        total=_total(all_rows,channel_mapping) if known==len(requested_keys) else None
        result.append(dict(business_day=day,present_count=known,requested_count=len(requested_keys),
              all_requested_complete=known==len(requested_keys),preview_total=total,restaurants=points,live=None,last_good=None))
    return dict(format="PRIVATE_SALES_REVENUE_PREVIEW_ONLY",source_kind="NETWORK_REVENUE_ONLY_NOT_QUALIFIED_CURRENT",
        state=state,source_sha256=candidate_pin,index_sha256=index_pin,observed_at=observed.isoformat(),
        metrics_qualified=False,current_reader_compatible=False,publication_allowed=False,public_route_allowed=False,
        days=result)

if __name__=="__main__":print("CORE_NETWORK_SALES_PROJECTION_OFF")
