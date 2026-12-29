"""Read-only bounded metadata for the fixed migration /data mount; no file content."""
import os
import re
import stat
import threading
import time
from pathlib import PurePosixPath

ROOT="/data"
MAX_ENTRIES=200000
MAX_DEPTH=32
BUDGET_SECONDS=3.0
CLASSES=("uploads","sales_uploads","operational_markers","other")
MARKER_ROOTS=frozenset((
    "wokker-employee-preflight","wokker-vendor-kernel-probe",
    "wokker-vendor-preflight","wokker-vendor-reverse-snapshot",
    "wokker-vendor-reverse-tls-probe","wokker-web-core-probe",
    "wokker-web-core-flow","wokker-push-pool-audit"))
ATTEMPT=re.compile(r"wokker-iiko-provision-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.attempt")
_DIRECTORY_FLAGS=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
_LOCK=threading.Lock()


def _unescape_mount(value):
    return re.sub(r"\\([0-7]{3})",lambda m:chr(int(m.group(1),8)),value)


def _mounts(root):
    # Only operating-system mount metadata; never expose or log entries.
    root=PurePosixPath(root)
    mount=None
    nested=set()
    with open("/proc/self/mountinfo","rt",encoding="utf-8",errors="strict") as source:
        for line in source:
            fields=line.split(" ")
            if len(fields)<6:
                raise ValueError("mount unavailable")
            target=PurePosixPath(_unescape_mount(fields[4]))
            if target==root:
                mount=int(fields[0])
            elif root in target.parents:
                nested.add(tuple(target.relative_to(root).parts))
    return mount,nested


def _mount_id(fd):
    with open(f"/proc/self/fdinfo/{fd}","rt",encoding="ascii",errors="strict") as source:
        for line in source:
            if line.startswith("mnt_id:"):
                return int(line.split(":",1)[1].strip())
    raise ValueError("mount unavailable")


def _category(parts):
    if parts[0]=="uploads":
        return "uploads"
    if parts[:3]==("data","uploads","sales"):
        return "sales_uploads"
    if parts[0] in MARKER_ROOTS or (len(parts)==1 and ATTEMPT.fullmatch(parts[0])):
        return "operational_markers"
    return "other"


def _unavailable(status):
    return {"status":status,"complete":False,"mount_verified":False,
            "data_dir_override":False,"counts":None,"classes":None,
            "atomic_snapshot":False}


def scan(root=ROOT,*,require_mount=True,max_entries=MAX_ENTRIES,max_depth=MAX_DEPTH,
         seconds=BUDGET_SECONDS,clock=time.monotonic):
    # Root is fixed by the caller in production, not taken from HTTP or env.
    # No symbolic link, ordinary file, symlink target, or special device is
    # ever opened. Directory opens are relative to an already-open fd.
    rootfd=None
    try:
        mount,nested=_mounts(root)
        if require_mount and mount is None:
            return _unavailable("mount_unverified")
        rootfd=os.open(root,_DIRECTORY_FLAGS)
        rootstat=os.fstat(rootfd)
        actual_mount=_mount_id(rootfd)
        if not stat.S_ISDIR(rootstat.st_mode) or (require_mount and actual_mount!=mount):
            return _unavailable("mount_unverified")
        counters=dict(regular_files=0,logical_bytes=0,allocated_bytes=0,directories=0,
                      symlinks=0,special_entries=0,cross_mounts=0,unreadable=0,
                      changed_entries=0,hardlinked_entries=0,limit_reached=0)
        classes={kind:{"regular_files":0,"logical_bytes":0} for kind in CLASSES}
        deadline=clock()+seconds
        visited=0

        def bounded():
            return visited<max_entries and clock()<deadline

        def walk(fd,parts,depth):
            nonlocal visited
            if depth>max_depth or not bounded():
                counters["limit_reached"]=1
                return
            try:
                iterator=os.scandir(fd)
            except OSError:
                counters["unreadable"]+=1
                return
            try:
                with iterator:
                    for entry in iterator:
                        if not bounded():
                            counters["limit_reached"]=1
                            return
                        visited+=1
                        child=(*parts,entry.name)
                        # Known nested mounts, including bind mounts, are
                        # skipped before stat. Dynamic directory mounts are
                        # also rejected by fd mount ID and same-device checks.
                        if child in nested:
                            counters["cross_mounts"]+=1
                            continue
                        try:
                            info=entry.stat(follow_symlinks=False)
                        except FileNotFoundError:
                            counters["changed_entries"]+=1
                            continue
                        except OSError:
                            counters["unreadable"]+=1
                            continue
                        mode=info.st_mode
                        if stat.S_ISLNK(mode):
                            counters["symlinks"]+=1
                        elif info.st_dev!=rootstat.st_dev:
                            counters["cross_mounts"]+=1
                        elif stat.S_ISREG(mode):
                            category=_category(child)
                            size=max(info.st_size,0)
                            counters["regular_files"]+=1
                            counters["logical_bytes"]+=size
                            counters["allocated_bytes"]+=max(info.st_blocks,0)*512
                            counters["hardlinked_entries"]+=int(info.st_nlink>1)
                            classes[category]["regular_files"]+=1
                            classes[category]["logical_bytes"]+=size
                        elif stat.S_ISDIR(mode):
                            counters["directories"]+=1
                            if depth>=max_depth:
                                counters["limit_reached"]=1
                                continue
                            sub=None
                            try:
                                sub=os.open(entry.name,_DIRECTORY_FLAGS,dir_fd=fd)
                                opened=os.fstat(sub)
                                if (opened.st_ino,opened.st_dev)!=(info.st_ino,info.st_dev):
                                    counters["changed_entries"]+=1
                                elif _mount_id(sub)!=actual_mount:
                                    counters["cross_mounts"]+=1
                                else:
                                    walk(sub,child,depth+1)
                            except FileNotFoundError:
                                counters["changed_entries"]+=1
                            except (OSError,ValueError):
                                counters["unreadable"]+=1
                            finally:
                                if sub is not None:
                                    os.close(sub)
                        else:
                            counters["special_entries"]+=1
            except OSError:
                counters["unreadable"]+=1

        walk(rootfd,(),0)
        # A non-default DATA_DIR may reference a separate path. Never inspect it.
        override=bool(os.getenv("DATA_DIR") and os.getenv("DATA_DIR")!=ROOT)
        complete=(not override and not any(counters[k] for k in
            ("symlinks","special_entries","cross_mounts","unreadable","changed_entries","limit_reached")))
        return {"status":"complete" if complete else "incomplete","complete":complete,
                "mount_verified":bool(require_mount and actual_mount==mount),
                "data_dir_override":override,"counts":counters,"classes":classes,
                "atomic_snapshot":False}
    except (OSError,ValueError,TypeError):
        return _unavailable("unavailable")
    finally:
        if rootfd is not None:
            os.close(rootfd)


def inspect_inventory():
    # Keep one scan per process even if the HTTP timeout/cancellation
    # returns before an OS metadata syscall completes.
    if not _LOCK.acquire(blocking=False):
        return _unavailable("busy")
    try:
        return scan()
    finally:
        _LOCK.release()
