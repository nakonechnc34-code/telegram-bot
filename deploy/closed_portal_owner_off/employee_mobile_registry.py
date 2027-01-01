"""OFF exact old mobile module advertisement, never a permission grant.
Only actual composed route inventory and independent per-module gates can
produce a navigation item. The data handlers must still revalidate authority.
"""
from dataclasses import dataclass
import inspect
import re
from utils.portal_staff_orders_policy import role_for,native_staff_access
from utils.portal_policy import Role, Scope, action_scope
PREFIX="/api/wokker/native/v1"
SALE_WEB=frozenset({("GET","/sales"),("GET","/sales/mobile"),("POST","/api/portal/launch")})
SALE_NATIVE=frozenset({("GET",PREFIX+"/sales/restaurants"),("POST",PREFIX+"/sales/overview")})
CONTROL_NATIVE=frozenset({("POST",PREFIX+"/control/registry"),("POST",PREFIX+"/control/report")})
# #1141 only supplies the old desktop read surface. Do not list mobile
# personal/roster or write paths until their independent adapters are approved.
SCHEDULE_WEB=frozenset({("GET","/schedule"),("POST","/api/portal/schedule/restaurants"),
                       ("POST","/api/portal/schedule/overview"),("POST","/api/portal/schedule/week")})
# Each surface is fixed to an old canonical UI destination. No arbitrary URL,
# wildcard, raw legacy route, or unrecognized old client module is accepted.
SURFACES={
 ("sales","desktop"):("/sales",SALE_WEB,"/sales"),
 ("sales","mobile"):("/sales/mobile",SALE_WEB,"/sales"),
 ("sales","native"):("sales",SALE_NATIVE,None),
 ("control","desktop"):("/control",frozenset({("GET","/control")}),"/control"),
 ("control","mobile_read"):("/control/mobile",frozenset({("GET","/control/mobile")}),None),
 ("control","mobile_execute"):("/mobile/control",frozenset({("GET","/mobile/control")}),None),
 ("control","native"):("control",CONTROL_NATIVE,None),
 ("schedule","desktop"):("/schedule",SCHEDULE_WEB,"/schedule"),
 ("time","desktop"):("/timesheet",frozenset({("GET","/timesheet")}),"/timesheet"),
 # There was no clickable Tabell native adapter in old v16/current APK.
 # A mobile read-only preview is not an executable route. This is optional
 # and only reflects actual enabled desktop module + exact existing grant.
}
ORDER=("sales","control","schedule","time")
HOME_NATIVE_ORDER=("control",)
def pin(value):return type(value)is str and re.fullmatch(r"[a-f0-9]{64}",value) is not None and value!="0"*64
def need(v):
    if not v:raise ValueError("HOLD mobile module registry")
def account_valid(user):
    return isinstance(user,dict) and type(user.get("user_id"))is int and user["user_id"]>0 and user.get("is_fired") is False and user.get("is_blocked") is False and isinstance(user.get("position"),str) and " ".join(user["position"].casefold().split())!="тайный гость" and role_for(user.get("position"),user.get("is_super_admin") is True)!=Role.GUEST
@dataclass(frozen=True)
class ScopedProof:
    actor_user_id:int
    scope_sha256:str
    destination:str
@dataclass(frozen=True)
class ReleasedSurface:
    module:str
    surface:str
    adapter_sha256:str
    release_receipt_sha256:str
    gate:object
