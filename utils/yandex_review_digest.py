"""Read-only review digest rendering and independent, complete Vendor snapshots.
No source credentials, scraping, notification scheduler, or Telegram access.
"""
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
import re
from zoneinfo import ZoneInfo

MOSCOW = ZoneInfo("Europe/Moscow")
SERVICE = "yandex_eats"
MAX_ROWS = 2000
MAX_POINTS = 200
FONT_DIR = Path(__file__).resolve().parents[1] / "assets/report-fonts"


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
            "expected_count","observed_at","from_date","through_date","coverage","reviews"}
    if (type(body) is not dict or set(body)!=fields or body["service"]!=SERVICE
            or body["service_filter_confirmed"] is not True or body["complete"] is not True
            or body["all_ratings"] is not True):
        raise ValueError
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
    coverage, reviews=body["coverage"],body["reviews"]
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
    today,observed,counts=parse_complete_snapshot(body,points,now)
    start,end=date.fromisoformat(body["from_date"]),date.fromisoformat(body["through_date"])
    cur.execute("""SELECT observed_at FROM wokker_vendor_reviews.daily_snapshot
                   WHERE report_date=%s AND start_date=%s AND end_date=%s FOR UPDATE""",(today,start,end))
    previous=cur.fetchone()
    if previous and observed<=previous["observed_at"]: raise ValueError
    cur.execute("""INSERT INTO wokker_vendor_reviews.daily_snapshot(report_date,start_date,end_date,observed_at)
        VALUES(%s,%s,%s,%s) ON CONFLICT(report_date,start_date,end_date) DO UPDATE SET observed_at=EXCLUDED.observed_at""",
        (today,start,end,observed))
    cur.execute("DELETE FROM wokker_vendor_reviews.daily_counts WHERE report_date=%s AND start_date=%s AND end_date=%s",(today,start,end))
    for (key,day),(low,high,total) in counts.items():
        cur.execute("""INSERT INTO wokker_vendor_reviews.daily_counts
            (report_date,start_date,end_date,restaurant_key,source_date,low_count,high_count,all_count)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",(today,start,end,key,day,low,high,total))
    cur.execute("DELETE FROM wokker_vendor_reviews.daily_snapshot WHERE report_date<%s",
                (today-timedelta(days=31),))
    return {"accepted":True,"report_date":today.isoformat(),"restaurant_days":len(counts),
            "observed_at":observed.isoformat(),"total_reviews":sum(c[2] for c in counts.values())}


def read_overview(cur, scoped_points, now, start_date, end_date):
    """Scheduler already resolves current authorized/active territory points.
    A same-day complete snapshot for at least one scoped point is required.
    """
    today,days=days_for(now,start_date,end_date)
    keys=point_map(scoped_points)
    cur.execute("""SELECT observed_at FROM wokker_vendor_reviews.daily_snapshot
                   WHERE report_date=%s AND start_date=%s AND end_date=%s""",(today,start_date,end_date))
    evidence=cur.fetchone()
    if not evidence or evidence["observed_at"].astimezone(MOSCOW).date()!=today: return None
    cur.execute("""SELECT restaurant_key,source_date,low_count,high_count,all_count
        FROM wokker_vendor_reviews.daily_counts
        WHERE report_date=%s AND start_date=%s AND end_date=%s AND restaurant_key=ANY(%s::text[])""",(today,start_date,end_date,list(keys)))
    entries={}
    for r in cur.fetchall():
        k,day,low,high,total=(r[f] for f in ("restaurant_key","source_date","low_count","high_count","all_count"))
        if k not in keys or day not in days or any(type(n) is not int or n<0 for n in (low,high,total)) or low+high>total:
            raise ValueError
        entries[k,day]=(low,high)
    if not entries: return None
    rows=[(keys[k],tuple(entries.get((k,day)) for day in days)) for k in keys]
    totals=[]
    for day in days:
        values=[entries[k,day] for k in keys if (k,day) in entries]
        totals.append((sum(x[0] for x in values),sum(x[1] for x in values),len(values),len(keys)))
    return {"days":days,"rows":rows,"totals":tuple(totals),"observed_at":evidence["observed_at"]}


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
    height=212+row_h*(count+1)+80
    image=Image.new("RGB",(width,height),"white")
    d=ImageDraw.Draw(image)
    d.text((32,24),"Яндекс Еда · отзывы",font=large,fill="#20252a")
    d.text((32,78),"1–3 ★ — жалобы   ·   5 ★ — хорошие отзывы",font=regular,fill="#565d66")
    d.text((32,125),"Ресторан",font=bold,fill="#222")
    for j,day in enumerate(data["days"]):
        x=454+j*216
        d.text((x+100,130),day.strftime("%d.%m.%Y"),font=bold,fill="#222",anchor="mm")
        for i,(label,color) in enumerate((("1–3","#c32b3f"),("5","#12734b"))):
            d.text((x+55+i*108,177),label,font=small,fill=color,anchor="mm")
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
        y=207+i*row_h
        if i%2==0: d.rectangle((24,y,width-24,y+row_h),fill="#f7f8fa")
        d.text((36,y+32),fit_name(name),font=regular,fill="#222",anchor="lm")
        for j,value in enumerate(values):
            cell(y,j,*(value or ("—","—")))
    y=207+count*row_h
    d.rectangle((24,y,width-24,y+row_h),fill="#eceff2")
    d.text((36,y+32),"Итого по выбранной территории",font=small,fill="#222",anchor="lm")
    partial=[]
    for j,(lo,hi,n,total) in enumerate(data["totals"]):
        cell(y,j,("≥"+str(lo) if n<total and n else lo) if n else "—",
                 ("≥"+str(hi) if n<total and n else hi) if n else "—")
        if n<total: partial.append(f'{data["days"][j]:%d.%m}: {n}/{total}')
    d.text((32,y+row_h+15),"— нет подтверждённых данных; ≥ частичный итог" if partial else "0 — подтверждено полным снимком",font=small,fill="#666")
    if partial: d.text((32,y+row_h+44),"Покрытие: "+", ".join(partial),font=small,fill="#666")
    buf=BytesIO()
    image.save(buf,format="PNG",optimize=False)
    return buf.getvalue()
