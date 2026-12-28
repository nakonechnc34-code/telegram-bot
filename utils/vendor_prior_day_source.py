"""Separate explicit prior-day source lane. Never modifies the ordinary snapshot/ledger.
Root installs one signed scope; existing pinned mTLS permits only scoped GETs.
"""
from datetime import timedelta
from hashlib import sha256
import hmac
import os
import re
from pathlib import Path
import pwd

from utils import vendor_periodic_stage as stage, vendor_reverse_snapshot as wire
from utils import vendor_order_alert_proof as order
from utils import vendor_prior_day_proof as prior, vendor_prior_day_observer as observer
from utils import vendor_recovery_mailbox as signing

FLAG="WOKKER_VENDOR_PERIODIC_PRIOR_DAY_SOURCE"
VERSION="wokker-vendor-prior-source-v2"
DOMAIN=b"wokker-vendor-prior-source-v2\x00"
POLICY="prior-day-scope.json"
REQUEST="prior-day-request.json"
PATH="/vendor-periodic/prior-proof/"
POST_PATH="/vendor-periodic/prior-mailbox"
MAILBOX=Path("/var/lib/wokker-vendor-prior-mailbox")
CHUNK=8
MIN_EXTRA_SECONDS=150


def enabled():return os.getenv(FLAG)=="1"


def sign(manifests,cert_pem,key_pem):
    """Receiver only, after independently authoritative exact scope issuance."""
    x509,hashes,serialization,padding,rsa=signing._rsa()
    cert=x509.load_pem_x509_certificate(cert_pem.encode("ascii"))
    key=serialization.load_pem_private_key(key_pem.encode("ascii"),password=None)
    if (not isinstance(key,rsa.RSAPrivateKey) or key.key_size<2048
            or not isinstance(cert.public_key(),rsa.RSAPublicKey)
            or key.public_key().public_numbers()!=cert.public_key().public_numbers()):
        raise stage.Stop("permission_required")
    content=wire.encode({"version":VERSION,"manifests":[wire.decode(x) for x in manifests]})
    sig=key.sign(DOMAIN+content,padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=32),hashes.SHA256())
    return wire.encode({"content":wire.decode(content),
         "certificate":signing._b64(cert.public_bytes(serialization.Encoding.DER)),
         "signature":signing._b64(sig)})


