"""CI-only transaction proof of selected-item approval; no runtime route/provider.

Uses actual shared V1 claim transaction. Do not mount or import in deployment.
A necessary prerequisite remains independently established source authorization
and current proof fetched by a real authenticated server endpoint.
"""
from datetime import timedelta
import hmac
from hashlib import sha256
from utils import vendor_order_alert_sender as sender
from utils import vendor_periodic_stage as health
from utils import vendor_reverse_snapshot as wire
from utils import vendor_deferred_comment as deferred
from utils import vendor_attempted_hold as hold
from routes import vendor_reviews as v

TABLE="public.vendor_selected_manual_lab_decision"


class Preview(Exception):
    def __init__(self,result):self.result=result


def decision(initial,snapshot,proofs,permit,clock,session,owner,index=None,*,approval=None,confirm=False):
    """No provider call; committed claim is only returned to the CI harness."""
    if approval is None:
        if type(index) is not int or index<0 or confirm is not False:raise ValueError
    elif (index is not None or confirm is not True or type(approval) is not dict
          or set(approval)!={"selector","until","digest"}):raise ValueError
    stamp=clock()

    def select(cur,cfg,uid,feed,receipt,routes,eligible):
        cur.execute("SELECT current_database() AS name,current_user AS role")
        env=cur.fetchone()
        if env["name"]!="yandex_collector_test" or env["role"]!="collector_ci":
            raise PermissionError
        v.actor(cur,session,owner)
        if uid!=owner or not sender._retry_margin(initial,snapshot,permit,clock()):
            raise PermissionError
        now=clock()
        def payload(row,item,target):
            # All values originated from the actual locked sender proof/route.
            if row["first_seen"].astimezone(health.MOSCOW).date()!=now.astimezone(health.MOSCOW).date():
                raise ValueError
            checked=health.timestamp(item.get("checked_at",item["first_seen"]))
            if not now-timedelta(seconds=225)<=checked<=now:raise ValueError
            return dict(owner=uid,session=hmac.new(cfg[4],session.encode(),sha256).hexdigest(),
                        pins=list(cfg[:3]),identity=row["observation_hash"],first_seen=row["first_seen"].isoformat(),
                        displayed=row["display_day"].isoformat(),rating=row["rating"],point=row["restaurant_key"],
                        snapshot=snapshot.digest,receipt_queued=receipt["queued"],receipt_state=receipt["state"],proof=sender._digest(cfg,snapshot,item),
                        epoch=permit[0],source_from=permit[1].isoformat(),source_until=permit[2].isoformat(),
                        transport_until=initial[0].until.isoformat(),routes=routes,binding=target["binding_revision"])
        def seal(row,item,target,until):
            body=payload(row,item,target)
            selector=hmac.new(cfg[4],b"manual-ci-selector\x00"+body["identity"].encode(),sha256).hexdigest()
            digest=hmac.new(cfg[4],b"manual-ci-grant\x00"+wire.encode(dict(body,until=until)),sha256).hexdigest()
            return dict(selector=selector,digest=digest,until=until)
        def guard(row):
            ident=row["observation_hash"]
            hold.guard(cur,ident)
            cur.execute("SELECT 1 FROM "+sender.TABLE+" WHERE observation_hash=%s UNION ALL SELECT 1 FROM "+deferred.RECOVERY_CLAIMS+" WHERE observation_hash=%s LIMIT 1",(ident,ident))
            if cur.fetchone() or row["receipt"] is not None:raise ValueError
        if approval is None:
            if index>=len(eligible):raise ValueError
            row,item,target=eligible[index];guard(row)
            until=min(now+timedelta(seconds=30),permit[2]-timedelta(seconds=75),initial[0].until-timedelta(seconds=75))
            if until<=now:raise ValueError
            # Exception exits db context before any automatic deferral or claim is committed.
            raise Preview(seal(row,item,target,until.isoformat()))
        until=health.timestamp(approval["until"])
        if not now<until<=now+timedelta(seconds=30):raise ValueError
        matches=[]
        for i,(row,item,target) in enumerate(eligible):
            candidate=seal(row,item,target,approval["until"])
            if all(type(approval[k]) is str and hmac.compare_digest(candidate[k],approval[k]) for k in ("selector","digest","until")):
                matches.append(i)
        if len(matches)!=1:raise ValueError
        selected=matches[0];row,item,target=eligible[selected];guard(row)
        v.actor(cur,session,owner)
        if clock()>=until or not sender._retry_margin(initial,snapshot,permit,clock()):raise ValueError
        # Same transaction: durable consent consumed alongside unique attempt.
        cur.execute("INSERT INTO "+TABLE+" (decision_digest,observation_hash,owner_id,confirmed_at) VALUES(%s,%s,%s,%s)",
                    (approval["digest"],row["observation_hash"],owner,clock()))
        return selected
    try:
        result=sender._claim_one(initial,snapshot,proofs,permit,stamp,selection=select)
    except Preview as preview:
        return preview.result
    if approval is None or result is None:raise ValueError
    return result
