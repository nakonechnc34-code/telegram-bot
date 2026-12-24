from datetime import datetime,timezone,date
import pytest
from utils.yandex_vendor_visible_counts import visible_cumulative_day,build_visible_count_payload
from utils.yandex_review_digest import parse_complete_snapshot

NOW=datetime(2026,12,24,7,tzinfo=timezone.utc)
DAY=date(2026,12,23)
MAPPING={f'p{i}':f'synthetic point {i}' for i in range(15)}
def raw(**kw):
    d=dict(source_date=DAY.isoformat(),visible_selected_date=DAY.isoformat(),publication_day_confirmed=True,
        source_date_groups_confirmed=True,complete=True,all_comments=True,all_statuses=True,service_filter="Все сервисы",service_options=["Еда","Деливери"],
        initial_all_total=48,repeat_all_total=48,cumulative={"5":41,"4,5":42,"3,4,5":43,"2,3,4,5":44,"1,2,3,4,5":48})
    d.update(kw);return d

def test_independent_filter_total_arithmetic_and_rejections():
    out=visible_cumulative_day(raw(),DAY,DAY,DAY)
    assert out["ratings"]=={"1":4,"2":1,"3":1,"4":1,"5":41}
    for bad in [raw(publication_day_confirmed=False),raw(source_date_groups_confirmed=False),
                raw(visible_selected_date="2026-12-24"),raw(repeat_all_total=49),
                raw(initial_all_total=200,repeat_all_total=200),
                raw(cumulative={"5":41,"4,5":40,"3,4,5":43,"2,3,4,5":44,"1,2,3,4,5":48}),
                raw(all_comments=False),raw(service_filter="Еда"),raw(service_options=["Еда"])]:
        with pytest.raises(ValueError):visible_cumulative_day(bad,DAY,DAY,DAY)

def test_all_15_points_and_complete_source_days_required():
    p=[dict(restaurant_key=k,source_key=v,exact_single_point_confirmed=True,complete=True,observed_at=NOW.isoformat(),days=[raw()]) for k,v in MAPPING.items()]
    obs=dict(source="vendor",interface="authorized_visible_ui",complete=True,observed_at=NOW.isoformat(),
             from_date=DAY.isoformat(),through_date=DAY.isoformat(),points=p)
    out=build_visible_count_payload(MAPPING,obs,NOW)
    assert out["snapshot"]["expected_count"]==48*15 and "reviews" not in out["snapshot"]
    assert out["snapshot"]["service"]=="vendor_all"
    _,_,counts=parse_complete_snapshot(out["snapshot"],[{"key":k,"name":v} for k,v in MAPPING.items()],NOW)
    assert all(v==[6,41,48] for v in counts.values())
    p[0]["exact_single_point_confirmed"]=False
    with pytest.raises(ValueError):build_visible_count_payload(MAPPING,obs,NOW)
    p[0]["exact_single_point_confirmed"]=True;p.pop()
    with pytest.raises(ValueError):build_visible_count_payload(MAPPING,obs,NOW)

def test_confirmed_zero_only_if_all_filters_repeat_zero():
    out=visible_cumulative_day(raw(initial_all_total=0,repeat_all_total=0,cumulative={"5":0,"4,5":0,"3,4,5":0,"2,3,4,5":0,"1,2,3,4,5":0}),DAY,DAY,DAY)
    assert out["expected_count"]==0 and set(out["ratings"].values())=={0}

def test_v2_contract_never_accepts_legacy_or_review_rows():
    p=[dict(restaurant_key=k,source_key=v,exact_single_point_confirmed=True,complete=True,observed_at=NOW.isoformat(),days=[raw()]) for k,v in MAPPING.items()]
    obs=dict(source="vendor",interface="authorized_visible_ui",complete=True,observed_at=NOW.isoformat(),from_date=DAY.isoformat(),through_date=DAY.isoformat(),points=p)
    snap=build_visible_count_payload(MAPPING,obs,NOW)["snapshot"]
    points=[{"key":k,"name":v} for k,v in MAPPING.items()]
    for wrong in [dict(snap,service="yandex_eats"),dict(snap,reviews=[]),dict(snap,visible_service_filter="Еда"),
                  dict(snap,visible_service_options=["Еда"]),dict(snap,service_scope_version=True)]:
        with pytest.raises(ValueError):parse_complete_snapshot(wrong,points,NOW)

