"""Private, read-only periodic Vendor staging contract.

A root-managed grant records an actual provider authorization; it is not
proof that a paid API or automatic access is allowed. No Telegram, database
or provider credentials are handled here.
"""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import os
import errno
from pathlib import Path
import re
import secrets
import stat

from utils import vendor_reverse_snapshot as wire
from utils.yandex_ui_poll import vendor_all_order_window
from utils.yandex_collector_contract import manifest_keys,MOSCOW

INTERVAL=300
MAX_AGE=timedelta(minutes=10)
CONFIG=Path("/etc/wokker-vendor-periodic")
SPOOL=Path("/var/lib/wokker-vendor-periodic-stage")
VERSION="wokker-vendor-periodic-v1"
HEALTH_PATH="/vendor-periodic/health"
REASONS={"starting","healthy","permission_required","permission_expired","permission_changed",
         "profile_unverified","sandbox_unverified","auth_or_origin_changed","activity_blocked",
         "source_unavailable","source_incomplete","comment_unverified","observation_changed",
         "cycle_timeout","operator_stopped","stage_unavailable","heartbeat_stale","heartbeat_invalid",
         "checking"}

class Stop(RuntimeError):pass

# No raw source exception or row is emitted. A current-capture caller may
# distinguish this one known invalid-rating case from local history corruption.
PROOF_DETAILS=frozenset({"proof_missing_rating","proof_source_unverified","proof_coverage_unverified",
                       "proof_order_evidence_unverified","proof_ambiguous_order_comment","proof_invalid"})
class ProofIncomplete(Stop):
    def __init__(self,detail):
        super().__init__("source_incomplete")
        self.detail=detail if detail in PROOF_DETAILS else "proof_invalid"

def now():return datetime.now(timezone.utc)

def timestamp(value):
    try:
        if type(value) is not str or len(value)>40:raise ValueError
        value=datetime.fromisoformat(value)
        if value.tzinfo is None:raise ValueError
        return value.astimezone(timezone.utc)
    except (ValueError,TypeError):raise Stop("heartbeat_invalid") from None

def grant(raw,manifest,stamp):
    """No caller-controlled URLs, callbacks, identity claims or indefinite permits."""
    try:
        g=wire.decode(raw,limit=16384)
        if (type(g) is not dict or set(g)!={"version","purpose","provider_permission_reference",
                "provider_allows_periodic_visible_read","provider_allows_visible_comments",
                "until","point_count","manifest_sha256","generation","binding","mapping"}
                or g["version"]!=VERSION or g["purpose"]!="read_only_stage"
                or g["provider_allows_periodic_visible_read"] is not True
                or type(g["provider_allows_visible_comments"]) is not bool
                or type(g["provider_permission_reference"]) is not str
                or not 1<=len(g["provider_permission_reference"])<=512
                or not g["provider_permission_reference"].strip()):
            raise Stop("permission_required")
        manifest_keys(manifest)
        if (type(g["point_count"]) is not int or not 2<=g["point_count"]<=200
                or g["point_count"]!=len(manifest) or len(set(manifest.values()))!=len(manifest)
                or g["manifest_sha256"]!=sha256(wire.encode(manifest)).hexdigest()):
            raise Stop("permission_changed")
        expires=timestamp(g["until"])
        if not stamp<expires<=stamp+timedelta(days=31):raise Stop("permission_expired")
        pins=(g["generation"],g["binding"],g["mapping"])
        wire.envelope(pins,{})
        return pins,expires,g["provider_allows_visible_comments"],sha256(raw).digest()
    except Stop:raise
    except Exception:raise Stop("permission_required") from None

def _no_extra_acl(fd,directory=False):
    for name in (("system.posix_acl_access","system.posix_acl_default") if directory else ("system.posix_acl_access",)):
        try:os.getxattr(fd,name)
        except OSError as exc:
            if exc.errno not in (errno.ENODATA,errno.ENOTSUP,errno.EOPNOTSUPP):raise Stop("stage_unavailable") from None
        else:raise Stop("stage_unavailable")

def _read(fd,limit,uid,gid,mode):
    _no_extra_acl(fd)
    attr=os.fstat(fd)
    if (not stat.S_ISREG(attr.st_mode) or attr.st_uid!=uid or attr.st_gid!=gid
            or stat.S_IMODE(attr.st_mode)!=mode or attr.st_nlink!=1 or not 1<=attr.st_size<=limit):
        raise Stop("stage_unavailable")
    chunks=[];remaining=limit+1
    while remaining:
        data=os.read(fd,min(remaining,65536))
        if not data:break
        chunks.append(data);remaining-=len(data)
    raw=b"".join(chunks)
    if len(raw)!=attr.st_size or len(raw)>limit:raise Stop("stage_unavailable")
    return raw

def open_directory(path,uid,gid,mode):
    if path.resolve()!=path:raise Stop("stage_unavailable")
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    attr=os.fstat(fd)
    if attr.st_uid!=uid or attr.st_gid!=gid or stat.S_IMODE(attr.st_mode)!=mode:
        os.close(fd);raise Stop("stage_unavailable")
    try:_no_extra_acl(fd,True)
    except BaseException:os.close(fd);raise
    return fd

def read_file(directory,name,limit,uid,gid,mode=0o640):
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,dir_fd=directory)
    try:return _read(fd,limit,uid,gid,mode)
    finally:os.close(fd)

