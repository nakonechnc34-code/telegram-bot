"""Read-only review digest rendering and independent, complete Vendor snapshots.
No source credentials, scraping, notification scheduler, or Telegram access.
"""
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
import re
import os
from zoneinfo import ZoneInfo

MOSCOW = ZoneInfo("Europe/Moscow")
SERVICE = "yandex_eats"
ALL_SERVICES = "vendor_all"
ALL_FLAG = "WOKKER_VENDOR_ALL_SERVICE_DIGEST"

def selected_service():
    return ALL_SERVICES if os.getenv(ALL_FLAG)=="1" else SERVICE

def _tables(service):
    if service==SERVICE:return "wokker_vendor_reviews.daily_snapshot","wokker_vendor_reviews.daily_counts"
    if service==ALL_SERVICES:return "wokker_vendor_reviews.daily_snapshot_all","wokker_vendor_reviews.daily_counts_all"
    raise ValueError("unverified_service")

MAX_ROWS = 2000
# Exact source list cap is not proof of complete point/day coverage.
VENDOR_VISIBLE_POINT_DAY_CAP = 200
MAX_POINTS = 200
FONT_DIR = Path(__file__).resolve().parents[1] / "assets/report-fonts"
WEEKDAYS=("Понедельник","Вторник","Среда","Четверг","Пятница","Суббота","Воскресенье")
# TK RF Art.112 federal non-working public holidays. Transfer days are
# weekends, not statutory holidays; do not infer them from weekdays.
FEDERAL_HOLIDAYS=frozenset({(1,i) for i in range(1,9)} | {(2,23),(3,8),(5,1),(5,9),(6,12),(11,4)})
def day_header(day):
    weekday=WEEKDAYS[day.weekday()]
    if (day.month,day.day) in FEDERAL_HOLIDAYS:
        return weekday,"#b52235","#fff1f2"
    if day.weekday()>=5:
        return weekday,"#2257a4","#eff5ff"
    return weekday,"#26303b","#f7f8fa"


def days_for(now,start_date=None,end_date=None):
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError
    today = now.astimezone(MOSCOW).date()
    if start_date is None and end_date is None:
        start_date,end_date=today-timedelta(days=3),today-timedelta(days=1)
    if type(start_date) is not date or type(end_date) is not date:
        raise ValueError
    span=(end_date-start_date).days+1
    if not 1<=span<=7 or end_date>=today or start_date<today-timedelta(days=31):
        raise ValueError
    return today, tuple(start_date+timedelta(days=i) for i in range(span))


def point_map(points):
    if not isinstance(points, (list, tuple)) or not 1 <= len(points) <= MAX_POINTS:
        raise ValueError
    result = {}
    for p in points:
        key, name = p["key"], p["name"]
        if (type(key) is not str or not key or len(key)>100 or not key.isprintable()
            or key!=key.strip() or key in result or type(name) is not str
            or not name.strip() or len(name)>200 or not name.isprintable()):
            raise ValueError
        result[key] = name
    return result


def confirmed_day(value, days):
    if type(value) is not str: raise ValueError
    day = date.fromisoformat(value)
    if day.isoformat() != value or day not in days: raise ValueError
    return day


