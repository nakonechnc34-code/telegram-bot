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

def test_partial_summary_labels_are_readable_with_bundled_font(monkeypatch):
    from PIL import ImageDraw, ImageFont
    # The exact bundled Noto Sans font has no >= glyph; do not draw a tofu
    # character that makes partial zero look confirmed. Literal "от" is legible.
    f=ImageFont.truetype(str(d.FONT_DIR/"NotoSans-Bold.ttf"),24)
    assert bytes(f.getmask("от"))!=bytes(f.getmask("\U0010ffff"))
    assert d.display_total(0,0,2)=="—"
    assert d.display_total(0,1,2)=="от 0"
    assert d.display_total(3,1,2)=="от 3"
    assert d.display_total(0,2,2)==0
    captured=[]
    original=ImageDraw.ImageDraw.text
    def track(self,xy,text,*args,**kwargs):
        captured.append(str(text))
        return original(self,xy,text,*args,**kwargs)
    monkeypatch.setattr(ImageDraw.ImageDraw,"text",track)
    from datetime import date
    days=(date(2026,12,19),date(2026,12,20),date(2026,12,21))
    data={"days":days,"rows":[("Альфа",((0,3),(0,0),None)),("Бета",(None,(0,0),None))],
          "totals":((0,3,1,2),(0,0,2,2),(0,0,0,2)),"service":d.ALL_SERVICES}
    image=d.render_png(data)
    assert Image.open(BytesIO(image)).format=="PNG"
    assert "от 0" in captured and "от 3" in captured
    assert "0" in captured and "—" in captured
    assert any("«от» — частичный итог" in x for x in captured)
    assert not any("≥" in x for x in captured)
