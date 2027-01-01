"""Static compatibility of composed restart/stop with exact Android operator source."""
import ast,hashlib,subprocess
from pathlib import Path
from deploy.closed_portal_owner_off import control_peer_review_off as review
from deploy.closed_portal_owner_off import control_composed_restart_guard as guard
ROOT=Path(__file__).resolve().parents[2]
revision="37b5019e1899617d0f16f220304b77ac697681a3"
raw=subprocess.check_output(["git","show",revision+":deploy/closed_portal_owner_off/employee_android_overlay.py"],cwd=ROOT)
assert hashlib.sha256(raw).hexdigest()==review.ANDROID_SHA
original=ast.parse(raw);rebased=ast.parse(Path(guard.__file__).read_bytes())
def func(tree,name):return next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
def attrs(node,prefix):
    return {n.attr for n in ast.walk(node) if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id==prefix}
def call_names(node):
    return {n.func.id for n in ast.walk(node) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)}
# Explicit rebase: exact native args/receipt/socket/role/profile stay in current operator.
run=func(rebased,"run");stop=func(rebased,"stop");state=func(rebased,"native_state")
assert {"args_android","peer","verify_container","wait_ready","receipt","remove_receipt","socket_dir","native_probes","profile","ENV"}<=attrs(run,"android")
assert {"args_android"}<=attrs(stop,"android")
assert {"get_state","raw","DROP_BODY","STATE"}<=attrs(state,"android")
assert {"active_db"} .isdisjoint(attrs(state,"v")) # no spoofed old whole-HBA proof
assert {"imagegate"}<=attrs(state,"b")
assert {"verify_role","verify_map"}<=attrs(state,"h")
assert {"verify_function_bodies","config"}<=attrs(state,"op")
assert "verify_control" in call_names(state) and "native_state" in call_names(run) and "native_state" in call_names(stop)
assert review.UID==10005 and review.GID==11005 and review.PORTAL_UID==19002
assert review.ANDROID_CADDY_SHA=="4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f"
consts={n.targets[0].id:ast.literal_eval(n.value) for n in original.body if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ("SOURCES","DROP_BODY")}
assert consts["SOURCES"]["Caddyfile.employee-android-pilot"]==review.ANDROID_CADDY_SHA
assert b"employee_android_overlay.py run" in consts["DROP_BODY"]
print("CONTROL_ANDROID_EXACT_SOURCE_REBASE_COMPATIBILITY_OK")
