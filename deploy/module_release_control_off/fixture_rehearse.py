"""Run only on disposable GitHub-hosted CI; never a host deployment agent."""
import os
import json
import subprocess as sp
import tempfile
import time
from pathlib import Path
from release_contract import fixture_switch,inspect_oci,_digest

def need(ok):
    if not ok:raise RuntimeError("fixture_hold")

def cmd(*args):
    return sp.check_output(["docker",*args],text=True).strip()

def inspect(name):
    value=json.loads(cmd("inspect",name))
    need(type(value)is list and len(value)==1)
    return value[0]

def start(name,iid,module):
    need(_digest(iid))
    info=inspect(iid)
    need(info["Id"]==iid and info["Config"]["Labels"]["org.wokker.fixture.module"]==module)
    cmd("run","-d","--pull","never","--network","none","--read-only","--cap-drop","ALL",
        "--security-opt","no-new-privileges","--pids-limit","32","--memory","64m","--cpus",".25",
        "--label","org.wokker.release.fixture=1","--name",name,iid)
    running=inspect(name)
    need(running["Image"]==iid and running["HostConfig"]["NetworkMode"]=="none"
         and running["HostConfig"]["ReadonlyRootfs"] is True and not running["Mounts"]
         and not running["HostConfig"]["PortBindings"])
    return running["Id"]

def health(name):
    for _ in range(60):
        state=inspect(name)["State"]
        if not state["Running"]:return False
        status=state["Health"]["Status"]
        if status=="healthy":return True
        if status=="unhealthy":return False
        time.sleep(.25)
    return False

def atomic(path,active):
    data=json.dumps(active,sort_keys=True,separators=(",",":")).encode()
    fd,temp=tempfile.mkstemp(dir=path.parent,prefix="fixture-slot-")
    try:
        with os.fdopen(fd,"wb") as file:
            file.write(data);file.flush();os.fsync(file.fileno())
        os.replace(temp,path)
        dirfd=os.open(path.parent,os.O_DIRECTORY)
        try:os.fsync(dirfd)
        finally:os.close(dirfd)
    finally:
        if os.path.exists(temp):os.unlink(temp)

def main():
    need(os.environ.get("GITHUB_ACTIONS")=="true"
         and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
         and os.environ.get("WOKKER_MODULE_RELEASE_FIXTURE")=="1")
    need(not any(k in os.environ for k in ("DOCKER_HOST","DOCKER_CONTEXT","DATABASE_URL","PGHOST","TELEGRAM_BOT_TOKEN","IIKO_API_KEY")))
    with tempfile.TemporaryDirectory(prefix="wokker-release-fixture-",dir=os.environ["RUNNER_TEMP"]) as temporary:
        d=Path(temporary);active_path=d/"active.json"
        prefix=d.name;names=[]
        try:
            def boot(slot,tag,module):
                name=prefix+"-"+slot
                names.append(name)
                iid=inspect("wokker-fixture:"+tag)["Id"]
                id_=start(name,iid,module)
                return name,iid,id_
            portal=boot("portal-a","portal-old","portal")
            sales=boot("sales-a","sales-old","sales")
            need(health(portal[0]) and health(sales[0]))
            active={"portal":portal[1],"sales":sales[1]};atomic(active_path,active)
            other_before=inspect(portal[0]);sales_before=inspect(sales[0])
            bad=boot("sales-bad","sales-bad","sales")
            need(not health(bad[0]))
            copy,status=fixture_switch(active,module="sales",expected_previous=sales[1],candidate=bad[1],health_ok=False)
            need(status=="HEALTH_HOLD" and copy==active and json.loads(active_path.read_text())==active)
            good=boot("sales-b","sales-new","sales")
            need(health(good[0]))
            new,status=fixture_switch(active,module="sales",expected_previous=sales[1],candidate=good[1],health_ok=True)
            need(status=="FIXTURE_SWITCHED");atomic(active_path,new)
            need(new["portal"]==portal[1] and json.loads(active_path.read_text())==new and health(sales[0]))
            # Rollback keeps old image/slot until rollback window expires.
            old,status=fixture_switch(new,module="sales",expected_previous=good[1],candidate=sales[1],health_ok=health(sales[0]))
            need(status=="FIXTURE_SWITCHED" and old==active);atomic(active_path,old)
            need(json.loads(active_path.read_text())==active)
            now=inspect(portal[0]);old_sales=inspect(sales[0])
            need(now["Id"]==other_before["Id"] and now["State"]["StartedAt"]==other_before["State"]["StartedAt"]
                 and old_sales["Id"]==sales_before["Id"] and old_sales["State"]["StartedAt"]==sales_before["State"]["StartedAt"])
            print("WOKKER_LOCAL_FIXTURE_MODULE_HEALTH_CAS_ROLLBACK_OK")
        finally:
            # Only own exact fixture containers; no global pruning/removal.
            for name in reversed(names):
                try:
                    value=inspect(name)
                    if value["Config"]["Labels"].get("org.wokker.release.fixture")=="1":
                        cmd("rm","-f",name)
                except (sp.CalledProcessError,KeyError):pass

if __name__=="__main__":main()
