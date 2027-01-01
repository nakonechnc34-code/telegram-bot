"""Minimized TREE diagnostics and exact #920 Sales scope qualification.
No live endpoint, no raw TREE retention, no fuzzy matching or orgId alias.
"""
from collections import Counter,defaultdict
from uuid import UUID
from datetime import timedelta
import re
import core_revenue_release as r

FORMAT="CORE_DIAGNOSTIC_FALLBACK_PRIVATE_V1_NOT_PUBLISHABLE"

def nonzero(value):
    try:
        u=UUID(value);return str(u) if u.int else None
    except (ValueError,TypeError,AttributeError):return None

def diagnose_tree(tree,cards):
    r.need(type(tree)is list and len(tree)<=1000 and all(type(x)is dict for x in tree))
    pending=[];agg=Counter(root_nodes=len(tree),root_department_nodes=sum(x.get("type")=="DEPARTMENT" for x in tree))
    for root in tree:
        children=root.get("children") or [];r.need(type(children)is list);pending.extend(children);r.need(len(pending)<=10000)
    pairs=defaultdict(list);names=Counter();codes=Counter();folded=Counter();uid_counts=Counter();numeric_codes=Counter()
    while pending:
        n=pending.pop();agg["nodes"]+=1;r.need(type(n)is dict and agg["nodes"]<=10000)
        children=n.get("children") or [];r.need(type(children)is list);pending.extend(children);r.need(len(pending)<=10000)
        if n.get("type")!="DEPARTMENT":
            agg["non_department_nodes"]+=1;continue
        agg["department_nodes"]+=1
        for key in ("iikoUid","organizationId","id","name","code"):
            if key in n:agg["department_has_"+key]+=1
        name,code=n.get("name"),n.get("code");raw=n.get("iikoUid");uid=nonzero(raw)
        if uid:uid_counts[uid]+=1;agg["department_valid_iikoUid"]+=1
        elif raw is not None:agg["department_invalid_iikoUid"]+=1
        else:agg["department_missing_iikoUid"]+=1
        if type(name)is str:names[name]+=1;folded[name.strip().casefold()]+=1;agg["department_name_string"]+=1
        if type(code)is str:
            codes[code]+=1;agg["department_code_string"]+=1
            if len(code)<=40 and re.fullmatch(r"[0-9]+",code):numeric_codes[int(code)]+=1
        elif type(code)is int:numeric_codes[code]+=1;agg["department_code_integer"]+=1
        elif code is not None:agg["department_code_other"]+=1
        if type(name)is str and type(code)is str:pairs[(name,code)].append(uid)
    agg["duplicate_department_uid_values"]=sum(v>1 for v in uid_counts.values())
    agg["duplicate_department_name_code_pairs"]=sum(len(v)>1 for v in pairs.values())
    rows=[]
    for c in cards:
        r.mapping_digest(c);name,code=c["name"],c["code"];hits=pairs[(name,code)]
        exact_name=names[name];exact_code=codes[code];folded_name=folded[name.casefold()]
        agg["cards_exact_name_present"]+=int(bool(exact_name));agg["cards_exact_code_present"]+=int(bool(exact_code))
        agg["cards_exact_pair_present"]+=int(bool(hits));agg["cards_unique_exact_pair"]+=int(len(hits)==1)
        if folded_name and not exact_name:agg["cards_casefold_name_only_diagnostic"]+=1
        if re.fullmatch(r"[0-9]+",code) and not exact_code and numeric_codes[int(code)]:agg["cards_numeric_code_only_diagnostic"]+=1
        dept=None
        if not hits:state="HOLD_NO_EXACT_PAIR"
        elif len(hits)!=1:state="HOLD_DUPLICATE_PAIR"
        elif hits[0] and uid_counts[hits[0]]!=1:state="HOLD_DUPLICATE_UID"
        elif hits[0]:state="EXACT_PAIR_UID";dept=hits[0]
        else:state="EXACT_PAIR_NO_UID"
        agg["cards_"+state]+=1
        rows.append(dict(c,department=dept,state=state,unique_name=folded_name==1,
                         exact_name_count=exact_name,exact_code_count=exact_code,exact_pair_count=len(hits)))
    # Fixed allowlist keys: values are only bounded counts, not arbitrary fields
    # or provider strings. Zero counters explicitly retained for diagnostics.
    keys=["root_nodes","root_department_nodes","nodes","department_nodes","non_department_nodes",
          "department_has_iikoUid","department_has_organizationId","department_has_id","department_has_name","department_has_code",
          "department_valid_iikoUid","department_invalid_iikoUid","department_missing_iikoUid","department_name_string",
          "department_code_string","department_code_integer","department_code_other","duplicate_department_uid_values",
          "duplicate_department_name_code_pairs","cards_exact_name_present","cards_exact_code_present","cards_exact_pair_present",
          "cards_unique_exact_pair","cards_casefold_name_only_diagnostic","cards_numeric_code_only_diagnostic",
          "cards_EXACT_PAIR_UID","cards_EXACT_PAIR_NO_UID","cards_HOLD_NO_EXACT_PAIR","cards_HOLD_DUPLICATE_PAIR","cards_HOLD_DUPLICATE_UID"]
    return {k:agg[k] for k in keys},rows

