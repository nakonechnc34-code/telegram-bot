"""Allocate a monthly turnover target using only closed historical dates."""
from calendar import monthrange
from datetime import date
from fractions import Fraction
from statistics import median


def allocate_month(month, cents, history):
    days = [month.replace(day=i+1) for i in range(monthrange(month.year, month.month)[1])]
    observations = sorted((d, Fraction(v)) for d, v in history if d < month and v > 0)
    # Normalize each sufficiently observed historical month so that growth and
    # inflation don't make the most expensive year control the daily profile.
    months = {}
    for d, v in observations:
        months.setdefault((d.year, d.month), []).append(v)
    levels = {m: median(v) for m, v in months.items() if len(v) >= 7}
    normalized = [(d, v / levels[(d.year, d.month)]) for d, v in observations
                  if (d.year, d.month) in levels]
    if len(normalized) < 14:
        normalized = []
    weights = []
    for day in days:
        peers = [(d, v) for d, v in normalized if d.weekday() == day.weekday()]
        recent = [v for d, v in peers if (month-d).days <= 91]
        seasonal = [v for d, v in peers if d.month == month.month]
        same_slot = [v for d, v in peers if (d.day-1)//7 == (day.day-1)//7]
        parts = [(median(v), w) for v, w, min_size in
                 ((recent, 5, 2), (seasonal, 3, 2), (same_slot, 2, 2)) if len(v) >= min_size]
        weights.append(sum(v*w for v,w in parts) / sum(w for _,w in parts)
                       if parts else median([v for _,v in peers]) if peers else Fraction(1))
    total = sum(weights)
    quotas = [w * cents / total for w in weights]
    values = [q.numerator // q.denominator for q in quotas]
    for i in sorted(range(len(days)), key=lambda i: (-(quotas[i] - values[i]), i))[:cents-sum(values)]:
        values[i] += 1
    return list(zip(days, values)), len(normalized)
