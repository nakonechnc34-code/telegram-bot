"""Pure planning calculations for WOKKER Расписание; no payroll writes."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")


def number(value):
    if isinstance(value, bool):
        raise ValueError("Некорректное число")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Некорректное число") from exc
    if not result.is_finite() or result < 0:
        raise ValueError("Некорректное число")
    return result


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def minute(value):
    if type(value) is not int or not 0 <= value <= 1440:
        raise ValueError("Время должно быть в минутах от начала суток")
    return value


def intervals_missing(start, end, intervals, minimum=1):
    """Return exact uncovered intervals; end is exclusive."""
    if type(minimum) is not int or minimum < 1:
        raise ValueError("Некорректный норматив численности")
    edges = {start, end}
    clipped = []
    for a, b in intervals:
        a, b = max(a, start), min(b, end)
        if a < b:
            clipped.append((a, b))
            edges.update((a, b))
    edges = sorted(edges)
    result = []
    for a, b in zip(edges, edges[1:]):
        missing = minimum - sum(x <= a < y for x, y in clipped)
        if missing > 0:
            if result and result[-1][1] == a and result[-1][2] == missing:
                result[-1] = (result[-1][0], b, missing)
            else:
                result.append((a, b, missing))
    return result


def hourly_forecast(days):
    """Average up to three complete comparable daily vectors from SALES.

    Missing daily vectors or hour values are unknown, not zero.
    The caller must select comparable dates using the SALES convention.
    """
    if len(days) > 3 or any(len(day) != 24 for day in days if day is not None):
        raise ValueError("Ожидается до трёх почасовых отчётов")
    hours, counts = [], []
    for hour in range(24):
        samples = [number(day[hour]) for day in days
                   if day is not None and day[hour] is not None]
        counts.append(len(samples))
        hours.append(money(sum(samples) / len(samples)) if samples else None)
    return {"hours": hours, "sample_counts": counts}


def summarize_week(monday, days, fot_percent, rates, rules):
    """Compute schedule cost and advisory violations, never generate shifts.

    Input: seven dated days, opening minutes, SALES plan (or None), shifts.
    Rates and role rules must come from authorized server-side settings.
    Shift employee and position IDs must be resolved from the server directory.
    This module does not perform authorization, persistence or publication.
    """
    if type(monday) is not date or monday.weekday() != 0 or len(days) != 7:
        raise ValueError("Выберите полную неделю с понедельника")
    percent = number(fot_percent) if fot_percent is not None else None
    if percent is not None and percent > 100:
        raise ValueError("ФОТ должен быть от 0 до 100 процентов")
    warnings, summaries = [], []
    total_cost = Decimal(0)
    total_plan = Decimal(0)
    known_plan = True
    known_cost = True
    for i, day in enumerate(days):
        current = monday + timedelta(days=i)
        if day["date"] != current:
            raise ValueError("Некорректная последовательность дат")
        iso = current.isoformat()
        opening, closing = minute(day["open"]), minute(day["close"])
        if opening >= closing:
            raise ValueError("Некорректный режим работы")
        shift_open, shift_close = map(minute, day.get("shift_bounds", (opening, closing)))
        if not (max(0, opening - 30) <= shift_open <= opening < closing <= shift_close <= min(1440, closing + 30)):
            raise ValueError("Некорректные границы смены")
        plan = day.get("plan")
        if plan is None:
            known_plan = False
            warnings.append({"code": "missing_sales_plan", "date": iso})
        else:
            total_plan += number(plan)
        by_employee, by_role = {}, {}
        cost, worked = Decimal(0), 0
        complete_cost = True
        for shift in day["shifts"]:
            employee, role = shift["employee_id"], shift["role_id"]
            start, end = minute(shift["start"]), minute(shift["end"])
            if not shift_open <= start < end <= shift_close:
                raise ValueError("Смена должна быть в пределах рабочего дня")
            existing = by_employee.setdefault(employee, [])
            if any(start < b and a < end for a, b in existing):
                raise ValueError("Пересекающиеся смены сотрудника")
            existing.append((start, end))
            breaks = sorted((minute(a), minute(b)) for a, b in shift.get("breaks", []))
            segments = []
            cursor = start
            for a, b in breaks:
                if not cursor <= a < b <= end:
                    raise ValueError("Некорректный перерыв")
                if cursor < a:
                    segments.append((cursor, a))
                cursor = b
            if cursor < end:
                segments.append((cursor, end))
            by_role.setdefault(role, []).extend(segments)
            minutes = sum(b-a for a,b in segments)
            worked += minutes
            rate = rates.get(role)
            if rate is None:
                complete_cost = False
                warnings.append({"code": "missing_rate", "date": iso, "role_id": role})
            else:
                cost += number(rate) * minutes / 60
            rule = rules.get(role, {})
            minimum = minute(rule.get("min_shift_minutes", 0))
            maximum = minute(rule.get("max_shift_minutes", 1440))
            if minimum > maximum:
                raise ValueError("Некорректный норматив длительности смены")
            if not minimum <= end-start <= maximum:
                warnings.append({"code": "shift_duration", "date": iso, "employee_id": employee,
                                 "role_id": role, "start": start, "end": end})
        for role, rule in rules.items():
            required = rule.get("minimum_present", 0)
            if type(required) is not int or not 0 <= required <= 100:
                raise ValueError("Некорректное обязательное покрытие")
            if required:
                for a, b, deficit in intervals_missing(opening, closing, by_role.get(role, []), required):
                    warnings.append({"code": "required_coverage", "date": iso, "role_id": role,
                                     "start": a, "end": b, "missing": deficit})
        total_cost += cost
        known_cost &= complete_cost
        summaries.append({"date": iso, "minutes": worked, "scheduled_cost": money(cost) if complete_cost else None})
    budget = money(total_plan * percent / 100) if known_plan and percent is not None else None
    scheduled = money(total_cost) if known_cost else None
    difference = scheduled - budget if budget is not None and scheduled is not None else None
    if percent is None:
        warnings.append({"code": "missing_fot_target"})
    if difference is not None and difference > 0:
        warnings.append({"code": "weekly_fot_overrun", "amount": difference})
    return {"days": summaries, "sales_plan": money(total_plan) if known_plan else None,
            "budget": budget, "scheduled_cost": scheduled, "difference": difference,
            "scheduled_percent": money(total_cost * 100 / total_plan) if known_cost and known_plan and total_plan else None,
            "warnings": warnings}
