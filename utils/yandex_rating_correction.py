"""Explicit owner correction of a recent already confirmed rating card.

No schedule changes, no overview/complaint replay, no original claim deletion.
"""
from datetime import date,datetime,timedelta,timezone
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


def correction_slot(b,now,requested_date=None):
    """Today by default; yesterday only when explicitly selected, less than 24h old."""
    local=now.astimezone(r.MOSCOW)
    if requested_date is None or requested_date==local.date():
        return r.due(b,now)
    if requested_date!=local.date()-timedelta(days=1):
        return None
    yesterday_end=(local-timedelta(days=1)).replace(hour=23,minute=59,second=59,microsecond=999999)
    at=r.due(b,yesterday_end)
    return at if at is not None and timedelta(0)<now-at<timedelta(hours=24) else None


def prior_complete(rows,statuses):
    # The renewed card cannot misrepresent an incomplete prior report as corrected.
    return bool(rows and all(statuses[src] and statuses[src]["fresh"] for src in r.SOURCES)
                and all(row["vendor"] is not None and row["maps"] is not None
                        and row["number_of_five_star_reviews"] is not None
                        and row["next_user_rating"] is not None for row in rows))


def context(cur,key,uid,sid,rev,now,requested_date=None):
    if not enabled():
        raise r.Conflict
    r.actor(cur,key,uid)
    r.owner_current(cur,uid)
    b=r.schedule(cur,uid,sid,rev,True)
    # A selected Vendor-only schedule has no authorized Maps correction path.
    if r.rating_sources(b)==("vendor",):raise r.Conflict
    at=correction_slot(b,now,requested_date)
    if at is None:
        raise r.Conflict
    r.target_ok(cur,b["chat_id"],b["topic_id"])
    # The current exact revision/target must match the selected original confirmed send.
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
    observed_day=now.astimezone(r.MOSCOW).date()
    if at.date()!=observed_day and not prior_complete(rows,status):
        raise r.Conflict
    digest=version(str(mapping["revision"]),active,rows)
    return b,at,rows,digest,observed_day


def preview_token(digest,at,observed_day):
    # A midnight rollover or selecting a different original slot requires a new preview.
    return hashlib.sha256(f"{digest}:{at.isoformat()}:{observed_day.isoformat()}".encode()).hexdigest()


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
    fields=("schedule_id","revision") if preview else ("schedule_id","revision","version","confirmed")
    if type(body) is dict and "report_date" in body:
        fields+=("report_date",)
    r.fields(body,fields)
    requested_date=None
    if "report_date" in body:
        raw=body["report_date"]
        if type(raw) is not str or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",raw):
            raise ValueError
        requested_date=date.fromisoformat(raw)
    sid,rev=r.revision(body["schedule_id"]),r.revision(body["revision"])
    if not preview and (body["confirmed"] is not True or type(body["version"]) is not str or not re.fullmatch(r"[a-f0-9]{64}",body["version"])):
        raise ValueError
    with r.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        r.set_short_lock_timeout(cur)
        r.locks(cur)
        b,at,rows,digest,observed_day=context(cur,key,uid,sid,rev,datetime.now(timezone.utc),requested_date)
        claim=current_claim(cur,b,at,digest)
        if preview:
            return {"version":preview_token(digest,at,observed_day),"available":not bool(claim),"state":claim["state"] if claim else "ready",
                "report_date":at.date().isoformat(),"observed_date":observed_day.isoformat(),
                "restaurants":len(rows),"vendor":sum(row["vendor"] is not None for row in rows),
                "maps":sum(row["maps"] is not None for row in rows),
                "five_star_counts":sum(row["number_of_five_star_reviews"] is not None for row in rows)}
        if preview_token(digest,at,observed_day)!=body["version"] or claim:
            raise r.Conflict
    client=r.api()
    r.private_topic(client,b["chat_id"])
    with r.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        r.set_short_lock_timeout(cur)
        r.locks(cur)
        b,at,rows,digest,observed_day=context(cur,key,uid,sid,rev,datetime.now(timezone.utc),requested_date)
        if preview_token(digest,at,observed_day)!=body["version"]:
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
            b,at,rows,digest,observed_day=context(cur,key,uid,sid,rev,datetime.now(timezone.utc),requested_date)
            if durable!=claim_key(b,at,digest) or preview_token(digest,at,observed_day)!=body["version"]:
                raise r.Conflict
            claim=current_claim(cur,b,at,digest)
            if not claim or claim["state"]!="attempted":
                raise r.Conflict
            png=card(at,rows,correction=True,observed_day=observed_day)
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
