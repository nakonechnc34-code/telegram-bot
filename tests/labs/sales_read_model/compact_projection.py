"""Isolated test-only compact verified Sales point/day/payment projection.

No runtime import by application. Build from the same raw groups used by
existing mobile API; compact only full-day ranges, never a partial cutoff.
"""
from decimal import Decimal
from collections import defaultdict
from utils.sales_check_values import reconcile_stored_channel_groups

METRICS=(("checks","check_rows"),("discounts","discount_rows"),("payment_checks","payment_check_rows"))

def valid_count(v):
    return v is not None and Decimal(v).is_finite() and v>=0 and v==int(v)

def _sum(vals):
    values=[v for v in vals if v is not None]
    return sum(values) if values else None

def compact(raw, *, payment_basis=False):
    # Reconcile whole point/day/hour before any payment filter. A payment
    # basis marks selected checks unknown for incomplete iiko days.
    methods=list({r["payment_method"] or "" for r in raw}) if payment_basis else None
    rows=reconcile_stored_channel_groups(raw,methods)
    by_hour=defaultdict(list)
    for r in rows:
        if r["hour"] is not None:
            by_hour[r["restaurant_key"],r["day"],r["hour"]].append(r)
    verified={
        k for k,items in by_hour.items()
        if all(r["payment_check_rows"]==r["row_count"]==r["check_rows"]
               and valid_count(r["payment_checks"]) and valid_count(r["checks"]) for r in items)
        and sum(r["payment_checks"] for r in items)==sum(r["checks"] for r in items)}
    buckets=defaultdict(list)
    for r in rows:buckets[r["restaurant_key"],r["day"],r["payment_method"]].append(r)
    result=[]
    for (point,day,payment),items in buckets.items():
        out={"restaurant_key":point,"day":day,"payment_method":payment,"hour":None,
             "row_count":sum(x["row_count"] for x in items),"sales":_sum(x["sales"] for x in items),
             "guest_rows":0,"guests":None,"iiko_day_incomplete":any(x.get("iiko_day_incomplete",False) for x in items)}
        if any(x["payment_checks"] is not None and not valid_count(x["payment_checks"]) for x in items):
            raise ValueError("unqualified fractional payment count")
        for metric,coverage in METRICS:
            vals=[x[metric] for x in items if x[metric] is not None]
            if any(not Decimal(v).is_finite() for v in vals):raise ValueError("unqualified nonfinite model")
            out[metric]=_sum(vals)
            out[coverage]=sum(x[coverage] for x in items)
        partial=[]
        for x in items:
            key=(x["restaurant_key"],x["day"],x["hour"])
            if (x["payment_check_rows"]==x["row_count"] and valid_count(x["payment_checks"])
                and x.get("iiko_hour_verified",key in verified)):
                partial.append(x["payment_checks"])
        out["confirmed_partial_checks"]=_sum(partial)
        result.append(out)
    return result

def select(rows,methods=None,*,other=False):
    if methods is None:return rows
    methods=set(methods)
    return [r for r in rows if ((r["payment_method"] or "") in methods)!=other]

def coverage(groups,mapping,*,incomplete_points=()):
    """Compact counterpart of actual mobile _channel_receipt_coverage."""
    incomplete=set(incomplete_points)|{r["restaurant_key"] for r in groups if r["iiko_day_incomplete"]}
    by_point={}
    for group in groups:
        name=mapping.get(group["payment_method"] or "","Не распределено")
        if name not in ("Зал","Доставка","Приложение","Киоск","Не распределено"):name="Не распределено"
        key=(name,group["restaurant_key"])
        point=by_point.setdefault(key,{"complete":True,"checks":0,"partial_checks":None})
        checks=group["payment_checks"]
        if group["restaurant_key"] in incomplete or group["payment_check_rows"]!=group["row_count"] or not valid_count(checks):
            point["complete"]=False
        else:point["checks"]+=int(checks)
        part=group["confirmed_partial_checks"]
        if part is not None:point["partial_checks"]=(point["partial_checks"] or 0)+int(part)
    result={};channel_points={}
    for (name,key),point in by_point.items():
        channel_points.setdefault(name,set()).add(key)
        item=result.setdefault(name,{"confirmed_checks":0,"confirmed_points":0,"points_with_rows":0})
        item["points_with_rows"]+=1
        if point["complete"]:
            item["confirmed_checks"]+=point["checks"];item["confirmed_points"]+=1
        elif point["partial_checks"] is not None:
            item["confirmed_partial_checks"]=item.get("confirmed_partial_checks",0)+point["partial_checks"]
    for name,item in result.items():
        if not item["confirmed_points"]:item["confirmed_checks"]=None
        missing=len(incomplete-channel_points[name])
        if missing:item["unassessed_points"]=missing
    return result
