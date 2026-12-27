"""Fixture adapter for authorized, visible source observations only.
No network, browser, login, cookies, hidden APIs or permissions bypass.
Raw stable IDs stay in caller memory. No real-source claim: monitor must
establish each asserted observation and complete pagination independently.
"""
from datetime import datetime,date,timedelta
from collections import Counter
import hashlib
import hmac
import re
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit,parse_qsl

MOSCOW=ZoneInfo("Europe/Moscow")
SCOPES={"vendor_reviews":("vendor","reviews"),"maps_reviews":("maps","reviews"),
        "vendor_digest":("vendor","digest"),"vendor_ratings":("vendor","ratings"),
        "maps_ratings":("maps","ratings")}
MAX_ROWS=2000


def exact(value,*names):
    if type(value) is not dict or set(value)!=set(names): raise ValueError("invalid_shape")


def manifest_keys(mapping):
    if type(mapping) is not dict or not 1<=len(mapping)<=200:
        raise ValueError("invalid_coverage")
    if any(type(k) is not str or not k or len(k)>100 or not k.isprintable()
           or type(s) is not str or not s or len(s)>180 or not s.isprintable()
           for k,s in mapping.items()) or len(set(mapping.values()))!=len(mapping):
        raise ValueError("invalid_coverage")
    return set(mapping)


def validate_coverage(coverage,mapping,rows):
    """Server checks the collector's explicit full-source count evidence.
    Count consistency isn't independent proof that source was truly complete.
    """
    keys=manifest_keys(mapping)
    if type(coverage) is not list or type(rows) is not list or len(rows)>MAX_ROWS: raise ValueError("invalid_coverage")
    found={}
    for c in coverage:
        exact(c,"restaurant_key","source_key","complete","expected_count")
        key=c["restaurant_key"]
        n=c["expected_count"]
        if (type(key) is not str or key not in keys or key in found
            or c["source_key"]!=mapping[key] or c["complete"] is not True
            or type(n) is not int or not 0<=n<=MAX_ROWS):
            raise ValueError("invalid_coverage")
        found[key]=n
    if set(found)!=keys: raise ValueError("incomplete_coverage")
    counts=Counter()
    for r in rows:
        if type(r) is not dict or type(r.get("restaurant_key")) is not str or r["restaurant_key"] not in keys:
            raise ValueError("invalid_point")
        counts[r["restaurant_key"]]+=1
    if any(found[k]!=counts[k] for k in keys):raise ValueError("incomplete_coverage")
    return len(rows)


def stable_hash(key,source,source_key,stable_id):
    if type(key) is not bytes or len(key)<32 or source not in ("vendor","maps"):
        raise ValueError("invalid_key")
    if type(stable_id) is not str or not re.fullmatch(r"[A-Za-z0-9._:-]{1,200}",stable_id):
        raise ValueError("unverified_stable_id")
    return hmac.new(key,("\0".join(("wokker-review:v1",source,source_key,stable_id))).encode(),hashlib.sha256).hexdigest()


def source_date(value,lo,hi):
    if type(value) is not str: raise ValueError("unknown_date")
    day=date.fromisoformat(value)
    if day.isoformat()!=value or not lo<=day<=hi: raise ValueError("unknown_date")
    return day


