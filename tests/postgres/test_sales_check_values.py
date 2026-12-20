"""Execute the actual Sales expressions in disposable PostgreSQL."""
import json
import os

import psycopg2
import pytest

from utils.sales_check_values import ALL_CHECKS, PAYMENT_CHECKS


pytestmark = pytest.mark.skipif(os.getenv("WOKKER_SALES_CHECKS_LOCAL") != "1",
                                reason="isolated PostgreSQL fixture not running")


@pytest.fixture
def query():
    conn = psycopg2.connect("postgresql://test@127.0.0.1:55497/sales_checks_synthetic_test")
    try:
        with conn, conn.cursor() as c:
            def read(rows):
                placeholders = ",".join(["(%s::text,%s::jsonb,%s::int)"] * len(rows))
                params = [x for group, data, quantity in rows for x in (group,json.dumps(data),quantity)]
                c.execute(f"""SELECT channel, COUNT(*), COUNT({PAYMENT_CHECKS}), SUM({PAYMENT_CHECKS}),
                            COUNT({ALL_CHECKS}), SUM({ALL_CHECKS})
                            FROM (VALUES {placeholders}) sr(channel,extra_data,quantity)
                            GROUP BY channel ORDER BY channel""",params)
                return c.fetchall()
            yield read
    finally:
        conn.close()


def test_preserves_verified_channel_counts_and_independent_overall(query):
    assert query([("hall",{"check_count":8,"iiko_hour_checks_contribution":12},None),
                  ("delivery",{"check_count":4,"iiko_hour_checks_contribution":0},None)]) == [
        ("delivery",1,1,4,1,0),("hall",1,1,8,1,12)
    ]


def test_bad_row_cannot_break_full_overview_or_turn_total_into_channel(query):
    assert query([("hall",{"check_count":"not reported","iiko_hour_checks_contribution":555},None),
                  ("delivery",{"iiko_hour_checks_contribution":0},None)]) == [
        ("delivery",1,0,None,1,0),("hall",1,0,None,1,555)
    ]


@pytest.mark.parametrize("bad",[-1,1.5,"NaN","Infinity",{},[],None,False,2147483648,"9"*400])
def test_unconfirmed_values_stay_missing_without_leaking_legacy_quantity(query,bad):
    assert query([("hall",{"check_count":bad,"source_restaurant":True},20)]) == [
        ("hall",1,0,None,0,None)
    ]


def test_explicit_zero_and_legacy_sales_import_are_distinguished(query):
    assert query([("app",{"check_count":"0.00"},100),
                  ("hall",{"source_restaurant":"old-import"},9),
                  ("kiosk",{},5)]) == [("app",1,1,0,1,0),("hall",1,1,9,1,9),("kiosk",1,0,None,0,None)]


def test_independent_total_metadata_present_but_invalid_stays_unknown(query):
    assert query([("hall",{"check_count":8,"iiko_hour_checks_contribution":"bad"},None)]) == [
        ("hall",1,1,8,0,None)
    ]
