"""Restricted original calendar data. No individual rates, actors, edit reasons or accruals."""

from collections import defaultdict

from contract import need, source

source("utils/attendance_rounding.py")
from utils.attendance_rounding import allocate_daily_minutes, round_daily_minutes


def single(cur, query):
    cur.execute(query)
    rows = cur.fetchall()
    need(len(rows) == 1)
    return dict(rows[0])


def read(cur, op, args):
    if op == "restaurants":
        cur.execute("""SELECT key,name,coalesce(territory_manager_id::text,'unassigned') territory_key
                       FROM restaurants ORDER BY name,key""")
        return {"restaurants": cur.fetchall()}
    if op == "workspace":
        return dict(
            single(cur, "SELECT name,default_month,suggestions,revision FROM workspace"), can_manage=False
        )
    if op == "approvals":
        cur.execute(
            """SELECT r.key,r.name,coalesce(a.status,'draft') status
                       FROM restaurants r LEFT JOIN approvals a
                       ON a.restaurant_key=r.key AND a.month_start=%s ORDER BY r.name,r.key""",
            (args["month"],),
        )
        return {"restaurants": cur.fetchall()}
    need(op == "matrix")
    interval = (args["date_from"], args["date_to"])
    step = single(cur, "SELECT step_minutes FROM rounding")["step_minutes"]
    cur.execute("""SELECT u.user_id,u.full_name,u.position,u.restaurant_key main_restaurant_key,
                          r.name restaurant_name FROM users u JOIN restaurants r ON r.key=u.restaurant_key
                   ORDER BY r.name,u.full_name,u.user_id LIMIT 2001""")
    employees = {
        row["user_id"]: dict(row, data={}, data_by_date={}, imported_by_date={}) for row in cur.fetchall()
    }
    need(len(employees) <= 2000)
    cur.execute(
        """SELECT user_id,work_date,restaurant_key,status,worked_minutes,incomplete FROM imports
                   WHERE work_date BETWEEN %s AND %s ORDER BY work_date,restaurant_key LIMIT 62001""",
        interval,
    )
    imported = defaultdict(dict)
    for row in cur:
        # Never round a partial multi-point day as if it were the entire day.
        need(not row["incomplete"] and cur.rownumber <= 62000)
        imported[row["user_id"], row["work_date"]][row["restaurant_key"]] = row
    for (uid, day), cells in imported.items():
        rounded = allocate_daily_minutes({key: r["worked_minutes"] for key, r in cells.items()}, step)
        employees[uid]["imported_by_date"][day.isoformat()] = {
            k: {
                "h": rounded[k] / 60,
                "minutes": rounded[k],
                "raw_minutes": r["worked_minutes"],
                "s": r["status"],
                "rk": k,
                "imported": True,
            }
            for k, r in cells.items()
        }
    cur.execute(
        """SELECT user_id,work_date,hours,status,restaurant_key,incomplete,
                          to_char(start_time,'HH24:MI') st,to_char(end_time,'HH24:MI') et
                   FROM records WHERE work_date BETWEEN %s AND %s LIMIT 62001""",
        interval,
    )
    for row in cur:
        need(not row["incomplete"] and cur.rownumber <= 62000)
        uid, day = row["user_id"], row["work_date"]
        cell = {
            "h": float(row["hours"] or 0),
            "s": row["status"] or "work",
            "rk": row["restaurant_key"],
            "st": row["st"] or "",
            "et": row["et"] or "",
        }
        if (uid, day) not in imported:
            raw = round(cell["h"] * 60)
            minutes = round_daily_minutes(raw, step)
            cell.update(raw_minutes=raw, minutes=minutes, h=minutes / 60)
        employees[uid]["data"][str(day.day)] = cell
        employees[uid]["data_by_date"][day.isoformat()] = cell
    return {"employees": list(employees.values())}