def build_payload(scope,mapping,observation,now,hash_key=None):
    """Convert explicit visible-UI fixtures. Not a scraper. No guessing
    IDs/dates/ratings, or completeness from page length; every point must
    assert a completed traversal and independent count.
    """
    if scope not in SCOPES or not isinstance(now,datetime) or now.tzinfo is None:
        raise ValueError("invalid_scope")
    source,kind=SCOPES[scope]
    keys=manifest_keys(mapping)
    exact(observation,"source","interface","complete","observed_at","from_date","through_date",
          "all_ratings","service","service_filter_confirmed","points")
    if (observation["source"]!=source or observation["interface"]!="authorized_visible_ui"
        or observation["complete"] is not True or observation["all_ratings"] is not True):
        raise ValueError("source_unverified")
    if kind=="digest" and (observation["service"]!="yandex_eats" or observation["service_filter_confirmed"] is not True):
        raise ValueError("service_unverified")
    stamp=observation["observed_at"]
    if type(stamp) is not str or len(stamp)>40: raise ValueError("unknown_date")
    observed=datetime.fromisoformat(stamp.replace("Z","+00:00"))
    today=now.astimezone(MOSCOW).date()
    if observed.tzinfo is None or observed.astimezone(MOSCOW).date()!=today or not now-timedelta(minutes=10)<=observed<=now+timedelta(seconds=30):
        raise ValueError("unknown_date")
    if kind=="ratings":
        if observation["from_date"]!=today.isoformat() or observation["through_date"]!=today.isoformat():raise ValueError("unknown_date")
        lo=hi=today
    else:
        lo=source_date(observation["from_date"],today-timedelta(days=31),today)
        hi=source_date(observation["through_date"],lo,today)
        if kind=="reviews" and (lo!=today-timedelta(days=2) or hi!=today):raise ValueError("unknown_date")
        if kind=="digest" and (hi>=today or (hi-lo).days>=7):raise ValueError("unknown_date")
    raw=observation["points"]
    if type(raw) is not list or len(raw)!=len(keys):raise ValueError("incomplete_coverage")
    rows=[];coverage=[];day_coverage=[];cards=[];seen=set()
    for point in raw:
        exact(point,"restaurant_key","source_key","complete","pagination_complete","expected_count","rows","days")
        k=point["restaurant_key"];src_key=point["source_key"];entries=point["rows"]
        if (type(k) is not str or k not in keys or src_key!=mapping[k] or point["complete"] is not True
            or point["pagination_complete"] is not True or type(entries) is not list
            or type(point["expected_count"]) is not int or len(entries)!=point["expected_count"]):
            raise ValueError("incomplete_coverage")
        coverage.append({"restaurant_key":k,"source_key":src_key,"complete":True,"expected_count":len(entries)})
        if kind=="ratings":
            if point["days"]!=[] or len(entries)!=1: raise ValueError("incomplete_coverage")
            r=entries[0]
            standard={"status","rating"}
            forecast={"number_of_five_star_reviews","next_user_rating","current_user_rating","needed_confirmed"}
            if type(r) is not dict or set(r) not in (standard,standard|forecast):raise ValueError("invalid_rating")
            if r["status"]=="no_rating_confirmed":
                if r["rating"] is not None or set(r)!=standard:raise ValueError("invalid_rating")
            elif r["status"]!="visible" or type(r["rating"]) is not str or not re.fullmatch(r"(?:[1-4][.,][0-9]|5[.,]0|[1-5])",r["rating"]):
                raise ValueError("invalid_rating")
            out={"restaurant_key":k,"source_key":src_key,"rating":r["rating"]}
            if set(r)==standard|forecast:
                if source!="vendor" or r["needed_confirmed"] is not True:raise ValueError("forecast_unverified")
                if type(r["number_of_five_star_reviews"]) is not int or not 1<=r["number_of_five_star_reviews"]<=1000000:
                    raise ValueError("forecast_unverified")
                for f in ("current_user_rating","next_user_rating"):
                    if type(r[f]) is not str or not re.fullmatch(r"(?:[1-4][.,][0-9]|5[.,]0|[1-5])",r[f]):raise ValueError("forecast_unverified")
                if float(r["next_user_rating"].replace(",","."))<=float(r["current_user_rating"].replace(",",".")):raise ValueError("forecast_unverified")
                out.update({f:r[f] for f in forecast})
            rows.append(out)
            continue
        if kind=="reviews" and point["days"]!=[]:raise ValueError("invalid_shape")
        if kind=="digest":
            if type(point["days"]) is not list:raise ValueError("incomplete_coverage")
            for c in point["days"]:
                exact(c,"source_date","complete","expected_count")
                source_date(c["source_date"],lo,hi)
                if c["complete"] is not True or type(c["expected_count"]) is not int or c["expected_count"]<0:raise ValueError("incomplete_coverage")
                day_coverage.append(dict(c,restaurant_key=k))
        if source=="maps" and kind=="reviews":
            cards.append({"card_id":src_key,"complete":True,"expected_count":len(entries)})
        for r in entries:
            core={"stable_id","stable_id_kind","stable_id_confirmed","source_date","rating"}
            allowed=core if kind=="digest" else core|{"issue"}
            order_fields={"visible_order_number","order_number_confirmed"}
            if type(r) is not dict or set(r) not in ((allowed,allowed|order_fields) if source=="vendor" and kind=="reviews" else (allowed,)):
                raise ValueError("invalid_review")
            if (r["stable_id_kind"]!="visible_review_id" or r["stable_id_confirmed"] is not True
                or type(r["rating"]) is not int or not 1<=r["rating"]<=5):raise ValueError("unverified_review")
            day=source_date(r["source_date"],lo,hi)
            h=stable_hash(hash_key,source,src_key,r["stable_id"])
            if h in seen:raise ValueError("duplicate_review")
            seen.add(h)
            out={"source_hash":h,"source_date":day.isoformat(),"restaurant_key":k,"rating":r["rating"]}
            if kind=="reviews":
                allowed_issues={"details","no_comment"}
                allowed_issues|=({"missing_item","missing_salad","wrong_order","quality","cold","late","packaging","other"} if r["rating"]<=3 else {"suggestion"} if r["rating"]==4 else {"tasty","service","fast","good_order"})
                if type(r["issue"]) is not str or r["issue"] not in allowed_issues:raise ValueError("unverified_issue")
                out["issue"]=r["issue"]
                if source=="maps":out["card_id"]=src_key
                if "visible_order_number" in r:
                    order=r["visible_order_number"]
                    if type(order) is not str or not re.fullmatch(r"[0-9]{6}-[0-9]{7}",order) or r["order_number_confirmed"] is not True:
                        raise ValueError("unverified_order")
                    date(2000+int(order[:2]),int(order[2:4]),int(order[4:6]))
                    out.update({f:r[f] for f in order_fields})
            rows.append(out)
    validate_coverage(coverage,mapping,rows)
    if kind=="ratings":
        snap={"source":source,"complete":True,"expected_count":len(rows),"observed_at":stamp,"rows":rows}
    elif kind=="reviews":
        snap={"complete":True,"unfiltered":True,"expected_count":len(rows),"observed_at":stamp,
            "from_date":lo.isoformat(),"through_date":hi.isoformat(),"reviews":rows}
        if source=="maps":snap["cards"]=cards
    else:
        expected={(k,(lo+timedelta(days=i)).isoformat()) for k in keys for i in range((hi-lo).days+1)}
        found={(c["restaurant_key"],c["source_date"]):c["expected_count"] for c in day_coverage}
        actual=Counter((r["restaurant_key"],r["source_date"]) for r in rows)
        if len(found)!=len(day_coverage) or set(found)!=expected or any(found[p]!=actual[p] for p in expected):
            raise ValueError("incomplete_coverage")
        snap={"service":"yandex_eats","service_filter_confirmed":True,"complete":True,"all_ratings":True,
            "expected_count":len(rows),"observed_at":stamp,"from_date":lo.isoformat(),"through_date":hi.isoformat(),
            "coverage":day_coverage,"reviews":rows}
    return {"coverage":coverage,"snapshot":snap}


