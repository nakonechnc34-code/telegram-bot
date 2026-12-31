"""Actual registered Control registry/report through the private #963 HTTPS socket."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import sys
from check import call, Local, HOST, ORIGIN, TLS, COOKIE, LOGIN, MOBILE, LOGOUT, SESSION

REG="/api/portal/control/registry"
REPORT="/api/portal/control/report"
DONE={"mode":"completed"}
BLOCKED=("/api/control/login","/api/control/checks/photos","/api/control/checks/report/photo",
         "/api/control/checks/operational/pdf","/api/control/checks/operational/download",
         "/api/control/checks/complete","/api/portal/order-invoices/setup")

def read(path,body,token,expected=200,*,origin=ORIGIN,extra=()):
    conn=Local(HOST,context=TLS,timeout=12)
    try:
        conn.putrequest("POST",path,skip_host=True)
        conn.putheader("Host",HOST)
        if token:conn.putheader("Cookie",COOKIE+"="+token)
        if origin:conn.putheader("Origin",origin)
        for k,v in extra:conn.putheader(k,v)
        payload=json.dumps(body).encode()
        conn.putheader("Content-Type","application/json")
        conn.putheader("Content-Length",str(len(payload)))
        conn.endheaders(payload)
        response=conn.getresponse();data=response.read()
        assert response.status==expected,(path,response.status,expected)
        if expected==200:
            assert response.headers["Cache-Control"]=="no-store" and not response.headers.get("Set-Cookie")
            return json.loads(data)
    finally:conn.close()

def main():
    password=sys.stdin.readline().strip()
    tokens={}
    for role,uid in (("owner",1),("hr",2),("tu",21),("mobile",21),("standards",25),("us",27)):
        tokens[role]=call(MOBILE if role in ("mobile","standards") else LOGIN,200,
                          body={"login":f"lab{uid:02}","password":password})
    # Two remaining module peers share #963 central login, but have no data.
    neighbor=call(LOGIN,200,body={"login":"lab99","password":password})
    def neighbor_ok():
        for module in ("tabell","orders"):
            call("/api/portal/closed/module-entry/"+module,204,neighbor)
    def parity():
        sample=[]
        for role,ids in (("owner",{"1","2"}),("hr",{"1","2"}),("tu",{"1"}),("mobile",{"1","2"}),
                         ("standards",{"1","2"})):
            result=read(REG,DONE,tokens[role]);assert {r["id"] for r in result["checks"]}==ids
            sample.append(result)
        read(REG,DONE,tokens["us"],403)
        read(REG,{"mode":"pending"},tokens["standards"],403)
        for role in ("tu","mobile"):
            assert [r["id"] for r in read(REG,{"mode":"pending"},tokens[role])["checks"]]==["3"]
        read(REPORT,{"id":"2"},tokens["tu"],404)
        for ident in ("4","5","6","7","8"):
            read(REPORT,{"id":ident},tokens["owner"],404)
        for role,ident in (("tu","1"),("mobile","2")):
            report=read(REPORT,{"id":ident},tokens[role])
            assert report["sections"][0]["passed"]==1 and report["sections"][0]["score"]==100
            sample.append(report)
        raw=json.dumps(sample,sort_keys=True)
        assert not any(word in raw for word in ("PRIVATE_","Hidden","photo_id","guest_id","uploaded_by"))
        return sha256(raw.encode()).digest()
    read(REG,DONE,None,401)
    read(REG,DONE,tokens["tu"],403,origin="https://invalid.example")
    read(REG,DONE,tokens["tu"],403,extra=[("Authorization","Bearer invalid")])
    read(REG,dict(DONE,scope="network"),tokens["tu"],400)
    for path in BLOCKED:read(path,{"id":"1"},tokens["owner"],404)
    digest=parity();neighbor_ok()
    print("CONTROL_ACTUAL_REGISTRY_REPORT_ROLE_OK",flush=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for line in sys.stdin:
            command=line.strip()
            if command=="down":
                read(REG,DONE,tokens["owner"],503)
                read(REPORT,{"id":"1"},tokens["tu"],503)
                for role in ("owner","tu"):call(SESSION,200,tokens[role])
                neighbor_ok()
            elif command=="up":
                assert parity()==digest;neighbor_ok()
            elif command=="moved":
                read(REPORT,{"id":"1"},tokens["tu"],404)
                assert not read(REG,DONE,tokens["tu"])["checks"]
                read(REPORT,{"id":"1"},tokens["mobile"],200)
                read(REG,DONE,tokens["us"],401)
            elif command=="start":
                pending=pool.submit(read,REPORT,{"id":"1"},tokens["owner"],401)
            elif command=="logout":
                call(LOGOUT,200,tokens["owner"])
            elif command=="revoked":
                pending.result(timeout=12)
                read(REG,DONE,tokens["owner"],401)
                read(REG,DONE,tokens["hr"],401)
                neighbor_ok()
            else:raise ValueError("unexpected command")
            print(command.upper()+"_OK",flush=True)

if __name__=="__main__":
    assert __debug__ and sys.argv[1:]==["--synthetic"]
    main()