def parse_complete_snapshot(body, points, now):
    """Coverage must describe every active restaurant × every finished day.
    Completeness is asserted after checking the actual visible service filter,
    pagination/counts. Reject any incomplete/unknown scope, not zeros.
    """
    fields={"service","service_filter_confirmed","complete","all_ratings",
            "expected_count","observed_at","from_date","through_date","coverage"}
    if type(body) is not dict:raise ValueError
    service=body.get("service")
    if service==SERVICE:
        if set(body) not in (fields,fields|{"reviews"}):raise ValueError
    elif service==ALL_SERVICES:
        if (set(body)!=fields|{"service_scope_version","visible_service_filter","visible_service_options"}
            or type(body["service_scope_version"]) is not int or body["service_scope_version"]!=2
            or body["visible_service_filter"]!="Все сервисы" or body["visible_service_options"]!=["Еда","Деливери"]):raise ValueError
    else:raise ValueError
    if (body["service_filter_confirmed"] is not True or body["complete"] is not True
            or body["all_ratings"] is not True):raise ValueError
    if type(body["from_date"]) is not str or type(body["through_date"]) is not str: raise ValueError
    today, days = days_for(now,date.fromisoformat(body["from_date"]),date.fromisoformat(body["through_date"]))
    keys = point_map(points)
    if body["from_date"]!=days[0].isoformat() or body["through_date"]!=days[-1].isoformat():
        raise ValueError
    stamp=body["observed_at"]
    if type(stamp) is not str or len(stamp)>40: raise ValueError
    observed=datetime.fromisoformat(stamp.replace("Z","+00:00"))
    if (observed.tzinfo is None or observed.astimezone(MOSCOW).date()!=today
            or not now-timedelta(minutes=10)<=observed<=now+timedelta(seconds=30)):
        raise ValueError
    coverage=body["coverage"]
    if "reviews" not in body:
        # Count-only source mode: exact independent visible counts for all
        # five ratings and entire point/day coverage. No fabricated IDs.
        expected=body["expected_count"]
        if type(coverage) is not list or type(expected) is not int or not 0<=expected<=MAX_ROWS:
            raise ValueError
        counted={}
        required={(key,day) for key in keys for day in days}
        for c in coverage:
            if (type(c) is not dict or set(c)!={"restaurant_key","source_date","complete","count_observed","expected_count","ratings"}
                or c["complete"] is not True or c["count_observed"] is not True):
                raise ValueError
            key=c["restaurant_key"];day=confirmed_day(c["source_date"],days);cnt=c["expected_count"];ratings=c["ratings"]
            if (type(key) is not str or key not in keys or (key,day) in counted
                or type(cnt) is not int or not 0<=cnt<=MAX_ROWS
                or (service==ALL_SERVICES and cnt>=VENDOR_VISIBLE_POINT_DAY_CAP)
                or type(ratings) is not dict or set(ratings)!={"1","2","3","4","5"}
                or any(type(n) is not int or not 0<=n<=MAX_ROWS for n in ratings.values()) or sum(ratings.values())!=cnt):
                raise ValueError
            counted[key,day]=[sum(ratings[k] for k in ("1","2","3")),ratings["5"],cnt]
        if set(counted)!=required or sum(c[2] for c in counted.values())!=expected:raise ValueError
        return today,observed,counted
    reviews=body["reviews"]
    if type(coverage) is not list or type(reviews) is not list or len(reviews)>MAX_ROWS:
        raise ValueError
    expected=body["expected_count"]
    if type(expected) is not int or expected!=len(reviews): raise ValueError
    declared={}
    for c in coverage:
        if type(c) is not dict or set(c)!={"restaurant_key","source_date","complete","expected_count"} or c["complete"] is not True:
            raise ValueError
        key=c["restaurant_key"]
        day=confirmed_day(c["source_date"],days)
        cnt=c["expected_count"]
        if (type(key) is not str or key not in keys or (key,day) in declared
                or type(cnt) is not int or not 0<=cnt<=MAX_ROWS):
            raise ValueError
        declared[key,day]=cnt
    required={(key,day) for key in keys for day in days}
    if set(declared)!=required or sum(declared.values())!=expected: raise ValueError
    counted={pair:[0,0,0] for pair in declared}
    seen=set()
    for r in reviews:
        if type(r) is not dict or set(r)!={"source_hash","source_date","restaurant_key","rating"}:
            raise ValueError
        h,k,rate=r["source_hash"],r["restaurant_key"],r["rating"]
        day=confirmed_day(r["source_date"],days)
        if (type(h) is not str or not re.fullmatch(r"[0-9a-f]{64}",h) or h in seen
                or type(k) is not str or k not in keys or type(rate) is not int or not 1<=rate<=5):
            raise ValueError
        seen.add(h)
        counts=counted[k,day]
        counts[0]+=int(rate<=3)
        counts[1]+=int(rate==5)
        counts[2]+=1
    if any(counted[p][2]!=cnt for p,cnt in declared.items()): raise ValueError
    return today,observed,counted


