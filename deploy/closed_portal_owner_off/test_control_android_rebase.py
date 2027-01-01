"""Static compatibility of guest v2 exact source and original restart methods."""
import ast,hashlib,subprocess
from pathlib import Path
from deploy.closed_portal_owner_off import control_peer_review_off as review
from deploy.closed_portal_owner_off import control_composed_restart_guard as single
from deploy.closed_portal_owner_off import control_sales_combined_restart_guard as combined
ROOT=Path(__file__).resolve().parents[2]
raw=subprocess.check_output(["git","show","811f5881cb54900b442df9583de536557e58e1c5:deploy/closed_portal_owner_off/employee_guest_held_overlay.py"],cwd=ROOT)
assert hashlib.sha256(raw).hexdigest()==review.GUEST_SHA
original=ast.parse(raw)
def func(tree,name):return next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name==name)
def attrs(node,prefix):return {n.attr for n in ast.walk(node) if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id==prefix}
for mod in (single,combined):
 tree=ast.parse(Path(mod.__file__).read_bytes());run=func(tree,"run");stop=func(tree,"stop");state=func(tree,"native_state")
 assert {"args_guest","wait_ready","receipt","remove_receipt","asset_probes","profile","ENV"}<=attrs(run,"guest")
 assert {"receipt","native_probes","verify_container","peer","socket_dir"}<=attrs(run,"android")
 assert {"args_guest"}<=attrs(stop,"guest")
 assert {"get_state","DROP_BODY","STATE"}<=attrs(state,"guest") and "active_db" not in attrs(state,"v")
 assert {"imagegate"}<=attrs(state,"b") and {"verify_role","verify_map"}<=attrs(state,"h") and {"verify_function_bodies","config"}<=attrs(state,"op")
consts={n.targets[0].id:ast.literal_eval(n.value) for n in original.body if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ("SOURCES","DROP_BODY","CADDY_SHA")}
assert consts["CADDY_SHA"]==review.ANDROID_CADDY_SHA and b"employee-guest-held-web-v2/employee_guest_held_overlay.py run" in consts["DROP_BODY"]
print("CONTROL_GUEST_WEB_V2_EXACT_SOURCE_REBASE_COMPATIBILITY_OK")
