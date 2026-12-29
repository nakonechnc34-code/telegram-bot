"""V7 private mobile roster, published plans only; no iiko attendance integration."""
from collections import defaultdict
from datetime import date, timedelta
import os

from psycopg2.extras import RealDictCursor
from db import get_conn
from routes import schedule_roster as roster
from utils.native_roster_day import selected_projection
from utils.schedule_access import publication_start, schedule_role
from utils.portal_policy import Role

API_PATH = roster.API_PATH + "-v7"


def enabled(native=False):
    return (os.getenv("WOKKER_SCHEDULE_ROSTER_V7_ENABLED") == "1"
            and (roster.native_enabled() if native else roster.enabled()))


def candidate(account, native=False):
    if not enabled(native) or not account or account.get("is_fired"):
        return False
    if roster._norm(account.get("position")) in ("тайный гость","специалист по стандартам"):
        return False
    role = schedule_role(account)
    return role in roster._ROLES or (role is Role.MANAGER and
        os.getenv("WOKKER_SCHEDULE_ROSTER_V7_MANAGER_PLAN_ENABLED") == "1")


def is_manager(account):
    return schedule_role(account) is Role.MANAGER


def parse_body(body, today):
    if type(body) is not dict or not {"date"} <= set(body) <= {"date","restaurant","plan_only"}:
        raise ValueError("Invalid request")
    raw=body["date"]
    if type(raw) is not str or len(raw)!=10:
        raise ValueError("Invalid date")
    day=date.fromisoformat(raw)
    if day.isoformat()!=raw or not today-timedelta(days=7)<=day<=roster.roster_monday(today,"next")+timedelta(days=6):
        raise ValueError("Invalid date")
    key=body.get("restaurant")
    if "restaurant" in body and (type(key) is not str or not 1<=len(key)<=200 or
            any(ord(c)<32 or ord(c)==127 or 0xd800<=ord(c)<=0xdfff for c in key)):
        raise ValueError("Invalid restaurant")
    if "plan_only" in body and body["plan_only"] is not True:
        raise ValueError("Invalid plan_only")
    return day,key,body.get("plan_only") is True


def _read_published_rows_batch(cur, keys, day, cross):
    cur.execute("""WITH latest AS (
                      SELECT DISTINCT ON (restaurant_key,work_date) restaurant_key,work_date,revision,shifts
                      FROM schedule_day_publications
                      WHERE restaurant_key=ANY(%s) AND work_date=%s
                      ORDER BY restaurant_key,work_date,revision DESC
                   )
                   SELECT l.restaurant_key,l.work_date,l.revision AS publication_revision,s.item->'start' AS begin_at,s.item->'end' AS end_at,
                          worker.full_name,worker.position,worker.role_title,
                          s.item->'employee_id' AS planned_user_id, worker.user_id AS worker_id,
                          worker.explicit_assignment,worker.assignment_same_home
                   FROM latest l LEFT JOIN LATERAL jsonb_array_elements(l.shifts) s(item) ON TRUE
                   LEFT JOIN LATERAL (
                     SELECT u.user_id,u.full_name,u.position,p.name AS role_title,
                            s.item ? 'assignment_home' AS explicit_assignment,
                            u.restaurant_key=l.restaurant_key AS assignment_same_home
                     FROM users u JOIN positions p ON s.item->'role_id'=to_jsonb(p.id)
                     JOIN restaurants home ON home.key=u.restaurant_key
                     WHERE s.item->'employee_id'=to_jsonb(u.user_id) AND (
                         (NOT (s.item ? 'assignment_home') AND u.restaurant_key=l.restaurant_key)
                         OR (%s AND s.item->>'assignment_home'=u.restaurant_key
                             AND lower(btrim(COALESCE(home.force_status,'open'))) IN ('','open')
                             AND lower(btrim(home.key)) NOT IN ('','office','офис')
                             AND lower(btrim(home.name)) NOT IN ('','office','офис')
                             AND NOT COALESCE(u.is_super_admin,FALSE))
                     )
                       AND NOT COALESCE(u.is_fired,FALSE) AND NOT COALESCE(u.office_employee,FALSE)
                       AND NOT COALESCE(p.is_archived,FALSE)
                       AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                     FOR SHARE OF u,p,home
                   ) worker ON TRUE
                   ORDER BY l.restaurant_key,l.work_date,begin_at,worker.full_name,worker.role_title LIMIT 20101""",
                (keys, day, cross))
    return cur.fetchall()