def test_v2_server_rejects_capped_point_day_even_when_network_totals_match():
    points=[{"key":"p1","name":"One"},{"key":"p2","name":"Two"}]
    snapshot=dict(service="vendor_all",service_scope_version=2,visible_service_filter="Все сервисы",
        visible_service_options=["Еда","Деливери"],service_filter_confirmed=True,complete=True,all_ratings=True,
        expected_count=398,observed_at=NOW.isoformat(),from_date=DAY.isoformat(),through_date=DAY.isoformat(),
        coverage=[dict(restaurant_key=p["key"],source_date=DAY.isoformat(),complete=True,count_observed=True,
            expected_count=199,ratings={"1":1,"2":0,"3":0,"4":1,"5":197}) for p in points])
    # The network total can exceed 200; cap rejection is per point/day.
    assert sum(c[2] for c in parse_complete_snapshot(snapshot,points,NOW)[2].values())==398
    for capped in (200,201):
        snapshot["coverage"][0]["expected_count"]=capped
        snapshot["coverage"][0]["ratings"]["5"]=capped-2
        snapshot["expected_count"]=199+capped
        # The manual/import server parser must reject it even if the visible
        # adapter wasn't used and all supplied counts are internally consistent.
        with pytest.raises(ValueError):parse_complete_snapshot(snapshot,points,NOW)


def test_isolated_postgres_union_never_reads_or_overwrites_legacy(monkeypatch):
    import os
    from pathlib import Path
    if os.getenv("WOKKER_VENDOR_UNION_TEST")!="1":pytest.skip("isolated PG fixture only")
    import psycopg2
    from psycopg2.extras import RealDictCursor
    from utils import yandex_review_digest as d
    root=Path(__file__).resolve().parents[1]
    conn=psycopg2.connect(host="127.0.0.1",port=5432,dbname="wokker_union_fixture",user="postgres",password="fixture")
    p=[dict(restaurant_key=k,source_key=v,exact_single_point_confirmed=True,complete=True,observed_at=NOW.isoformat(),days=[raw()]) for k,v in MAPPING.items()]
    obs=dict(source="vendor",interface="authorized_visible_ui",complete=True,observed_at=NOW.isoformat(),from_date=DAY.isoformat(),through_date=DAY.isoformat(),points=p)
    snap=build_visible_count_payload(MAPPING,obs,NOW)["snapshot"]
    points=[{"key":k,"name":v} for k,v in MAPPING.items()]
    # Synthetic legacy snapshot has distinct count. It must not be used by V2.
    legacy={k:v for k,v in snap.items() if k not in ("service_scope_version","visible_service_filter","visible_service_options")}
    legacy["service"]="yandex_eats"
    legacy["coverage"]=[dict(row,expected_count=1,ratings={"1":1,"2":0,"3":0,"4":0,"5":0}) for row in snap["coverage"]]
    legacy["expected_count"]=len(points)
    try:
        with conn,conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("DROP SCHEMA IF EXISTS wokker_vendor_reviews CASCADE; CREATE SCHEMA wokker_vendor_reviews")
            for f in ("wokker-review-daily-digest.sql","wokker-vendor-all-service-digest.sql"):
                c.execute((root/"docs/sql"/f).read_text())
            monkeypatch.delenv(d.ALL_FLAG,raising=False)
            d.replace_snapshot(c,legacy,points,NOW)
            assert d.read_overview(c,points,NOW,DAY,DAY)["totals"][0][0]==15
            with pytest.raises(ValueError):d.replace_snapshot(c,snap,points,NOW)
            monkeypatch.setenv(d.ALL_FLAG,"1")
            assert d.read_overview(c,points,NOW,DAY,DAY) is None
            with pytest.raises(ValueError):d.replace_snapshot(c,legacy,points,NOW)
            d.replace_snapshot(c,snap,points,NOW)
            union=d.read_overview(c,points,NOW,DAY,DAY)
            assert union["service"]=="vendor_all" and union["totals"][0]==(90,615,15,15)
            assert d.overview_png(c,points,NOW,DAY,DAY).startswith(bytes([0x89])+b"PNG")
            # A previously accepted capped row cannot be advertised as complete.
            c.execute("UPDATE wokker_vendor_reviews.daily_counts_all SET all_count=200 WHERE restaurant_key='p0'")
            assert d.read_overview(c,points,NOW,DAY,DAY) is None
            assert d.overview_png(c,points,NOW,DAY,DAY) is None
            monkeypatch.delenv(d.ALL_FLAG,raising=False)
            assert d.read_overview(c,points,NOW,DAY,DAY)["totals"][0][0]==15
    finally:
        conn.close()
