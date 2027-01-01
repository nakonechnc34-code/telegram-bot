"""Exact #1009 admission review (OFF); no fixture identity, database or production start."""
from __future__ import annotations

import ast
import asyncio
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess as sp
import sys

REV="4aa7e94b119d3fe9bdafcd80822838a56b9d48f3"
PROTECTED=("app.py","config.py","db.py","routes","utils","middleware","database","frontend","requirements.txt")
BASE={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LANG":"C.UTF-8",
      "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}
READ_ONLY_ORDERS={"setup","history","form","territory_queue","summary"}
ORDERS_ACTIONS={"setup","form","submit","summary","adjust","finalize","export","supplier","supplier_export",
                "configure","share","history","mark_sent","supplier_routes","save_supplier_routes","supplier_choices",
                "territory_queue","matrix_save","move_delivery","matrix_send","cancel_restaurant_order"}
ORDER_WRITES={"submit","adjust","finalize","configure","share","mark_sent","save_supplier_routes","matrix_save",
              "move_delivery","matrix_send","cancel_restaurant_order"}
PREFIXES=("/api/control/","/api/timesheet/","/api/payments/","/api/accruals/","/api/orders/",
          "/api/portal/control/","/api/portal/timesheet/","/api/portal/orders/","/api/portal/order-invoices/",
          "/api/wokker/native/v1/control/","/api/wokker/native/v1/orders/")
# Explicit business mutations/finalizations (all other originally registered API
# actions in the selected modules are inventoried and anonymously checked too).
CONTROL_WRITES={
  "templates/save","templates/delete","checks/assign","checks/self-start","checks/draft/save",
  "checks/photo","checks/draft/photo/delete","checks/draft/receipt","checks/complete","checks/operational/review",
  "reports/manage/change","receipts/delete","tasks/change","haccp/equipment/save","haccp/readings/add",
  "schedules/save","schedules/pause","documents/save","documents/acknowledge","notifications/read","email/settings/save"}
TIMESHEET_WRITES={"rounding","workspace","save_cell","matching","import_attendance/delete",
  "import_attendance/partial_reports/1/stage","import_attendance/stage","import_attendance","settings/save",
  "approval/transition","individual-rate","rate-requests","rate-requests/1/decision","kol/plans","kol/attribution"}

# Source anchors identify actual object and transaction code; this is NOT proof
# of successful authorized mutation, DB ACL, rollback or filesystem durability.
ANCHORS={
 "routes/portal_session.py":{
  "is_portal_same_origin":["request.headers.getall(\"Origin\", []) == [PORTAL_ORIGIN]","same-origin"],
  "get_portal_session_user":["is_portal_same_origin","_request_db_key","_sync_get_session_user","_staff_account"]},
 "routes/control.py":{
  "control_user":["X-Wokker-Portal","bound_user","token_hash","control_sessions","control_allowed","MOBILE_PATHS","EXECUTION_PATHS"],
  "portal_control_user":["EXECUTION_PATHS","portal_control_desktop_allowed","get_portal_session_user"],
  "check_draft":["conn.transaction()","locked_check_draft","draft_revision","INSERT INTO control_check_drafts"],
  "upload_check_photo":["sanitize_photo","conn.transaction()","draft_revision","INSERT INTO control_check_photos","upload_request_id"],
  "delete_draft_check_photo":["conn.transaction()","locked_check_draft","uploaded_by=$3","draft_revision"],
  "complete_check":["conn.transaction()","draft_revision","INSERT INTO control_check_receipts","INSERT INTO control_tasks"],
  "get_check_photo":["control_guest_evidence_public","restaurant_scope","p.content"],
  "_apply_report_change":["conn.transaction()","report_revision","allow_legacy","FOR UPDATE"],
  "self_start_check":["conn.transaction()","FOR UPDATE","INSERT INTO control_checks"]},
 "routes/portal_timesheet.py":{
  "edit":["_sync_save_cell","portal=True"],"transition":["_sync_approval_transition","portal=True"]},
 "routes/timesheet.py":{
  "_timesheet_user":["get_portal_session_user","portal_timesheet_allowed","_extract_token","_sync_timesheet_session"],
  "_sync_save_cell":["with get_conn() as conn","pg_advisory_xact_lock","FOR UPDATE","INSERT INTO timesheet_records"],
  "_sync_approval_transition":["pg_advisory_xact_lock","FOR UPDATE","timesheet_approval_history","ROLLBACK TO SAVEPOINT"],
  "_sync_set_individual_rate":["pg_advisory_xact_lock","FOR UPDATE","timesheet_rate_history"],
  "_sync_decide_rate_request":["FOR UPDATE","timesheet_rate_history","timesheet_rate_requests"],
  "_sync_stage_attendance":["pg_advisory_xact_lock","FOR SHARE","source_file","attendance_import_days"]},
 "routes/procurement.py":{
  "access":["FOR SHARE","is_fired","additional_restaurant_keys","from_portal","тайный гость"],
  "operation":["await access(","save_supplier_routes","enqueue_async_if_enabled","matrix_send","cancel_restaurant_order"],
  "handle":["conn.transaction()","supplier_operation","from_portal=portal_user is not None"]},
 "routes/procurement_invoice_http.py":{
  "_lab":["LAB_KEY","type(lab) is Lab"],"_connection":["procurement_browser_test","procurement_invoice_test_","procurement_ci"]},
 "routes/wokker_native.py":{"orders":["_native_user","_can_order","serve_order"]},
 "utils/payment_registers.py":{
  "create_register":["request_id","INSERT INTO timesheet_payment_registers","INSERT INTO timesheet_payment_register_lines"],
  "transition":["FOR UPDATE","operation_id","UPDATE timesheet_payment_registers"]},
 "db.py":{"get_conn":["with conn:","yield conn","putconn(conn)"]}
}

def require(ok,msg):
    if not ok:raise RuntimeError(msg)

def git(root,*args):
    return sp.check_output(["git","-c","safe.directory="+str(root),"-C",str(root),*args],env=BASE)

def check_sources(root):
    require(root==root.resolve(strict=True),"source directory not canonical")
    require(git(root,"rev-parse","--show-toplevel").decode().strip()==str(root),"source checkout")
    require(git(root,"rev-parse",REV+"^{commit}").decode().strip()==REV,"pinned source revision absent")
    # Include the complete original runtime source inputs (not just selected
    # handler files). New admission tests/docs live outside these paths.
    require(not git(root,"diff","--name-only",REV,"--",*PROTECTED).strip(),"original source drift")
    require(not git(root,"status","--porcelain","--untracked-files=all","--",*PROTECTED).strip(),"uncommitted source drift")
    return anchors(root)

def anchors(root):
    checks=0
    for p,functions in ANCHORS.items():
        src=(root/p).read_text(encoding="utf-8")
        tree=ast.parse(src)
        for name,fragments in functions.items():
            nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==name]
            require(len(nodes)==1,"anchor missing "+p+":"+name)
            body=ast.get_source_segment(src,nodes[0])
            for token in fragments:
                require(token in body,"anchor drift "+p+":"+name)
                checks+=1
    return checks

