"""Use only unambiguous single-day directory hours; never infer day exceptions."""
import re

_DAILY = re.compile(
    r"(?:(?:ежедневно)\s*[:：]?\s*)?([01][0-9]|2[0-3]):([0-5][0-9])\s*[-–—]\s*"
    r"([01][0-9]|2[0-4]):([0-5][0-9])",
    re.IGNORECASE,
)


def resolve_hours(raw_hours, legacy, *, allow_directory):
    if allow_directory and isinstance(raw_hours, str) and len(raw_hours) <= 120:
        match = _DAILY.fullmatch(raw_hours.strip())
        if match:
            oh, om, ch, cm = map(int, match.groups())
            opening, closing = 60 * oh + om, 60 * ch + cm
            if opening < closing <= 1440:
                return (opening, closing), "directory"
    return legacy, "schedule" if legacy is not None else "unconfigured"
