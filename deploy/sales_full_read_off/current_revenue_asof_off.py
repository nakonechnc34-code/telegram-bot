"""Read-only scoped explicit latest/last-known revenue projection.
Separate from exact V47 full metrics; never coalesce UNKNOWN to zero or
mix earlier evidence into current network total. No DB/provider IO here.
"""
from datetime import timedelta
from decimal import Decimal
from current_source import CurrentSource,IndexedSource,MSK,need,roster_digest,utc
def amount(point):
    need(point["coverage"]["revenue"]=="PRESENT" and point["rows"])
    return format(sum((Decimal(r["total_amount"]) for r in point["rows"]),Decimal("0")),".2f")
def interval(src):
    return {"revenue_observed_not_before":src.started.astimezone(MSK).isoformat(),
      "metrics_observed_at":src.observed.astimezone(MSK).isoformat(),"receipt_completed_at":src.completed.astimezone(MSK).isoformat(),"generation":src.generation}
def projection(source,keys,display_names,roster_pin,now):
    need(type(source) in (CurrentSource,IndexedSource) and type(keys)is tuple and 0<len(keys)<=14 and len(set(keys))==len(keys)
      and set(keys)<=set(source.names) and roster_pin==roster_digest(source.names) and type(display_names)is dict and set(display_names)==set(keys)
      and all(type(v)is str and 0<len(v)<=150 and v.isprintable() for v in display_names.values()))
    latest=source.latest if isinstance(source,IndexedSource) else source
    need(now>=latest.completed)
    result=[]
    for day in latest.dates:
        points=[]
        for key in keys:
            p=latest.points[key,day];present=p["coverage"]["revenue"]=="PRESENT"
            row=dict(key=key,name=display_names[key],coverage=p["coverage"]["revenue"],turnover=amount(p) if present else None,
              coverage_metrics=dict(p["coverage"]),last_known=None)
            if not present and isinstance(source,IndexedSource):
                ref=source.index["days"][day][key]["revenue"]["last_known"]
                if ref is not None:
                    source.ref(ref,"revenue");earlier=source.loader(ref["generation"])
                    need(earlier.names==latest.names and (key,day) in earlier.points and earlier.points[key,day]["coverage"]["revenue"]==ref["coverage"]=="PRESENT"
                         and earlier.completed==utc(ref["observed_at"]) and earlier.completed<=latest.completed)
                    row["last_known"]={"turnover":amount(earlier.points[key,day]),"interval":interval(earlier),"status":"LAST_KNOWN_NOT_LIVE"}
            points.append(row)
        values=[Decimal(x["turnover"]) for x in points if x["coverage"]=="PRESENT"]
        result.append(dict(day=day,points=points,present=len(values),unknown=len(points)-len(values),
          turnover=format(sum(values,Decimal(0)),".2f") if len(values)==len(points) else None))
    return dict(source="Последний полученный снимок выручки; не полный отчёт Sales",observed_at=latest.started.astimezone(MSK).isoformat(),
      source_interval=interval(latest),stale=(now-latest.started>timedelta(minutes=10) or now.astimezone(MSK).date()!=latest.started.astimezone(MSK).date()),
      metrics_qualified=False,checks=None,discounts=None,channels=None,publication_allowed=False,days=result,unknown_is_zero=False,last_known_used_in_total=False)