PORTAL_RECIPE="38c948db987a217212dbea432061dd9a2f980855"

def check_staged(root,expected):
    require(os.geteuid()==0 and root==root.resolve(strict=True),"root canonical stage")
    require(re.fullmatch(r"[a-f0-9]{64}",expected),"trusted stage receipt SHA required")
    st=root.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o700,"private stage directory")
    receipt=root/"source-receipt.json"
    def regular(path,maximum):
        info=path.lstat()
        require(path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode) and info.st_uid==0
                and info.st_nlink==1 and stat.S_IMODE(info.st_mode) in (0o400,0o600)
                and 0<=info.st_size<=maximum,"private staged file")
        data=path.read_bytes()
        require(len(data)==info.st_size,"staged size changed")
        return data
    raw=regular(receipt,512*1024)
    require(hashlib.sha256(raw).hexdigest()==expected,"stage receipt changed")
    def unique(pairs):
        d=dict(pairs);require(len(d)==len(pairs),"duplicate receipt field");return d
    r=json.loads(raw,object_pairs_hook=unique)
    require(r["format"]=="PORTAL_STAGED_SOURCE_ONLY_OFF" and r["recipe_revision"]==PORTAL_RECIPE
            and r["app_source"]==REV and r["source_pins"]["native_stage_1009"]==REV
            and r["no_runtime_started"] is True and r["no_database_access"] is True
            and r["no_external_calls"] is True and r["no_business_data"] is True,"incorrect #1017 receipt")
    files=r["files"]
    require(type(files)is dict and 200<len(files)<3000,"stage inventory size")
    all_files=set()
    for path in root.rglob("*"):
        i=path.lstat();require(i.st_uid==0 and not i.st_mode&0o022 and not path.is_symlink(),"unsafe staged entry")
        if stat.S_ISREG(i.st_mode):all_files.add(path.relative_to(root).as_posix())
        else:require(stat.S_ISDIR(i.st_mode),"unsafe stage entry")
    require(all_files==set(files)|{"source-receipt.json"},"stage inventory differs")
    total=0
    for name,pin in files.items():
        require(re.fullmatch(r"[a-f0-9]{64}",pin) and
                (name in {"Dockerfile","guard.py","versions.json","compose-template.json"} or name.startswith("app/"))
                and not name.startswith("/") and ".." not in Path(name).parts,"unexpected stage path")
        body=regular(root/name,8*1024*1024)
        total+=len(body)
        require(total<40*1024*1024 and hashlib.sha256(body).hexdigest()==pin,"stage bytes differ")
    return anchors(root/"app"),len(files)

