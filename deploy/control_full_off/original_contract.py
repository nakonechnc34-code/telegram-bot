"""Offline exact original Control source inventory, not runtime authorization."""
import ast,collections,hashlib,json,re,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
MANIFEST=Path(__file__).with_name("original_contract.json")
D=json.loads(MANIFEST.read_text())
def blob(ref,path):
    return subprocess.check_output(["git","rev-parse",ref+":"+path],cwd=ROOT,text=True).strip()
def raw(ref,path):
    return subprocess.check_output(["git","show",ref+":"+path],cwd=ROOT).decode()
def need(x):
    if not x:raise RuntimeError("HOLD_CONTROL_ORIGINAL_CONTRACT")
def truth(ref,items):
    for path,sha in items.items():need(blob(ref,path)==sha)
def defs(tree):
    return {n.name:n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
def handlers(tree):
    result={}
    for n in defs(tree).values():
        for d in n.decorator_list:
            if isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute) and isinstance(d.func.value,ast.Name) and d.func.value.id=="routes" and d.func.attr in ("get","post") and d.args:
                p=ast.literal_eval(d.args[0]);key=(d.func.attr.upper(),p);need(key not in result);result[key]=n.name
    return result
def called(node):
    return {n.func.id for n in ast.walk(node) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)}
def closure(tree,name):
    f=defs(tree);seen=set();todo=[name]
    while todo:
        n=todo.pop()
        if n in seen or n not in f:continue
        seen.add(n);todo.extend(called(f[n])-seen)
    return seen
def literal_text(node):
    return "\n".join(n.value for n in ast.walk(node) if isinstance(n,ast.Constant) and isinstance(n.value,str))
REL=re.compile(r"\b(?:FROM|JOIN|UPDATE|INSERT\s+INTO|DELETE\s+FROM|LOCK\s+TABLE)\s+([a-z_][a-z_0-9.]*)",re.I)
WRITE=re.compile(r"\b(?:INSERT\s+INTO|UPDATE\s+[a-z_][a-z_0-9.]*\s+SET|DELETE\s+FROM|TRUNCATE|FOR\s+(?:UPDATE|SHARE))\b",re.I)
def special(path,authority):
    if path=="/api/control/notifications":return "write_refresh_and_read"
    if path=="/api/control/checks/draft":return "transactional_locked_read"
    if path in ("/api/control/checks/archive/download","/api/control/checks/operational/download"):return "protected_native_form_download"
    return authority
def route_review():
    source=D["source"];legacy=D["legacy"];need(D["runtime_held"] is True)
    truth(source,legacy["assets"]);truth(source,legacy["backend"]);truth(source,D["additional"]);truth(source,D["browser"])
    for item in D["actual"]:need(blob(item["ref"],item["path"])==item["blob"])
    # These pure business handlers and exact original assets still exist byte for byte
    # in the checked-out #1168 stack; native portal adapters are changed separately.
    business={k:v for k,v in {**legacy["backend"],**D["additional"]}.items() if k.startswith("routes/control")}
    adapter=json.loads(Path(__file__).with_name("native_adapter_contract.json").read_text())
    for path,changes in adapter.items():
        old=raw(source,path)
        for before,after in changes:
            need(old.count(before)==1);old=old.replace(before,after,1)
        need((ROOT/path).read_text()==old)
    truth("HEAD",{**{k:v for k,v in business.items() if k not in adapter},**legacy["assets"]});truth("HEAD",D["current_adapter"])
    trees={p:ast.parse(raw(source,p)) for p in ("routes/control.py","routes/control_email.py","routes/control_mobile_archive.py")}
    routes={}
    for p in ("routes/control.py","routes/control_email.py"):
        for (m,path),handler in handlers(trees[p]).items():routes[(m,path)]=(p,handler)
    need(set(routes)=={(r["method"],r["path"]) for r in legacy["routes"]} and len(routes)==76)
    rows=[]
    for r in legacy["routes"]:
        key=(r["method"],r["path"]);src,handler=routes[key];need(src==r["source"]);tree=trees[src];calls=closure(tree,handler)
        scope=set(calls);texts=[literal_text(defs(tree)[name]) for name in calls]
        if handler=="mobile_archive":
            scope.update(closure(trees["routes/control_mobile_archive.py"],"handler"))
            texts.extend(literal_text(defs(trees["routes/control_mobile_archive.py"])[n]) for n in closure(trees["routes/control_mobile_archive.py"],"handler"))
        sql="\n".join(texts)
        rels=sorted({x for x in REL.findall(sql) if x.startswith(("control_","academy_")) or x in ("users","restaurants")})
        rows.append(dict(method=key[0],path=key[1],handler=handler,authority=special(key[1],r["authority"]),relations_lexical=rels,local_calls=sorted(scope),possible_write_or_lock=bool(WRITE.search(sql)),activation_allowed=False))
    bypath={r["path"]:r for r in rows}
    need(bypath["/api/control/notifications"]["authority"]=="write_refresh_and_read" and "refresh_control_notifications" in bypath["/api/control/notifications"]["local_calls"] and bypath["/api/control/notifications"]["possible_write_or_lock"])
    need(bypath["/api/control/checks/draft"]["handler"]==bypath["/api/control/checks/draft/save"]["handler"] and bypath["/api/control/checks/draft"]["possible_write_or_lock"])
    need(bypath["/api/control/checks/operational/download"]["authority"]==bypath["/api/control/checks/archive/download"]["authority"]=="protected_native_form_download")
    need(all(r["activation_allowed"] is False for r in rows))
    return rows
if __name__=="__main__":
    rows=route_review()
    # Source metadata only. Candidate review must inspect dynamic SQL, helper calls,
    # migrations, role grants and runtime behavior; lexical inventory not authority.
    print(json.dumps({"routes":rows,"counts":collections.Counter(r["authority"] for r in rows),"activation_allowed":False},ensure_ascii=False,sort_keys=True))
    print("CONTROL_ORIGINAL_76_ROUTE_AUTHORITY_DEPENDENCY_INVENTORY_OFF_OK")