# Observed public UI share contract, not an official API specification.
# Unknown shape is rejected until independently confirmed.
_TRACKING=frozenset({"utm_source","utm_medium","utm_campaign","utm_content","utm_term"})

def maps_public_review_id(visible_share_href,org_id):
    """Parse only the user-visible share link; no network or Telegram open.
    Exact org ID derived from trusted mapping, not from link itself.
    """
    if type(org_id) is not str or not re.fullmatch(r"[1-9][0-9]{0,19}",org_id):
        raise ValueError("unverified_org")
    if type(visible_share_href) is not str or not 1<=len(visible_share_href)<=2000 or not visible_share_href.isprintable():
        raise ValueError("unverified_share")
    url=urlsplit(visible_share_href)
    if url.scheme=="https" and url.netloc=="t.me" and url.path=="/share/url" and not url.fragment:
        pairs=parse_qsl(url.query,keep_blank_values=True,strict_parsing=True,max_num_fields=4)
        if len(pairs)!=len({k for k,_ in pairs}) or set(k for k,_ in pairs)-{"url","text"}:
            raise ValueError("unverified_share")
        values=dict(pairs)
        if "url" not in values:raise ValueError("unverified_share")
        url=urlsplit(values["url"])
    if url.scheme!="https" or url.netloc!="yandex.com" or url.path!="/maps/org/"+org_id+"/reviews" or url.fragment:
        raise ValueError("unverified_share")
    pairs=parse_qsl(url.query,keep_blank_values=True,strict_parsing=True,max_num_fields=8)
    if len(pairs)!=len({k for k,_ in pairs}) or set(k for k,_ in pairs)-(_TRACKING|{"reviews[publicId]"}):
        raise ValueError("unverified_share")
    review_id=dict(pairs).get("reviews[publicId]")
    if type(review_id) is not str or not re.fullmatch(r"[a-z0-9]{26}",review_id):
        raise ValueError("unverified_review_id")
    return review_id