class ModuleRegistry:
    def __init__(self,released,active_routes,caddy_routes,*,legacy_tabell_preview=False):
        need(type(released) in (tuple,list) and type(active_routes) is frozenset and type(caddy_routes) is frozenset and type(legacy_tabell_preview)is bool)
        for paths in (active_routes,caddy_routes):
            need(all(type(v)is tuple and len(v)==2 and v[0] in ("GET","POST") and type(v[1])is str and v[1].startswith("/") and "*" not in v[1] and "{" not in v[1] and "?" not in v[1] for v in paths))
        self._modules={};self._routes=active_routes;self._caddy=caddy_routes;self._legacy_preview=legacy_tabell_preview
        for r in released:
            need(type(r)is ReleasedSurface and (r.module,r.surface) in SURFACES and (r.module,r.surface) not in self._modules and pin(r.adapter_sha256) and pin(r.release_receipt_sha256) and callable(r.gate))
            _,required,_=SURFACES[r.module,r.surface]
            need(required<=active_routes and required<=caddy_routes)
            self._modules[r.module,r.surface]=r
    def validate_web_boundary(self,read_paths,post_paths):
        actual=frozenset({("GET",p) for p in read_paths}|{("POST",p) for p in post_paths})
        for module,surface in self._modules:
            if surface!="native":
                need(SURFACES[module,surface][1]<=actual)
    def validate_registered(self,app):
        actual=frozenset((r.method,r.resource.canonical) for r in app.router.routes())
        for module,surface in self._modules:need(SURFACES[module,surface][1]<=actual)
    async def current(self,user,module,surface,prior=None):
        if not account_valid(user):return None
        if module=="schedule":
            role=role_for(user.get("position"),user.get("is_super_admin") is True)
            if role not in {Role.TERRITORY,Role.HR,Role.PROJECT,Role.OWNER} or action_scope(role,"schedule.open")==Scope.NONE:return None
        r=self._modules.get((module,surface))
        if r is None:return None
        target,_,old_prior=SURFACES[module,surface]
        if old_prior is not None and (not isinstance(prior,dict) or prior.get(module)!=old_prior):return None
        try:
            proof=r.gate(user)
            if inspect.isawaitable(proof):proof=await proof
            return proof if type(proof)is ScopedProof and type(proof.actor_user_id)is int and proof.actor_user_id==user["user_id"] and pin(proof.scope_sha256) and proof.destination==target else None
        except Exception:return None
    async def web(self,user,prior,mobile):
        result={};extras={};preview=[]
        if not account_valid(user):return {"connected_modules":result,"preview_modules":[],"held_modules":[]}
        sale=await self.current(user,"sales","mobile" if mobile else "desktop",prior)
        if sale:result["sales"]="/sales" # original browser selects /sales/mobile
        if mobile:
            # Old mobile executor and report paths have different gates.
            # Ambiguous dual positive cannot be resolved by a broad default.
            control=[p for p in (await self.current(user,"control","mobile_execute",prior),await self.current(user,"control","mobile_read",prior)) if p]
            if len(control)==1:
                result["control"]="/control";extras["control_mobile"]=control[0].destination
            if self._legacy_preview and await self.current(user,"time","desktop",prior):preview.append("time")
        else:
            if await self.current(user,"control","desktop",prior):result["control"]="/control"
            if await self.current(user,"schedule","desktop",prior):result["schedule"]="/schedule"
            if await self.current(user,"time","desktop",prior):result["time"]="/timesheet"
        result={key:result[key] for key in ORDER if key in result}
        return {"connected_modules":result,"preview_modules":list(result),"held_modules":preview,**extras}
    async def native(self,user,prior=None,*,directory=False):
        # Native v16 accepts module names, not web URLs. Directory is a
        # separately qualified real personal source. No news/OTA placeholders.
        if not account_valid(user):return {"modules":[],"home":{"tiles":[],"preview_tiles":[],"directory":False,"news":False,"position":""}}
        modules=[]
        for key in ("sales","control"):
            if await self.current(user,key,"native",prior):modules.append(key)
        preview=[]
        if self._legacy_preview and native_staff_access(user) and await self.current(user,"time","desktop",prior):preview.append("time")
        return {"modules":modules,"home":{"tiles":[k for k in HOME_NATIVE_ORDER if k in modules],
              "preview_tiles":preview,"directory":directory is True and native_staff_access(user),"news":False,"position":user.get("position") or ""}}
def scope_pin(keys):
    """For trusted scope gate only; not a new account/module grant."""
    import hashlib,json
    need(type(keys) in (tuple,list) and 0<len(keys)<=100 and all(type(k)is str and k for k in keys) and len(set(keys))==len(keys))
    return hashlib.sha256(json.dumps(sorted(keys),ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
