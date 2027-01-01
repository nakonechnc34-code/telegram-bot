"""Approved isolated native Sales UI overlay. No Caddy restart, provider or DB writes."""
import argparse,hashlib,importlib.util,json,os,re,stat,subprocess,tempfile,time,traceback
from pathlib import Path
NORMAL=Path("/mnt/wokker-db-secure/employee-sales-ui-overlay-v1")
SHADOW=Path("/mnt/wokker-db-secure/employee-sales-ui-shadow-v1")
STATE=SHADOW if Path(__file__).resolve().parent==SHADOW else NORMAL
RUN=Path("/run/wokker-employee-sales-ui-overlay-receipt")
FRESH=Path("/mnt/wokker-db-secure/sales-employee-preview-fresh-v1/preview.json")
FRESH_EVIDENCE=Path("/mnt/wokker-db-secure/sales-fresh-materialization-evidence-v1")
DROPPATH=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
SOURCES={"employee_sales_button_shadow.py":"1c16c8d1eada570067d5412950d2e9803866ccd56344196fa652a5934a8e3952","portal-module-launch-native-sales.js":"bbb7b0555758b5ef33f08005b36395a34434550e84c10bdaf1d846b394d2c03d","employee_sales_ui_mount.py":"d81edf0958c5067a038a20a40e9f75af13002cb17c198285a5697e8d905f68cc","sales_visual_preview.py":"c4a721de181fd226eb50d5cd4f37140960643ef90b1c11397428319ffcbe3997","public_employee_sales_ui_runtime.py":"75797bee9832d06f5013c4c3c5fd7e848a8a851261a5a8722acfb46d0f581912"}
JS_SHA=SOURCES["portal-module-launch-native-sales.js"]
ORIGINAL_JS_SHA="6634522578214e14f91448dffdc15c96970d16c9bc62830c9bedd5a672c4cf0a"
DROP=b"""[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-sales-ui-overlay-v1/employee_sales_ui_overlay.py run
ExecStop=
ExecStop=/usr/bin/python3 -I -B /mnt/wokker-db-secure/employee-sales-ui-overlay-v1/employee_sales_ui_overlay.py stop
"""
UID=19002
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def raw(path,mode=0o600):
    q=Path(path);s=q.lstat();need(q.is_absolute() and q.resolve()==q and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==mode and 0<s.st_size<2_000_000)
    return q.read_bytes()
def directory(path):
    d=Path(path);s=d.lstat();need(d.is_absolute() and d.resolve()==d and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700);return d
