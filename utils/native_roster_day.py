"""Native Android pilot: one explicit selected day from a verified superadmin snapshot.

Transport-independent; called only by the explicit-date native endpoint. The transport must resolve the existing native
bearer and revalidate the same session and pilot eligibility in owner_now(). No client
supplied role, portal cookies, static user IDs or direct iiko calls are accepted here.
"""
from datetime import date


def _small_text(v):
    return type(v) is str and 0 < len(v) <= 200 and not any(ord(c) < 32 or ord(c) == 127 or 0xd800 <= ord(c) <= 0xdfff for c in v)


def _minute(n):
    return type(n) is int and 0 <= n < 1440


def _positive_event(row):
    if type(row) is not dict or not _minute(row.get("arrived_minute")):
        raise ValueError("Invalid confirmed arrival")
    event = {"arrived_minute": row["arrived_minute"]}
    if "closed_minute" in row:
        if not _minute(row["closed_minute"]) or row["closed_minute"] < row["arrived_minute"]:
            raise ValueError("Invalid recorded close")
        event["closed_minute"] = row["closed_minute"]
    return event


def selected_projection(week, restaurant, selected):
    """Output one aligned plan + its positive facts; never expose internal or other-day fields."""
    if type(week) is not dict or type(week.get("days")) is not list:
        raise ValueError("Invalid scoped week")
    days = [d for d in week["days"] if type(d) is dict and d.get("date") == selected]
    if len(days) != 1 or "shifts" not in days[0]:
        raise ValueError("Selected day missing/ambiguous")
    day = days[0]
    shifts = day["shifts"]
    planned = None
    if shifts is not None:
        if type(shifts) is not list or len(shifts) > 200:
            raise ValueError("Invalid shifts")
        planned = []
        for s in shifts:
            if (type(s) is not dict or not _small_text(s.get("employee")) or not _small_text(s.get("position"))
                    or not _minute(s.get("start")) or type(s.get("end")) is not int or not s["start"] < s["end"] <= 1440):
                raise ValueError("Invalid planned shift")
            planned.append({k: s[k] for k in ("employee","position","start","end")})
    result = {"date": selected, "restaurant_key": restaurant, "shifts": planned, "attendance": {"state":"unavailable"}}
    f = day.get("attendance")
    if type(f) is not dict or f.get("date") != selected or f.get("restaurant_key") != restaurant or type(f.get("version")) is not int or f["version"] != 1:
        return result
    if f.get("state") == "waiting":
        result["attendance"] = {"state":"waiting"}
        return result
    if f.get("mapped_only") is not True:
        return result
    kinds = ("planned", "split_day", "outside", "actual_only", "unlinked")
    if f.get("state") == "empty":
        if any(f.get(k) for k in kinds):
            return result
        result["attendance"] = {"state":"empty","mapped_only":True}
        return result
    if f.get("state") != "ready":
        return result
    rows = []
    occupied = set()
    for kind in kinds:
        source=f.get(kind, [])
        if type(source) is not list or len(source)+len(rows)>100 or (source and (planned is None) != (kind=="actual_only")):
            raise ValueError("Invalid confirmed roster")
        for item in source:
            event=_positive_event(item)
            if kind in ("outside","actual_only","unlinked"):
                if not _small_text(item.get("name")) or not _small_text(item.get("position")):
                    raise ValueError("Invalid confirmed employee")
                event.update(name=item["name"],position=item["position"])
            else:
                ids=[item.get("shift_index")] if kind=="planned" else item.get("shift_indexes")
                if (type(ids) is not list or not 1<=len(ids)<=len(planned) or (kind=="split_day" and len(ids)<2)
                        or any(type(i) is not int or not 0<=i<len(planned) for i in ids)
                        or len(set(ids))!=len(ids) or occupied.intersection(ids)):
                    raise ValueError("Invalid shift link")
                occupied.update(ids)
                event["shift_indexes"]=list(ids)
            # v16 renders actual_only with the current name and role. A changed
            # role cannot be linked to an old shift or labelled as outside it.
            rows.append({"kind": "actual_only" if kind == "unlinked" else kind, **event})
    if rows:
        result["attendance"]={"state":"ready","mapped_only":True,"events":rows}
    return result


async def selected_day(body, *, enabled, owner_now, checked_date, read_scoped):
    """Pure orchestration. read_scoped must recheck map + restaurant and never return raw provider IDs."""
    if not enabled():
        return 404, None
    actor = await owner_now()
    if type(actor) is not int or actor < 1:
        return 403, None
    if type(body) is not dict or set(body) != {"restaurant","week","attendance_date"}:
        return 400, None
    key, which, target = body["restaurant"],body["week"],body["attendance_date"]
    if not _small_text(key) or which not in ("previous","current") or type(target) is not str:
        return 400,None
    try:
        # Production binding: schedule_roster.parse_attendance_date (MSK, explicitly <=7 days).
        checked=checked_date(target, which)
        if type(checked) is not date or checked.isoformat()!=target:
            return 400,None
    except (ValueError,TypeError):
        return 400,None
    week=await read_scoped(actor,key,which,checked)
    after=await owner_now()
    if type(after) is not int or after!=actor or not enabled() or week is None:
        return 403,None
    try:
        return 200, selected_projection(week,key,target)
    except ValueError:
        # Unknown/inconsistent payload is never converted to an empty or absent employee.
        return 503,None
