"""Visible all-services Vendor filter totals -> explicit V2 count-only digest.

No fetching or inferred review identity. The caller must independently verify
provider permission, point identity, complete source day semantics, date
heading reconciliation, all-comments/status filters, exact two-service union and uncapped
source UI. Network totals cannot be distributed to points. Unknown day/cap
must fail closed; this is never an alert payload.
"""
from datetime import timedelta
from . import yandex_collector_contract as c
from .yandex_review_digest import VENDOR_VISIBLE_POINT_DAY_CAP


def visible_cumulative_day(raw,expected_day,lo,hi):
    c.exact(raw,"source_date","visible_selected_date","publication_day_confirmed",
            "source_date_groups_confirmed","complete","all_comments","all_statuses",
            "service_filter","service_options","initial_all_total","repeat_all_total","cumulative")
    day=c.source_date(raw["source_date"],lo,hi)
    if (day!=expected_day or raw["visible_selected_date"]!=day.isoformat()
        or raw["publication_day_confirmed"] is not True or raw["source_date_groups_confirmed"] is not True
        or raw["complete"] is not True or raw["all_comments"] is not True
        or raw["all_statuses"] is not True or raw["service_filter"]!="Все сервисы" or raw["service_options"]!=["Еда","Деливери"]):
        raise ValueError("unverified_count_date_or_filter")
    total=raw["initial_all_total"];repeat=raw["repeat_all_total"]
    # Documented list limit 200 comments. Do not equate exact cap to a
    # complete count, nor invent rating counts from all ratings aggregate.
    if type(total) is not int or type(repeat) is not int or total!=repeat or not 0<=total<VENDOR_VISIBLE_POINT_DAY_CAP:
        raise ValueError("unverified_total")
    cumulative=raw["cumulative"]
    keys=("5","4,5","3,4,5","2,3,4,5","1,2,3,4,5")
    if type(cumulative) is not dict or set(cumulative)!=set(keys):
        raise ValueError("unverified_filter_sequence")
    values=[cumulative[k] for k in keys]
    if any(type(n) is not int or not 0<=n<=total for n in values):
        raise ValueError("invalid_filter_counts")
    if values!=sorted(values) or values[-1]!=total:
        raise ValueError("count_changed_or_incomplete")
    counts={str(r):n-prev for r,n,prev in zip(range(5,0,-1),values,[0]+values[:-1])}
    return {"source_date":day.isoformat(),"complete":True,"count_observed":True,
            "expected_count":total,"ratings":counts}


def build_visible_count_payload(mapping,observation,now):
    c.exact(observation,"source","interface","complete","observed_at","from_date","through_date","points")
    if observation["source"]!="vendor" or observation["interface"]!="authorized_visible_ui" or observation["complete"] is not True:
        raise ValueError("unverified_source")
    keys=c.manifest_keys(mapping)
    today=now.astimezone(c.MOSCOW).date()
    lo=c.source_date(observation["from_date"],today-timedelta(days=31),today-timedelta(days=1))
    hi=c.source_date(observation["through_date"],lo,today-timedelta(days=1))
    if (hi-lo).days>=7:raise ValueError("invalid_date_range")
    expected={lo+timedelta(days=i) for i in range((hi-lo).days+1)}
    points=observation["points"]
    if type(points) is not list or len(points)!=len(keys):raise ValueError("incomplete_coverage")
    normalized=[];scope=[];stamps=[];seen_points=set()
    for p in points:
        c.exact(p,"restaurant_key","source_key","exact_single_point_confirmed","complete","observed_at","days")
        if (type(p["restaurant_key"]) is not str or p["restaurant_key"] not in keys
            or p["source_key"]!=mapping[p["restaurant_key"]] or p["exact_single_point_confirmed"] is not True
            or p["complete"] is not True or type(p["days"]) is not list or len(p["days"])!=len(expected)):
            raise ValueError("incomplete_point")
        if p["restaurant_key"] in seen_points:raise ValueError("duplicate_point")
        seen_points.add(p["restaurant_key"])
        at=c.visible_observation_time(p["observed_at"],now)
        if at>c.visible_observation_time(observation["observed_at"],now):raise ValueError("stale_point")
        stamps.append(at)
        seen=set();days=[]
        for raw in p["days"]:
            day=c.source_date(raw["source_date"],lo,hi)
            if day not in expected or day in seen:raise ValueError("unverified_date")
            seen.add(day);days.append(visible_cumulative_day(raw,day,lo,hi))
        normalized.extend(dict(day,restaurant_key=p["restaurant_key"]) for day in days)
        scope.append({"restaurant_key":p["restaurant_key"],"source_key":p["source_key"],"complete":True,
                      "expected_count":sum(day["expected_count"] for day in days)})
    total=c.validate_count_coverage(scope,mapping,normalized)
    return {"coverage":scope,"snapshot":{"service":"vendor_all","service_scope_version":2,
        "visible_service_filter":"Все сервисы","visible_service_options":["Еда","Деливери"],
        "service_filter_confirmed":True,"complete":True,"all_ratings":True,"expected_count":total,
        "observed_at":min(stamps).isoformat(),"from_date":lo.isoformat(),"through_date":hi.isoformat(),
        "coverage":normalized}}
