"""Owner-only second territory for the reviewed Vendor order-observation stream.

No source or scheduler. Existing full snapshot, global identity and primary
binding are retained. The second destination is bound once per new claim.
"""
import os
from datetime import datetime, timezone
from uuid import uuid4

from psycopg2.extras import RealDictCursor
from routes import vendor_reviews as v

FLAG="WOKKER_VENDOR_OBSERVATION_TERRITORIES_V2"
TABLE="wokker_vendor_reviews.order_observation_second_binding"
ROUTES="wokker_vendor_reviews.order_observation_route"


def enabled():
    return os.getenv(FLAG)=="1"



CUTOVER_FLAG="WOKKER_VENDOR_TERRITORY_CUTOVER_ALLOWED"
LEGACY_CUTOVER_FLAG="WOKKER_VENDOR_OBSERVATION_TERRITORY_CUTOVER_ALLOWED"


def cutover_enabled():
    # Prefer the short deployment-friendly name. Existing installations may
    # use the legacy alias; explicitly conflicting values must fail closed.
    current=os.getenv(CUTOVER_FLAG)
    legacy=os.getenv(LEGACY_CUTOVER_FLAG)
    if current is not None and legacy is not None and current!=legacy:
        return False
    return enabled() and (current if current is not None else legacy)=="1"


def prospective(cur,b,allowed,names):
    """Inactive, verified second destination, explicit full disjoint coverage."""
    if not cutover_enabled():raise v.Conflict
    second=binding(cur)
    if not second or second["activated_at"] or second["test_state"]!="sent" or not second["test_receipt"]:
        raise v.Conflict
    primary=v.observation_delivery_territory(cur,b)
    if not primary["ready"] or {p["key"] for p in primary["points"]}!=allowed:raise v.Conflict
    name,points=validate(cur,b,second,primary)
    other={p["key"] for p in points}
    if allowed&other or allowed|other!=set(names):raise v.Conflict
    return {
        "primary":{"binding":b,"territory_id":int(primary["territory_id"]),"name":primary["name"],"points":allowed},
        "secondary":{"binding":second,"territory_id":second["territory_id"],"name":name,"points":other}
    }


def activate_reviewed(cur,plan,feed,now):
    """Only invoked by the exact snapshot preparation transaction."""
    if not cutover_enabled():raise v.Conflict
    second=plan["secondary"]["binding"]
    cur.execute("UPDATE "+TABLE+" SET activated_at=%s,baseline_observed_at=%s WHERE singleton AND revision=%s AND activated_at IS NULL AND test_state='sent'",
                (now,feed["observed_at"],str(second["revision"])))
    if cur.rowcount!=1:raise v.Conflict


def schema(cur):
    cur.execute("SELECT to_regclass(%s) AS binding,to_regclass(%s) AS routes",(TABLE,ROUTES))
    rows=cur.fetchone()
    if bool(rows["binding"])!=bool(rows["routes"]):raise v.Conflict
    return bool(rows["binding"])


def binding(cur):
    if not schema(cur):
        if enabled():raise v.Conflict
        return None
    cur.execute("SELECT * FROM "+TABLE+" WHERE singleton FOR UPDATE")
    return cur.fetchone()


def point_sets(cur, primary, territory):
    cur.execute("SELECT user_id,full_name FROM wokker_yandex_acl.territories() ORDER BY user_id")
    territories={x["user_id"]:x["full_name"] for x in cur.fetchall()}
    if not primary["ready"] or territory not in territories or str(territory)==primary["territory_id"]:
        raise v.Conflict
    cur.execute("SELECT key,name FROM wokker_yandex_acl.active_points(NULL,%s) ORDER BY key",(territory,))
    points=[dict(x) for x in cur.fetchall()]
    if not points or len(points)>200 or set(p["key"] for p in points)&set(p["key"] for p in primary["points"]):
        raise v.Conflict
    return territories[territory],points


def verify_target(cur,chat,topic,territory):
    v.target_ok(cur,chat,topic)
    cur.execute("""SELECT 1 FROM wokker_yandex_ratings.binding WHERE chat_id=%s AND topic_id=%s
                   AND territory_id IS DISTINCT FROM %s LIMIT 1""",(chat,topic,territory))
    if cur.fetchone():raise v.Conflict


def validate(cur,b,second,primary):
    if (second["owner_id"]!=b["owner_id"] or str(second["primary_revision"])!=str(b["revision"])
            or second["chat_id"]==b["chat_id"] or not primary["ready"]
            or str(second["primary_territory_id"])!=primary["territory_id"]
            or sorted(p["key"] for p in primary["points"])!=second["primary_point_keys"]):
        raise v.Conflict
    name,points=point_sets(cur,primary,second["territory_id"])
    if sorted(p["key"] for p in points)!=second["point_keys"]:raise v.Conflict
    verify_target(cur,second["chat_id"],second["topic_id"],second["territory_id"])
    return name,points


