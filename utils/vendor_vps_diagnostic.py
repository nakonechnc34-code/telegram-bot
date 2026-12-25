"""VPS supervised diagnostic state. No delivery, raw order numbers or guest text.

The existing visible parser and VendorOrderComparison own observation validation.
SQLite only retains hashed identities, minimum scoped metadata and aggregate health.
"""
from collections import Counter
from datetime import datetime
try:import fcntl
except ImportError:fcntl=None
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from scripts.vendor_visible_robot import local_outbox_key
from utils.vendor_visible_robot import RobotError
from utils.yandex_ui_poll import VendorOrderComparison,vendor_all_order_window

HASH=re.compile(r"^[0-9a-f]{64}$")
SAFE_ERRORS=frozenset(("manifest_invalid","profile_invalid","state_invalid","state_busy",
    "sandbox_unverified","operator_stopped","permission_required","noninteractive",
    "login_or_origin_changed","rolling_window_or_filters_changed","access_or_activity_blocked",
    "filter_unverified","filter_unavailable","restaurant_tab_unverified","total_unverified",
    "visible_comment_cap","scope_unverified","point_chip_unverified","point_count_unverified",
    "point_scope_changed","point_apply_missing","list_changed_during_read","pagination_incomplete",
    "pagination_limit","card_layout_changed","coverage_unverified","unverified_card",
    "read_timeout","rolling_window_changed","visible_source_unavailable","stale_observation",
    "comparison_capacity","browser_unavailable","source_unavailable","local_state_unavailable",
    "scope_changed","unexpected_error"))


def private(path,directory=False):
    """Existing, private, owner-owned paths only; no symlink or symlinked ancestor."""
    p=Path(path)
    try:
        if not p.is_absolute() or p.resolve(strict=True)!=p or p.is_symlink():raise ValueError
        st=p.stat()
        if st.st_uid!=os.geteuid() or st.st_mode & 0o077:raise ValueError
        if directory and not p.is_dir() or not directory and (not p.is_file() or st.st_nlink!=1):raise ValueError
    except (OSError,ValueError):
        raise RobotError("state_invalid") from None
    return p


def local_lock(directory):
    if fcntl is None:raise RobotError("noninteractive")
    p=directory/"supervised.lock"
    fd=os.open(p,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    st=os.fstat(fd)
    if st.st_uid!=os.geteuid() or st.st_mode & 0o077:
        os.close(fd);raise RobotError("state_invalid")
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd);raise RobotError("state_busy") from None
    except OSError:
        os.close(fd);raise RobotError("state_invalid") from None
    return fd


def health_write(directory,state,now,details=None,error=None):
    """Aggregate only, fixed schema; a failure never means zero reviews."""
    if state not in ("passed","stopped"):raise ValueError
    result={"status":state,"checked_at":now.isoformat(),"telegram_sent":False,
            "feedback_id_verified":False,"publication_time_verified":False}
    if state=="passed":
        allowed={"baseline","visible_rows","new_order_observations","not_visible_now",
                 "reappeared","changed_observations","ratings"}
        if type(details) is not dict or set(details)!=allowed:raise ValueError
        result.update(details)
    else:
        result["error"]=error if error in SAFE_ERRORS else "unexpected_error"
    fd,name=tempfile.mkstemp(prefix=".health-",dir=directory)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as file:
            json.dump(result,file,ensure_ascii=False,sort_keys=True)
            file.write("\n");file.flush();os.fsync(file.fileno())
        os.replace(name,directory/"health.json")
    finally:
        if os.path.exists(name):os.unlink(name)
    return result


class DurableDiagnostic:
    def __init__(self,directory,mapping):
        directory=private(directory,True)
        self.mapping=dict(mapping);self.key=local_outbox_key(directory)
        path=directory/"supervised.sqlite"
        if path.exists() or path.is_symlink():private(path)
        else:
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
            os.close(fd)
        # Exclusive outer lock is held by the runner. No provider I/O in SQLite.
        self.db=sqlite3.connect(path,timeout=0,isolation_level=None)
        try:
            os.chmod(path,0o600)
            self.db.execute("PRAGMA journal_mode=DELETE")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("""CREATE TABLE IF NOT EXISTS diagnostic(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                scope TEXT NOT NULL, observed_at TEXT NOT NULL,
                window TEXT NOT NULL, previous TEXT NOT NULL, seen TEXT NOT NULL)""")
        except Exception:
            self.db.close();raise
    def close(self):
        self.db.close()
    def _load(self,model,curr):
        row=self.db.execute("SELECT scope,observed_at,window,previous,seen FROM diagnostic WHERE singleton=1").fetchone()
        if row is None:return
        scope,stamp,win,old,seen=row
        if scope!=curr["scope"]:raise RobotError("scope_changed")
        previous=json.loads(old);seen=json.loads(seen);win=json.loads(win)
        at=datetime.fromisoformat(stamp)
        if (at.tzinfo is None or type(previous) is not dict or type(seen) is not list
            or len(previous)>199 or len(seen)>2000 or len(seen)!=len(set(seen))
            or not all(type(k) is str and HASH.fullmatch(k) for k in seen)
            or not set(previous).issubset(seen) or type(win) is not list or len(win)!=2):
            raise RobotError("state_invalid")
        if any(type(x) is not str for x in win):raise RobotError("state_invalid")
        for value in previous.values():
            if (type(value) is not list or len(value)!=3 or value[0] not in self.mapping
                or value[1] not in win or type(value[2]) is not int or not 1<=value[2]<=5):
                raise RobotError("state_invalid")
        model.previous={"scope":scope,"observed_at":at,"window":tuple(win),
                        "order_observations":{k:tuple(v) for k,v in previous.items()}}
        model.seen=set(seen)
    def accept(self,observation,now):
        try:
            current=vendor_all_order_window(self.mapping,observation,now,self.key)
            model=VendorOrderComparison(self.mapping,self.key)
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self._load(model,current)
                result=model.compare(observation,now)
                data=current["order_observations"]
                self.db.execute("""INSERT INTO diagnostic VALUES(1,?,?,?,?,?)
                    ON CONFLICT(singleton) DO UPDATE SET scope=excluded.scope,
                    observed_at=excluded.observed_at,window=excluded.window,
                    previous=excluded.previous,seen=excluded.seen""",
                    (current["scope"],current["observed_at"].isoformat(),json.dumps(current["window"]),
                     json.dumps(data,sort_keys=True),json.dumps(sorted(model.seen))))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK");raise
            result["ratings"]=dict(sorted(Counter(v[2] for v in data.values()).items()))
            return result
        except RobotError:raise
        except ValueError as exc:
            code=str(exc)
            raise RobotError(code if code in SAFE_ERRORS else "state_invalid") from None
        except Exception:
            raise RobotError("local_state_unavailable") from None
