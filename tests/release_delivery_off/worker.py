"""Internal non-root OFF test worker. No real release command or remote endpoint."""
import os
from pathlib import Path
import socket
import sqlite3
import subprocess as sp
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from delivery import Pull,Hold,need,dirfd,read,parse,exact,ENVIRONMENT,integer
from journal import Journal,SyntheticRuntime,version

ACTIONS={"bootstrap","prepare","prepare-crash","switch","switch-crash-before","switch-crash-after","switch-unhealthy",
         "commit","commit-crash","reconcile","reconcile-crash-before","reconcile-crash-after"}

def confined():
    status={line.split(":",1)[0]:line.split(":",1)[1].strip() for line in Path("/proc/self/status").read_text().splitlines() if ":" in line}
    need(os.geteuid()==65534 and os.getegid()==65534 and not os.getgroups() and status.get("NoNewPrivs")=="1"
         and int(status.get("CapEff","1"),16)==0 and {name for _,name in socket.if_nameindex()}=={"lo"}
         and not os.access("/var/run/docker.sock",os.R_OK|os.W_OK),"WORKER_CONFINEMENT")

def main():
    if len(sys.argv)!=7 or sys.argv[1]!="--synthetic" or sys.argv[2] not in ACTIONS or not sys.flags.isolated or not __debug__:
        raise SystemExit("OFF")
    confined()
    action,inbox,trust,state,clock=sys.argv[2:]
    now=int(clock);need(integer(now),"CLOCK")
    os.umask(0o077)
    state=Path(state)
    fd=dirfd(state,private=True);os.close(fd)
    t=dirfd(trust)
    try:policy=parse(read(t,"policy.json",4096))
    finally:os.close(t)
    exact(policy,("schema","environment","target","pins","initial"))
    need(policy["schema"]=="synthetic-trust/v1" and policy["environment"]==ENVIRONMENT,"TRUST_SCOPE")
    pull=Pull(inbox,trust,state,policy["target"],policy["pins"])
    journal=None
    runtime=SyntheticRuntime(state)
    try:
        # Explicit test-only provisioning, no owner's key/approval.
        if action=="bootstrap":
            need(not runtime.path.exists(),"ALREADY_PROVISIONED")
            initial=version(policy["initial"])
            journal=Journal(state,policy["target"],initial=initial)
            runtime.replace(initial,healthy=True)
            print("BOOTSTRAP_SYNTHETIC_OK");return
        journal=Journal(state,policy["target"])
        if action.startswith("reconcile"):
            fault={"reconcile-crash-before":"before-rollback","reconcile-crash-after":"after-rollback"}.get(action)
            result=journal.reconcile(runtime,fault=fault)
            if result=="ACTIVE_OK":
                rev=pull.revocation(now,journal);journal.check_current_revocation(rev)
            print(result);return
        try:
            claim=pull.claims(now,journal)
            if action.startswith("prepare"):
                pull.stage(claim);journal.prepare(claim,runtime)
                if action=="prepare-crash":os._exit(79)
                print("PREPARED_OK")
            elif action.startswith("switch"):
                pull.check_staged(claim)
                _,candidate=journal.begin_switch(claim,runtime)
                if action=="switch-crash-before":os._exit(79)
                runtime.replace(candidate,healthy=action!="switch-unhealthy")
                if action=="switch-crash-after":os._exit(79)
                print("SWITCHED_OK")
            elif action.startswith("commit"):
                pull.check_staged(claim);journal.commit(claim,runtime)
                if action=="commit-crash":os._exit(79)
                print("COMMITTED_OK")
        except (Hold,OSError,sp.SubprocessError,sqlite3.Error) as e:
            # Authorization loss/expiry/tamper or failed health after prepare
            # never silently leaves an uncommitted candidate active.
            reason=str(e) if isinstance(e,Hold) else "IO"
            if action.startswith(("switch","commit")) and journal.pending() is not None:
                result=journal.reconcile(runtime)
                print("HOLD_"+reason+"_"+result)
            else:print("HOLD_"+reason)
    finally:
        if journal is not None:journal.close()
        pull.close()

if __name__=="__main__":
    try:main()
    except Hold as e:print("HOLD_"+str(e))
    except (OSError,sp.SubprocessError,sqlite3.Error,ValueError):print("HOLD_IO")
