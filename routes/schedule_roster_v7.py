"""V7 private mobile roster. Single bounded plan and exact-generation cache reads.
No direct provider calls, writes, inferred matches, or desktop grants.
"""
from collections import defaultdict
from datetime import date, timedelta
import os

from psycopg2 import Error as DatabaseError
from psycopg2.extras import RealDictCursor
from db import get_conn
from routes import schedule_roster as roster
from routes import schedule_iiko_network as network
from utils import iiko_roster_sync_store as store
from utils.native_roster_day import selected_projection
from utils.schedule_access import publication_start, schedule_role
from utils.portal_policy import Role
from utils import iiko_roster_link_read as reviewed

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


def facts_enabled(actor, native, target, today, plan_only):
    if plan_only or target>today or not network._shared_on():
        return False
    if os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED") != "1":
        return False
    if native and os.getenv("WOKKER_NATIVE_ANDROID_IIKO_FACTS_ENABLED") != "1":
        return False
    if schedule_role(actor) is Role.MANAGER:
        return False
    return actor.get("is_super_admin") is True or (schedule_role(actor) in
        {Role.TERRITORY,Role.HR,Role.PROJECT} and os.getenv("WOKKER_SCHEDULE_ROSTER_V7_SUPERVISOR_FACTS_ENABLED")=="1")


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


def _summary(point, day, planned, people, hit, wanted):
    result={"key":point["key"],"name":point["name"],"planned_count":None if planned is None else len(planned),
            "confirmed_count":None,"attendance_state":"unavailable" if wanted else "plan_only","observed_at":None}
    if not wanted or hit is None or hit.state not in ("ready","empty"):
        return result
    result["observed_at"]=hit.observed_at.isoformat()
    # Only identities with exact current plan links count toward the denominator.
    # Split shifts are one employee. Outside/detached never inflate this count.
    if planned is None:
        result["attendance_state"]="partial"
        # A missing publication has no plan denominator. Preserve the known
        # positive actual count separately; never claim an empty/complete day.
        actual=len({f.user_id for f in hit.facts if f.user_id in people
                    and people[f.user_id][0] is not None})
        if actual:
            result["confirmed_actual_count"]=actual
        return result
    eligible={uid for uid,(indexes,_) in people.items() if isinstance(indexes,list) and indexes}
    confirmed=len({f.user_id for f in hit.facts} & planned & eligible)
    # A complete provider read over all visible planned IDs, with reconciled
    # source counts, is required to claim a numeric zero/full coverage.
    complete=(planned<=eligible and hit.source_counts is not None
              and hit.source_counts[1]==len(hit.facts))
    result["attendance_state"]=("ready" if confirmed else "empty") if complete else "partial"
    result["confirmed_count"]=confirmed if complete or confirmed else None
    return result