def visible_observation_time(value,now):
    if (not isinstance(now,datetime) or now.tzinfo is None or type(value) is not str or len(value)>40):
        raise ValueError("unknown_date")
    at=datetime.fromisoformat(value.replace("Z","+00:00"))
    if (at.tzinfo is None or at.astimezone(MOSCOW).date()!=now.astimezone(MOSCOW).date()
        or not now-timedelta(minutes=10)<=at<=now+timedelta(seconds=30)):
        raise ValueError("stale_point")
    return at


def visible_maps_payload(mapping,observation,now,hash_key):
    """Trusted collector preflight: every captured review's exact public Share
    href, per-card actual observation time, complete coverage/pagination.
    Raw links/IDs never appear in returned payload. No source fetch.
    """
    if not isinstance(now,datetime) or now.tzinfo is None:raise ValueError("unknown_date")
    keys=manifest_keys(mapping)
    exact(observation,"source","interface","complete","observed_at","from_date","through_date",
          "all_ratings","service","service_filter_confirmed","points")
    if observation["source"]!="maps" or observation["interface"]!="authorized_visible_ui" or observation["service"]!="maps":
        raise ValueError("source_unverified")
    completed=visible_observation_time(observation["observed_at"],now)
    if type(observation["points"]) is not list or len(observation["points"])!=len(keys):raise ValueError("incomplete_coverage")
    stamps=[];points=[]
    for p in observation["points"]:
        exact(p,"restaurant_key","source_key","complete","pagination_complete","expected_count","rows","days","observed_at")
        k=p["restaurant_key"]
        if type(k) is not str or k not in keys or p["source_key"]!=mapping[k] or type(p["rows"]) is not list:
            raise ValueError("unverified_org")
        at=visible_observation_time(p["observed_at"],now)
        if at>completed:raise ValueError("stale_card")
        stamps.append(at)
        rows=[]
        for row in p["rows"]:
            exact(row,"visible_share_href","source_date","rating","issue")
            ident=maps_public_review_id(row["visible_share_href"],mapping[k])
            rows.append({"stable_id":ident,"stable_id_kind":"visible_review_id","stable_id_confirmed":True,
                "source_date":row["source_date"],"rating":row["rating"],"issue":row["issue"]})
        points.append({**{f:p[f] for f in p if f not in ("rows","observed_at")},"rows":rows})
    # Earliest card observation, never artificially fresh completion timestamp.
    at=min(stamps)
    obs={**observation,"observed_at":at.isoformat(),"points":points}
    return build_payload("maps_reviews",mapping,obs,now,hash_key)


