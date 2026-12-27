"""Batch equivalent of schedule_roster.service_eligible_ids' database read.

Caller authenticates, bounds and verifies map/flags before and after; use one
read-only repeatable-read transaction with a short statement timeout.
Internal IDs must never be serialized to the client.
"""
from datetime import date

from routes.mobile_week import _norm
from routes.schedule_roster import _ACTIVE, _projection, roster_monday
from utils.iiko_roster_network import NetworkPoint

_MAX_POINTS = 15
_MAX_SLOTS = 1000
_EXCLUDED = ("", "тайный гость", "специалист по стандартам")
_NON_RESTAURANT = ("", "office", "офис")

def is_restaurant_entry(key, name):
    """Apply the same directory normalization after the active SQL join."""
    return _norm(key) not in _NON_RESTAURANT and _norm(name) not in _NON_RESTAURANT


def is_roster_position(position):
    return _norm(position) not in _EXCLUDED


def eligible_points(cur, points, today, start, cross):
    if (type(points) is not dict or len(points) > _MAX_POINTS or type(today) is not date
            or type(start) is not date or type(cross) is not bool):
        return None
    ids_by_key = {}
    seen = set()
    for key, point in points.items():
        if (type(point) is not NetworkPoint or type(key) is not str or key != point.restaurant_key
                or point.date != today or type(point.employees) is not tuple
                or not 1 <= len(point.employees) <= 100):
            return None
        ids = tuple(uid for uid, _ in point.employees)
        if any(type(uid) is not int or not 0 < uid <= 2**63-1 or uid in seen for uid in ids):
            return None
        if len(set(ids)) != len(ids):
            return None
        seen.update(ids)
        ids_by_key[key] = ids
    if not ids_by_key:
        return {}
    # Restaurant labels are public directory data, not employee names. Reuse
    # the exact Python normalizer instead of duplicating casefold in PostgreSQL.
    cur.execute(f"""SELECT r.key,r.name FROM restaurants r
                    WHERE r.key=ANY(%s) AND {_ACTIVE}""", (list(ids_by_key),))
    active = {r["key"] for r in cur.fetchall()
              if is_restaurant_entry(r["key"], r["name"])}
    result = {key: () for key in ids_by_key}
    if not active:
        return result

    # Compare exact mapped pairs; no FD/employee-history records leave SQL.
    cur.execute("""SELECT u.user_id, u.restaurant_key, u.position
                   FROM unnest(%s::text[], %s::bigint[]) AS m(key,uid)
                   JOIN users u ON u.user_id=m.uid AND u.restaurant_key=m.key
                   WHERE u.full_name IS NOT NULL AND u.full_name<>'' AND
                         NOT COALESCE(u.is_fired,FALSE)
                     AND NOT COALESCE(u.office_employee,FALSE)
                     AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)""",
                ([key for key in sorted(active) for _ in ids_by_key[key]],
                 [uid for key in sorted(active) for uid in ids_by_key[key]]))
    eligible = {key: [] for key in active}
    for r in cur.fetchall():
        if is_roster_position(r["position"]):
            eligible[r["restaurant_key"]].append(r["user_id"])
    queried = sorted(key for key in active if eligible[key])
    if not queried or start > today:
        result.update((key, tuple(sorted(eligible[key]))) for key in queried)
        return result

    # The unexpanded latest JSON determines each point's work before LATERAL
    # expansion. Keep only the employee IDs whose eligibility is being tested.
    cur.execute(f"""WITH latest AS MATERIALIZED (
        SELECT DISTINCT ON (restaurant_key) restaurant_key,work_date,shifts
        FROM schedule_day_publications WHERE restaurant_key=ANY(%s) AND work_date=%s
        ORDER BY restaurant_key,revision DESC
      ), sized AS MATERIALIZED (
        SELECT restaurant_key, work_date, shifts,
           CASE WHEN jsonb_typeof(shifts)='array' THEN jsonb_array_length(shifts) END AS n
        FROM latest
      ), requested AS (
        SELECT * FROM unnest(%s::text[], %s::bigint[]) AS m(key,uid)
      )
      SELECT l.restaurant_key,l.work_date,l.n,
             s.item->'start' AS begin_at,s.item->'end' AS end_at,
             COALESCE(worker.has_name,FALSE) AS has_name,worker.position,worker.role_title,
             s.item->'employee_id' AS planned_user_id,worker.user_id AS worker_id,
             worker.explicit_assignment,worker.assignment_same_home
      FROM sized l
      LEFT JOIN LATERAL (
          SELECT item FROM jsonb_array_elements(
              CASE WHEN l.n<=%s THEN l.shifts ELSE '[]'::jsonb END
          ) AS items(item)
          JOIN requested m ON m.key=l.restaurant_key AND items.item->'employee_id'=to_jsonb(m.uid)
      ) s ON TRUE
      LEFT JOIN LATERAL (
         SELECT u.user_id,(u.full_name IS NOT NULL AND u.full_name<>'') AS has_name,
               u.position,p.name AS role_title,
               s.item ? 'assignment_home' AS explicit_assignment,
               u.restaurant_key=l.restaurant_key AS assignment_same_home
         FROM users u JOIN positions p ON s.item->'role_id'=to_jsonb(p.id)
         JOIN restaurants home ON home.key=u.restaurant_key
         WHERE s.item->'employee_id'=to_jsonb(u.user_id) AND (
             (NOT (s.item ? 'assignment_home') AND u.restaurant_key=l.restaurant_key)
             OR (%s AND s.item->>'assignment_home'=u.restaurant_key
                 AND {_ACTIVE.replace('r.', 'home.')}
                 AND NOT COALESCE(u.is_super_admin,FALSE))
           )
           AND NOT COALESCE(u.is_fired,FALSE) AND NOT COALESCE(u.office_employee,FALSE)
           AND NOT COALESCE(p.is_archived,FALSE)
           AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
      ) worker ON TRUE
      ORDER BY l.restaurant_key,begin_at""",
                (queried, today, [key for key in queried for _ in eligible[key]],
                 [uid for key in queried for uid in eligible[key]], _MAX_SLOTS, cross))
    rows = {key: [] for key in queried}
    bad = set()
    for row in cur.fetchall():
        key = row["restaurant_key"]
        if type(row["n"]) is not int or not 0 <= row["n"] <= _MAX_SLOTS:
            bad.add(key)
            continue
        rows[key].append({**row, "full_name":"_" if row["has_name"] else None})
    monday = roster_monday(today,"current")
    for key in queried:
        if key in bad:
            result[key] = None
        else:
            _, indexes = _projection("_", monday, today, rows[key],
                                     private_ids=tuple(eligible[key]), allow_no_plan=True, allow_split=True, allow_detached=True)
            result[key] = tuple(sorted(uid for uid, idx in indexes.items() if idx is not None))
    return result
