from datetime import date

from utils.sales_hourly_plan import goal_through, hourly_goals, reference_dates


def profile(**hours):
    return [hours.get(f"h{h}", 0) for h in range(24)]


def test_same_weekdays_and_equal_weight_per_day():
    assert reference_dates(date(2026, 12, 8)) == [
        date(2026, 12, 1), date(2026, 11, 24), date(2026, 11, 17)
    ]
    goals, sample = hourly_goals(50_000_000, [
        profile(h13=40, h14=60), profile(h13=600, h14=400)
    ])
    assert sample == 2
    assert goals[13:15] == [25_000_000, 25_000_000]
    assert goal_through(goals, 13 * 60) == 0
    assert goal_through(goals, 14 * 60 + 30) == 37_500_000
    assert goal_through(goals, 24 * 60) == 50_000_000


def test_invalid_days_and_exact_kopecks():
    valid = profile(h12=1, h13=1, h14=1)
    assert hourly_goals(100, [valid, profile(), profile(h12=-1, h13=50)]) == (None, 1)
    goals, sample = hourly_goals(100, [valid, valid])
    assert sample == 2
    assert goals[12:15] == [34, 33, 33]
    assert sum(goals) == 100
    assert sum(hourly_goals(0, [valid, valid])[0]) == 0