def visible_vendor_count_payload(mapping,observation,now):
    """No fabricated review IDs: exact visible independent counts per
    restaurant/day/rating, in the explicit Yandex Eats service filter.
    All five counts, including zero, must be independently confirmed.
    """
    keys=manifest_keys(mapping)
    exact(observation,"source","interface","complete","observed_at","from_date","through_date",
          "all_ratings","service","service_filter_confirmed","visible_service_filter","points")
    if (observation["source"]!="vendor" or observation["interface"]!="authorized_visible_ui"
        or observation["complete"] is not True or observation["all_ratings"] is not True
        or observation["service"]!="yandex_eats" or observation["service_filter_confirmed"] is not True
        or observation["visible_service_filter"]!="eda"):
        raise ValueError("service_unverified")
    if not isinstance(now,datetime) or now.tzinfo is None:raise ValueError("unknown_date")
    today=now.astimezone(MOSCOW).date()
    completed=visible_observation_time(observation["observed_at"],now)
    lo=source_date(observation["from_date"],today-timedelta(days=31),today-timedelta(days=1))
    hi=source_date(observation["through_date"],lo,today-timedelta(days=1))
    if (hi-lo).days>=7:raise ValueError("unknown_date")
    points=observation["points"]
    if type(points) is not list or len(points)!=len(keys):raise ValueError("incomplete_coverage")
    scope=[];coverage=[];stamps=[];seen=set()
    expected_days={(lo+timedelta(days=i)).isoformat() for i in range((hi-lo).days+1)}
    for p in points:
        exact(p,"restaurant_key","source_key","complete","observed_at","days")
        k=p["restaurant_key"]
        if type(k) is not str or k not in keys or k in seen or p["source_key"]!=mapping[k] or p["complete"] is not True:
            raise ValueError("incomplete_coverage")
        seen.add(k)
        at=visible_observation_time(p["observed_at"],now)
        if at>completed:raise ValueError("stale_point")
        stamps.append(at)
        if type(p["days"]) is not list or len(p["days"])!=len(expected_days):raise ValueError("incomplete_coverage")
        got=set();count=0
        for day in p["days"]:
            exact(day,"source_date","complete","count_observed","expected_count","ratings")
            dt=day["source_date"]
            if type(dt) is not str or dt not in expected_days or dt in got or day["complete"] is not True or day["count_observed"] is not True:
                raise ValueError("incomplete_coverage")
            got.add(dt)
            ratings=day["ratings"]
            if type(ratings) is not dict or set(ratings)!={"1","2","3","4","5"} or any(type(n) is not int or not 0<=n<=MAX_ROWS for n in ratings.values()):
                raise ValueError("invalid_counts")
            n=day["expected_count"]
            if type(n) is not int or sum(ratings.values())!=n or n>MAX_ROWS:raise ValueError("invalid_counts")
            count+=n
            coverage.append({"restaurant_key":k,"source_date":dt,"complete":True,"count_observed":True,"expected_count":n,"ratings":ratings})
        scope.append({"restaurant_key":k,"source_key":mapping[k],"complete":True,"expected_count":count})
    total=sum(x["expected_count"] for x in scope)
    if total>MAX_ROWS:raise ValueError("snapshot_limit")
    return {"coverage":scope,"snapshot":{"service":"yandex_eats","service_filter_confirmed":True,"complete":True,
        "all_ratings":True,"expected_count":total,"observed_at":min(stamps).isoformat(),
        "from_date":lo.isoformat(),"through_date":hi.isoformat(),"coverage":coverage}}