def exact_scope(sales,cols,card,dept,unique_name,days):
    """Derive expected exact #920 query. No actual provider call here.

    Prefer exact name AND code filters/echoes. If no qualifying code field
    exists, retain #920 exact unique-name fallback only after a fresh exact
    TREE name+code pair and globally unique casefold name. No fuzzy alias or
    Organization.Id cross-namespace linkage.
    """
    r.need(type(cols)is list and 0<len(cols)<=5000 and all(type(c)is dict and type(c.get("name"))is str for c in cols))
    by={c["name"]:c for c in cols};r.need(len(by)==len(cols))
    day=sales.DAY_FIELD;net=sales.NET_FIELD;did=sales.DEPARTMENT_ID
    diag=dict(department_id_can_filter=by.get(did,{}).get("canFilter") is True,
           department_id_can_group=by.get(did,{}).get("canGroup") is True,
           day_can_group_filter=by.get(day,{}).get("canGroup") is True and by.get(day,{}).get("canFilter") is True,
           net_can_aggregate=by.get(net,{}).get("canAggregate") is True,
           exact_name_field=None,exact_code_field=None,hour_field=None,payment_field=None,scope_mode="HOLD_METADATA")
    if not diag["day_can_group_filter"] or not diag["net_can_aggregate"]:return diag,None
    if dept and diag["department_id_can_filter"] and diag["department_id_can_group"]:
        scope={did:dept};mode="DEPARTMENT_ID_EXACT";extra=[]
    else:
        n=sales._scope_field(cols,sales._SCOPE_NAME_FIELDS,sales._SCOPE_NAME_LABELS)
        c=sales._scope_field(cols,sales._SCOPE_CODE_FIELDS,sales._SCOPE_CODE_LABELS)
        diag["exact_name_field"]=n;diag["exact_code_field"]=c
        reserved={day,did,net}
        if not n or n in reserved or c in reserved or n==c:return diag,None
        if c:
            scope={n:card["name"],c:card["code"]};mode="EXACT_NAME_AND_CODE_ECHO"
        else:
            # Distinguish zero usable code fields from multiple ambiguous
            # usable fields. Old matcher already established exact pair.
            code_candidates=[x for x in cols if sales.FIELD_NAME.fullmatch(x["name"])
                and x.get("canGroup") is True and x.get("canFilter") is True
                and (x["name"] in sales._SCOPE_CODE_FIELDS or (isinstance(x.get("displayName"),str)
                    and x["displayName"].strip().casefold() in sales._SCOPE_CODE_LABELS))]
            if code_candidates or unique_name is not True:return diag,None
            scope={n:card["name"]};mode="EXACT_UNIQUE_NAME_ECHO"
        extra=[did] if diag["department_id_can_group"] else []
    groups=[day,*scope,*extra]
    hour=sales._group_by_labels(cols,{"час открытия","opening hour","hour of opening"})
    payment=sales._group_by_labels(cols,{"тип оплаты","типы оплат","типы оплаты","способ оплаты","payment type","payment types","payment method"})
    diag["hour_field"]=hour;diag["payment_field"]=payment
    if not hour or not payment or hour==payment or {hour,payment}&{*groups,did,net}:return diag,None
    diag["scope_mode"]=mode
    return diag,sales._sales_query(days[0],days[-1],scope,groups+[hour,payment],[net])

if __name__=="__main__":print("CORE_IDENTITY_DIAGNOSTICS_OFF_NO_PROVIDER_NO_DATABASE")