def verify(policy_raw,request_raw,mapping,base,grant,stamp):
    """Exact separate root policy and pinned signer; no inferred historical permission."""
    try:
        p=wire.decode(policy_raw,limit=16384)
        if (type(p) is not dict or set(p)!={"version","provider_allows_prior_day_comment_transfer",
                "owner","route_sha256","base_grant_sha256","grant_sha256","pins","epoch",
                "not_before","until","client_fingerprint","routes","max_items"}
                or p["version"]!=VERSION or p["provider_allows_prior_day_comment_transfer"] is not True
                or wire.encode(p)!=policy_raw or not all(prior._hash(p[x]) for x in
                    ("owner","route_sha256","base_grant_sha256","grant_sha256","client_fingerprint"))
                or p["base_grant_sha256"]!=base[3].hex() or p["grant_sha256"]!=grant[3].hex()
                or p["pins"]!=list(base[0]) or p["epoch"]!=grant[0]
                or type(p["max_items"]) is not int or not 1<=p["max_items"]<=35
                or type(p["routes"]) is not dict or set(p["routes"])!=set(mapping)
                or any(not prior._uuid(v) for v in p["routes"].values()) or len(set(p["routes"].values()))!=2):raise ValueError
        start,end=stage.timestamp(p["not_before"]),stage.timestamp(p["until"])
        if not grant[1]<=start<=stamp<end<=grant[2]<=base[1]:
            raise ValueError
        req=wire.decode(request_raw)
        if (type(req) is not dict or set(req)!={"content","certificate","signature"}
                or wire.encode(req)!=request_raw):raise ValueError
        content=wire.encode(req["content"])
        cert_der=signing._unb64(req["certificate"],16384)
        if not hmac.compare_digest(sha256(cert_der).hexdigest(),p["client_fingerprint"]):raise ValueError
        x509,hashes,serialization,padding,rsa=signing._rsa()
        cert=x509.load_der_x509_certificate(cert_der);key=cert.public_key()
        if (not isinstance(key,rsa.RSAPublicKey) or key.key_size<2048
                or not cert.not_valid_before_utc<=start<end<=cert.not_valid_after_utc):raise ValueError
        key.verify(signing._unb64(req["signature"],2048),DOMAIN+content,
                   padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=32),hashes.SHA256())
        body=req["content"]
        if (type(body) is not dict or set(body)!={"version","manifests"} or body["version"]!=VERSION
                or type(body["manifests"]) is not list or not 1<=len(body["manifests"])<=p["max_items"]):raise ValueError
        entries=[];seen=set();receipts=set();window=None
        args=dict(pins=base[0],grant=grant,owner=p["owner"],route=p["route_sha256"],
                  base_sha=p["base_grant_sha256"],mapping=mapping)
        for manifest in body["manifests"]:
            raw=wire.encode(manifest);m,lo,hi=prior._manifest(raw,**args,stamp=stamp)
            item=m["item"];identity=order.key(item)
            if window is None:window=(lo,hi)
            if ((lo,hi)!=window or not start<=lo<hi<=end or p["routes"][item["restaurant_key"]]!=item["binding_revision"]
                    or identity in seen or m["receipt"] in receipts):raise ValueError
            seen.add(identity);receipts.add(m["receipt"]);entries.append((raw,item))
        p=dict(p,not_before=window[0].isoformat(),until=window[1].isoformat(),count=len(entries))
        return p,tuple(entries),sha256(policy_raw+content).hexdigest()
    except Exception:raise stage.Stop("permission_required") from None


def _policy(group):
    d=stage.open_directory(stage.CONFIG,0,group,0o750)
    try:return stage.read_file(d,POLICY,16384,0,group)
    finally:os.close(d)


def _mailbox(group):
    uid=pwd.getpwnam("wokker-transport").pw_uid
    return stage.open_directory(MAILBOX,uid,group,0o2750),uid


def load(group,mapping,base,grant,stamp):
    if not enabled() or not prior.enabled():raise stage.Stop("permission_required")
    d,uid=_mailbox(group)
    try:return verify(_policy(group),stage.read_file(d,REQUEST,wire.MAX_BODY,uid,group),mapping,base,grant,stamp)
    finally:os.close(d)


def install(group,mapping,base,grant,stamp,request_raw,peer_pin):
    """Transport-account sole writer, exact signed batch over existing pinned mTLS."""
    if not enabled() or not prior.enabled():raise stage.Stop("permission_required")
    policy=_policy(group);candidate=verify(policy,request_raw,mapping,base,grant,stamp)
    p,entries,ident=candidate
    if not hmac.compare_digest(p["client_fingerprint"],peer_pin):raise stage.Stop("permission_required")
    d,uid=_mailbox(group)
    try:
        try:old=stage.read_file(d,REQUEST,wire.MAX_BODY,uid,group)
        except FileNotFoundError:old=None
        if old is not None:
            try:existing=verify(policy,old,mapping,base,grant,stamp)
            except stage.Stop:
                # An expired old request may be replaced, but malformed/unknown
                # storage is not silently discarded. Verify at its last instant.
                try:
                    body=wire.decode(old)["content"]["manifests"]
                    expiry=stage.timestamp(body[0]["until"])
                    if expiry>stamp:raise ValueError
                    existing=verify(policy,old,mapping,base,grant,expiry-timedelta(microseconds=1))
                except Exception:raise stage.Stop("permission_changed") from None
                if ident==existing[2]:raise stage.Stop("permission_changed")
            else:
                if existing!=candidate:raise stage.Stop("permission_changed")
                return wire.encode({"state":"installed","scope_sha256":ident,"count":p["count"]})
        if _policy(group)!=policy:raise stage.Stop("permission_changed")
        stage.publish(d,REQUEST,request_raw)
        return wire.encode({"state":"installed","scope_sha256":ident,"count":p["count"]})
    finally:os.close(d)


