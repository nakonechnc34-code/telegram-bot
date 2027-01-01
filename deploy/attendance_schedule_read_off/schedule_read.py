"""Use the pinned original schedule read algorithms without legacy auth, pools or mutation code."""

import ast
from contextlib import nullcontext
from datetime import datetime, timedelta
from decimal import Decimal
from types import CodeType, FunctionType, SimpleNamespace
from zoneinfo import ZoneInfo

from contract import day, need, source
from psycopg2.extras import RealDictCursor

for dependency in ("schedule_calculations", "schedule_directory_hours"):
    source("utils/" + dependency + ".py")
from utils.schedule_calculations import money, summarize_week
from utils.schedule_directory_hours import reviewed_hours, shift_bounds


def compile_reads():
    raw = source("utils/schedule_workspace.py")
    # Guest filtering is mandatory in the scoped users view itself. The reader
    # cannot query the identity history. Isolation is set before any SELECT.
    guest = "AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)"
    isolation = 'cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")'
    need(raw.count(guest) == 2 and raw.count(isolation) == 2)
    tree = ast.parse(raw.replace(guest, "").replace(isolation, ""))
    allowed = {
        "comparable_dates",
        "_week_date",
        "_restaurant_directory",
        "restaurants",
        "_forecast",
        "week",
        "overview",
    }
    tree.body = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name in allowed]
    need(len(tree.body) == len(allowed) and {f.name for f in tree.body} == allowed)
    need(all(not f.decorator_list for f in tree.body))
    # Bind only these functions. Never evaluate module statements, decorators
    # or default expressions. All arguments, including today, are explicit.
    code = compile(tree, "pinned_schedule_workspace", "exec")
    functions = {item.co_name: item for item in code.co_consts if isinstance(item, CodeType)}
    need(set(functions) == allowed)
    return functions


READS = compile_reads()


def access(cur, actor, key, *, week_end):
    cur.execute("SELECT key,name,hours directory_hours,false active FROM restaurants WHERE key=%s", (key,))
    row = cur.fetchone()
    need(row)
    return row


def verify_shifts(cur, monday, key):
    cur.execute(
        """SELECT shifts FROM schedule_days WHERE work_date BETWEEN %s AND %s
                   AND (%s::text IS NULL OR restaurant_key=%s)""",
        (monday, monday + timedelta(days=6), key, key),
    )
    for row in cur:
        shifts = row["shifts"]
        need(type(shifts) is list and len(shifts) <= 250)
        for shift in shifts:
            need(all(type(shift[k]) is int for k in ("employee_id", "role_id", "start", "end")))
            need(0 <= shift["start"] < shift["end"] <= 1440)
            pauses = shift["breaks"]
            need(type(pauses) is list and len(pauses) <= 24)
            last = shift["start"]
            for pause in pauses:
                need(type(pause) is list and len(pause) == 2 and all(type(v) is int for v in pause))
                need(last <= pause[0] < pause[1] <= shift["end"])
                last = pause[1]


def read(cur, op, args):
    monday = day(args["monday"])
    key = args.get("restaurant_key")
    verify_shifts(cur, monday, key)
    # Scope was resolved twice at the gateway and the exact database directory
    # is restricted by the request-local projection. No legacy actor lookup.
    store = SimpleNamespace(
        get_conn=lambda: nullcontext(cur.connection),
        _access=access,
        _title=lambda text: " ".join((text or "").casefold().split()),
        _EXCLUDED_SHIFT_TITLES={"", "тайный гость", "специалист по стандартам"},
        ACTIVE_RESTAURANT="TRUE",
        _validate_date=lambda d: day(d.isoformat()),
        cross_assignments_enabled=lambda: False,
        transferred_assignments=lambda *_: set(),
    )
    namespace = {
        "store": store,
        "_actor": lambda *_: True,
        "datetime": datetime,
        "timedelta": timedelta,
        "Decimal": Decimal,
        "ZoneInfo": ZoneInfo,
        "RealDictCursor": RealDictCursor,
        "summarize_week": summarize_week,
        "money": money,
        "reviewed_hours": reviewed_hours,
        "shift_bounds": shift_bounds,
    }
    for name, code in READS.items():
        namespace[name] = FunctionType(code, namespace, name)
    if op == "week":
        payload = namespace["week"](None, key, monday, False, args.get("navigation", False), today=None)
        for row in payload["days"]:
            row["can_edit"] = False
        if "navigation" in payload:
            payload["navigation"]["can_configure"] = False
    elif op == "overview":
        payload = namespace["overview"](None, monday, today=None)
    else:
        need(op == "restaurants")
        payload = namespace["restaurants"](None, monday)
    payload.update(can_configure=False, can_edit=False)
    return {"success": True, "data": payload}
