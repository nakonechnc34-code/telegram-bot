"""Explicit owner correction of today's already confirmed rating card.

No schedule changes, no overview/complaint replay, no original claim deletion.
"""
from datetime import datetime,timezone
import hashlib
import json
import os
import re
from psycopg2.extras import RealDictCursor
from routes import yandex_ratings as r
from utils.yandex_rating_image import card


def enabled():
    return os.getenv("WOKKER_YANDEX_RATINGS_CORRECTION")=="1" and r.worker_enabled()


def version(mapping_revision,active,rows):
    # Same scoped displayed content cannot be sent again just by reloading a
    # source or changing its timestamp. Mapping and active keys are bound.
    body={"mapping":mapping_revision,"scope":sorted((p["key"],p["name"]) for p in active),
          "rows":rows}
    return hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()


def context(cur,key,uid,sid,rev,now):
    if not enabled():
        raise r.Conflict
    r.actor(cur,key,uid)
    r.owner_current(cur,uid)
    b=r.schedule(cur,uid,sid,rev,True)
    at=r.due(b,now)
    if at is None:
        raise r.Conflict
    r.target_ok(cur,b["chat_id"],b["topic_id"])
    # The current exact revision/target must match today's original confirmed send.
    cur.execute("""SELECT receipt FROM wokker_yandex_ratings.dispatch
        WHERE schedule_id=%s AND report_date=%s AND scheduled_at=%s AND kind='ratings'
          AND revision=%s AND chat_id=%s AND topic_id=%s AND state='sent' FOR SHARE""",
        (sid,at.date(),at,rev,b["chat_id"],b["topic_id"]))
    original=cur.fetchone()
    if not original or not original["receipt"]:
        raise r.Conflict
    mapping=r.setting(cur,uid,True)
    active=r.scope_points(cur,b["territory_id"])
    if not mapping or not active or not all(all(mapping["mapping"].get(p["key"],{}).get(src) for src in r.SOURCES) for p in active):
        raise r.Conflict
    rows,status=r.report(cur,mapping,active,now)
    # Corrections concern current verified Vendor ratings and five-star counts;
    # missing Maps or count values must remain visibly unavailable, never zero.
    if not status["vendor"] or not status["vendor"]["fresh"] or not any(row["vendor"] is not None for row in rows):
        raise r.Conflict
    digest=version(str(mapping["revision"]),active,rows)
    return b,at,rows,digest


def claim_key(b,at,digest):
    return str(b["schedule_id"]),at.date(),at,b["chat_id"],b["topic_id"],digest


def current_claim(cur,b,at,digest):
    cur.execute("""SELECT state FROM wokker_yandex_ratings.correction
        WHERE schedule_id=%s AND report_date=%s AND scheduled_at=%s
        AND chat_id=%s AND topic_id=%s AND content_hash=%s""",claim_key(b,at,digest))
    return cur.fetchone()


def action(key,uid,op,body):
    preview=op=="correction_preview"
    if not preview and op!="correct_ratings":
        raise ValueError
    r.fields(body,("schedule_id","revision") if preview else ("schedule_id","revision","version","confirmed"))
    sid,rev=r.revision(body["schedule_id"]),r.revision(body["revision"])
    if not preview and (body["confirmed"] is not True or type(body["version"]) is not str or not re.fullmatch(r"[a-f0-9]{64}",body["version"])):
        raise ValueError
    with r.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        r.set_short_lock_timeout(cur)
        r.locks(cur)
        b,at,rows,digest=context(cur,key,uid,sid,rev,datetime.now(timezone.utc))
        claim=current_claim(cur,b,at,digest)
        if preview:
            return {"version":digest,"available":not bool(claim),"state":claim["state"] if claim else "ready",
                "restaurants":len(rows),"vendor":sum(row["vendor"] is not None for row in rows),
                "maps":sum(row["maps"] is not None for row in rows),
                "five_star_counts":sum(row["number_of_five_star_reviews"] is not None for row in rows)}
        if digest!=body["version"] or claim:
            raise r.Conflict
    client=r.api()
    r.private_topic(client,b["chat_id"])
    with r.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        r.set_short_lock_timeout(cur)
        r.locks(cur)
        b,at,rows,digest=context(cur,key,uid,sid,rev,datetime.now(timezone.utc))
        if digest!=body["version"]:
            raise r.Conflict
        cur.execute("""INSERT INTO wokker_yandex_ratings.correction
            (schedule_id,report_date,scheduled_at,chat_id,topic_id,content_hash,revision,state)
            VALUES(%s,%s,%s,%s,%s,%s,%s,'attempted') ON CONFLICT DO NOTHING RETURNING state""",
            (*claim_key(b,at,digest),rev))
        if not cur.fetchone():
            raise r.Conflict
        durable=claim_key(b,at,digest)
    # Claim committed before provider upload; never retry attempted/unconfirmed.
    outcome="skipped"
    receipt=None
    with r.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        r.set_short_lock_timeout(cur)
        # Same bounded row locks as the normal sender; do not hold shared
        # review/topic advisory locks across a provider network call.
        try:
            b,at,rows,digest=context(cur,key,uid,sid,rev,datetime.now(timezone.utc))
            if durable!=claim_key(b,at,digest):
                raise r.Conflict
            claim=current_claim(cur,b,at,digest)
            if not claim or claim["state"]!="attempted":
                raise r.Conflict
            png=card(at,rows,correction=True)
            r.actor(cur,key,uid)
            if not enabled():
                raise r.Conflict
            outcome="unconfirmed"
            receipt=r.send_photo(client,b["chat_id"],b["topic_id"],png)
            if type(receipt) is int and receipt>0:
                outcome="sent"
        except (r.Conflict,PermissionError):
            pass
        except Exception:
            outcome="unconfirmed"
        cur.execute("""UPDATE wokker_yandex_ratings.correction SET state=%s,receipt=%s
            WHERE schedule_id=%s AND report_date=%s AND scheduled_at=%s AND chat_id=%s AND topic_id=%s
              AND content_hash=%s AND state='attempted'""",(outcome,receipt if outcome=="sent" else None,*durable))
    return {"state":outcome}
