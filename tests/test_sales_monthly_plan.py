from datetime import date, timedelta
from decimal import Decimal

from utils.sales_monthly_plan import allocate_month


def test_leap_month_rounding_and_exact_total():
    rows, history = allocate_month(date(2028, 2, 1), 10001, [])
    assert len(rows) == 29 and rows[-1][0].day == 29
    assert history == 0 and sum(v for _, v in rows) == 10001
    assert max(v for _, v in rows)-min(v for _, v in rows) == 1
    assert not any(v for _, v in allocate_month(date(2027, 2, 1), 0, [])[0])


def test_closed_historical_weekend_profile_and_future_excluded():
    month = date(2026, 12, 1)
    history = [(date(2025, 12, 1)+timedelta(days=i),
                Decimal('230.5') if (date(2025, 12, 1)+timedelta(days=i)).weekday() >= 5 else Decimal('85.75'))
               for i in range(31)]
    rows, n = allocate_month(month, 7_000_000, history + [(month, Decimal('10000000'))])
    assert n == 31 and sum(v for _, v in rows) == 7_000_000
    assert min(v for d,v in rows if d.weekday()>=5) > max(v for d,v in rows if d.weekday()<5)


def test_too_little_history_is_explicit_fallback():
    month = date(2026, 12, 1)
    rows, n = allocate_month(month, 3100, [(month-timedelta(days=i+1), 10+i) for i in range(13)])
    assert n == 0 and all(v == 100 for _,v in rows)