def visible_vendor_rating_payload(mapping,observation,now,*,required_forecasts=None):
    """Prepare a complete Vendor rating + visible growth forecast for existing ingest.

    The caller must independently verify each restaurant and both Eda/Delivery
    service coverage on the authorized visible UI. This adapter does no collection;
    synthetic fixture success is not source compatibility or permission proof.
    No guessed count, inferred forecast, or fabricated Maps data are accepted.
    """
    keys=manifest_keys(mapping)
    # Legacy fixture contract requires forecast for every point. A report may
    # request an exact subset; extra forecasts are not silently collected.
    forecasts=keys if required_forecasts is None else required_forecasts
    if type(forecasts) not in (set,frozenset) or not forecasts or not forecasts<=keys:
        raise ValueError("invalid_scope")
    exact(observation,"source","interface","complete","observed_at","expected_count",
          "visible_service_filter","service_filter_confirmed","observed_services","points")
    services=observation["observed_services"]
    if (observation["source"]!="vendor" or observation["interface"]!="authorized_visible_ui"
        or observation["complete"] is not True or observation["visible_service_filter"]!="all"
        or observation["service_filter_confirmed"] is not True
        or type(services) is not list or len(services)!=2
        or any(type(v) is not str for v in services) or set(services)!={"eda","delivery"}):
        raise ValueError("service_unverified")
    complete=visible_observation_time(observation["observed_at"],now)
    points=observation["points"]
    if (type(observation["expected_count"]) is not int or observation["expected_count"]!=len(keys)
        or type(points) is not list or len(points)!=len(keys)):
        raise ValueError("incomplete_coverage")
    normalized=[]
    seen=set()
    timestamps=[]
    for point in points:
        base_fields={"restaurant_key","source_key","complete","rating_observed_at","rating"}
        forecast_fields={"forecast_observed_at","current_user_rating","next_user_rating",
                         "number_of_five_star_reviews","needed_confirmed"}
        if type(point) is not dict or type(point.get("restaurant_key")) is not str:
            raise ValueError("incomplete_coverage")
        k=point["restaurant_key"]
        expected=base_fields|forecast_fields if k in forecasts else base_fields
        if set(point)!=expected or point["rating"] is None:
            raise ValueError("incomplete_coverage")
        if (type(k) is not str or k not in keys or k in seen or point["source_key"]!=mapping[k]
            or point["complete"] is not True):
            raise ValueError("incomplete_coverage")
        seen.add(k)
        time_fields=("rating_observed_at","forecast_observed_at") if k in forecasts else ("rating_observed_at",)
        for field in time_fields:
            at=visible_observation_time(point[field],now)
            if at>complete:
                raise ValueError("stale_point")
            timestamps.append(at)
        row={"status":"visible","rating":point["rating"]}
        if k in forecasts:
            row.update({f:point[f] for f in forecast_fields-{"forecast_observed_at"}})
        normalized.append({"restaurant_key":k,"source_key":mapping[k],"complete":True,
                           "pagination_complete":True,"expected_count":1,"rows":[row],"days":[]})
    today=now.astimezone(MOSCOW).date().isoformat()
    # Oldest detail/list timestamp governs freshness of the whole complete snapshot.
    return build_payload("vendor_ratings",mapping,{"source":"vendor","interface":"authorized_visible_ui",
                         "complete":True,"observed_at":min(timestamps).isoformat(),"from_date":today,"through_date":today,
                         "all_ratings":True,"service":"all_delivery","service_filter_confirmed":True,
                         "points":normalized},now)


def validate_count_coverage(coverage,mapping,day_counts):
    """Check all point counts against exact per-day count payload, no dummy review IDs."""
    keys=manifest_keys(mapping)
    if type(day_counts) is not list or type(coverage) is not list:raise ValueError("incomplete_coverage")
    observed=Counter()
    for row in day_counts:
        if type(row) is not dict or type(row.get("restaurant_key")) is not str or row["restaurant_key"] not in keys:
            raise ValueError("invalid_point")
        n=row.get("expected_count")
        if type(n) is not int or not 0<=n<=MAX_ROWS:raise ValueError("invalid_counts")
        observed[row["restaurant_key"]]+=n
    declared={}
    for c in coverage:
        exact(c,"restaurant_key","source_key","complete","expected_count")
        k=c["restaurant_key"];n=c["expected_count"]
        if type(k) is not str or k not in keys or k in declared or c["source_key"]!=mapping[k] or c["complete"] is not True or type(n) is not int or not 0<=n<=MAX_ROWS:
            raise ValueError("incomplete_coverage")
        declared[k]=n
    if set(declared)!=keys or any(declared[k]!=observed[k] for k in keys) or sum(declared.values())>MAX_ROWS:
        raise ValueError("incomplete_coverage")
    return sum(declared.values())