def replace_snapshot(cur, body, points, now):
    """Caller owns same transaction, owner authorization and advisory lock.
    Only counts retained, never source hashes or individual review records.
    """
    if type(body) is not dict or body.get("service")!=selected_service():raise ValueError("unverified_service")
    snapshot_table,counts_table=_tables(body["service"])
    today,observed,counts=parse_complete_snapshot(body,points,now)
    start,end=date.fromisoformat(body["from_date"]),date.fromisoformat(body["through_date"])
    cur.execute(f"""SELECT observed_at FROM {snapshot_table}
                   WHERE report_date=%s AND start_date=%s AND end_date=%s FOR UPDATE""",(today,start,end))
    previous=cur.fetchone()
    if previous and observed<=previous["observed_at"]: raise ValueError
    cur.execute(f"""INSERT INTO {snapshot_table}(report_date,start_date,end_date,observed_at)
        VALUES(%s,%s,%s,%s) ON CONFLICT(report_date,start_date,end_date) DO UPDATE SET observed_at=EXCLUDED.observed_at""",
        (today,start,end,observed))
    cur.execute(f"DELETE FROM {counts_table} WHERE report_date=%s AND start_date=%s AND end_date=%s",(today,start,end))
    for (key,day),(low,high,total) in counts.items():
        cur.execute(f"""INSERT INTO {counts_table}
            (report_date,start_date,end_date,restaurant_key,source_date,low_count,high_count,all_count)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",(today,start,end,key,day,low,high,total))
    cur.execute(f"DELETE FROM {snapshot_table} WHERE report_date<%s",
                (today-timedelta(days=31),))
    return {"accepted":True,"report_date":today.isoformat(),"restaurant_days":len(counts),
            "observed_at":observed.isoformat(),"total_reviews":sum(c[2] for c in counts.values())}


def read_overview(cur, scoped_points, now, start_date, end_date, *, all_points=None):
    """Scheduler already resolves current authorized/active territory points.
    A same-day complete snapshot for at least one scoped point is required.
    """
    today,days=days_for(now,start_date,end_date)
    service=selected_service();snapshot_table,counts_table=_tables(service)
    keys=point_map(scoped_points)
    # Opt-in exact network evidence for the selected all-service schedule.
    # Do not silently substitute the legacy Eats-only table.
    required=point_map(all_points) if all_points is not None else keys
    if all_points is not None and (service!=ALL_SERVICES or not set(keys)<=set(required)):
        return None
    if all_points is not None:
        cur.execute("SELECT to_regclass(%s) IS NOT NULL AND to_regclass(%s) IS NOT NULL AS ready",(snapshot_table,counts_table))
        if not cur.fetchone()["ready"]:return None
    cur.execute(f"""SELECT observed_at FROM {snapshot_table}
                   WHERE report_date=%s AND start_date=%s AND end_date=%s""",(today,start_date,end_date))
    evidence=cur.fetchone()
    if not evidence or evidence["observed_at"].astimezone(MOSCOW).date()!=today: return None
    # For exact network coverage, do not hide unexpected keys with ANY.
    query=f"""SELECT restaurant_key,source_date,low_count,high_count,all_count
        FROM {counts_table}
        WHERE report_date=%s AND start_date=%s AND end_date=%s"""
    if all_points is None:
        cur.execute(query+" AND restaurant_key=ANY(%s::text[])",(today,start_date,end_date,list(keys)))
    else:
        cur.execute(query+" LIMIT %s",(today,start_date,end_date,len(required)*len(days)+1))
    entries={}
    for r in cur.fetchall():
        k,day,low,high,total=(r[f] for f in ("restaurant_key","source_date","low_count","high_count","all_count"))
        if all_points is not None and k not in required:
            return None
        if k not in required or day not in days or (k,day) in entries or any(type(n) is not int or n<0 for n in (low,high,total)) or low+high>total:
            raise ValueError
        # Older imports before this check may contain a capped total.
        # Do not render it as a confirmed zero or partial/complete count.
        if service==ALL_SERVICES and total>=VENDOR_VISIBLE_POINT_DAY_CAP:
            return None
        entries[k,day]=(low,high)
    if not entries: return None
    if all_points is not None and (evidence["observed_at"]>now or set(entries)!={(k,d) for k in required for d in days}):
        return None
    rows=[(keys[k],tuple(entries.get((k,day)) for day in days)) for k in keys]
    totals=[]
    for day in days:
        values=[entries[k,day] for k in keys if (k,day) in entries]
        totals.append((sum(x[0] for x in values),sum(x[1] for x in values),len(values),len(keys)))
    return {"days":days,"rows":rows,"totals":tuple(totals),"observed_at":evidence["observed_at"],"service":service}


def overview_png(cur, scoped_points, now, start_date, end_date):
    data=read_overview(cur,scoped_points,now,start_date,end_date)
    return render_png(data) if data else None


def render_png(data):
    """Render text on an original canvas only (never open external images)."""
    from PIL import Image,ImageDraw,ImageFont
    regular=ImageFont.truetype(str(FONT_DIR/"NotoSans-Regular.ttf"),24)
    bold=ImageFont.truetype(str(FONT_DIR/"NotoSans-Bold.ttf"),24)
    large=ImageFont.truetype(str(FONT_DIR/"NotoSans-Bold.ttf"),32)
    small=ImageFont.truetype(str(FONT_DIR/"NotoSans-Regular.ttf"),20)
    width=474+216*len(data['days'])
    row_h=64
    count=len(data["rows"])
    if not 1<=count<=60: raise ValueError
    height=244+row_h*(count+1)+80
    image=Image.new("RGB",(width,height),"white")
    d=ImageDraw.Draw(image)
    title="Яндекс Еда и Деливери · отзывы" if data.get("service")==ALL_SERVICES else "Яндекс Еда · отзывы"
    d.text((32,24),title,font=large,fill="#20252a")
    d.text((32,78),f'{data["days"][0]:%d.%m.%Y} — {data["days"][-1]:%d.%m.%Y}',font=regular,fill="#565d66")
    d.rectangle((24,117,454,239),fill="#f7f8fa")
    d.text((36,178),"Ресторан",font=bold,fill="#222",anchor="lm")
    for j,day in enumerate(data["days"]):
        x=454+j*216
        weekday,color,bg=day_header(day)
        d.rectangle((x,117,x+216,193),fill=bg)
        d.text((x+108,140),day.strftime("%d.%m.%Y"),font=bold,fill=color,anchor="mm")
        d.text((x+108,172),weekday,font=small,fill=color,anchor="mm")
        for i,(label,_color) in enumerate((("1–3","#c32b3f"),("5","#12734b"))):
            d.text((x+55+i*108,215),label,font=small,fill="#47515c",anchor="mm")
    def cell(y,j,low,high):
        x=454+j*216
        for i,(n,color) in enumerate(((low,"#c32b3f"),(high,"#12734b"))):
            d.text((x+55+i*108,y+32),str(n),font=bold,fill=color if n!="—" else "#777",anchor="mm")
    def fit_name(name):
        original=name
        while name and d.textlength(name+("…" if name!=original else ""),font=regular)>390:
            name=name[:-1]
        return name+"…" if name!=original else name
    for i,(name,values) in enumerate(data["rows"]):
        y=239+i*row_h
        d.text((36,y+32),fit_name(name),font=regular,fill="#222",anchor="lm")
        for j,value in enumerate(values):
            cell(y,j,*(value or ("—","—")))
    y=239+count*row_h
    d.rectangle((24,y,width-20,y+row_h),fill="#eef0f2")
    d.text((36,y+32),"Итого по выбранной территории",font=small,fill="#222",anchor="lm")
    partial=False
    for j,(lo,hi,n,total) in enumerate(data["totals"]):
        if 0<n<total:
            # One marker per date, not per number: both shown counts are
            # confirmed lower bounds, never a full result for the territory.
            x=454+j*216
            d.rectangle((x+1,y+1,x+215,y+row_h-1),fill="#fff7e6")
            for i,(value,color) in enumerate(((lo,"#c32b3f"),(hi,"#12734b"))):
                d.text((x+55+i*108,y+19),str(value),font=bold,fill=color,anchor="mm")
            d.text((x+108,y+47),f"Неполно · {n}/{total}",font=small,fill="#805516",anchor="mm")
        else:
            cell(y,j,lo if n else "—",hi if n else "—")
        if n<total: partial=True
    # Hairline grid: neutral separators, no colored rating cells.
    xend=454+216*len(data["days"])
    for yy in (117,193,239,*[239+i*row_h for i in range(1,count+2)]):
        d.line((454 if yy==193 else 24,yy,xend,yy),fill="#d8dde3",width=1)
    for xx in (24,454,*[454+j*216 for j in range(1,len(data["days"])+1)]):
        d.line((xx,117,xx,y+row_h),fill="#d8dde3",width=1)
    for j in range(len(data["days"])):
        xx=454+j*216+108
        d.line((xx,193,xx,y if 0<data["totals"][j][2]<data["totals"][j][3] else y+row_h),fill="#e1e4e8",width=1)
    legend=(( "1–3 — жалобы","#c32b3f"),("5 — хорошие","#12734b"),
            ("Выходные","#2257a4"),("Праздники","#b52235"))
    legend_font=ImageFont.truetype(str(FONT_DIR/"NotoSans-Regular.ttf"),18)
    x=32
    for label,color in legend:
        d.text((x,y+row_h+13),label,font=legend_font,fill=color)
        x+=int(d.textlength(label,font=legend_font))+22
    if partial:
        d.text((32,y+row_h+39),"— нет данных; неполные итоги — минимум, не полный результат",font=legend_font,fill="#666")
    else:
        d.text((32,y+row_h+39),"0 — подтверждено полным снимком",font=legend_font,fill="#666")
    buf=BytesIO()
    image.save(buf,format="PNG",optimize=False)
    return buf.getvalue()
