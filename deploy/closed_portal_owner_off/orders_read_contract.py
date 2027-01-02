"""Exact bounded Orders read protocol; no credentials, provider or portal cookie."""
import hashlib,hmac,json,re
PREFIX="/api/portal/orders/"
SCOPE="/internal/orders/scope"
ACTIONS=frozenset({"setup","history","form","territory_queue","summary","supplier_choices","supplier_routes","configure"})
PATHS=frozenset(PREFIX+x for x in ACTIONS)
PEER_PATHS=PATHS|{SCOPE}
LIMIT=256*1024
BODY_LIMIT=8192
UID=10007
PORTAL_UID=19002
DIGEST=re.compile(r"[0-9a-f]{64}\Z")
HEADERS={"Cache-Control":"no-store, private","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff",
 "Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"}
# Exact original #944 ten projections, no raw supplier keys, invoice, actors or employee data.
PROJECTIONS={
 "users":"user_id,position,restaurant_key,additional_restaurant_keys,is_super_admin,is_fired",
 "restaurants":"key,name,territory_manager_id,sort,force_status",
 "procurement_suppliers":"id,name,template_id,archived_at,items,layout",
 "procurement_templates":"id,name",
 "procurement_batches":"id,territory_id,supplier_id,delivery_date,catalog,layout,replacement_for,finalized_at,shared_at,sent_at,revision",
 "procurement_orders":"batch_id,restaurant_key,restaurant_name,delivery_date,supplier_id,original,created_by_territory,cancelled_at,submitted_at",
 "procurement_adjustments":"batch_id,restaurant_key,revision,quantities,note,saved_at",
 "procurement_item_blocks":"supplier_id,sku",
 "procurement_template_routing":"template_id,default_supplier_id",
 "procurement_restaurant_suppliers":"restaurant_key,template_id,supplier_id",
}
def need(ok):
    if not ok:raise ValueError("orders_hold")
def encode(v):return json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def decode(raw):
    def pairs(xs):
        d={}
        for k,v in xs:
            need(k not in d);d[k]=v
        return d
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:need(False))
def proof(key,nonce,path,body):
    data=json.dumps(["POST",path,"",nonce,hashlib.sha256(body).hexdigest()],ensure_ascii=True,separators=(",",":")).encode()
    return nonce+"."+hmac.new(key,data,hashlib.sha256).hexdigest()
def validate(path,body):
    need(path in PEER_PATHS and type(body)is dict and len(encode(body))<=BODY_LIMIT)
    keys=set(body);action=path.removeprefix(PREFIX)
    if path==SCOPE or action in ("setup","supplier_routes"):need(not keys)
    elif action=="history":need(keys<={"offset"})
    elif action=="form":need({"supplier","date","restaurant"}<=keys<={"supplier","date","restaurant","batch"})
    elif action=="summary":need({"supplier","date"}<=keys<={"supplier","date","batch"})
    elif action=="territory_queue":need(keys<={"status","offset","search","date","supplier","template","restaurant","from_date","to_date"})
    elif action=="supplier_choices":need({"restaurant","date"}<=keys<={"restaurant","date","detail"})
    elif action=="configure":
        need(body.get("action") in ("catalog","templates"))
        need(keys==({"action","supplier"} if body["action"]=="catalog" else {"action"}))
    else:need(False)
def response_shape(path,data):
    if path==SCOPE:return data=={}
    if type(data)is not dict or set(data)!={"data"}:return False
    value=data["data"];action=path.removeprefix(PREFIX)
    if action=="setup":
        if type(value)is not dict or value.get("supplier_access")!=[]:return False
    elif action in ("supplier_choices","supplier_routes","configure"):
        if type(value) not in (dict,list):return False
    elif type(value)is not dict:return False
    def clean(v,depth=0):
        if depth>20:return False
        if type(v)is dict:
            denied={"password","password_hash","token","token_hash","api_key","secret","submitted_by","actor_id","admin_id","supplier_token","session_token"}
            return all(type(k)is str and k.casefold() not in denied and clean(x,depth+1) for k,x in v.items())
        if type(v)is list:return all(clean(x,depth+1) for x in v)
        return type(v) in (str,int,float,bool,type(None))
    return clean(value) and len(encode(data))<LIMIT-1024