def visible_vendor_all_count_payload(mapping,observation,now):
    """Separate, all-service count-only adapter. No source collection.
    Every point/day must independently evidence actual review-date semantics,
    full pagination, uncapped visible count and all five explicit rank counts.
    Earliest cell timestamp governs freshness; no raw identifiers are accepted.
    """
    from utils import yandex_review_digest as digest
    keys=manifest_keys(mapping)
    exact(observation,"source","interface","complete","observed_at","from_date","through_date",
          "all_ratings","service","service_filter_confirmed","visible_service_filter",
          "visible_service_options","points")
    if (observation["source"]!="vendor" or observation["interface"]!="authorized_visible_ui"
        or observation["complete"] is not True or observation["all_ratings"] is not True
        or observation["service"]!=digest.ALL_SERVICES or observation["service_filter_confirmed"] is not True
        or observation["visible_service_filter"]!="Все сервисы"
        or observation["visible_service_options"]!=["Еда","Деливери"]):
        raise ValueError("service_unverified")
    completed=visible_observation_time(observation["observed_at"],now)
    today=now.astimezone(MOSCOW).date()
    lo=source_date(observation["from_date"],today-timedelta(days=31),today-timedelta(days=1))
    hi=source_date(observation["through_date"],lo,today-timedelta(days=1))
    if (hi-lo).days>=7:raise ValueError("unknown_date")
    expected_days={(lo+timedelta(days=i)).isoformat() for i in range((hi-lo).days+1)}
    points=observation["points"]
    if type(points) is not list or len(points)!=len(keys):raise ValueError("incomplete_coverage")
    scope=[];coverage=[];stamps=[];seen=set()
    for p in points:
        exact(p,"restaurant_key","source_key","complete","days")
        k=p["restaurant_key"]
        if (type(k) is not str or k not in keys or k in seen
            or p["source_key"]!=mapping[k] or p["complete"] is not True):
            raise ValueError("incomplete_coverage")
        if type(p["days"]) is not list or len(p["days"])!=len(expected_days):
            raise ValueError("incomplete_coverage")
        seen.add(k)
        got=set();count=0
        for day in p["days"]:
            exact(day,"source_date","date_semantics","complete","pagination_complete",
                  "count_observed","expected_count","ratings","observed_at")
            dt=day["source_date"]
            if (type(dt) is not str or dt not in expected_days or dt in got
                or day["date_semantics"]!="review_date" or day["complete"] is not True
                or day["pagination_complete"] is not True or day["count_observed"] is not True):
                raise ValueError("incomplete_coverage")
            got.add(dt)
            at=visible_observation_time(day["observed_at"],now)
            if at>completed:raise ValueError("stale_point")
            stamps.append(at)
            n=day["expected_count"]
            ratings=day["ratings"]
            if (type(n) is not int or not 0<=n<digest.VENDOR_VISIBLE_POINT_DAY_CAP
                or type(ratings) is not dict or set(ratings)!={"1","2","3","4","5"}
                or any(type(v) is not int or not 0<=v<=n for v in ratings.values())
                or sum(ratings.values())!=n):
                raise ValueError("invalid_counts")
            count+=n
            coverage.append({"restaurant_key":k,"source_date":dt,"complete":True,"count_observed":True,
                             "expected_count":n,"ratings":dict(ratings)})
        if got!=expected_days:raise ValueError("incomplete_coverage")
        scope.append({"restaurant_key":k,"source_key":mapping[k],"complete":True,"expected_count":count})
    total=validate_count_coverage(scope,mapping,coverage)
    snapshot={"service":digest.ALL_SERVICES,"service_scope_version":2,
              "visible_service_filter":"Все сервисы","visible_service_options":["Еда","Деливери"],
              "service_filter_confirmed":True,"complete":True,"all_ratings":True,
              "expected_count":total,"observed_at":min(stamps).isoformat(),
              "from_date":lo.isoformat(),"through_date":hi.isoformat(),"coverage":coverage}
    # Reuse actual server parser without DB, so fixture and ingest agree.
    digest.parse_complete_snapshot(snapshot,[{"key":k,"name":k} for k in mapping],now)
    return {"coverage":scope,"snapshot":snapshot}