def scope_rows(app):
    rows={}
    for route in app.router.routes():
        path=route.resource.canonical
        if route.method=="HEAD" or not path.startswith(PREFIXES):continue
        if path.endswith(("/login","/logout","/session/resume")):continue
        key=(route.method,path)
        require(key not in rows,"duplicate module route")
        handler=route.handler
        rows[key]=(handler.__module__,handler.__name__)
    return rows

def concrete(path):
    if path=="/api/control/guest/{guest_view}":
        return ["/api/control/guest/directory","/api/control/guest/profile"]
    if path.startswith(("/api/portal/control/","/api/wokker/native/v1/control/")) and "{" in path:
        return [path.replace("{operation}",a) for a in ("registry","report")]
    if path.startswith("/api/portal/timesheet/") and "{" in path:
        return [path.replace("{operation}",a) for a in ("restaurants","matrix","export","edit","approval","transition")]
    if path.startswith(("/api/portal/orders/","/api/orders/")) and "{" in path:
        return [path.replace("{action}",a) for a in sorted(ORDERS_ACTIONS)]
    if path.startswith("/api/portal/order-invoices/") and "{" in path:
        return [path.replace("{action}",a) for a in ("setup","list","attach","bundle")]
    if path.startswith("/api/wokker/native/v1/orders/") and "{" in path:
        return [path.replace("{action}",a) for a in ("setup","history","supplier_choices","form","submit","owner_queue")]
    return [re.sub(r"\{[^}]+\}","1",path)]

def mutation(method,path):
    if method not in ("POST","DELETE","PUT","PATCH"):return False
    if path.startswith("/api/control/"):return path.removeprefix("/api/control/") in CONTROL_WRITES
    if path.startswith("/api/portal/timesheet/"):return path.rsplit("/",1)[1] in ("edit","transition")
    if path.startswith("/api/timesheet/payment-registers"):return True
    if path.startswith("/api/timesheet/"):return path.removeprefix("/api/timesheet/") in TIMESHEET_WRITES
    if path.startswith(("/api/payments/","/api/accruals/")):return not path.endswith("/employee")
    if path.startswith("/api/portal/order-invoices/"):return path.rsplit("/",1)[1] in ("attach","bundle")
    if path.startswith(("/api/portal/orders/","/api/orders/","/api/wokker/native/v1/orders/")):
        return path.rsplit("/",1)[1] in ORDER_WRITES
    return False

def isolated():
    links=json.loads(sp.check_output(["ip","-j","link","show"],env=BASE))
    require({x["ifname"] for x in links}=={"lo"} and "UP" in links[0]["flags"],
            "run in separate network namespace with only loopback UP")

