"""Synthetic native-login smoke client response/revoke test; no credentials or real socket."""
import importlib.util
import json
from pathlib import Path
root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("smoke",root/"deploy/closed_portal_owner_off/private_owner_login_smoke.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
token="A"*43
head=[("Set-Cookie",p.COOKIE+"="+token+"; Secure; HttpOnly; SameSite=Lax; Path=/")]
def mock(fail_workspace=False,login_status=200,broken=False):
    calls=[]
    def request(method,path,body=None,cookie=None):
        calls.append((method,path))
        if path.endswith("/login"):
            assert json.loads(body)=={"login":"own99","password":"fixture-only"} and cookie is None
            return login_status, ([] if broken else head), b'{"ok":true}'
        assert cookie==token
        if path.endswith("/logout"):return 200,[],b'{"ok":true}'
        if path.endswith("/workspace"):return (503 if fail_workspace else 200),[],b'{"connected_modules":{}}'
        return (401 if ("POST","/api/portal/logout") in calls else 200),[],b'{"ok":true}'
    return request,calls
for fail,status,broken,marker in ((False,200,False,None),(True,200,False,"HOLD_PRIVATE_WORKSPACE_OR_SESSION_PROOF"),
 (False,401,False,"HOLD_PRIVATE_LOGIN_HTTP_401_NO_RETRY"),(False,200,True,"HOLD_PRIVATE_SESSION_REVOKE_UNCERTAIN")):
    ask,calls=mock(fail,status,broken)
    try:
        assert p.smoke("own99","fixture-only",ask)
        assert marker is None
    except p.Hold as exc:assert str(exc)==marker
    if status==401 or broken:assert len(calls)==1
    else:assert calls[-2:]==[("POST","/api/portal/logout"),("GET","/api/portal/session")]
print("PRIVATE_OWNER_NATIVE_SMOKE_CLIENT_NO_RETRY_REVOKE_NEGATIVES_OK")