def purge_request(group,mapping,base,grant,stamp):
    """Transport alone removes only an independently revalidated expired request."""
    if not enabled():return
    d,uid=_mailbox(group)
    try:
        try:raw=stage.read_file(d,REQUEST,wire.MAX_BODY,uid,group)
        except FileNotFoundError:return
        try:
            expiry=stage.timestamp(wire.decode(raw)["content"]["manifests"][0]["until"])
            if expiry>stamp:return
            verify(_policy(group),raw,mapping,base,grant,expiry-timedelta(microseconds=1))
        except Exception:return
        os.unlink(REQUEST,dir_fd=d);os.fsync(d)
    finally:os.close(d)


def _name(digest):return "prior-proof-"+digest+".json"


def artifact(raw_manifest,before,after,proof):
    return wire.encode({"manifest":wire.decode(raw_manifest),"before":wire.decode(before),
                         "after":wire.decode(after),"proof":wire.decode(proof)})


def get(fd,uid,gid,digest,scope,mapping,base,grant,stamp,peer_pin):
    """Read-only transport; same exact signed request, active scope, both snapshots."""
    if not enabled() or not wire.HASH.fullmatch(digest):raise stage.Stop("permission_required")
    p,entries,_=scope
    if not hmac.compare_digest(p["client_fingerprint"],peer_pin):raise stage.Stop("permission_required")
    matches=[r for r,_ in entries if sha256(r).hexdigest()==digest]
    if len(matches)!=1:raise stage.Stop("permission_required")
    raw=stage.read_file(fd,_name(digest),wire.MAX_BODY,uid,gid)
    body=wire.decode(raw)
    if type(body) is not dict or set(body)!={"manifest","before","after","proof"} or wire.encode(body)!=raw:
        raise stage.Stop("comment_unverified")
    manifest=wire.encode(body["manifest"]);before=wire.encode(body["before"]);after=wire.encode(body["after"])
    if manifest!=matches[0] or type(body["proof"]) is not dict or set(body["proof"])!={"version","manifest_sha256","before_sha256","after_sha256","cards"}:
        raise stage.Stop("comment_unverified")
    cards=body["proof"]["cards"]
    if type(cards) is not list or len(cards)!=2:raise stage.Stop("comment_unverified")
    args=dict(pins=base[0],grant=grant,owner=p["owner"],route=p["route_sha256"],
              base_sha=p["base_grant_sha256"],mapping=mapping,stamp=stamp)
    if prior.build(manifest,before,after,*cards,**args)!=wire.encode(body["proof"]):
        raise stage.Stop("comment_unverified")
    return raw


