from datetime import datetime,timezone,timedelta
from pathlib import Path
import copy
import os
from io import BytesIO

import pytest
import psycopg2
from psycopg2.extras import RealDictCursor
from PIL import Image
from utils import yandex_review_digest as d

NOW=datetime(2026,12,24,7,0,tzinfo=timezone.utc)
POINTS=[{"key":"a","name":"Ресторан 1"},{"key":"b","name":"Ресторан 2"}]
DATES=(d.days_for(NOW)[1][0],d.days_for(NOW)[1][-1])
ROOT=Path(__file__).resolve().parents[1]
DSN=os.getenv("VENDOR_REVIEW_TEST_DSN")

def body():
    _,days=d.days_for(NOW)
    coverage=[{"restaurant_key":p["key"],"source_date":day.isoformat(),"complete":True,
        "expected_count":3 if p["key"]=="a" and day==days[0] else 0} for p in POINTS for day in days]
    rows=[{"source_hash":str(i)*64,"source_date":days[0].isoformat(),"restaurant_key":"a","rating":rating}
        for i,rating in enumerate((2,4,5),1)]
    return dict(service="yandex_eats",service_filter_confirmed=True,complete=True,all_ratings=True,
        expected_count=3,observed_at=NOW.isoformat(),from_date=days[0].isoformat(),
        through_date=days[-1].isoformat(),coverage=coverage,reviews=rows)

def test_validate_all_coverage_and_neutral():
    today,stamp,counts=d.parse_complete_snapshot(body(),POINTS,NOW)
    assert str(today)=="2026-12-24"
    assert counts["a",d.days_for(NOW)[1][0]]==[1,1,3]
    assert counts["b",d.days_for(NOW)[1][0]]==[0,0,0]
    for changes in ({"service":"maps"},{"service_filter_confirmed":False},{"all_ratings":False},
                    {"complete":False},{"expected_count":4},{"through_date":"2026-12-24"}):
        with pytest.raises(ValueError): d.parse_complete_snapshot(dict(body(),**changes),POINTS,NOW)

def test_reject_incomplete_edited_or_unverified_rows():
    for edit in (
        lambda b:b["coverage"].pop(),
        lambda b:b["coverage"][0].update(complete=False),
        lambda b:b["coverage"][0].update(expected_count=0),
        lambda b:b["coverage"][0].update(restaurant_key="unknown"),
        lambda b:b["reviews"][0].update(customer="forbidden"),
        lambda b:b["reviews"][0].update(source_hash=b["reviews"][1]["source_hash"]),
        lambda b:b["reviews"][0].update(rating=True),
        lambda b:b["reviews"][0].update(source_date="2026-12-24"),
    ):
        b=body();edit(b)
        with pytest.raises(ValueError): d.parse_complete_snapshot(b,POINTS,NOW)

@pytest.mark.skipif(not DSN,reason="requires isolated PostgreSQL")
def test_complete_snapshots_replace_edits_and_render_scope_only():
    conn=psycopg2.connect(DSN)
    assert conn.info.dbname=="vendor_review_test"
    try:
        with conn,conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("DROP SCHEMA IF EXISTS wokker_vendor_reviews CASCADE; CREATE SCHEMA wokker_vendor_reviews")
            c.execute((ROOT/"docs/sql/wokker-review-daily-digest.sql").read_text())
            assert d.overview_png(c,POINTS,NOW,*DATES) is None
            result=d.replace_snapshot(c,body(),POINTS,NOW)
            assert result["total_reviews"]==3 and result["restaurant_days"]==6
            overview=d.read_overview(c,POINTS,NOW,*DATES)
            assert overview["rows"][0][1][0]==(1,1)
            assert overview["rows"][1][1][0]==(0,0)
            assert overview["totals"][0]==(1,1,2,2)
            assert d.read_overview(c,[POINTS[1]],NOW,*DATES)["totals"][0]==(0,0,1,1)
            changed_scope=POINTS+[{"key":"c","name":"New"}]
            partial=d.read_overview(c,changed_scope,NOW,*DATES)
            assert partial["rows"][2][1]==(None,None,None)
            assert partial["totals"][0]==(1,1,2,3)
            png=d.overview_png(c,changed_scope,NOW,*DATES)
            assert Image.open(BytesIO(png)).format=="PNG"
            revised=body()
            revised["observed_at"]=(NOW+timedelta(minutes=1)).isoformat()
            revised["reviews"][0]["rating"]=5
            d.replace_snapshot(c,revised,POINTS,NOW+timedelta(minutes=1))
            assert d.read_overview(c,POINTS,NOW+timedelta(minutes=1),*DATES)["totals"][0]==(0,2,2,2)
            with pytest.raises(ValueError): d.replace_snapshot(c,body(),POINTS,NOW+timedelta(minutes=2))
            assert d.overview_png(c,POINTS,NOW+timedelta(days=1),*DATES) is None
            c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='wokker_vendor_reviews' AND table_name='daily_counts'")
            assert set(r["column_name"] for r in c.fetchall())=={"report_date","start_date","end_date","restaurant_key","source_date","low_count","high_count","all_count"}
    finally:
        with conn,conn.cursor() as c:c.execute("DROP SCHEMA IF EXISTS wokker_vendor_reviews CASCADE")
        conn.close()


