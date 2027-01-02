"""Plan-only owner maintenance contract. Not mounted; no writes or dispatcher."""
import hashlib,hmac,json,re,secrets,time
from dataclasses import dataclass
from typing import Optional
MODULES=frozenset({"sales","control","orders","schedule","tabell","admin"})
ACTIONS=frozenset({"start","stop","restart","maintenance_on","maintenance_off"})
ORIGIN="https://wokkeruser.ru"
def need(ok):
    if not ok:raise ValueError("HOLD_MAINTENANCE")
def encode(v):return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
def mac(key,namespace,v):return hmac.new(key,namespace.encode()+b"\x00"+encode(v),hashlib.sha256).hexdigest()
def valid_hash(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None
@dataclass(frozen=True)
class Owner:
    actor_id:int
    exact_owner_id:int
    staff:bool
    superadmin:bool
    native_session_digest:str
def authorize(o,origin,key,csrf):
    need(type(o)is Owner and type(o.actor_id)is int and o.actor_id>0 and o.actor_id==o.exact_owner_id and o.staff is True and o.superadmin is True and valid_hash(o.native_session_digest))
    need(origin==ORIGIN and type(key)is bytes and len(key)>=32 and valid_hash(csrf))
    need(hmac.compare_digest(csrf,mac(key,"csrf-v1",{"session":o.native_session_digest,"owner":o.actor_id})))
def state_check(state):
    need(type(state)is dict and set(state)=={"module","revision","active","maintenance","verified_at"} and state["module"] in MODULES and valid_hash(state["revision"]) and type(state["active"])is bool and type(state["maintenance"])is bool and type(state["verified_at"])is int)
def make_plan(o,origin,key,csrf,body,state,now=None):
    authorize(o,origin,key,csrf);state_check(state)
    now=int(time.time()) if now is None else now
    need(type(body)is dict and set(body)=={"module","action","revision"} and body["module"] in MODULES and body["action"] in ACTIONS and body["revision"]==state["revision"] and body["module"]==state["module"] and 0<=now-state["verified_at"]<=120)
    # Recovery access cannot be interrupted. Core not an allowed module.
    need(body["module"]!="admin" or body["action"] in {"start","maintenance_off"})
    need(body["action"]!="stop" or state["active"] is True)
    need(body["action"]!="start" or state["active"] is False)
    need(body["action"]!="restart" or state["active"] is True)
    need(body["action"]!="maintenance_on" or state["maintenance"] is False)
    need(body["action"]!="maintenance_off" or state["maintenance"] is True)
    p={"format":"WOKKER_OWNER_MAINTENANCE_PLAN_OFF_V1","module":body["module"],"action":body["action"],"revision":state["revision"],"state_sha256":hashlib.sha256(encode(state)).hexdigest(),"owner":o.actor_id,"session":o.native_session_digest,"nonce":secrets.token_hex(16),"issued":now,"expires":now+90,"executed":False,"queue_created":False}
    return {"plan":p,"signature":mac(key,"plan-v1",p)}
def confirm_plan(o,origin,key,csrf,body,state,now=None):
    authorize(o,origin,key,csrf);state_check(state)
    now=int(time.time()) if now is None else now
    need(type(body)is dict and set(body)=={"plan","signature","confirmation"} and body["confirmation"]=="1" and valid_hash(body["signature"]))
    p=body["plan"];need(type(p)is dict and set(p)=={"format","module","action","revision","state_sha256","owner","session","nonce","issued","expires","executed","queue_created"})
    need(hmac.compare_digest(body["signature"],mac(key,"plan-v1",p)) and p["format"]=="WOKKER_OWNER_MAINTENANCE_PLAN_OFF_V1")
    need(p["module"]==state["module"] and p["revision"]==state["revision"] and p["state_sha256"]==hashlib.sha256(encode(state)).hexdigest() and p["owner"]==o.actor_id and p["session"]==o.native_session_digest and p["issued"]<=now<=p["expires"] and p["expires"]-p["issued"]==90 and 0<=now-state["verified_at"]<=120 and p["executed"] is p["queue_created"] is False)
    # Confirmation is evidence only, not a one-use execution permit.
    return {"format":"WOKKER_MAINTENANCE_CONFIRMATION_HOLD_V1","plan_sha256":hashlib.sha256(encode(p)).hexdigest(),"module":p["module"],"action":p["action"],"executed":False,"queue_created":False,"operator_required":True}
def module_entry_state(module,authorized,reviewed_state):
    """Call only after original native role/scope authorization. No path inference."""
    if authorized is not True:return "DENY"
    if module not in MODULES:return "DENY"
    if reviewed_state is None:return "UNVERIFIED"
    state_check(reviewed_state)
    need(reviewed_state["module"]==module)
    if reviewed_state["maintenance"] is True:return "TECHNICAL_WORKS"
    return "NORMAL_ENTRY"
