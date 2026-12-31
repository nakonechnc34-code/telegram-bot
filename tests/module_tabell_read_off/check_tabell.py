"""Real portal directory + workspace; GET trusted marker is generated server-side."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import sys
from check import call, Local, HOST, ORIGIN, TLS, COOKIE, LOGIN, MOBILE, LOGOUT, SESSION

DIRECTORY="/api/portal/timesheet/restaurants"
WORKSPACE="/api/timesheet/workspace"
CONTROL="/api/portal/control/registry"

def request(path,token,expected=200,*,method="POST",body=None,extra=()):
    conn=Local(HOST,context=TLS,timeout=12)
    try:
        conn.putrequest(method,path,skip_host=True);conn.putheader("Host",HOST)
        if token:conn.putheader("Cookie",COOKIE+"="+token)
        conn.putheader("Origin",ORIGIN)
        for k,v in extra:conn.putheader(k,v)
        payload=json.dumps(body or {}).encode() if method=="POST" else None
        if payload:conn.putheader("Content-Type","application/json");conn.putheader("Content-Length",str(len(payload)))
        conn.endheaders(payload);response=conn.getresponse();data=response.read()
        assert response.status==expected,(path,response.status,expected)
        if expected==200:
            assert response.headers["Cache-Control"]=="no-store" and not response.headers.get("Set-Cookie")
            return json.loads(data)
    finally:conn.close()

def main():
    password=sys.stdin.readline().strip()
    tokens={}
    for role,uid in (("owner",1),("hr",2),("tu",21),("mobile",21),("rp",26),("us",29),("employee",28)):
        tokens[role]=call(MOBILE if role=="mobile" else LOGIN,200,body={"login":f"lab{uid:02}","password":password})
    neighbor=call(LOGIN,200,body={"login":"lab99","password":password})
    def neighbor_ok():
        assert {r["id"] for r in request(CONTROL,tokens["owner"],body={"mode":"completed"})["checks"]}=={"1","2"}
        call("/api/portal/closed/module-entry/orders",204,neighbor)
    def parity():
        rows=[]
        for role in ("owner","hr","tu","mobile","rp"):
            directory=request(DIRECTORY,tokens[role])
            expected={"tabell-a"} if role in ("tu","mobile") else {"tabell-a","tabell-b"}
            assert {r["key"] for r in directory["restaurants"]}==expected
            assert all(set(r)=={"key","name"} for r in directory["restaurants"])
            workspace=request(WORKSPACE,tokens[role],method="GET")
            assert set(workspace)=={"name","default_month","suggestions","revision","can_manage"}
            assert workspace["revision"]==0 and workspace["can_manage"]==(role=="owner")
            rows += [directory,workspace]
        for role in ("us","employee"):
            request(DIRECTORY,tokens[role],403);request(WORKSPACE,tokens[role],403,method="GET")
        return sha256(json.dumps(rows,sort_keys=True).encode()).digest()
    request(DIRECTORY,None,401)
    request(WORKSPACE,None,401,method="GET")
    for path,method in ((DIRECTORY,"POST"),(WORKSPACE,"GET")):
        for extra in ([("X-Wokker-Portal","timesheet")],[("X-Wokker-Portal","timesheet"),("X-Wokker-Portal","timesheet")],
                      [("X-Wokker-Portal","orders")],[("Authorization","Bearer invalid")]):
            request(path,tokens["owner"],403,method=method,extra=extra)
    for path in ("/api/timesheet/restaurants","/api/timesheet/login","/api/portal/timesheet/matrix",
                 "/api/portal/timesheet/approval","/api/portal/timesheet/export","/api/portal/timesheet/edit",
                 "/api/timesheet/payment-registers","/api/portal/order-invoices/setup",WORKSPACE):
        request(path,tokens["owner"],404)
    digest=parity();neighbor_ok()
    print("TABELL_ACTUAL_DIRECTORY_WORKSPACE_ROLE_OK",flush=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for line in sys.stdin:
            command=line.strip()
            if command=="down":
                request(DIRECTORY,tokens["owner"],503)
                request(WORKSPACE,tokens["tu"],503,method="GET")
                call(SESSION,200,tokens["owner"]);neighbor_ok()
            elif command=="up":
                assert parity()==digest;neighbor_ok()
            elif command=="moved":
                assert not request(DIRECTORY,tokens["tu"])["restaurants"]
                assert not request(DIRECTORY,tokens["mobile"])["restaurants"]
                request(DIRECTORY,tokens["us"],401)
            elif command=="start":pending=pool.submit(request,WORKSPACE,tokens["rp"],401,method="GET")
            elif command=="logout":call(LOGOUT,200,tokens["rp"])
            elif command=="revoked":
                pending.result(timeout=12)
                request(WORKSPACE,tokens["rp"],401,method="GET");neighbor_ok()
            else:raise ValueError("unexpected command")
            print(command.upper()+"_OK",flush=True)

if __name__=="__main__":
    assert __debug__ and sys.argv[1:]==["--synthetic"]
    main()