def test_variable_date_ranges():
    day,ds=d.days_for(NOW)
    assert len(d.days_for(NOW,day-timedelta(days=7),day-timedelta(days=1))[1])==7
    assert len(d.days_for(NOW,day-timedelta(days=2),day-timedelta(days=1))[1])==2
    for start,end in ((day-timedelta(days=8),day-timedelta(days=1)),(day,day),(day-timedelta(days=1),day-timedelta(days=2))):
        with pytest.raises(ValueError):d.days_for(NOW,start,end)
    b=body()
    b["from_date"]=ds[1].isoformat()
    b["coverage"]=[r for r in b["coverage"] if r["source_date"]!=ds[0].isoformat()]
    b["reviews"]=[];b["expected_count"]=0
    assert len(d.parse_complete_snapshot(b,POINTS,NOW)[2])==4


def test_calendar_header_priority_and_actual_weekday():
    from datetime import date
    assert d.day_header(date(2026,12,19))[:2]==("Суббота","#2257a4")
    assert d.day_header(date(2026,12,20))[:2]==("Воскресенье","#2257a4")
    assert d.day_header(date(2026,12,21))[:2]==("Понедельник","#26303b")
    assert d.day_header(date(2027,1,2))[:2]==("Суббота","#b52235")
    assert d.day_header(date(2026,11,4))[:2]==("Среда","#b52235")


def test_calendar_transferred_days_and_year_boundary():
    from datetime import date
    gray=("#26303b","#f7f8fa")
    blue=("#2257a4","#eff5ff")
    red=("#b52235","#fff1f2")
    assert d.day_header(date(2026,1,9))==("Пятница",*blue)
    assert d.day_header(date(2026,12,30))==("Среда",*gray)
    assert d.day_header(date(2026,12,31))==("Четверг",*blue)
    january_weekdays=("Пятница","Суббота","Воскресенье","Понедельник",
                      "Вторник","Среда","Четверг","Пятница")
    for day,weekday in enumerate(january_weekdays,1):
        assert d.day_header(date(2027,1,day))==(weekday,*red)
    assert d.day_header(date(2027,1,9))==("Суббота",*blue)
    assert d.day_header(date(2027,1,10))==("Воскресенье",*blue)
    assert d.day_header(date(2027,1,11))==("Понедельник",*gray)
    # The 2026 transfer is not a recurring holiday on 31 December.
    assert d.day_header(date(2027,12,31))==("Пятница",*gray)


def test_render_year_boundary_date_header_colors():
    from datetime import date
    days=tuple(date(2026,12,30)+timedelta(days=i) for i in range(4))
    data={"days":days,"rows":[("Альфа",((0,0),)*4)],
          "totals":((0,0,1,1),)*4,"service":d.ALL_SERVICES}
    image=Image.open(BytesIO(d.render_png(data)))
    assert image.format=="PNG"
    assert [image.getpixel((454+j*216+4,121)) for j in range(len(days))]==[
        (247,248,250),(239,245,255),(255,241,242),(255,241,242)]


