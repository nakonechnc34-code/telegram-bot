"""Only module-local, typed read operations. Never transport a portal identity or SQL."""

import hashlib
import json
import re
from calendar import monthrange
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
PINS = json.loads((HERE / "sources.json").read_text())
MODULES = {"time": "wk_times", "schedule": "wk_shifts"}
ROUTES = {
    "/api/timesheet/restaurants": ("POST", "time", "restaurants"),
    "/api/timesheet/workspace": ("GET", "time", "workspace"),
    "/api/timesheet/matrix": ("POST", "time", "matrix"),
    "/api/timesheet/approval/overview": ("GET", "time", "approvals"),
    **{"/api/portal/schedule/" + op: ("POST", "schedule", op) for op in ("restaurants", "overview", "week")},
}
BOUND = 2 * 1024 * 1024


class Hold(Exception):
    """No fallback, no exception details in responses."""


def need(condition):
    if not condition:
        raise Hold()


def source(name):
    data = (HERE.parents[1] / name).read_bytes()
    need(hashlib.sha256(data).hexdigest() == PINS[name])
    return data.decode("utf8")


def strict(raw):
    def pairs(items):
        result = dict(items)
        need(len(result) == len(items))
        return result

    def reject(_):
        raise Hold()

    return json.loads(raw.decode("utf8"), object_pairs_hook=pairs, parse_constant=reject)


def point(key):
    need(type(key) is str and re.fullmatch(r"[a-zA-Z0-9А-Яа-яЁё_-]{1,100}", key))
    return key


def day(raw):
    need(type(raw) is str and len(raw) == 10)
    d = date.fromisoformat(raw)
    need(d.isoformat() == raw and 2000 <= d.year <= 2100)
    return d


def check(module, op, args):
    need(type(args) is dict and any((m, o) == (module, op) for _, m, o in ROUTES.values()))
    if module == "schedule":
        if op == "week":
            need(set(args) in ({"monday", "restaurant_key"}, {"monday", "restaurant_key", "navigation"}))
            point(args["restaurant_key"])
            need(type(args.get("navigation", False)) is bool)
        else:
            need(set(args) == {"monday"})
        need(day(args["monday"]).weekday() == 0)
    elif op == "matrix":
        need(set(args) == {"date_from", "date_to", "period", "include_edits"})
        need(type(args["include_edits"]) is bool)
        start, end = day(args["date_from"]), day(args["date_to"])
        if args["period"] == "week":
            need(start.weekday() == 0 and (end - start).days == 6)
        else:
            need(
                args["period"] == "month"
                and start.day == 1
                and end == start.replace(day=monthrange(start.year, start.month)[1])
            )
    elif op == "approvals":
        need(set(args) == {"month"} and day(args["month"]).day == 1)
    else:
        need(not args)
