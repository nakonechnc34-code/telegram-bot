"""Future employee Sales scope resolver (OFF), distinct from owner mount.

Requires a separately bound live readonly directory authority and native
employee current session. Never reads a header/client keys as an authority.
No role creation, app startup, DB/provider calls or publication in module.
"""
import json
import re

def need(ok):
    if not ok:raise ValueError("HOLD")
def explicitly_granted(user):
    perms=user.get("permissions")
    if type(perms)is str:perms=json.loads(perms)
    return type(perms)is dict and perms.get("sales_access") is True
def resolve(user,rows,source_keys):
    from routes import portal_session as central,portal_sales
    from routes.portal_access import role_for
    from utils.portal_policy import Role,Scope,action_scope
    from utils.sales_directory import is_sales_office
    # Native employee registrar may also resolve an existing superadmin.
    if not user or not central._staff_account(user) or type(user.get("is_super_admin")) is not bool or user.get("is_blocked") is not False or user.get("is_fired") is not False:return ()
    if not portal_sales.sales_allowed(user) or (user["is_super_admin"] is not True and not explicitly_granted(user)):return ()
    uid=user.get("user_id");need(type(uid)is int and uid>0)
    need(type(rows)is list and 1<=len(rows)<=100 and type(source_keys)is tuple and 0<len(source_keys)<=50 and len(set(source_keys))==len(source_keys))
    active={}
    seen=set()
    for row in rows:
        need(type(row)is dict and set(row)=={"key","name","active","territory_manager_id"}
             and type(row["key"])is str and re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}",row["key"]) and row["key"] not in seen
             and type(row["name"])is str and 0<len(row["name"])<=150 and type(row["active"])is bool)
        manager=row["territory_manager_id"];need(manager is None or type(manager)is int and manager>0)
        seen.add(row["key"])
        if row["active"] and not is_sales_office(row["name"],row["key"]):active[row["key"]]=manager
    # Directory/source drift rejects entire scope rather than showing stale or newly closed points.
    need(set(active)==set(source_keys))
    role=role_for(user.get("position"),user["is_super_admin"] is True)
    if role==Role.OWNER and user["is_super_admin"] is True:return tuple(sorted(active))
    scope=action_scope(role,"sales.read")
    if scope==Scope.NETWORK:return tuple(sorted(active))
    if scope==Scope.TERRITORY:
        # Preserve early conservative territory scope. Do NOT copy legacy
        # portal_read widening for TU, or infer company scope from title.
        return tuple(sorted(k for k,manager in active.items() if manager==uid)) if role==Role.TERRITORY else ()
    return ()
class EmployeeSalesScope:
    def __init__(self,live_directory):
        # The launcher must bind this only from independently reviewed actual
        # peer/role receipt, not from route/config env or an arbitrary request.
        need(callable(live_directory));self._read=live_directory
    async def current(self,user,source_keys):
        rows=await self._read()
        return resolve(user,rows,source_keys)
    async def unchanged(self,first_user,second_user,source_keys,first_keys):
        # Always query new directory after the protected data read. Native
        # current user is independently reread by the portal session backend.
        if not second_user or first_user!=second_user:return False
        return first_keys==await self.current(second_user,source_keys)
