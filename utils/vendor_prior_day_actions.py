"""Explicit owner-only prior-day approval and one-item dispatch actions."""
import asyncio
from datetime import timedelta
from hashlib import sha256
import hmac
import os
from uuid import uuid4,UUID
from psycopg2.extras import RealDictCursor,Json

from utils import vendor_observation_transport as obs
from utils import vendor_periodic_intake as auto
from utils import vendor_deferred_comment as deferred
from utils import vendor_prior_day_authority as authority
from utils import vendor_prior_day_receiver as receiver
from utils import vendor_prior_day_source as source
from utils import vendor_periodic_stage as stage
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_periodic_receiver as periodic
from utils import vendor_observation_territories as territorial
from utils import vendor_attempted_hold as hold

APPROVALS="wokker_vendor_reviews.order_observation_prior_day_approval"


def _selection(cur,session,uid,stamp,ctx,checked_at):
    initial,grant,base_sha=ctx
    cfg,owner,b,mapping,names,allowed,feed,route=auto.locked(cur,initial,stamp)
    if owner!=uid or receiver.context(stamp)!=ctx:raise obs.Reject
    obs.v.actor(cur,session,uid);obs._check_fresh(feed,stamp)
    today=stamp.astimezone(stage.MOSCOW).date()
    if feed["display_day"]!=today:raise obs.Reject
    plan=territorial.routing(cur,b,allowed)
    if plan is None:raise obs.Reject
    old=deferred.records(cur,cfg,uid)
    cur.execute("SELECT to_regclass(%s) AS a,to_regclass(%s) AS c",(APPROVALS,authority.CLAIMS))
    if not all(cur.fetchone().values()):raise obs.Reject
    cur.execute("SELECT * FROM "+deferred.SEEN+""" WHERE state='pending' AND visible
             AND receipt IS NULL AND order_number IS NOT NULL AND display_day=%s AND first_seen>%s
             ORDER BY observation_hash LIMIT 200 FOR UPDATE""",(today-timedelta(days=1),stamp-timedelta(hours=24)))
    rows=cur.fetchall()
    if len(rows)>=200:raise obs.Reject
    selected=[]
    for row in rows:
        ident=row["observation_hash"]
        if ident not in old:continue
        cur.execute("SELECT 1 FROM "+authority.CLAIMS+" WHERE observation_hash=%s",(ident,))
        if cur.fetchone():continue
        hold.guard(cur,ident)
        pin=territorial.pinned(cur,plan,b,allowed,row)
        if pin is None or old[ident]["route_sha256"]!=route:raise obs.Reject
        target=territorial.destination(pin)
        selected.append(dict(identity=ident,day=row["display_day"].isoformat(),first=row["first_seen"].isoformat(),
                   point=row["restaurant_key"],rating=row["rating"],origin=old[ident]["origin_snapshot_sha256"],
                   origin_proof=old[ident]["proof_sha256"],binding=target["binding_revision"]))
    if not 1<=len(selected)<=35:raise obs.Reject
    evidence=dict(owner=uid,pins=list(initial[0].pins),route=route,grant=grant[3].hex(),
                  base=base_sha,selected=selected,checked_at=checked_at.isoformat())
    return cfg,route,selected,authority._seal(cfg[4],b"vendor-prior-approval-v1",evidence)


def preview(session,uid,stamp):
    ctx=receiver.context(stamp)
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        _,_,selected,digest=_selection(cur,session,uid,stamp,ctx,stamp)
        return {"count":len(selected),"decision_digest":digest,"checked_at":stamp.isoformat(),"delivery":"not_started"}


