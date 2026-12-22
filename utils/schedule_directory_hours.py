"""Resolve restaurant-directory hours without guessing legacy exceptions."""
import re

_DAILY = re.compile(
    r"(?:ежедневно(?:\s*[:：]\s*|\s+))?([01][0-9]|2[0-3]):([0-5][0-9])\s*[-–—]\s*"
    r"([01][0-9]|2[0-4]):([0-5][0-9])",
    re.IGNORECASE,
)


WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
_WEEK = re.compile(r"(?:пн\s*[-–—]\s*вс)\s*[:：]\s*", re.IGNORECASE)
_CLOCK = re.compile(r"([01][0-9]|2[0-4]):([0-5][0-9])")


def _minute(value):
    match = _CLOCK.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError("Invalid clock")
    return int(match[1]) * 60 + int(match[2])


def _encode_period(raw):
    if raw is None:
        return "выходной"
    if not isinstance(raw, list) or len(raw) != 2:
        raise ValueError("Invalid interval")
    start, end = map(_minute, raw)
    if not 0 <= start < end <= 1440:
        raise ValueError("Invalid interval")
    return f"{raw[0]}–{raw[1]}"


def format_weekly_hours(week):
    if not isinstance(week, list) or len(week) != 7:
        raise ValueError("Expected seven days")
    values = [_encode_period(period) for period in week]
    if len(set(values)) == 1 and week[0] is not None:
        return values[0]
    return "; ".join(f"{day}: {value}" for day, value in zip(WEEKDAYS, values))


def _parse_week(raw):
    parts = raw.split(";")
    if len(parts) != 7:
        return None
    week = {}
    for part in parts:
        name, sep, hours = part.strip().partition(":")
        if not sep or name.lower() not in tuple(d.lower() for d in WEEKDAYS) or name.lower() in week:
            return None
        hours = hours.strip()
        if hours == "выходной":
            week[name.lower()] = None
        else:
            match = _DAILY.fullmatch(hours)
            if not match:
                return None
            oh, om, ch, cm = map(int, match.groups())
            period = (60 * oh + om, 60 * ch + cm)
            if not period[0] < period[1] <= 1440:
                return None
            week[name.lower()] = period
    return week


def resolve_hours(raw_hours, legacy, *, allow_directory, weekday=None):
    if allow_directory and isinstance(raw_hours, str) and len(raw_hours) <= 200:
        raw = raw_hours.strip()
        week = _parse_week(raw) if weekday in range(7) else None
        if week is not None:
            period = week[WEEKDAYS[weekday].lower()]
            return period, "directory" if period else "directory_closed"
        match = _DAILY.fullmatch(_WEEK.sub("", raw, count=1))
        if match:
            oh, om, ch, cm = map(int, match.groups())
            opening, closing = 60 * oh + om, 60 * ch + cm
            if opening < closing <= 1440:
                return (opening, closing), "directory"
    return legacy, "schedule" if legacy is not None else "unconfigured"


def shift_bounds(period, source):
    """Prep and closing minutes belong to the shift, not to trading hours."""
    if period and source in ("directory", "directory_history"):
        return max(0, period[0] - 30), min(1440, period[1] + 30)
    return period


def reviewed_hours(raw_hours, legacy, existing_shifts, *, allow_directory, weekday=None):
    """Return display bounds, calculation bounds, source and admin conflict."""
    # Directory-only restaurants have no legacy schedule hours. Crossing midnight
    # must not hide an already saved day. Prefer legacy history when it exists;
    # otherwise use the current directory schedule as the explicitly marked fallback.
    historical_fallback = not allow_directory and legacy is None
    period, source = resolve_hours(raw_hours, legacy, allow_directory=allow_directory or historical_fallback,
                                   weekday=weekday)
    if historical_fallback and source == "directory":
        source = "directory_history"
    if period is None and source == "unconfigured" and existing_shifts:
        # Keep visible saved shifts readable when no operating hours can be resolved.
        # These are display bounds, never inferred trading or calculation hours.
        return (min(s["start"] for s in existing_shifts), max(s["end"] for s in existing_shifts)), None, "review", True
    if source == "directory_closed" and existing_shifts:
        start = min(s["start"] for s in existing_shifts)
        end = max(s["end"] for s in existing_shifts)
        return (start, end), None, source, True
    if source not in ("directory", "directory_history") or not existing_shifts:
        return period, period, source, False
    start = min(s["start"] for s in existing_shifts)
    end = max(s["end"] for s in existing_shifts)
    earliest, latest = shift_bounds(period, source)
    if earliest <= start and end <= latest:
        return period, period, source, False
    if legacy and legacy[0] <= start and end <= legacy[1]:
        return legacy, legacy, "schedule", True
    # Keep every shift visible, but do not infer operating hours for payroll.
    return (min(period[0], start), max(period[1], end)), None, "review", True