class PostPublication:
    """One bounded supplemental read after the *next* ordinary publication.

    First pass uses ordinary snapshot, then second pass next ordinary cycle,
    followed by one independent final full scan. Never modifies ordinary files.
    In-memory raw comments discarded on any mismatch or restart.
    """
    def __init__(self):self.first=None;self.processed=set();self.scope_id=None

    def purge(self,fd,uid,gid,stamp):
        # Remove only this lane's expired local evidence, never ordinary artifacts.
        names=[n for n in os.listdir(fd) if re.fullmatch(r"prior-read-[0-9a-f]{64}\\.json",n)]
        if len(names)>2000:raise stage.Stop("stage_unavailable")
        for marker in names:
            try:meta=wire.decode(stage.read_file(fd,marker,4096,uid,gid,mode=0o600),limit=4096)
            except (OSError,stage.Stop,wire.PullError):continue
            if type(meta) is not dict or set(meta)!={"scope","until"} or not prior._hash(meta["scope"]):continue
            try:expired=stage.timestamp(meta["until"])<=stamp
            except stage.Stop:continue
            if not expired:continue
            digest=marker[11:-5]
            try:
                stage.read_file(fd,_name(digest),wire.MAX_BODY,uid,gid)
                os.unlink(_name(digest),dir_fd=fd)
            except FileNotFoundError:pass
            os.unlink(marker,dir_fd=fd);os.fsync(fd)

    def run(self,browser,observation,fd,uid,gid,mapping,base,grant,clock,mono,begun,ordinary_allowed):
        if not enabled():return
        try:self.purge(fd,uid,gid,clock())
        except (OSError,stage.Stop):return
        try:scope=load(gid,mapping,base,grant,clock())
        except (OSError,stage.Stop):
            self.first=None
            return
        p,entries,ident=scope
        if self.scope_id!=ident:
            self.first=None;self.processed=set();self.scope_id=ident
        def guard():
            if not ordinary_allowed():raise stage.Stop("permission_changed")
            if mono()-begun>=stage.INTERVAL-45:raise stage.Stop("cycle_timeout")
            if load(gid,mapping,base,grant,clock())!=scope:raise stage.Stop("permission_changed")
            return True
        def cards(obs,selected):
            guard();browser.verify_calendar_recovery(mapping,obs,clock,guard)
            index={order.key(x):x for x in obs["rows"]};out={}
            for raw,item in selected:
                guard()
                expected={k:v for k,v in item.items() if k not in
                          ("binding_revision","observation_hash","origin_receipt_sha256")}
                if index.get(order.key(item))!=expected:continue
                result=observer._card(browser,mapping,obs,expected,clock,guard)
                if result is not None:out[sha256(raw).hexdigest()]=result
            browser.verify_calendar_recovery(mapping,obs,clock,guard)
            return out
        try:
            if self.first is not None:
                before,selected,first=self.first;self.first=None
                # Fail held if budget insufficient; do not interrupt ordinary cadence.
                if stage.INTERVAL-(mono()-begun)>=MIN_EXTRA_SECONDS:
                    second=cards(observation,selected)
                    guard()
                    final=browser.read(mapping,clock,guard)
                    browser.verify_calendar_recovery(mapping,final,clock,guard)
                    a=stage.proof(mapping,before,clock());m=stage.proof(mapping,observation,clock())
                    b=stage.proof(mapping,final,clock())
                    if prior.continuity(a,m) and prior.continuity(m,b):
                        rb,ra=wire.envelope(base[0],before),wire.envelope(base[0],final)
                        for raw,item in selected:
                            guard();digest=sha256(raw).hexdigest()
                            if digest not in first or digest not in second:continue
                            try:
                                proof=prior.build(raw,rb,ra,first[digest],second[digest],pins=base[0],
                                    grant=grant,owner=p["owner"],route=p["route_sha256"],
                                    base_sha=p["base_grant_sha256"],mapping=mapping,stamp=clock())
                            except stage.Stop:continue
                            body=artifact(raw,rb,ra,proof)
                            # Never overwrite exact one-time manifest output.
                            try:stage.read_file(fd,_name(digest),wire.MAX_BODY,uid,gid)
                            except FileNotFoundError:stage.publish(fd,_name(digest),body)
                        observation=final
                    else:return
                else:return
            if stage.INTERVAL-(mono()-begun)<90:return
            selected=[]
            for raw,item in entries:
                digest=sha256(raw).hexdigest()
                if digest in self.processed:continue
                self.processed.add(digest)
                # Read attempt marker survives source restart; raw never persisted.
                marker="prior-read-"+digest+".json"
                try:stage.read_file(fd,marker,4096,uid,gid,mode=0o600)
                except FileNotFoundError:
                    stage.publish(fd,marker,wire.encode({"scope":ident,"until":p["until"]}),mode=0o600)
                    selected.append((raw,item))
                if len(selected)==CHUNK:break
            if selected:
                first=cards(observation,selected)
                self.first=(observation,tuple(selected),first)
        except stage.Stop as exc:
            self.first=None
            # Ordinary permission/source protection must still stop the worker.
            if not ordinary_allowed() or str(exc) in ("activity_blocked","auth_or_origin_changed"):
                raise
            return
        except observer.ui.RobotError as exc:
            self.first=None
            if not ordinary_allowed() or str(exc) in ("access_or_activity_blocked","login_or_origin_changed"):
                raise
            return
