"""Strict test-only single-container release plan. No production authorization."""
import hashlib
import json
import re
from dataclasses import dataclass

OLD="b805edba6a035dcbc7f70069ed00ac42e1740162"
SOURCE="tests/module_orders_read_off/orders_peer.py"
PAYLOAD="tests/module_release_off/orders_change.json"
ORCHESTRATION={"tests/module_release_off/plan.py","tests/module_release_off/probe.py",
               "tests/module_release_off/run.py","tests/module_release_off/prepare_ci.py",
               "tests/module_release_off/README.md",".github/workflows/module-release-off.yml"}
HEX40=re.compile(r"[a-f0-9]{40}")
HEX64=re.compile(r"[a-f0-9]{64}")

class Hold(ValueError):pass

def require(ok,why):
    if not ok:raise Hold(why)

def sha(data):return hashlib.sha256(data).hexdigest()

@dataclass(frozen=True)
class Plan:
    base:str
    revision:str
    role:str
    old_source:str
    new_source:str

def classify(base,head,changes,payload,old_source):
    require(base==OLD and HEX40.fullmatch(head) and head!=base,"revision")
    # Only the single explicit synthetic payload + new isolated rehearsal files.
    # Shared/discovered arbitrary application changes, rename, delete, two modules
    # or unreviewed runtime files are NOT guessed into an autonomous release.
    paths={p for mode,p in changes}
    require(len(paths)==len(changes) and PAYLOAD in paths and paths<={PAYLOAD}|ORCHESTRATION
            and all(mode=="A" for mode,_ in changes),"diff ownership HOLD")
    try:change=json.loads(payload)
    except (ValueError,TypeError):raise Hold("payload")
    require(change=={"kind":"SYNTHETIC_ORDERS_RELEASE_ONLY","path":SOURCE,
                     "before":"LIMIT=256*1024","after":"LIMIT=256*1024\n# Exact source-only second release rehearsal; no business or permission change."},
            "exact synthetic payload")
    before=change["before"].encode();after=change["after"].encode()
    require(old_source.count(before)==1,"old source shape")
    candidate=old_source.replace(before,after)
    require(candidate!=old_source,"no change")
    compile(candidate,SOURCE,"exec")
    return Plan(base,head,"orders",sha(old_source),sha(candidate)),candidate

def negative_checks(head,payload,source):
    for changes in ([("A",PAYLOAD),("M","routes/portal_session.py")],
                    [("A",PAYLOAD),("M","tests/module_tabell_read_off/tabell_peer.py")],
                    [("D",PAYLOAD)],[("A","unknown")],[("R",PAYLOAD)],[("A",PAYLOAD),("A",PAYLOAD)]):
        try:classify(OLD,head,changes,payload,source)
        except Hold:pass
        else:raise AssertionError("unsafe diff admitted")
    try:classify("0"*40,head,[("A",PAYLOAD)],payload,source)
    except Hold:pass
    else:raise AssertionError("stale base admitted")
    print("RELEASE_PLAN_NEGATIVES_OK",flush=True)