def _visible_uid(row):
    pos,title=roster._norm(row["position"]),roster._norm(row["role_title"])
    a,b=row["begin_at"],row["end_at"]
    if (row["full_name"] and (row.get("explicit_assignment") or pos==title)
            and pos not in ("","тайный гость","специалист по стандартам")
            and title not in ("","тайный гость","специалист по стандартам")
            and type(a) is int and type(b) is int and 0<=a<b<=1440
            and type(row["worker_id"]) is int):
        return row["worker_id"]


def _summary(point,planned):
    # A retired source is unknown, never a measured zero. Keep the stable DTO
    # shape needed by existing web/native clients.
    return {"key":point["key"],"name":point["name"],"planned_count":None if planned is None else len(planned),
            "confirmed_count":None,"attendance_state":"plan_only","observed_at":None}


def read(account, session_key, body, *, native=False):
    if not candidate(account,native) or not session_key:
        return 403,None
    today=roster._today()
    day,key,_=parse_body(body,today)
    start=publication_start()
    cross=roster.cross_assignments_enabled()
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("SET LOCAL statement_timeout = '500ms'")
        cur.execute("SET LOCAL lock_timeout = '100ms'")
        actor=roster._actor(cur,account["user_id"],session_key)
        if not candidate(actor,native) or (native and actor["login"]!=account.get("login")):
            return 403,None
        role=schedule_role(actor)
        cur.execute(f"""SELECT r.key,r.name FROM restaurants r WHERE {roster._ACTIVE}
                        AND (%s OR (%s AND r.territory_manager_id=%s) OR (%s AND r.key=%s))
                        AND (%s::text IS NULL OR r.key=%s)
                        ORDER BY r.sort,r.name,r.key LIMIT 101 FOR SHARE OF r""",
                    (role in {Role.OWNER,Role.HR,Role.PROJECT},role is Role.TERRITORY,actor["user_id"],
                     role is Role.MANAGER,actor["restaurant_key"],key,key))
        choices=[dict(r) for r in cur.fetchall() if roster._norm(r["key"]) not in ("","office","офис")
                 and roster._norm(r["name"]) not in ("","office","офис")]
        if len(choices)>100:
            return 503,None
        if (key or role is Role.MANAGER) and not choices:
            return 403,None
        if role is Role.MANAGER:
            if len(choices)!=1:
                return 403,None
            key=choices[0]['key']
        keys=[r["key"] for r in choices]
        rows=defaultdict(list)
        if keys and start<=day:
            for row in _read_published_rows_batch(cur,keys,day,cross):
                rows[row["restaurant_key"]].append(row)
                if len(rows[row["restaurant_key"]])>200:
                    return 503,None
        if (today!=roster._today() or not candidate(actor,native) or start!=publication_start()
                or cross!=roster.cross_assignments_enabled()):
            return 503,None
        result={"date":day.isoformat(),"today":today.isoformat(),
                "scope":"territory" if role is Role.TERRITORY else "network","restaurants":[]}
        for choice in choices:
            k=choice["key"]
            week=roster._projection(choice["name"],roster.roster_monday(day,"current"),today,rows[k])
            selected=next(d for d in week["days"] if d["date"]==day.isoformat())
            planned=None if selected["shifts"] is None else {uid for row in rows[k] if (uid:=_visible_uid(row)) is not None}
            summary=_summary(choice,planned)
            result["restaurants"].append(summary)
            if key:
                detail=selected_projection({"days":[selected]},k,day.isoformat())
                detail["summary"]=summary
                detail["today"]=today.isoformat()
                if role is Role.MANAGER:
                    detail["scope"]="own"
                return 200,detail
        return 200,result