def write(path,data,mode=0o600):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:os.fchmod(w.fileno(),mode);w.write(data);w.flush();os.fsync(w.fileno())
def helper(path):
    need(sha(raw(path))==SOURCES["employee_sales_button_shadow.py"]);spec=importlib.util.spec_from_file_location("reviewed_button_shadow",path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def source_files(folder):
    folder=directory(folder);need({p.name for p in folder.iterdir()}==set(SOURCES))
    out={n:raw(folder/n) for n in SOURCES};need(all(sha(out[n])==h for n,h in SOURCES.items()));return out
def replace_drop(before,after):
    need(raw(DROPPATH,0o644)==before and DROPPATH.parent.resolve()==DROPPATH.parent and DROPPATH.parent.stat().st_uid==0)
    fd,tmp=tempfile.mkstemp(prefix=".sales-ui-",dir=DROPPATH.parent)
    try:
        with os.fdopen(fd,"wb") as f:os.fchmod(f.fileno(),0o644);f.write(after);f.flush();os.fsync(f.fileno())
        need(raw(DROPPATH,0o644)==before);os.replace(tmp,DROPPATH)
        d=os.open(DROPPATH.parent,os.O_DIRECTORY);os.fsync(d);os.close(d)
    finally:
        if os.path.lexists(tmp):os.unlink(tmp)
def args_ui(v,op,plan,shadow=False):
    a=v.runtime_args(op,plan,shadow=shadow)
    old_mount="/app/deploy/closed_portal_owner_off/employee_sales_mount.py"
    old_runtime="/run/public_employee_sales_durable_runtime.py";new_runtime="/run/public_employee_sales_ui_runtime.py"
    replace={old_mount:str(STATE/"employee_sales_ui_mount.py")+":"+old_mount+":ro",old_runtime:str(STATE/"public_employee_sales_ui_runtime.py")+":"+new_runtime+":ro"}
    seen=set()
    for i,x in enumerate(a):
        if i and a[i-1]=="-v":
            dest=x.rsplit(":",2)[1]
            if dest in replace:a[i]=replace[dest];seen.add(dest)
    need(seen==set(replace) and a.count(old_runtime)==1)
    a[a.index(old_runtime)]=new_runtime
    inserts=[str(STATE/"portal-module-launch-native-sales.js")+":/app/frontend/portal-module-launch.js:ro",
      str(STATE/"sales_visual_preview.py")+":/app/deploy/closed_portal_owner_off/sales_visual_preview.py:ro",str(RUN)+":/run/wokker-sales-ui-receipt:ro",str(FRESH.parent)+":"+str(FRESH.parent)+":ro"]
    i=a.index("--entrypoint")
    for x in inserts:a[i:i]=["-v",x];i+=2
    i=len(a)-1 if shadow else len(a);a[i:i]=["--ui-receipt","/run/wokker-sales-ui-receipt/ui.json"]
    return a
def create_ui(v,q,shadow):
    need(not os.path.lexists(RUN));RUN.mkdir(mode=0o750);os.chown(RUN,0,UID);os.chmod(RUN,0o750)
    prior=v.raw(v.RUN/"sales.json",0o440,UID)
    ui=dict(format="WOKKER_NATIVE_SALES_UI_OVERLAY_V1",base_sales_receipt_sha256=sha(prior),runtime_source_sha256=SOURCES["public_employee_sales_ui_runtime.py"],
      overlay_plan_pin=q["plan_pin"],overlay_approval_pin=q["approval_pin"],asset_sha256=JS_SHA,mount_sha256=SOURCES["employee_sales_ui_mount.py"],
      visual_sha256=SOURCES["sales_visual_preview.py"],fresh_source=q["plan"]["fresh_source"],shadow_only=shadow,business_writes=False,provider_calls=False)
    v.write(RUN/"ui.json",canon(ui),0o440,UID)
def remove_ui(v):
    if not os.path.lexists(RUN):return
    s=RUN.lstat();need(RUN.resolve()==RUN and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o750 and {p.name for p in RUN.iterdir()}<={"ui.json"})
    if os.path.lexists(RUN/"ui.json"):v.raw(RUN/"ui.json",0o440,UID);(RUN/"ui.json").unlink()
    RUN.rmdir()
def strict(data):
    def pairs(xs):
        q=dict(xs);need(len(q)==len(xs));return q
    return json.loads(data,object_pairs_hook=pairs,parse_constant=lambda _:need(False))
def pinned(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def fresh_info(v):
    directory(FRESH_EVIDENCE);need({p.name for p in FRESH_EVIDENCE.iterdir()}=={"source-review.json","transfer-receipt.json","stage-result.json"})
    sr=raw(FRESH_EVIDENCE/"source-review.json",0o400);tr=raw(FRESH_EVIDENCE/"transfer-receipt.json",0o400);st=raw(FRESH_EVIDENCE/"stage-result.json",0o400)
    review= strict(sr);transfer=strict(tr);stage=strict(st)
    need(type(review)is dict and set(review)==set("version action scope_sha256 root_intent_sha256 policy_sha256 closed_sha256 reheld_sha256 release_sha256 relay_sha256 candidate_sha256 recorded_cycles attempts_total present_point_days unknown_point_days observed_at dates projection_sha256 publication_allowed metrics_qualified".split())
      and review["version"]==1 and review["action"]=="CORE_CLOSED_STANDING_FRESH_REVENUE_PREVIEW_ONLY" and review["publication_allowed"] is review["metrics_qualified"] is False
      and all(pinned(review[k]) for k in ("scope_sha256","root_intent_sha256","policy_sha256","closed_sha256","reheld_sha256","release_sha256","relay_sha256","candidate_sha256","projection_sha256"))
      and type(review["recorded_cycles"])is list and 1<=len(review["recorded_cycles"])<=2 and type(review["attempts_total"])is int and 24<=review["attempts_total"]<=28)
    for c in review["recorded_cycles"]:
        need(type(c)is dict and set(c)==set("batch intent_sha256 result_sha256 outcome new_attempts candidate_sha256".split()) and pinned(c["intent_sha256"]) and pinned(c["result_sha256"]) and type(c["new_attempts"])is int and 1<=c["new_attempts"]<=4)
    need(type(transfer)is dict and set(transfer)==set("version action source_review_sha256 scope_sha256 candidate_sha256 projection_sha256 owner_approval_reference publication_allowed metrics_qualified".split())
      and transfer["version"]==1 and transfer["action"]=="CORE_FRESH_REVENUE_MINIMIZED_PRIVATE_PREVIEW_STAGED_NO_PUBLICATION" and transfer["publication_allowed"] is transfer["metrics_qualified"] is False
      and transfer["source_review_sha256"]==sha(sr) and all(transfer[k]==review[k] for k in ("scope_sha256","candidate_sha256","projection_sha256"))
      and type(transfer["owner_approval_reference"])is str and 0<len(transfer["owner_approval_reference"])<=120)
    d=FRESH.parent.lstat();need(FRESH.parent.resolve()==FRESH.parent and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o750 and {p.name for p in FRESH.parent.iterdir()}=={"preview.json"})
    p=v.raw(FRESH,0o440,UID);doc=strict(p)
    need(type(stage)is dict and set(stage)==set("preview_sha256 transfer_receipt_sha256 source_review_sha256 publication_allowed".split())
      and stage=={"preview_sha256":sha(p),"transfer_receipt_sha256":sha(tr),"source_review_sha256":sha(sr),"publication_allowed":False})
    need(type(doc)is dict and set(doc)==set("format source_index_sha256 source_candidate_sha256 source_scope_sha256 transfer_receipt_sha256 projection_sha256 observed_at names days metrics_qualified publication_allowed last_good_write_allowed scope".split())
      and doc["format"]=="WOKKER_SALES_PRIVATE_REVENUE_VIEW_V1" and doc["scope"]=="PRIVATE_REVENUE_PREVIEW_ONLY" and doc["metrics_qualified"] is doc["publication_allowed"] is doc["last_good_write_allowed"] is False
      and doc["source_index_sha256"]==sha(sr) and doc["source_candidate_sha256"]==transfer["candidate_sha256"] and doc["source_scope_sha256"]==transfer["scope_sha256"] and doc["transfer_receipt_sha256"]==sha(tr)
      and doc["projection_sha256"]==transfer["projection_sha256"] and doc["observed_at"]==review["observed_at"])
    names=doc["names"];days=doc["days"];need(type(names)is dict and len(names)==14 and type(days)is list and len(days)==2 and [d["day"] for d in days]==review["dates"])
    for k,n in names.items():need(type(k)is str and re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}",k) and type(n)is str and 0<len(n)<=150 and n==n.strip() and n.isprintable())
    counts=[]
    for d in days:
        pts=d["points"];need(set(d)=={"day","points"} and type(pts)is list and len(pts)==14 and {p["key"] for p in pts}==set(names))
        for p in pts:
            need(set(p)=={"key","coverage","turnover"})
            if p["coverage"]=="UNKNOWN_NO_ROWS":need(p["turnover"] is None)
            else:need(p["coverage"]=="PRESENT" and type(p["turnover"])is str and re.fullmatch(r"-?[0-9]{1,20}\.[0-9]{2}",p["turnover"]))
            counts.append(p["coverage"])
    present=counts.count("PRESENT");unknown=counts.count("UNKNOWN_NO_ROWS")
    need(type(review["present_point_days"])is type(review["unknown_point_days"])is int and present==review["present_point_days"] and unknown==review["unknown_point_days"] and present+unknown==28)
    return dict(preview_path=str(FRESH),preview_sha256=sha(v.raw(FRESH,0o440,UID)),transfer_receipt_sha256=sha(tr),source_review_sha256=sha(sr),stage_result_sha256=sha(st),
      candidate_sha256=transfer["candidate_sha256"],scope_sha256=transfer["scope_sha256"],projection_sha256=transfer["projection_sha256"],observed_at=doc["observed_at"],active_count=14,present_count=present,unknown_count=unknown),tuple(sorted(names))
def collect(opt):
    folder=directory(opt.source_dir);files=source_files(folder);m=helper(folder/"employee_sales_button_shadow.py");v=m.module()
    need(not os.path.lexists(STATE))
    r,b,st,op,p,peer,im,pub,h,cid,proxy,gid=m.current(v)
    fresh,keys=fresh_info(v);need(v.roster(p,keys)==r["plan"]["directory_roster_sha256"])
    need(raw(DROPPATH,0o644)==v.DROP_BODY)
    code,body=op.probe("/portal-module-launch.js");need(code==200 and sha(body)==ORIGINAL_JS_SHA)
    plan=dict(format="WOKKER_NATIVE_SALES_UI_OVERLAY_REVIEW_V1",scope="NATIVE_SALES_UI_GET_AND_SCOPED_VISUAL_SAME_SESSION_DIRECTORY_SOURCE_NO_CADDY_DB_CHANGE",
      v3_plan_pin=r["plan_pin"],v3_state_sha256=sha(v.raw(v.STATE/"state.json")),v3_container_id=cid,v3_auth_receipt_sha256=sha(v.raw(v.RUN/"auth.json",0o440,UID)),
      old_drop_sha256=sha(v.DROP_BODY),new_drop_sha256=sha(DROP),caddy_config_sha256=r["plan"]["new_caddy_sha256"],base_image_id=im["local_config_id"],
      operator_sha256=sha(Path(__file__).read_bytes()),source_sha256=SOURCES,fresh_source=fresh,old_asset_sha256=ORIGINAL_JS_SHA,shadow_only=STATE==SHADOW,
      session_continuity=True,provider_calls=False,db_role_writes=False,business_writes=False,caddy_restart=False)
    return plan,(files,m,v,r,b,st,op,p,peer,im,pub,h)
def get_state(require_drop=True,require_fresh=True):
    directory(STATE);q=json.loads(raw(STATE/"state.json"));plan=q["plan"]
    need(q["format"]=="WOKKER_NATIVE_SALES_UI_OVERLAY_STATE_V1" and q["plan_pin"]==sha(canon(plan)) and re.fullmatch(r"[a-f0-9]{64}",q["approval_pin"])
      and plan["operator_sha256"]==sha(Path(__file__).read_bytes()) and plan["new_drop_sha256"]==sha(DROP) and plan["source_sha256"]==SOURCES and plan["shadow_only"] is (STATE==SHADOW)
      and plan["session_continuity"] is True and plan["provider_calls"] is plan["db_role_writes"] is plan["business_writes"] is plan["caddy_restart"] is False)
    need(all(sha(raw(STATE/n,0o600 if n=="employee_sales_button_shadow.py" else 0o444))==h for n,h in SOURCES.items()))
    m=helper(STATE/"employee_sales_button_shadow.py");v=m.module()
    need(raw(STATE/"old-drop")==v.DROP_BODY and sha(v.DROP_BODY)==plan["old_drop_sha256"])
    if require_drop:need(raw(DROPPATH,0o644)==DROP)
    r,b,st,op,p,peer,im,pub,h=v.get_state(require_drop=False)
    need(r["plan_pin"]==plan["v3_plan_pin"] and sha(v.raw(v.STATE/"state.json"))==plan["v3_state_sha256"] and im["local_config_id"]==plan["base_image_id"])
    if require_fresh:
        fresh,keys=fresh_info(v);need(fresh==plan["fresh_source"] and v.roster(p,keys)==r["plan"]["directory_roster_sha256"])
    v.active_db(r,b,st,op,p,peer,im,h);need(sha(op.config()[0])==plan["caddy_config_sha256"] and v.preview()[0]==r["plan"]["preview_sha256"] and v.roster(p,v.preview()[1])==r["plan"]["directory_roster_sha256"])
    return q,m,v,r,b,st,op,p,peer,im,pub,h
def profile(q,v,r,op,im):
    c=op.inspect_container();ready=json.loads(v.raw(v.RUN/"ready.json"));ui=json.loads(v.raw(RUN/"ui.json",0o440,UID))
    need(c is not None and c["State"]["Running"] and c["Image"]==im["local_config_id"] and c["Id"]==ready["container_id"] and ready["plan_pin"]==r["plan_pin"]
      and ui["overlay_plan_pin"]==q["plan_pin"] and ui["overlay_approval_pin"]==q["approval_pin"] and ui["base_sales_receipt_sha256"]==sha(v.raw(v.RUN/"sales.json",0o440,UID)))
    args=args_ui(v,op,r["plan"]);idx=args.index("--entrypoint")
    expected={(a,d,mode=="rw") for a,d,mode in [s.rsplit(":",2) for i,s in enumerate(args) if i and args[i-1]=="-v"]}
    need({(x["Source"],x["Destination"],x["RW"]) for x in c["Mounts"] if x["Type"]=="bind"}==expected and c["Config"]["Cmd"]==args[idx+3:] and c["Config"]["User"]=="19002:19002" and c["HostConfig"]["NetworkMode"]=="none"
      and c["HostConfig"]["ReadonlyRootfs"] is True and c["HostConfig"]["CapDrop"]==["ALL"] and not c["HostConfig"].get("PortBindings"))
    code,body=op.probe("/portal-module-launch.js");need(code==200 and sha(body)==JS_SHA)
    v.probes(op);return c["Id"]
def shadow_run():
    q,m,v,r,b,st,op,p,peer,im,pub,h=get_state(require_drop=False)
    old=m.current(v);cid,proxy,gid=old[9:12]
    need(not os.path.lexists(RUN) and not os.path.lexists(v.SHADOW_HTTP.parent) and op.docker(["container","inspect",v.SHADOW_NAME],missing=True) is None)
    child=None
    try:
        create_ui(v,q,True)
        v.SHADOW_HTTP.parent.mkdir(mode=0o700);os.chown(v.SHADOW_HTTP.parent,UID,UID);os.chmod(v.SHADOW_HTTP.parent,0o700)
        os.setxattr(v.SHADOW_HTTP.parent,op.ACL_XATTR,op.acl(proxy,7,1),follow_symlinks=False)
        need(stat.S_IMODE(v.SHADOW_HTTP.parent.stat().st_mode)==0o710 and os.getxattr(v.SHADOW_HTTP.parent,op.ACL_XATTR)==op.acl(proxy,7,1))
        child=subprocess.Popen(args_ui(v,op,r["plan"],True),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
        v.wait_ready_socket(op,proxy,child,path=v.SHADOW_HTTP,name=v.SHADOW_NAME)
        need(b"PUBLIC_EMPLOYEE_SALES_UI_OVERLAY_PINS_OK" in op.docker(["logs",v.SHADOW_NAME]))
        probe=lambda path,**kw:v.shadow_probe(proxy,gid,0,path,direct=True,**kw)
        code,body=probe("/portal-module-launch.js");need(code==200 and sha(body)==JS_SHA)
        v.probes(op,probe,"UI_SHADOW")
    finally:
        try:v.stop_shadow(op,im,child,proxy)
        finally:remove_ui(v)
    need(m.current(v)[9]==cid)
    print("EMPLOYEE_SALES_UI_SHADOW_OK_EXACT_OLD_VISUAL_PINS_PUBLIC_UNCHANGED",flush=True)
    return 0
def shadow_check(q,m,v,r,b,st,op,p,peer,im,pub,h):
    args=["systemd-run","--wait","--collect","--pipe","--quiet","--unit=wokker-employee-sales-ui-shadow-v1.service",
      "--property=RuntimeMaxSec=100","--property=User=root","--property=UMask=0077","--property=NoNewPrivileges=true","--property=PrivateTmp=true","--property=ProtectHome=true","--property=ProtectSystem=strict","--property=ReadWritePaths=/run",
      "/usr/bin/python3","-I","-B",str(STATE/"employee_sales_ui_overlay.py"),"shadow-run"]
    x=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    for line in x.stdout.decode("ascii","replace").splitlines():
        if re.fullmatch(r"EMPLOYEE_SALES_ANON_GATE UI_SHADOW /[A-Za-z0-9_/-]+ [1-5][0-9]{2}",line) or re.fullmatch(r"HOLD_EMPLOYEE_SALES_UI_OVERLAY [A-Z]+ [A-Za-z_]+ [A-Za-z0-9_.:<>-]+",line):print(line,flush=True)
    need(x.returncode==0 and b"EMPLOYEE_SALES_UI_SHADOW_OK_EXACT_OLD_VISUAL_PINS_PUBLIC_UNCHANGED" in x.stdout)
    print("EMPLOYEE_SALES_UI_EXACT_SYSTEMD_SHADOW_OK",flush=True)
def run():
    q,m,v,r,b,st,op,p,peer,im,pub,h=get_state();pid,proxy=op.service(st["plan"]["caddy_binary_sha256"])
    v.cleanup(b,op,pub);remove_ui(v);auth=v.prepare_receipts(r,st,peer,pub,proxy);create_ui(v,q,False)
    op.HTTP.parent.mkdir(mode=0o700);os.chown(op.HTTP.parent,UID,UID);os.chmod(op.HTTP.parent,0o700);os.setxattr(op.HTTP.parent,op.ACL_XATTR,op.acl(proxy,7,1),follow_symlinks=False)
    need(stat.S_IMODE(op.HTTP.parent.stat().st_mode)==0o710 and os.getxattr(op.HTTP.parent,op.ACL_XATTR)==op.acl(proxy,7,1))
    child=subprocess.Popen(args_ui(v,op,r["plan"]),env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    try:
        s=v.wait_ready_socket(op,proxy,child);need(b"PUBLIC_EMPLOYEE_SALES_UI_OVERLAY_PINS_OK" in op.docker(["logs",op.NAME]))
        code,body=op.probe("/portal-module-launch.js");need(code==200 and sha(body)==JS_SHA)
        v.probes(op);need(op.service(st["plan"]["caddy_binary_sha256"])==(pid,proxy))
        c=op.inspect_container();need(c is not None and c["Image"]==im["local_config_id"] and c["State"]["Running"])
        v.write(v.RUN/"ready.json",v.canon({"plan_pin":r["plan_pin"],"container_id":c["Id"],"socket_device":s.st_dev,"socket_inode":s.st_ino}))
        profile(q,v,r,op,im)
        print("EMPLOYEE_SALES_UI_OVERLAY_READY",flush=True);return child.wait()
    except BaseException:
        try:op.stop_exact(im["local_config_id"])
        except Exception:pass
        raise
    finally:
        if op.inspect_container() is None:
            v.cleanup(b,op,auth);remove_ui(v)
def stop():
    q,m,v,r,b,st,op,p,peer,im,pub,h=get_state(require_fresh=False)
    op.stop_exact(im["local_config_id"])
def restore():
    q,m,v,r,b,st,op,p,peer,im,pub,h=get_state(require_drop=False,require_fresh=False)
    cur=raw(DROPPATH,0o644);need(cur in (DROP,v.DROP_BODY))
    if cur==v.DROP_BODY and b.command(["systemctl","is-active",b.SERVICE],ok=False).returncode==0:
        m.current(v);print("EMPLOYEE_SALES_UI_ROLLBACK_OLD_V3_READY",flush=True);return
    b.command(["systemctl","stop",b.SERVICE],timeout=45,ok=False);op.stop_exact(im["local_config_id"]);v.cleanup(b,op,pub);remove_ui(v)
    if cur==DROP:replace_drop(DROP,v.DROP_BODY)
    b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
    for _ in range(90):
        if (v.RUN/"ready.json").is_file():break
        time.sleep(.5)
    m.current(v);code,body=op.probe("/portal-module-launch.js");need(code==200 and sha(body)==ORIGINAL_JS_SHA)
    print("EMPLOYEE_SALES_UI_ROLLBACK_OLD_V3_READY_SESSIONS_PRESERVED",flush=True)
def review(opt):
    plan,_=collect(opt);out=directory(opt.output_dir);need(not list(out.iterdir()));pin=sha(canon(plan));write(out/"review.json",canon({"plan":plan,"plan_pin":pin}))
    print("EMPLOYEE_SALES_UI_OVERLAY_REVIEW_OK_NO_CHANGES",pin,plan["fresh_source"]["observed_at"],plan["fresh_source"]["active_count"],plan["fresh_source"]["present_count"],plan["fresh_source"]["unknown_count"])
def activate(opt):
    plan,items=collect(opt);files,m,v,r,b,st,op,p,peer,im,pub,h=items
    pin=sha(canon(plan));read=raw(opt.review_receipt);need(json.loads(read)=={"plan":plan,"plan_pin":pin} and opt.approved_plan==pin and re.fullmatch(r"[A-Za-z0-9_:-]{10,120}",opt.approval_ref))
    ap=sha(canon({"plan":pin,"review":sha(read),"ref":opt.approval_ref}))
    STATE.mkdir(mode=0o700);write(STATE/"employee_sales_ui_overlay.py",Path(__file__).read_bytes())
    for name,data in files.items():write(STATE/name,data,0o600 if name=="employee_sales_button_shadow.py" else 0o444)
    write(STATE/"old-drop",v.DROP_BODY)
    q={"format":"WOKKER_NATIVE_SALES_UI_OVERLAY_STATE_V1","plan":plan,"plan_pin":pin,"approval_pin":ap};write(STATE/"state.json",canon(q))
    touched=False
    try:
        shadow_check(q,m,v,r,b,st,op,p,peer,im,pub,h);need(m.current(v)[9]==plan["v3_container_id"])
        if STATE==SHADOW:
            write(STATE/"shadow-applied.json",canon({"plan_pin":pin,"original_ui_unchanged":True,"no_caddy_restart":True,"no_db_writes":True}))
            print("EMPLOYEE_SALES_UI_SHADOW_ONLY_OLD_PUBLIC_UNCHANGED",flush=True);return 0
        touched=True;b.command(["systemctl","stop",b.SERVICE],timeout=45);op.stop_exact(im["local_config_id"]);v.cleanup(b,op,pub)
        replace_drop(v.DROP_BODY,DROP);b.command(["systemd-analyze","verify",str(b.UNIT)]);b.command(["systemctl","daemon-reload"]);b.command(["systemctl","reset-failed",b.SERVICE]);b.command(["systemctl","start",b.SERVICE],timeout=45)
        for _ in range(90):
            if (v.RUN/"ready.json").is_file():break
            time.sleep(.5)
        profile(q,v,r,op,im)
        write(STATE/"applied.json",canon({"plan_pin":pin,"asset_sha256":JS_SHA,"session_continuity":True,"caddy_restarted":False,"db_role_writes":False}))
    except BaseException as e:
        diagnostic("ACTIVATE",e)
        if touched:
            try:restore()
            except BaseException as e:diagnostic("ROLLBACK",e);print("HOLD_EMPLOYEE_SALES_UI_ROLLBACK_UNCERTAIN",flush=True)
        else:print("HOLD_EMPLOYEE_SALES_UI_SHADOW_ORIGINAL_UNCHANGED",flush=True)
        return 78
    print("EMPLOYEE_SALES_UI_OVERLAY_HTTPS_READY_SESSIONS_PRESERVED_NO_CADDY_RESTART",flush=True);return 0
def rollback(opt):
    q,*_=get_state(require_drop=False,require_fresh=False);need(opt.approved_rollback and opt.approved_plan==q["plan_pin"]);restore()
def diagnostic(stage,e):print("HOLD_EMPLOYEE_SALES_UI_OVERLAY",stage,type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True)
def main():
    global STATE
    need(os.geteuid()==0);os.umask(0o077);a=argparse.ArgumentParser();a.add_argument("mode",choices=("review","activate","shadow-run","run","stop","rollback"))
    for name in ("source-dir","output-dir","review-receipt","approved-plan","approval-ref"):a.add_argument("--"+name)
    a.add_argument("--approved-rollback",action="store_true");a.add_argument("--shadow-only",action="store_true");opt=a.parse_args()
    if opt.shadow_only:need(opt.mode in ("review","activate") and STATE==NORMAL);STATE=SHADOW
    if opt.mode in ("run","stop","rollback"):need(STATE==NORMAL)
    return {"review":lambda:review(opt),"activate":lambda:activate(opt),"shadow-run":shadow_run,"run":run,"stop":stop,"rollback":lambda:rollback(opt)}[opt.mode]() or 0
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:diagnostic("OPERATOR",e);raise SystemExit(78) from None