def approve(session,uid,stamp,count,digest,checked_at):
    checked=stage.timestamp(checked_at)
    if not stamp-timedelta(minutes=2)<=checked<=stamp:raise obs.Reject
    ctx=receiver.context(stamp)
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,route,selected,actual=_selection(cur,session,uid,stamp,ctx,checked)
        if type(count) is not int or count!=len(selected) or type(digest) is not str or not hmac.compare_digest(digest,actual):
            raise obs.Reject
        # Exact owner decision is single use. No new approval for identical scope.
        initial,grant,base=ctx
        end=min(stamp+timedelta(minutes=30),initial[0].until,grant[2],stage.timestamp(os.environ["WOKKER_VENDOR_PERIODIC_PRIOR_DAY_PERMISSION_UNTIL"]))
        if end<=stamp+timedelta(minutes=6):raise obs.Reject
        ident=str(uuid4());entries=tuple((x["identity"],str(uuid4())) for x in selected)
        cur.execute("INSERT INTO "+APPROVALS+""" (approval_id,owner_id,decision_digest,route_sha256,
            grant_sha256,base_grant_sha256,not_before,until,entries)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(ident,uid,digest,route,grant[3].hex(),base,
            stamp,end,Json(entries)))
        return {"approval_id":ident,"count":count,"until":end.isoformat(),"delivery":"not_started"}


def _approval(cur,ident,uid,stamp,ctx):
    cur.execute("SELECT * FROM "+APPROVALS+" WHERE approval_id=%s AND owner_id=%s",(ident,uid))
    row=cur.fetchone()
    if (not row or not row["not_before"]<=stamp<row["until"]
            or row["grant_sha256"]!=ctx[1][3].hex() or row["base_grant_sha256"]!=ctx[2]):raise obs.Reject
    entries=tuple(tuple(x) for x in row["entries"])
    return row,(row["not_before"].isoformat(),row["until"].isoformat(),entries)


def issue_scope(session,uid,ident,stamp):
    """Protected operator handoff only, not a public endpoint or raw UI response.

    The caller stores returned policy and signed request in root-owned source
    config through an authorized private channel. No write/send is performed.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    ctx=receiver.context(stamp);initial,grant,base_sha=ctx
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg,owner,b,mapping,names,allowed,feed,route=auto.locked(cur,initial,stamp)
        if owner!=uid:raise obs.Reject
        approval_row,approval=_approval(cur,ident,uid,stamp,ctx)
        if approval_row["route_sha256"]!=route:raise obs.Reject
        entries=authority.locked_manifests(cur,initial,session,uid,approval,grant=grant,base_sha=base_sha,
                  stamp=stamp,authority=lambda:_approval(cur,ident,uid,stamp,ctx)[1])
        plan=territorial.routing(cur,b,allowed)
        if plan is None:raise obs.Reject
        routes={point:str(x["binding"]["revision"]) for x in plan.values() for point in x["points"]}
        if set(routes)!=set(mapping):raise obs.Reject
        prefix=periodic.PREFIX
        pem=os.environ[prefix+"CLIENT_CERT_PEM"];key=os.environ[prefix+"CLIENT_KEY_PEM"]
        signed=source.sign(tuple(x[0] for x in entries),pem,key)
        cert=x509.load_pem_x509_certificate(pem.encode("ascii"))
        fingerprint=sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
        policy=dict(version=source.VERSION,provider_allows_prior_day_comment_transfer=True,
            owner=authority._seal(cfg[4],b"vendor-prior-owner-v1",str(uid)),route_sha256=route,
            base_grant_sha256=base_sha,grant_sha256=grant[3].hex(),pins=list(initial[0].pins),
            epoch=grant[0],not_before=stage.timestamp(os.environ["WOKKER_VENDOR_PERIODIC_PRIOR_DAY_PERMISSION_FROM"]).isoformat(),
            until=stage.timestamp(os.environ["WOKKER_VENDOR_PERIODIC_PRIOR_DAY_PERMISSION_UNTIL"]).isoformat(),
            client_fingerprint=fingerprint,routes=routes,max_items=35)
        if not stage.timestamp(policy["not_before"])<=stage.timestamp(approval[0])<stage.timestamp(approval[1])<=stage.timestamp(policy["until"]):raise obs.Reject
        return wire.encode(policy),signed


def install_scope(session,uid,ident,stamp):
    """Owner-approved signed exact batch, transmitted only over existing pinned mTLS."""
    phase="prepare"
    try:
        policy,request=issue_scope(session,uid,ident,stamp)
        phase="receiver_context"
        meta=wire.decode(policy)
        ctx=receiver.context(stamp);initial=ctx[0]
        phase="tls_context"
        tls=periodic.client_context(periodic.PREFIX)
        content=wire.encode(wire.decode(request)["content"])
        count=len(wire.decode(content)["manifests"])
        expected=wire.encode({"state":"installed","scope_sha256":sha256(policy+content).hexdigest(),"count":count})
        phase="post"
        response=asyncio.run(peer._exchange(initial[0].address,peer.PORT,tls,"POST",source.POST_PATH,request,max_body=256))
        phase="receipt"
        if response!=expected or receiver.context(stage.now())!=ctx:raise obs.Reject
        return {"approval_id":ident,"count":count,"until":meta["until"],"handoff":"installed"}
    except Exception as exc:
        # Fixed phase and reason only: never exception messages, manifests,
        # addresses, credentials, response bodies, or order identifiers.
        reason=("wire_response" if isinstance(exc,wire.PullError) else
                "guard_rejected" if isinstance(exc,(obs.Reject,auto.Blocked,stage.Stop)) else
                "io" if isinstance(exc,OSError) else "unavailable")
        print("VENDOR_PRIOR_ISSUE_STOP phase="+phase+" reason="+reason,flush=True)
        raise


def source_policy(session,uid,ident,stamp):
    """Safe root provisioning metadata only; no order IDs, manifest or signing key."""
    policy,_=issue_scope(session,uid,ident,stamp)
    return {"source_policy":wire.decode(policy),"sha256":sha256(policy).hexdigest()}


def send_selected(session,uid,ident,index,clock=stage.now):
    stamp=clock();ctx=receiver.context(stamp);initial,grant,base=ctx
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        auto.locked(cur,initial,stamp)
        _,approval=_approval(cur,ident,uid,stamp,ctx)
        if type(index) is not int or not 0<=index<len(approval[2]):raise obs.Reject
        selected=approval[2][index][0]
        entries=authority.locked_manifests(cur,initial,session,uid,approval,grant=grant,
             base_sha=base,stamp=stamp,authority=lambda:_approval(cur,ident,uid,stamp,ctx)[1],
             subset=(selected,))
        manifest=entries[0][0]
    digest=sha256(manifest).hexdigest()
    tls=periodic.client_context(periodic.PREFIX)
    def fetch():
        if receiver.context(clock())!=ctx:raise obs.Reject
        raw=asyncio.run(peer._exchange(initial[0].address,peer.PORT,tls,"GET",source.PATH+digest))
        body=wire.decode(raw)
        if wire.encode(body)!=raw or wire.encode(body["manifest"])!=manifest:raise obs.Reject
        return body
    state=receiver.send_one(session,uid,approval,lambda cur:_approval(cur,ident,uid,clock(),ctx)[1],fetch,clock)
    return {"state":state,"index":index}


def send_ready(session,uid,ident,start,clock=stage.now):
    """Bounded explicit owner wave; unavailable proof is not a claim.
    A durable prior claim is never submitted again. No provider retry loop.
    """
    if type(start) is not int or not 0<=start<35:raise ValueError
    stamp=clock();ctx=receiver.context(stamp)
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        auto.locked(cur,ctx[0],stamp);obs.v.actor(cur,session,uid)
        _,approval=_approval(cur,ident,uid,stamp,ctx)
        candidates=[]
        for i,(identity,_) in enumerate(approval[2]):
            if not start<=i<start+8:continue
            cur.execute("SELECT state FROM "+authority.CLAIMS+" WHERE observation_hash=%s",(identity,))
            if cur.fetchone() is None:candidates.append(i)
    counts={"sent":0,"unconfirmed":0,"withheld":0}
    for i in candidates:
        try:state=send_selected(session,uid,ident,i,clock)["state"]
        except (obs.Reject,auto.Blocked,stage.Stop,wire.PullError,OSError):
            counts["withheld"]+=1;continue
        counts[state]+=1
    return counts | {"checked":len(candidates),"start":start}


def status(session,uid,ident):
    """Owner-only read, includes uncertain claims after approval expiry; no raw identifiers."""
    with obs.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        cfg=obs.config();owner,*_=obs.locked_context(cur,cfg)
        if owner!=uid:raise obs.Reject
        obs.v.actor(cur,session,uid)
        cur.execute("SELECT entries,until FROM "+APPROVALS+" WHERE approval_id=%s AND owner_id=%s",(ident,uid))
        row=cur.fetchone()
        if not row:raise obs.Reject
        selected=[x[0] for x in row["entries"]]
        cur.execute("SELECT state,count(*) AS n FROM "+authority.CLAIMS+
                    " WHERE observation_hash=ANY(%s::text[]) GROUP BY state",(selected,))
        counts={x["state"]:x["n"] for x in cur.fetchall()}
        total=len(selected);claimed=sum(counts.values())
        if claimed>total:raise obs.Reject
        return {"requested":total,"sent":counts.get("sent",0),"attempted":counts.get("attempted",0),
                "unconfirmed":counts.get("unconfirmed",0),"pending":total-claimed,
                "until":row["until"].isoformat(),"active":stage.now()<row["until"]}


def action(session,uid,body):
    """Same-origin owner route; no raw manifest, proof, order ID, or guest data."""
    try:
        if type(body) is not dict:raise ValueError
        operation=body["operation"]
        if operation=="prior_preview" and set(body)=={"operation"}:
            return preview(session,uid,stage.now())
        if operation=="prior_approve" and set(body)=={"operation","count","decision_digest","checked_at","confirm"} and body["confirm"] is True:
            return approve(session,uid,stage.now(),body["count"],body["decision_digest"],body["checked_at"])
        if operation=="prior_status" and set(body)=={"operation","approval_id"}:
            ident=body["approval_id"]
            if type(ident) is not str or str(UUID(ident))!=ident:raise ValueError
            return status(session,uid,ident)
        if operation=="prior_policy" and set(body)=={"operation","approval_id"}:
            ident=body["approval_id"]
            if type(ident) is not str or str(UUID(ident))!=ident:raise ValueError
            return source_policy(session,uid,ident,stage.now())
        if operation=="prior_issue" and set(body)=={"operation","approval_id","confirm"} and body["confirm"] is True:
            ident=body["approval_id"]
            if type(ident) is not str or str(UUID(ident))!=ident:raise ValueError
            return install_scope(session,uid,ident,stage.now())
        if operation=="prior_send" and set(body)=={"operation","approval_id","index","confirm"} and body["confirm"] is True:
            ident=body["approval_id"]
            if type(ident) is not str or str(UUID(ident))!=ident:raise ValueError
            return send_selected(session,uid,ident,body["index"])
        if operation=="prior_send_ready" and set(body)=={"operation","approval_id","start","confirm"} and body["confirm"] is True:
            ident=body["approval_id"]
            if type(ident) is not str or str(UUID(ident))!=ident:raise ValueError
            return send_ready(session,uid,ident,body["start"])
        raise ValueError
    except (obs.Reject,auto.Blocked,stage.Stop,wire.PullError,OSError) as exc:
        raise obs.v.Conflict from None
