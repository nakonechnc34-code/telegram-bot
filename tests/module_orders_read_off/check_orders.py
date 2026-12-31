"""Actual Orders setup/history/form/queue/summary via the central HTTPS listener."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import sys
from check import call, Local, HOST, ORIGIN, TLS, COOKIE, LOGIN, MOBILE, LOGOUT, SESSION

PREFIX="/api/portal/orders/"
A,A2,MISSING,B,CLOSED=("orders-ci-a","orders-ci-extra","orders-ci-missing","orders-ci-b","orders-ci-closed")
def request(path,token,expected=200,*,body=None,method="POST",extra=()):
    conn=Local(HOST,context=TLS,timeout=12)
    try:
        conn.putrequest(method,path,skip_host=True);conn.putheader("Host",HOST)
        if token:conn.putheader("Cookie",COOKIE+"="+token)
        conn.putheader("Origin",ORIGIN)
        for k,v in extra:conn.putheader(k,v)
        payload=json.dumps(body or {}).encode() if method=="POST" else None
        if payload:conn.putheader("Content-Type","application/json");conn.putheader("Content-Length",str(len(payload)))
        conn.endheaders(payload);r=conn.getresponse();data=r.read()
        assert r.status==expected,(path,r.status,expected)
        if expected==200:
            assert r.headers["Cache-Control"]=="no-store" and not r.headers.get("Set-Cookie")
            return json.loads(data)
    finally:conn.close()

def main():
    password=sys.stdin.readline().strip()
    tokens={role:call(MOBILE if role=="foreign_us" else LOGIN,200,body={"login":f"ord{i:02}","password":password})
            for i,role in enumerate(("owner","tu","foreign_tu","us","foreign_us","hr","rp"),1)}
    def read(role,action,body=None,expected=200,**kw):
        result=request(PREFIX+action,tokens.get(role),expected,body=body,**kw)
        return result["data"] if expected==200 else None
    def neighbors():
        owner=tokens["owner"]
        assert {r["id"] for r in request("/api/portal/control/registry",owner,body={"mode":"completed"})["checks"]}=={"1","2"}
        assert {r["key"] for r in request("/api/portal/timesheet/restaurants",owner)["restaurants"]}=={"tabell-a","tabell-b"}
        assert request("/api/timesheet/workspace",owner,method="GET")["revision"]==0
    setup=read("owner","setup");assert setup["configure"] is True
    payload={"supplier":1,"date":setup["today"]}
    def parity():
        cases=[("owner","setup",{}),("tu","setup",{}),("us","setup",{}),("us","history",{}),("foreign_us","history",{}),
               ("us","form",{**payload,"restaurant":A,"batch":"1"}),("us","form",{**payload,"restaurant":A2,"batch":"1"}),
               ("tu","territory_queue",{"status":"all"}),("foreign_tu","territory_queue",{"status":"all"}),
               ("tu","summary",{**payload,"batch":"1"}),("foreign_tu","summary",{**payload,"batch":"2"})]
        data=[read(*case) for case in cases]
        assert {r["key"] for r in data[2]["restaurants"]}=={A,A2}
        assert {r["restaurant"] for r in data[3]["orders"]}=={A,A2}
        assert {r["restaurant"] for r in data[4]["orders"]}=={B}
        assert data[6]["quantities"]=={"RICE":"4"} and data[9]["totals"]=={"RICE":"6"}
        assert {r["key"] for r in data[9]["missing"]}=={MISSING}
        assert data[10]["totals"]=={"RICE":"9"}
        for role in ("hr","rp"):read(role,"setup",expected=403)
        for restaurant in (B,CLOSED):read("us","form",{**payload,"restaurant":restaurant},403)
        read("us","form",{**payload,"restaurant":A,"batch":"2"},404)
        read("us","territory_queue",expected=403)
        read("tu","history",expected=403)
        read("tu","territory_queue",{"restaurant":B},403)
        read("tu","summary",{**payload,"batch":"2"},404)
        read("owner","summary",{**payload,"batch":"1"},403)
        raw=json.dumps(data,sort_keys=True)
        assert "PRIVATE_FIXTURE" not in raw and "token_hash" not in raw and "submitted_by" not in raw
        return sha256(raw.encode()).digest()
    read("owner","setup",expected=403,extra=[("Authorization","Bearer invalid")])
    read(None,"setup",expected=401)
    for action in ("submit","adjust","finalize","matrix_send","share","mark_sent","configure","supplier","supplier_export","save_supplier_routes"):
        read("owner",action,expected=404)
    for path in ("/api/portal/order-invoices/setup","/api/orders/history","/portal-pilot/orders/invoices"):
        request(path,tokens["owner"],404)
    digest=parity();neighbors()
    print("ORDERS_ACTUAL_LIST_DETAIL_ROLE_OK",flush=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for line in sys.stdin:
            command=line.strip()
            if command=="down":
                read("owner","setup",expected=503);read("tu","summary",{**payload,"batch":"1"},503)
                call(SESSION,200,tokens["owner"]);neighbors()
            elif command=="up":
                assert parity()==digest;neighbors()
            elif command=="moved":
                read("us","form",{**payload,"restaurant":A2},403)
                assert {r["restaurant"] for r in read("us","history")["orders"]}=={A}
                read("foreign_us","setup",expected=401)
            elif command=="start":pending=pool.submit(read,"tu","summary",{**payload,"batch":"1"},401)
            elif command=="logout":call(LOGOUT,200,tokens["tu"])
            elif command=="revoked":
                pending.result(timeout=12);read("tu","territory_queue",expected=401);neighbors()
            else:raise ValueError("unexpected command")
            print(command.upper()+"_OK",flush=True)

if __name__=="__main__":
    assert __debug__ and sys.argv[1:]==["--synthetic"]
    main()
