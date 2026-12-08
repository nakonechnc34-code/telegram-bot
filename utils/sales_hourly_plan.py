"""Intraday hall goal from the same weekday in the last three weeks."""

from datetime import timedelta
from fractions import Fraction


def reference_dates(day):
    return [day - timedelta(weeks=week) for week in (1, 2, 3)]


def hourly_goals(cents, profiles):
    """Average normalized day shapes; apportion to whole kopecks exactly."""
    shares = []
    for profile in profiles:
        if len(profile) != 24 or any(value < 0 for value in profile):
            continue
        total = sum(profile)
        if total > 0:
            shares.append([Fraction(value) / Fraction(total) for value in profile])
    count = len(shares)
    if count < 2:
        return None, count
    quotas = [sum(hour) * cents / count for hour in zip(*shares)]
    goals = [q.numerator // q.denominator for q in quotas]
    order = sorted(range(24), key=lambda hour: (goals[hour] - quotas[hour], hour))
    for hour in order[:cents - sum(goals)]:
        goals[hour] += 1
    return goals, count


def goal_through(goals, minute):
    if not 0 <= minute <= 24 * 60:
        raise ValueError("Invalid minute")
    hour, offset = divmod(minute, 60)
    return sum(goals[:hour]) + (goals[hour] * offset // 60 if offset else 0)