def config(group,stamp):
    try:fd=open_directory(CONFIG,0,group,0o750)
    except (OSError,Stop):raise Stop("permission_required") from None
    try:
        raw=read_file(fd,"grant.json",16384,0,group)
        mapping=wire.decode(read_file(fd,"manifest.json",100000,0,group),limit=100000)
        return mapping,grant(raw,mapping,stamp)
    except OSError:raise Stop("permission_required") from None
    finally:os.close(fd)

def publish(fd,name,raw,mode=0o640):
    # Same-directory atomic replacement; readers see complete old or new bytes.
    tmp="."+name+"."+secrets.token_hex(12)
    out=os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW|os.O_CLOEXEC,mode,dir_fd=fd)
    try:
        os.fchmod(out,mode)
        with os.fdopen(out,"wb") as file:
            out=None;file.write(raw);file.flush();os.fsync(file.fileno())
        os.replace(tmp,name,src_dir_fd=fd,dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        if out is not None:os.close(out)
        try:os.unlink(tmp,dir_fd=fd)
        except FileNotFoundError:pass

def health(state,reason,stamp,last=None,count=None,digest=None,comments=None):
    if state not in ("checking","healthy","stopped") or reason not in REASONS:raise Stop("heartbeat_invalid")
    return {"version":VERSION,"state":state,"reason":reason,"checked_at":stamp.isoformat(),
            "last_success":last.isoformat() if last else None,"visible_count":count,
            "snapshot_sha256":digest,"comment_states":comments,
            "feedback_id_verified":False,"publication_time_verified":False,"automatic_delivery":False}

def valid_health(raw,stamp):
    try:
        h=wire.decode(raw,limit=4096)
        if (type(h) is not dict or set(h)!={"version","state","reason","checked_at","last_success","visible_count",
                   "snapshot_sha256","comment_states","feedback_id_verified","publication_time_verified","automatic_delivery"}
                or h["version"]!=VERSION or h["state"] not in ("checking","healthy","stopped")
                or h["reason"] not in REASONS
                or any(h[k] is not False for k in ("feedback_id_verified","publication_time_verified","automatic_delivery"))):
            raise Stop("heartbeat_invalid")
        checked=timestamp(h["checked_at"])
        last=timestamp(h["last_success"]) if h["last_success"] is not None else None
        if checked>stamp+timedelta(seconds=30) or (last and last>checked):raise Stop("heartbeat_invalid")
        if h["state"]=="healthy":
            if (h["reason"]!="healthy" or last is None or type(h["visible_count"]) is not int
                    or not 0<=h["visible_count"]<200 or type(h["snapshot_sha256"]) is not str
                    or not wire.HASH.fullmatch(h["snapshot_sha256"])):
                raise Stop("heartbeat_invalid")
        elif any(h[k] is not None for k in ("visible_count","snapshot_sha256","comment_states")):
            raise Stop("heartbeat_invalid")
        comments=h["comment_states"]
        if comments is not None and (type(comments) is not dict or set(comments) not in ([{"visible","absent"},{"visible","absent","unverified"}] if os.getenv("WOKKER_VENDOR_PERIODIC_PARTIAL_PROOF")=="1" else [{"visible","absent"}])
                or any(type(x) is not int or not 0<=x<200 for x in comments.values())
                or sum(comments.values())>h["visible_count"]):
            raise Stop("heartbeat_invalid")
        if h["state"]=="stopped":return h
        if checked<stamp-MAX_AGE or (last and last<stamp-MAX_AGE):
            return health("stopped","heartbeat_stale",stamp,last)
        return h
    except Stop:raise
    except Exception:raise Stop("heartbeat_invalid") from None

def proof(mapping,snapshot,stamp):
    try:
        p=vendor_all_order_window(mapping,snapshot,stamp,b"\x00"*32)
        if any(row[2] is None for row in p["order_observations"].values()):raise ProofIncomplete("proof_missing_rating")
        return p
    except ProofIncomplete:raise
    except ValueError as exc:
        # Only known fixed validation names, not arbitrary exception text.
        code="proof_"+str(exc)
        raise ProofIncomplete(code if code in PROOF_DETAILS else "proof_invalid") from None
    except Exception:raise ProofIncomplete("proof_invalid") from None

def compare(mapping,previous,current,stamp):
    """First run/new Moscow day is silent. Same-day drift cannot mimic new orders."""
    p=proof(mapping,current,stamp)
    if previous is None:return [],True
    old_stamp=timestamp(previous["observed_at"])
    old=proof(mapping,previous,old_stamp)
    if p["observed_at"]<=old["observed_at"]:raise Stop("observation_changed")
    if p["window"][1]>old["window"][1]:return [],True
    if p["window"]!=old["window"]:raise Stop("observation_changed")
    old_rows=old["order_observations"];new_rows=p["order_observations"]
    if not set(old_rows)<=set(new_rows) or any(new_rows[k]!=v for k,v in old_rows.items()):
        raise Stop("observation_changed")
    prior={(x["restaurant_key"],x["visible_order_number"]) for x in previous["rows"]}
    fresh=[x for x in current["rows"] if (x["restaurant_key"],x["visible_order_number"]) not in prior
           and x["display_group_day"]==current["through_date"]]
    return fresh,False