def read(account, session_key, body, *, native=False):
    if not candidate(account,native) or not session_key:
        return 403,None
    today=roster._today()
    day,key,plan_only=parse_body(body,today)
    now=network._now()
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
        wanted=facts_enabled(actor,native,day,today,plan_only)
        overlay=reviewed.enabled()
        def point_for(k, when):
            p=network.load_network_point(k,when,attendance_date=day)
            return p if p is not None and p.restaurant_key==k and p.date==day and p.valid_through is not None else None
        points={k:point_for(k,now) for k in keys} if wanted and not overlay else {}
        points={k:p for k,p in points.items() if p is not None}
        ids=sorted({uid for p in points.values() for uid,_ in p.employees})
        workers={}
        if ids:
            cur.execute("""SELECT u.user_id,u.restaurant_key,u.full_name,u.position FROM users u
                           WHERE u.user_id=ANY(%s) AND u.restaurant_key=ANY(%s)
                             AND NOT COALESCE(u.is_fired,FALSE)
                             AND NOT COALESCE(u.office_employee,FALSE)
                             AND NOT EXISTS (SELECT 1 FROM control_guest_identity_history g WHERE g.user_id=u.user_id)
                           FOR SHARE OF u""",(ids,keys))
            workers={(r["restaurant_key"],r["user_id"]):r for r in cur.fetchall() if r["full_name"]
                     and roster._norm(r["position"]) not in ("","тайный гость","специалист по стандартам")}
        rows=defaultdict(list)
        if keys and start<=day:
            for row in _read_published_rows_batch(cur,keys,day,cross):
                rows[row["restaurant_key"]].append(row)
                if len(rows[row["restaurant_key"]])>200:
                    return 503,None
        values={}
        scopes={}
        for choice in choices:
            k=choice["key"]
            mapped=tuple(uid for uid,_ in points[k].employees) if k in points else ()
            value=roster._projection(choice["name"],roster.roster_monday(day,"current"),today,rows[k],
                                     private_ids=mapped,fact_date=day,allow_no_plan=True,
                                     allow_split=True,allow_detached=True)
            week,indexes=value if mapped else (value,{})
            people={uid:(indexes[uid],workers[(k,uid)]) for uid in mapped if (k,uid) in workers}
            allowed=tuple(sorted(uid for uid,(matches,_) in people.items() if matches is not None))
            if allowed:
                scopes[k]=store.scope_from_point(points[k],allowed)
            selected=next(d for d in week["days"] if d["date"]==day.isoformat())
            planned=None if selected["shifts"] is None else {uid for row in rows[k] if (uid:=_visible_uid(row)) is not None}
            values[k]=(selected,planned,people)
        hits={}
        if scopes:
            # Cached facts are optional; an unavailable/old schema or timeout must
            # not discard the already-authorized published plan or trigger provider I/O.
            cur.execute('SAVEPOINT v7_cached_facts')
            try:
                with db.cursor() as snapshot_cur:
                    hits=store.read_many(snapshot_cur,list(scopes.values()),now)
            except (DatabaseError,ValueError):
                cur.execute('ROLLBACK TO SAVEPOINT v7_cached_facts')
            finally:
                cur.execute('RELEASE SAVEPOINT v7_cached_facts')
        clock=network._now()
        if (today!=roster._today() or not candidate(actor,native) or start!=publication_start()
                or cross!=roster.cross_assignments_enabled()
                or wanted!=facts_enabled(actor,native,day,today,plan_only)
                or overlay!=reviewed.enabled()
                or any(point_for(k,clock)!=points.get(k) for k in keys if wanted and not overlay)):
            return 503,None
        # Reuse the same locked actor/session grant as the legacy web roster.
        # The explicit report independently repeats the authorization check.
        coverage_hint={"attendance_cache_coverage_allowed":True} if (not native
            and account.get("is_super_admin") is True
            and roster._private_actor(cur,actor,require_superadmin=True)) else {}
        result={"date":day.isoformat(),"today":today.isoformat(),"scope":"territory" if role is Role.TERRITORY else "network","restaurants":[],**coverage_hint}
        for choice in choices:
            k=choice["key"]
            selected,planned,people=values[k]
            hit=hits.get(scopes[k].db_key()) if k in scopes else None
            if hit is not None and (hit.observed_at is None or not timedelta(0)<=clock-hit.observed_at<store.FRESH):
                hit=None
            summary=_summary(choice,selected,planned,people,hit,wanted)
            result["restaurants"].append(summary)
            if key:
                if hit is not None and hit.state in ("ready","empty"):
                    selected["attendance"]=network._cached_fact(selected,k,people,hit)
                detail=selected_projection({"days":[selected]},k,day.isoformat())
                # A partial map is never labelled verified empty in the detail.
                if summary["attendance_state"]=="partial" and detail["attendance"]["state"]=="empty":
                    detail["attendance"]={"state":"unavailable"}
                detail["summary"]=summary
                detail["today"]=today.isoformat()
                detail.update(coverage_hint)
                if role is Role.MANAGER:
                    detail["scope"]="own"
                return 200,detail
        return 200,result