def routing(cur,b,allowed):
    """Return exact deterministic routes and frozen registry under existing locks."""
    second=binding(cur)
    if not second or second["activated_at"] is None:return None
    if not enabled():raise v.Conflict
    primary=v.observation_delivery_territory(cur,b)
    if not primary["ready"] or {p["key"] for p in primary["points"]}!=allowed:raise v.Conflict
    name,points=validate(cur,b,second,primary)
    if second["test_state"]!="sent" or not second["test_receipt"]:raise v.Conflict
    return {
        "primary":{"binding":b,"territory_id":int(primary["territory_id"]),"name":primary["name"],"points":allowed},
        "secondary":{"binding":second,"territory_id":second["territory_id"],"name":name,
                     "points":{p["key"] for p in points}}
    }


def evidence(plan):
    if plan is None:return None
    return [{"revision":str(x["binding"]["revision"]),"territory":x["territory_id"],
             "target":[x["binding"]["chat_id"],x["binding"]["topic_id"]],
             "categories":[x["binding"][k] for k in v.CATEGORY_FIELDS],
             "points":sorted(x["points"]),
             "activated_at":x["binding"]["activated_at"].isoformat() if "activated_at" in x["binding"] and x["binding"]["activated_at"] else None} for x in plan.values()]


def choose(plan,b,allowed,point,rating,observed_at=None):
    if plan is None:
        return {"binding":b} if point in allowed and v.eligible(b,rating) else None
    return next((x for x in plan.values() if point in x["points"] and v.eligible(x["binding"],rating)
                 and (observed_at is None or x is plan["primary"] or observed_at>x["binding"]["activated_at"])),None)


def destination(x):
    return {"binding_revision":str(x["binding"]["revision"]),"territory_id":x["territory_id"],
            "chat_id":x["binding"]["chat_id"],"topic_id":x["binding"]["topic_id"]}


def bind_claim(cur,ident,route):
    d=destination(route)
    cur.execute("INSERT INTO "+ROUTES+" (observation_hash,binding_revision,territory_id,chat_id,topic_id) VALUES(%s,%s,%s,%s,%s)",
                (ident,d["binding_revision"],d["territory_id"],d["chat_id"],d["topic_id"]))


def pinned(cur,plan,b,allowed,row):
    route=choose(plan,b,allowed,row["restaurant_key"],row["rating"])
    if plan is None:return route
    cur.execute("SELECT binding_revision,territory_id,chat_id,topic_id FROM "+ROUTES+" WHERE observation_hash=%s",(row["observation_hash"],))
    pin=cur.fetchone()
    if not pin or route is None:return None
    return route if dict(pin,binding_revision=str(pin["binding_revision"]))==destination(route) else None


def clear(cur,uid):
    from utils import vendor_observation_transport as obs
    cur.execute("SELECT 1 FROM wokker_vendor_reviews.order_observation_seen WHERE state IN ('pending','attempted','unconfirmed') LIMIT 1")
    if cur.fetchone():raise v.Conflict
    legacy=obs._legacy_counts(cur,uid)
    if legacy["pending"] or legacy["uncertain"]:raise v.Conflict


def status(cur,b,second):
    primary=v.observation_delivery_territory(cur,b)
    cur.execute("SELECT user_id,full_name FROM wokker_yandex_acl.territories() ORDER BY full_name,user_id")
    ids=[{"id":str(x["user_id"]),"name":x["full_name"]} for x in cur.fetchall() if str(x["user_id"])!=primary["territory_id"]]
    result={"available":True,"territories":ids,"binding":None}
    if cutover_enabled():result["reviewed_cutover_available"]=True
    if second:
        valid=True
        try:name,points=validate(cur,b,second,primary)
        except v.Conflict:valid=False;name=None;points=[]
        result["binding"]={"revision":str(second["revision"]),"territory_id":str(second["territory_id"]),
            "name":name,"points":points,"valid":valid,"topic_link":second["topic_link"],
            **{k:second[k] for k in v.CATEGORY_FIELDS},"test_state":second["test_state"],
            "active":second["activated_at"] is not None}
    return result


def _locks(cur,key,uid):
    cur.execute("SET LOCAL lock_timeout='2s'")
    cur.execute("SET LOCAL statement_timeout='10s'")
    for lock in (572440190,572440191,572440192,572440193):
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(lock,))
    v.actor(cur,key,uid)
    if not enabled() or not schema(cur):raise v.Conflict
    b=v.lock_binding(cur,uid)
    if not b or b["test_state"]!="sent" or not b["test_receipt"] or not b["vendor_enabled"]:raise v.Conflict
    return b,binding(cur)


def _now():return datetime.now(timezone.utc)


