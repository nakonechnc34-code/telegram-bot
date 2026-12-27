"""Offline preflight for the selected six-point WOKKER Vendor report.
Does not read the upstream source or send any HTTP, Telegram or DB requests.
Inputs must be independent, actually observed, authorized visible UI evidence.
"""
import argparse
import csv
import io
from datetime import datetime, timedelta, timezone
import json
import os
import re
from pathlib import Path
import sys
import tempfile

# Direct script entry and Python module invocation from repository root.
if __package__ in (None, ""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from utils import yandex_collector_contract as c

TERRITORY=frozenset({"cdm","erevan_plaza","kuzminki_mall","moskva_city","okeaniya","shchelkovskaya"})
NETWORK=TERRITORY|frozenset({"belyaevo","mega_himki","mega_teplyy_stan","metropolis","polkovaya","shuka","tsvetnoy","vernadka"})
PERIODS={0:3,2:2,4:2}
MAX_INPUT_BYTES=500000


def unique_pairs(items):
    result={}
    for k,v in items:
        if k in result:raise ValueError("duplicate_json_key")
        result[k]=v
    return result


def read_json(path):
    with open(path,"rb") as f:
        raw=f.read(MAX_INPUT_BYTES+1)
    if len(raw)>MAX_INPUT_BYTES:raise ValueError("input_limit")
    return json.loads(raw,object_pairs_hook=unique_pairs,
                      parse_constant=lambda _v: (_ for _ in ()).throw(ValueError("invalid_json")))


# An operator worksheet, NOT a provider export format or browser scraper.
# Each row must explicitly assert only facts verified in the permitted UI.
COMMON=("source","interface","complete","service_filter_confirmed","visible_service_filter")
DIGEST_COLUMNS=COMMON+("service","visible_service_options","all_ratings","restaurant_key","source_key",
    "source_date","date_semantics","pagination_complete","count_observed","observed_at",
    "expected_count","1","2","3","4","5")
RATING_COLUMNS=COMMON+("observed_services","restaurant_key","source_key","rating_observed_at","rating",
    "forecast_observed_at","current_user_rating","next_user_rating","number_of_five_star_reviews","needed_confirmed")


def worksheet_rows(kind,text):
    if type(text) is not str or len(text.encode("utf-8"))>MAX_INPUT_BYTES:raise ValueError("input_limit")
    columns=DIGEST_COLUMNS if kind=="digest" else RATING_COLUMNS if kind=="ratings" else None
    if columns is None:raise ValueError("invalid_scope")
    reader=csv.reader(io.StringIO(text,newline=""),delimiter="\t",strict=True)
    if tuple(next(reader,()))!=columns:raise ValueError("invalid_worksheet_header")
    rows=[]
    for values in reader:
        if (len(values)!=len(columns) or any(v and (v!=v.strip() or not v.isprintable()) for v in values)):
            raise ValueError("invalid_worksheet_row")
        rows.append(dict(zip(columns,values)))
        if len(rows)>(42 if kind=="digest" else 14):raise ValueError("incomplete_coverage")
    if not rows:raise ValueError("incomplete_coverage")
    return rows


def confirmed(value):
    if value!="true":raise ValueError("unverified_worksheet")
    return True


def whole(value):
    if not re.fullmatch(r"0|[1-9][0-9]{0,6}",value):raise ValueError("invalid_counts")
    return int(value)


def worksheet_time(value,now):
    at=c.visible_observation_time(value,now)
    # A manually supplied worksheet has no independent clock-skew proof.
    # Do not let a future row manufacture a future completion timestamp.
    if at>now:raise ValueError("stale_point")
    return at


def worksheet_capture(kind,text,now):
    """Translate explicitly attested rows into the existing preflight format.

    No default timestamps/ratings/counts, no inferred service permission or
    scope. The existing prepare()/server validators still decide completeness.
    """
    rows=worksheet_rows(kind,text)
    times=[]
    groups={}
    points=[]
    for row in rows:
        if row["source"]!="vendor" or row["interface"]!="authorized_visible_ui":raise ValueError("service_unverified")
        confirmed(row["complete"]);confirmed(row["service_filter_confirmed"])
        k=row["restaurant_key"];address=row["source_key"]
        if kind=="digest":
            if (row["service"]!="vendor_all" or row["visible_service_filter"]!="Все сервисы"
                or row["visible_service_options"]!="Еда|Деливери" or row["date_semantics"]!="review_date"):
                raise ValueError("service_unverified")
            confirmed(row["all_ratings"]);confirmed(row["pagination_complete"]);confirmed(row["count_observed"])
            times.append(worksheet_time(row["observed_at"],now))
            group=groups.setdefault(k,{"restaurant_key":k,"source_key":address,"complete":True,"days":[]})
            if group["source_key"]!=address:raise ValueError("invalid_mapping")
            group["days"].append({"source_date":row["source_date"],"date_semantics":row["date_semantics"],
                "complete":True,"pagination_complete":True,"count_observed":True,"observed_at":row["observed_at"],
                "expected_count":whole(row["expected_count"]),"ratings":{n:whole(row[n]) for n in ("1","2","3","4","5")}})
        else:
            if row["visible_service_filter"]!="all" or row["observed_services"]!="eda|delivery":
                raise ValueError("service_unverified")
            times.append(worksheet_time(row["rating_observed_at"],now))
            point={"restaurant_key":k,"source_key":address,"complete":True,
                "rating_observed_at":row["rating_observed_at"],"rating":row["rating"]}
            forecast=("forecast_observed_at","current_user_rating","next_user_rating","number_of_five_star_reviews","needed_confirmed")
            if k in TERRITORY:
                times.append(worksheet_time(row["forecast_observed_at"],now))
                point.update({f:row[f] for f in forecast[:3]})
                point.update(number_of_five_star_reviews=whole(row["number_of_five_star_reviews"]),
                    needed_confirmed=confirmed(row["needed_confirmed"]))
            elif any(row[f] for f in forecast):
                raise ValueError("invalid_scope")
            points.append(point)
    # This is the latest actual row evidence, not the current time. Existing
    # adapters preserve the oldest evidence timestamp for the emitted snapshot.
    common={"source":"vendor","interface":"authorized_visible_ui","complete":True,
        "service_filter_confirmed":True,"observed_at":max(times).isoformat()}
    if kind=="digest":
        dates=sorted(r["source_date"] for r in rows)
        return common|{"service":"vendor_all","all_ratings":True,"visible_service_filter":"Все сервисы",
            "visible_service_options":["Еда","Деливери"],"from_date":dates[0],"through_date":dates[-1],
            "points":list(groups.values())}
    return common|{"visible_service_filter":"all","observed_services":["eda","delivery"],
        "expected_count":len(points),"points":points}


def read_worksheet(path):
    with open(path,"rb") as f:raw=f.read(MAX_INPUT_BYTES+1)
    if len(raw)>MAX_INPUT_BYTES:raise ValueError("input_limit")
    return raw.decode("utf-8-sig")


# Operator transcription of the observed visible rating panel, not a browser scraper.
# The list selector «Все доставки» cannot prove Еда+Деливери equivalence.
# Independent source/owner evidence must be verified before setting this gate.
PANEL_OVERALL_BASIS="Основан на оценках пользователей и кол-ве отмен на стороне ресторана"
PANEL_USER_BASIS="На основе 200 последних оценок. Чем новее оценка, тем больше она влияет на рейтинг"
PANEL_RATING=r"(?:[1-4][.,][0-9]|5[.,]0|[1-5])"
PANEL_FORECAST=re.compile(r"Еще ([1-9][0-9]{0,5}) (пятёрка|пятёрки|пятёрок), и оценка пользователя вырастет до ("+PANEL_RATING+r")")


def panel_rating(value):
    if type(value) is not str or re.fullmatch(PANEL_RATING,value) is None:
        raise ValueError("unverified_panel_rating")
    value=value.replace(",",".")
    return value if "." in value else value+".0"


def panel_label_rating(value,label):
    if type(value) is not str or not value.startswith(label+" "):
        raise ValueError("unverified_panel_label")
    return panel_rating(value[len(label)+1:])


def panel_forecast(text):
    if type(text) is not str or len(text)>160:
        raise ValueError("forecast_unverified")
    match=PANEL_FORECAST.fullmatch(text)
    if not match:
        raise ValueError("forecast_unverified")
    n=int(match[1]); last=n%10; teen=11<=n%100<=14
    word="пятёрок" if teen or last==0 or last>=5 else "пятёрка" if last==1 else "пятёрки"
    if match[2]!=word:
        raise ValueError("forecast_unverified")
    return n,panel_rating(match[3])


def panel_capture(mapping,evidence,now):
    """Strictly convert separately verified operator-visible text to preflight.

    No provider link/ID, order or guest data in input or output. A list rating
    is the overall composite; the detail's forecast changes USER rating, not
    the composite. Require exact matched visible list→detail navigation; the
    detail alone lacks restaurant address. Never derive service semantics from
    the «Все доставки» selector and never submit disconnected rows.
    """
    if c.manifest_keys(mapping)!=NETWORK:raise ValueError("invalid_scope")
    c.exact(evidence,"source","interface","service_filter_confirmed","observed_services","list_heading",
        "list_filter","enabled_heading","disabled_heading","expanded_visible","list_observed_at",
        "excluded_statuses","rows")
    if (evidence["source"]!="vendor" or evidence["interface"]!="authorized_visible_ui"
        or evidence["service_filter_confirmed"] is not True
        or evidence["observed_services"] not in (["eda","delivery"],["delivery","eda"])
        or evidence["list_heading"]!="15 ресторанов" or evidence["list_filter"]!="Все доставки"
        or evidence["enabled_heading"]!="Включены" or evidence["disabled_heading"]!="Отключены"
        or evidence["expanded_visible"] is not True or evidence["excluded_statuses"]!=["Отключён"]
        or type(evidence["rows"]) is not list or len(evidence["rows"])!=14):
        raise ValueError("unverified_panel_scope")
    list_time=worksheet_time(evidence["list_observed_at"],now)
    stamps=[list_time]; points=[]; seen=set()
    for row in evidence["rows"]:
        if type(row) is not dict or type(row.get("restaurant_key")) is not str:
            raise ValueError("unverified_panel_row")
        k=row["restaurant_key"]
        expected={"restaurant_key","source_key","status_text","rating_text"}
        if k in TERRITORY:expected.add("detail")
        if set(row)!=expected or k not in mapping or k in seen or row["source_key"]!=mapping[k] or row["status_text"]!="Подключён":
            raise ValueError("unverified_panel_row")
        seen.add(k);rating=panel_rating(row["rating_text"])
        point=dict(restaurant_key=k,source_key=mapping[k],complete=True,
                   rating_observed_at=list_time.isoformat(),rating=rating)
        if k in TERRITORY:
            detail=row["detail"]
            c.exact(detail,"navigation_verified","observed_at","overall_rating_text","overall_basis_text",
                "user_rating_text","cancel_rating_text","user_detail_text","user_basis_text","forecast_text")
            if (detail["navigation_verified"] is not True or detail["overall_basis_text"]!=PANEL_OVERALL_BASIS
                or detail["user_basis_text"]!=PANEL_USER_BASIS or panel_rating(detail["overall_rating_text"])!=rating):
                raise ValueError("unverified_panel_detail")
            current=panel_label_rating(detail["user_rating_text"],"Оценка пользователей")
            if current!=panel_label_rating(detail["user_detail_text"],"Оценка пользователей:"):
                raise ValueError("unverified_panel_detail")
            panel_label_rating(detail["cancel_rating_text"],"Рейтинг отмен")
            n,next_rating=panel_forecast(detail["forecast_text"])
            if float(next_rating)<=float(current):raise ValueError("forecast_unverified")
            stamp=worksheet_time(detail["observed_at"],now)
            if stamp<list_time:raise ValueError("stale_point")
            stamps.append(stamp)
            point.update(forecast_observed_at=stamp.isoformat(),current_user_rating=current,
                number_of_five_star_reviews=n,next_user_rating=next_rating,needed_confirmed=True)
        points.append(point)
    if seen!=NETWORK:raise ValueError("unverified_panel_scope")
    return dict(source="vendor",interface="authorized_visible_ui",complete=True,service_filter_confirmed=True,
        observed_at=max(stamps).isoformat(),visible_service_filter="all",observed_services=["eda","delivery"],
        expected_count=14,points=points)


def prepare(kind,mapping,observation,now):
    if c.manifest_keys(mapping)!=NETWORK:raise ValueError("invalid_network_scope")
    if any(v!=v.strip() or len(v)<5 or any(x in v for x in ("@","http:","https:","<",">"))
           for v in mapping.values()):
        raise ValueError("invalid_mapping")
    # Date is captured from clock; user input cannot manufacture a different report date.
    if not isinstance(now,datetime) or now.tzinfo is None:raise ValueError("unknown_date")
    today=now.astimezone(c.MOSCOW).date()
    if today.weekday() not in PERIODS:raise ValueError("not_report_day")
    if kind=="digest":
        lo=(today-timedelta(days=PERIODS[today.weekday()])).isoformat()
        hi=(today-timedelta(days=1)).isoformat()
        if type(observation) is not dict or observation.get("from_date")!=lo or observation.get("through_date")!=hi:
            raise ValueError("incorrect_report_period")
        return c.visible_vendor_all_count_payload(mapping,observation,now)
    if kind=="ratings":
        return c.visible_vendor_rating_payload(mapping,observation,now,required_forecasts=TERRITORY)
    raise ValueError("invalid_scope")


def main(argv=None,*,now=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind",choices=("digest","ratings"))
    cli.add_argument("--mapping",required=True,type=Path,help="Owner-confirmed exact 14 vendor source-address mapping")
    cli.add_argument("--capture",required=True,type=Path,help="Authorized visible UI observation evidence, no personal data")
    cli.add_argument("--capture-format",choices=("json","tsv","rating-panel"),default="json",help="Canonical JSON, operator TSV, or verified visible rating-panel transcription; not a provider export")
    cli.add_argument("--output",required=True,type=Path,help="New local JSON file; existing files are never overwritten")
    cli.add_argument("--collector-envelope",action="store_true",help="Optional existing scoped collector input instead of owner UI snapshot")
    args=cli.parse_args(argv)
    try:
        stamp=now if now is not None else datetime.now(timezone.utc)
        mapping=read_json(args.mapping)
        if args.capture_format=="rating-panel":
            if args.kind!="ratings":raise ValueError("invalid_scope")
            observation=panel_capture(mapping,read_json(args.capture),stamp)
        else:
            observation=(read_json(args.capture) if args.capture_format=="json" else
                worksheet_capture(args.kind,read_worksheet(args.capture),stamp))
        payload=prepare(args.kind,mapping,observation,stamp)
        # Never output an empty or partially validated file. Never overwrite.
        data=(json.dumps(payload if args.collector_envelope else payload["snapshot"],
                         ensure_ascii=False,allow_nan=False,indent=2)+"\n").encode()
        with tempfile.NamedTemporaryFile(dir=args.output.parent,prefix=".vendor-preflight-",delete=False) as file:
            temporary=Path(file.name)
            try:
                file.write(data);file.flush();os.fsync(file.fileno())
                file.close()
                # Link an already complete file, exclusively: unlike replace(),
                # this fails if anyone has meanwhile created the destination.
                os.link(temporary,args.output)
            finally:
                temporary.unlink(missing_ok=True)
    except (ValueError,TypeError,KeyError,AttributeError,OSError,RecursionError,csv.Error):
        print("Снимок не подготовлен: проверьте реальную полноту, фильтр, даты, свежесть, сопоставление и путь вывода.",file=sys.stderr)
        return 2
    print(f"Готов локальный снимок: {len(payload['coverage'])} точек, {payload['snapshot']['expected_count']} записей. Ничего не отправлено.")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
