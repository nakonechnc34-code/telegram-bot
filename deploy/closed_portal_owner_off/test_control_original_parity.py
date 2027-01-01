"""Exact pre-migration CONTROL visual/backend route inventory; no deployment."""
import ast,hashlib,json,re,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
manifest=json.loads((Path(__file__).with_name("control_original_parity_manifest.json")).read_text())
ref=manifest["source"]
def source(path):return subprocess.check_output(["git","show",ref+":"+path],cwd=ROOT)
def blob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
for p,w in {**manifest["assets"],**manifest["backend"]}.items():
 assert blob(source(p))==w,(p,"source drift")
actual=[]
for p in ("routes/control.py","routes/control_email.py"):
 tree=ast.parse(source(p))
 for f in ast.walk(tree):
  if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef)):
   for d in f.decorator_list:
    if isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute) and isinstance(d.func.value,ast.Name) and d.func.value.id=="routes" and d.func.attr in ("get","post"):
     actual.append((d.func.attr.upper(),ast.literal_eval(d.args[0]),p))
expected=[(r["method"],r["path"],r["source"]) for r in manifest["routes"]]
assert len(expected)==len(set(expected))==76 and sorted(actual)==sorted(expected)
assert len(manifest["assets"])==17 and all(r["authority"] in {"guest_authority","native_session_adapter","write_transaction","protected_binary_or_evidence","read_or_catalog"} for r in manifest["routes"])
# Real existing old business handlers are already byte-identical in current branch.
assert blob((ROOT/"routes/control.py").read_bytes())==manifest["backend"]["routes/control.py"]
desktop=source("frontend/control.html").decode();mobile=source("frontend/control-mobile-v3.html").decode()
for token in ("/control.css","/control.js","/control-report-v3.js","/control/mobile"):assert token in desktop
for token in ("/control-mobile-v3.css","/control-mobile-v3.js","/control-report-v3.js","/control-mobile.webmanifest"):assert token in mobile
print("CONTROL_ORIGINAL_17_ASSETS_76_API_ROUTES_PINNED")
paths=subprocess.check_output(["git","ls-tree","-r","--name-only",ref,"tests"],cwd=ROOT).decode().splitlines()
print("\n".join(p for p in paths if re.search(r"control|audit",p,re.I))[:10000])