def action(key,uid,body,now=None):
    """Owner-only control plane. Test has its own durable one-shot receipt."""
    from utils import vendor_observation_transport as obs
    if type(body) is not dict or type(body.get("operation")) is not str:raise ValueError
    op=body["operation"]
    if op=="read" and not enabled():
        with v.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:v.actor(cur,key,uid)
        return {"available":False}
    now=now or _now()
    with v.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        b,second=_locks(cur,key,uid)
        if op=="read" and set(body)=={"operation"}:return status(cur,b,second)
        if op=="save":
            if set(body)!={"operation","revision","territory_id","topic_link",*v.CATEGORY_FIELDS,"confirm"} or body["confirm"] is not True:
                raise ValueError
            if (str(second["revision"]) if second else None)!=body["revision"] or (second and (second["activated_at"] or second["test_state"] in ("attempted","unconfirmed"))):raise v.Conflict
            if type(body["territory_id"]) is not str or not body["territory_id"].isdigit() or len(body["territory_id"])>18:raise ValueError
            territory=int(body["territory_id"])
            chat,topic=v.parse_link(body["topic_link"])
            if type(chat) is not int or not -(2**63)<chat<0 or chat==b["chat_id"]:raise ValueError
            cats=[body[k] for k in v.CATEGORY_FIELDS]
            if any(type(x) is not bool for x in cats) or not any(cats):raise ValueError
            primary=v.observation_delivery_territory(cur,b)
            _,points=point_sets(cur,primary,territory)
            verify_target(cur,chat,topic,territory)
            clear(cur,uid)
            cur.execute("INSERT INTO "+TABLE+""" (singleton,revision,owner_id,primary_revision,primary_territory_id,primary_point_keys,territory_id,point_keys,chat_id,topic_id,topic_link,
                    complaint_enabled,neutral_enabled,praise_enabled,test_state) VALUES(true,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'untested')
                    ON CONFLICT(singleton) DO UPDATE SET revision=EXCLUDED.revision,owner_id=EXCLUDED.owner_id,primary_revision=EXCLUDED.primary_revision,
                    primary_territory_id=EXCLUDED.primary_territory_id,primary_point_keys=EXCLUDED.primary_point_keys,
                    territory_id=EXCLUDED.territory_id,point_keys=EXCLUDED.point_keys,chat_id=EXCLUDED.chat_id,topic_id=EXCLUDED.topic_id,
                    topic_link=EXCLUDED.topic_link,complaint_enabled=EXCLUDED.complaint_enabled,neutral_enabled=EXCLUDED.neutral_enabled,
                    praise_enabled=EXCLUDED.praise_enabled,test_state='untested',test_receipt=NULL,activated_at=NULL,baseline_observed_at=NULL""",
                (str(uuid4()),uid,str(b["revision"]),int(primary["territory_id"]),sorted(p["key"] for p in primary["points"]),territory,sorted(p["key"] for p in points),chat,topic,body["topic_link"].strip(),*cats))
            return status(cur,b,binding(cur))
        if set(body)!={"operation","revision","confirm"} or body["confirm"] is not True or not second or str(second["revision"])!=body["revision"]:
            raise v.Conflict
        if op=="disable":
            clear(cur,uid)
            cur.execute("UPDATE "+TABLE+" SET activated_at=NULL,baseline_observed_at=NULL WHERE singleton")
            return status(cur,b,binding(cur))
        validate(cur,b,second,v.observation_delivery_territory(cur,b))
        if op=="activate":
            if cutover_enabled():raise v.Conflict
            if second["activated_at"] or second["test_state"]!="sent" or not obs._review_cutover():raise v.Conflict
            cfg=obs.config()
            current,primary,mapping,names,allowed=obs.locked_context(cur,cfg)
            if current!=uid or str(primary["revision"])!=str(b["revision"]) or not set(second["point_keys"]).issubset(names):raise v.Conflict
            feed=obs._feed(cur)
            obs.check_feed(feed,uid,cfg,obs.expected_scope(mapping,cfg[4]))
            obs._check_fresh(feed,now)
            if feed["display_day"]!=now.astimezone(v.MOSCOW).date():raise v.Conflict
            clear(cur,uid)
            cur.execute("UPDATE "+TABLE+" SET activated_at=%s,baseline_observed_at=%s WHERE singleton",(now,feed["observed_at"]))
            return status(cur,b,binding(cur))
        if op!="test" or not v.allow_tests() or second["test_state"]!="untested" or second["activated_at"]:raise v.Conflict
        cur.execute("UPDATE "+TABLE+" SET test_state='attempted' WHERE singleton")
        # Commit before the provider call. Unknown provider result is terminal.
    with v.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        b,latest=_locks(cur,key,uid)
        if not latest or str(latest["revision"])!=body["revision"] or latest["test_state"]!="attempted" or not v.allow_tests():raise v.Conflict
        validate(cur,b,latest,v.observation_delivery_territory(cur,b))
        try:
            client=v.api()
            v.verify_group(client,latest["chat_id"])
            receipt=v.send(client,latest["chat_id"],latest["topic_id"],"<b>WOKKER</b> · Проверка второй территории. Отзывы не отправлялись.")
        except Exception:receipt=None
        good=type(receipt) is int and receipt>0
        cur.execute("UPDATE "+TABLE+" SET test_state=%s,test_receipt=%s WHERE singleton",("sent" if good else "unconfirmed",receipt if good else None))
        return status(cur,b,binding(cur))