def test_aggregate_requires_owner_and_independent_flag(monkeypatch):
    from routes import vendor_reviews as v
    from contextlib import contextmanager
    from unittest.mock import Mock,MagicMock
    c=Mock()
    c.fetchall.return_value=POINTS
    db=MagicMock()
    db.cursor.return_value.__enter__.return_value=c
    @contextmanager
    def pool(): yield db
    actor=Mock(side_effect=PermissionError)
    replace=Mock(return_value={"accepted":True})
    monkeypatch.setattr(v,"get_conn",pool)
    monkeypatch.setattr(v,"actor",actor)
    monkeypatch.setattr(v,"replace_snapshot",replace)
    monkeypatch.delenv("WOKKER_VENDOR_REVIEW_AGGREGATE",raising=False)
    with pytest.raises(PermissionError): v.action("synthetic_session",11,"aggregate",{"snapshot":body()})
    actor.side_effect=None
    with pytest.raises(v.Conflict): v.action("synthetic_session",11,"aggregate",{"snapshot":body()})
    replace.assert_not_called()
    monkeypatch.setenv("WOKKER_VENDOR_REVIEW_AGGREGATE","1")
    monkeypatch.delenv("WOKKER_VENDOR_REVIEW_SEND",raising=False)
    assert v.action("synthetic_session",11,"aggregate",{"snapshot":body()})=={"accepted":True}
    replace.assert_called_once()
    assert replace.call_args.args[2]==POINTS
    # No alert target/binding/dispatch read is needed to store counts.
    assert not any("binding" in str(call.args[0]) for call in c.execute.call_args_list)

@pytest.mark.parametrize("span", (1, 2, 3, 7))
def test_partial_summary_one_date_status_and_unknown_zero(monkeypatch, span):
    from PIL import ImageDraw, ImageFont
    from datetime import date
    f=ImageFont.truetype(str(d.FONT_DIR/"NotoSans-Regular.ttf"),20)
    assert bytes(f.getmask("Н"))!=bytes(f.getmask("\U0010ffff"))
    captured=[]
    original=ImageDraw.ImageDraw.text
    def track(self,xy,text,*args,**kwargs):
        # Record actual rendered coordinates and bounding boxes; all text must
        # stay within even the narrowest one-day report and inside status row.
        box=self.textbbox(xy,text,font=kwargs.get("font"),anchor=kwargs.get("anchor"))
        captured.append((xy,str(text),box))
        return original(self,xy,text,*args,**kwargs)
    monkeypatch.setattr(ImageDraw.ImageDraw,"text",track)
    days=tuple(date(2026,12,18)+timedelta(days=i) for i in range(span))
    av=((0,3),(0,0),None)+(None,)*4
    bv=(None,(0,0),None)+(None,)*4
    totals=((0,3,1,2),(0,0,2,2),(0,0,0,2))+((0,0,0,2),)*4
    data={"days":days,"rows":[("Альфа",av[:span]),("Бета",bv[:span])],
          "totals":totals[:span],"service":d.ALL_SERVICES}
    image=Image.open(BytesIO(d.render_png(data)))
    assert image.format=="PNG"
    assert image.width==474+216*span
    assert all(0<=box[0]<=box[2]<=image.width and 0<=box[1]<=box[3]<=image.height
               for _,_,box in captured)
    y=239+2*64
    labels={(xy,t) for xy,t,_ in captured}
    assert [t for _,t,_ in captured if t.startswith("Неполно")] == ["Неполно · 1/2"]
    assert ((509,y+19),"0") in labels and ((617,y+19),"3") in labels
    assert ((562,y+47),"Неполно · 1/2") in labels
    assert image.getpixel((460,y+2))==(255,247,230)
    assert span<2 or (((725,y+32),"0") in labels and ((833,y+32),"0") in labels
                      and image.getpixel((676,y+2))==(238,240,242))
    assert span<3 or (((941,y+32),"—") in labels and ((1049,y+32),"—") in labels)
    assert sum("неполные итоги — минимум" in t for _,t,_ in captured)==1
    assert not any(t.startswith("от ") or "≥" in t for _,t,_ in captured)
    status=next(box for _,t,box in captured if t.startswith("Неполно"))
    count_boxes=[box for xy,t,box in captured if xy in ((509,y+19),(617,y+19))]
    assert len(count_boxes)==2 and max(box[3] for box in count_boxes)<status[1]
    assert 454<status[0]<status[2]<670 and status[3]<y+64