async def exercise(root):
    # The actual original application/middleware, with service lifecycle
    # callbacks disabled. No fake cookie, employee, database or session result.
    os.environ.clear()
    os.environ.update(BASE, PYTHONDONTWRITEBYTECODE="1",PYTHON_DOTENV_DISABLED="1",ENV="development",
                      DATABASE_URL="postgresql://no_database:invalid@127.0.0.1:1/no_database",
                      ADMIN_PASSWORD="offline-preflight-only-no-password", API_RATE_LIMIT_PER_MINUTE="10000",
                      WOKKER_PORTAL_PILOT="1",WOKKER_PORTAL_PRIMARY="1",
                      WOKKER_PORTAL_SESSION_SECRET="01"*32)
    sys.path.insert(0,str(root))
    import dotenv
    import asyncpg
    import psycopg2
    from psycopg2 import pool
    from aiohttp.test_utils import TestClient,TestServer,make_mocked_request

    attempts=[];permitted=set()
    def halt(label):
        attempts.append(label)
        raise RuntimeError("HOLD attempted external or DB connection "+label)
    def tripwire(*args,**kw):halt("DB")
    async def tripwire_async(*args,**kw):halt("DB")
    def audit(event,args):
        if event=="socket.connect":
            sock,addr=args
            if sock.family!=socket.AF_INET or not isinstance(addr,tuple) or addr not in context["loopback"]:
                halt("socket.connect")
        if event=="socket.getaddrinfo" and args[0] not in ("127.0.0.1",None):
            halt("socket.getaddrinfo")
        if event in ("subprocess.Popen","os.system"):halt("process spawn")
    context={"loopback":permitted}
    sys.addaudithook(audit)
    dotenv.load_dotenv=lambda *a,**k:False
    psycopg2.connect=tripwire
    pool.ThreadedConnectionPool=tripwire
    asyncpg.connect=tripwire_async
    asyncpg.create_pool=tripwire_async
    import db
    db.get_conn=db.get_pool=db.init_pool=tripwire
    db._run=db.init_async_pool=tripwire_async
    import app as original
    from routes import portal_session,procurement,procurement_invoice_http
    require(Path(original.__file__).resolve()==root/"app.py","incorrect actual app")
    actual=original.app
    require(set(procurement.ACTIONS)==ORDERS_ACTIONS,"Orders action contract drift")
    require(procurement_invoice_http.LAB_KEY not in actual,"invoice fixture must stay absent")
    middleware=tuple(getattr(m,"__name__",None) for m in actual.middlewares)
    require("browser_portal_gate" in middleware and "retire_pilot_documents" in middleware and
            "api_rate_middleware" in middleware and "security_headers_middleware" in middleware,"original middleware omitted")
    actual.cleanup_ctx.clear();actual.on_startup.clear();actual.on_shutdown.clear();actual.on_cleanup.clear()
    inventory=scope_rows(actual)
    require(len(inventory)>=100,"full registered module API incomplete")
    # Non-HTTP source-only proof never labels write-enabled; this HTTP proof
    # must resolve every actual concrete path and exercise production handlers.
    base_h={"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,"Sec-Fetch-Site":"same-origin"}
    cases=[];failures=[]
    server=TestServer(actual,host="127.0.0.1")
    async with TestClient(server) as client:
        permitted.add(("127.0.0.1",server.port))
        async def hit(key,path,variant,headers,expected=None):
            method,canonical=key
            # Prove this is the intended registered handler, not a missing path.
            hit_match=await actual.router.resolve(make_mocked_request(method,path,headers=headers,app=actual))
            got=hit_match.handler
            handler=(getattr(got,"__module__",None),getattr(got,"__name__",None))
            if handler!=inventory[key]:
                failures.append("unmapped "+method+" "+canonical+" sample "+path)
                return
            kw={"headers":headers,"allow_redirects":False}
            if method!="GET":kw["json"]={}
            async with client.request(method,path,**kw) as response:
                body=await response.read()
                status=response.status
                if expected==303:
                    require(response.headers.get("Location")=="/" and not body
                            and "no-store" in response.headers.get("Cache-Control",""),"guest login redirect contract")
            expect={expected} if expected is not None else {401,403,404}
            require(not attempts,"unexpected provider/DB attempt")
            if status not in expect:failures.append("unexpected admission "+variant+" "+method+" "+path+" "+str(status))
            cases.append({"method":method,"path":path,"variant":variant,"status":status})
        for key in sorted(inventory):
            method,canonical=key
            for path in concrete(canonical):
                invoice=path.startswith("/api/portal/order-invoices/")
                native=path.startswith("/api/wokker/native/v1/")
                await hit(key,path,"anonymous",base_h,303 if path in {"/api/control/guest/workspace","/api/control/guest/directory","/api/control/guest/profile"} else
                          404 if invoice or native else None)
                if mutation(method,path):
                    # Only malformed headers/cookies; no valid token, actor, data.
                    marker=("control-mobile" if path.startswith("/api/control/") else
                            "timesheet" if path.startswith(("/api/timesheet/","/api/payments/","/api/accruals/")) else "orders")
                    forged=[*base_h.items(),("X-Wokker-Portal",marker),("X-Wokker-Control-Context","untrusted"),
                            ("Cookie",portal_session.PORTAL_COOKIE_NAME+"=invalid")]
                    await hit(key,path,"forged-context",forged,404 if invoice or native else None)
                    cross={**base_h,"Origin":"https://invalid.example","Sec-Fetch-Site":"cross-site",
                           "Cookie":portal_session.PORTAL_COOKIE_NAME+"=invalid"}
                    await hit(key,path,"cross-origin-invalid-cookie",cross,404 if invoice or native else None)
                    if path.startswith("/api/control/"):
                        dupe=[*base_h.items(),("X-Wokker-Portal","control"),("X-Wokker-Portal","control-mobile")]
                        await hit(key,path,"duplicate-context",dupe)
        # Native OFF and explicit enabled no-credential denial use real native guard.
        os.environ.update(WOKKER_NATIVE_ANDROID_ENABLED="1",WOKKER_NATIVE_ANDROID_ALL_STAFF="1",
                          WOKKER_NATIVE_ANDROID_SESSION_SECRET="02"*32)
        native_key=next(k for k in inventory if k[1].startswith("/api/wokker/native/v1/orders/"))
        await hit(native_key,"/api/wokker/native/v1/orders/submit","native-enabled-no-token",base_h,401)
        os.environ["WOKKER_NATIVE_ANDROID_ENABLED"]="0"
    require(not attempts,"unexpected provider/DB attempt")
    require(not failures,"; ".join(failures))
    return {"registered_route_templates":len(inventory),"concrete_requests":len(cases),
            "variants":dict(Counter(x["variant"] for x in cases)),
            "checks":cases,"schema_data_accessed":False,"sessions_created":0,"auth_fabricated":False,
            "original_middleware":middleware,
            "inventory_sha256":hashlib.sha256(json.dumps(sorted((list(k),list(v)) for k,v in inventory.items()),
                                                         separators=(",",":")).encode()).hexdigest()}

def main(argv):
    staged=len(argv)==4 and argv[1]=="--staged-source-only"
    require(staged or (len(argv)==3 and argv[1] in ("--source-only","--http-no-db")),
            "preflight.py --source-only|--http-no-db /absolute/exact-checkout | --staged-source-only /absolute/portal-source TRUSTED_RECEIPT_SHA")
    root=Path(argv[2])
    if staged:
        require(sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__,"python -IB required")
        checks,files=check_staged(root,argv[3])
    else:checks=check_sources(root)
    result={"status":"WRITE_SIDE_SOURCE_REVIEWED_OFF","source_commit":REV,
            "source_anchor_checks":checks,"activation_allowed":False,
            "remaining_hold":["authorized object-level scope/revocation during transaction","grants and row/storage identity on read-write DB role",
                              "atomic concurrent write/rollback & revision parity","private photo/receipt/PDF and upload/import retention",
                              "native/legacy/supplier session contract","invoice real production implementation","provider worker dedup/receipt"],
            "writes_performed":0}
    if staged:
        result.update(status="WRITE_SIDE_STAGED_SOURCE_REVIEWED_OFF",staged_files_verified=files,
                      source_receipt_sha256=argv[3],source_only=True,full_git_migrations_rechecked=False)
    if argv[1]=="--http-no-db":
        require(sys.flags.isolated and __debug__,"python -IB required")
        isolated()
        result.update(asyncio.run(exercise(root)))
        result["status"]="WRITE_SIDE_ANONYMOUS_ADMISSION_REVIEWED_OFF"
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))

if __name__=="__main__":
    try:main(sys.argv)
    except (RuntimeError,OSError,sp.SubprocessError) as err:
        print("HOLD:",err,file=sys.stderr);raise SystemExit(2)
