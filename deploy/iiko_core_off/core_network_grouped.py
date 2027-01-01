"""Grouped network read: one exact iiko OLAP for the independently approved roster.

Reuses old Sales identity, field selection, amount semantics, dates and zero
without-payment suppression. No fuzzy mapping, no cross-product scope expansion,
no publication. Unknown (no rows) is not zero. No provider calls here.
"""
from collections import Counter
import json
import re
from utils import iiko_sales as sales
from utils.modular_iiko_kernel import _normalize
from core_identity_map_diagnostics import diagnose_tree, exact_scope, nonzero
from contract import need

FORMAT="CORE_NETWORK_GROUPED_REVENUE_PRIVATE_V1_NOT_PUBLISHABLE"
MAX_CARDS=50
MAX_PER_DAY=500

def network_scope(tree,cards,cols,days):
    need(type(cards)is list and 1<=len(cards)<=MAX_CARDS)
    counts,entries=diagnose_tree(tree,cards)
    need(len(entries)==len(cards))
    for e in entries:
        need(e["state"] in ("EXACT_PAIR_UID","EXACT_PAIR_NO_UID"))
        need(sales._department_match(tree,e["name"],e["code"])==(e["department"],e["unique_name"]))
    metadata,proposals=[],[]
    # A mixed UID/text roster uses the old text fallback uniformly; only use
    # ID mode when every current card has a fresh unique nonzero Dept UID.
    all_uid=all(e["department"] for e in entries)
    for e in entries:
        m,p=exact_scope(sales,cols,e,e["department"] if all_uid else None,e["unique_name"],days)
        need(p is not None)
        metadata.append(m);proposals.append(p)
    first=proposals[0];meta=metadata[0]
    need(all(m==meta for m in metadata) and all(
        p["groupByRowFields"]==first["groupByRowFields"] and p["aggregateFields"]==first["aggregateFields"]
        and p["filters"][0]==first["filters"][0] and [f["name"] for f in p["filters"][1:]]==[f["name"] for f in first["filters"][1:]]
        for p in proposals))
    if meta["scope_mode"]=="EXACT_NAME_AND_CODE_ECHO":
        # IncludeValues across two fields is a Cartesian filter. Prove the
        # exact full TREE intersection contains only approved pairs before
        # retrieval. No possibility of silently discarding an outside row.
        names={e["name"] for e in entries};codes={e["code"] for e in entries}
        exact=Counter((e["name"],e["code"]) for e in entries)
        found=Counter();pending=list(tree);visited=0
        while pending:
            n=pending.pop();visited+=1;need(visited<=11000 and type(n)is dict)
            pending.extend(n.get("children") or [])
            if n.get("type")=="DEPARTMENT" and n.get("name") in names and n.get("code") in codes:
                found[(n["name"],n["code"])]+=1
        need(found==exact)
    elif meta["scope_mode"]=="EXACT_UNIQUE_NAME_ECHO":
        need(all(e["unique_name"] is True for e in entries))
    elif meta["scope_mode"]=="DEPARTMENT_ID_EXACT":
        need(all_uid and len({e["department"] for e in entries})==len(entries))
    else:raise ValueError("SCOPE_HOLD")
    payload=dict(first,filters=[first["filters"][0]]+[
        {**f,"values":sorted({p["filters"][i]["values"][0] for p in proposals})}
        for i,f in enumerate(first["filters"][1:],1)])
    return counts,entries,meta,payload

def parse_network(report,entries,meta,days):
    """Reject the entire report on any unexpected echo, duplicate, malformed
    amount/date/hour/payment. Per-point/day absence remains explicit UNKNOWN.
    """
    day_map={d.isoformat():d for d in days}
    need(type(report)is dict and type(report.get("data"))is list)
    data=report["data"];need(len(data)<=len(entries)*len(days)*MAX_PER_DAY)
    mode=meta["scope_mode"];nf=meta["exact_name_field"];cf=meta["exact_code_field"]
    def key(e):
        if mode=="DEPARTMENT_ID_EXACT":return e["department"]
        if mode=="EXACT_NAME_AND_CODE_ECHO":return e["name"],e["code"]
        need(mode=="EXACT_UNIQUE_NAME_ECHO");return e["name"]
    mapping={key(e):e for e in entries};need(len(mapping)==len(entries))
    out={e["key"]:{day:[] for day in day_map} for e in entries}
    seen=set();echoes={}
    for row in data:
        need(type(row)is dict)
        if mode=="DEPARTMENT_ID_EXACT":k=nonzero(row[sales.DEPARTMENT_ID])
        elif mode=="EXACT_NAME_AND_CODE_ECHO":k=(row[nf],row[cf])
        else:k=row[nf]
        need(k in mapping);e=mapping[k];rk=e["key"]
        date=row[sales.DAY_FIELD];need(type(date)is str and date in day_map)
        if meta["department_id_can_group"]:
            need(sales.DEPARTMENT_ID in row)
            echoed=nonzero(row[sales.DEPARTMENT_ID])
            if e["department"] is not None:need(echoed==e["department"])
            # Preserve old per-card single-echo consistency even when
            # TREE did not supply an independently verified UID.
            if rk in echoes:need(echoes[rk]==echoed)
            else:echoes[rk]=echoed
        hour=row[meta["hour_field"]];payment=row[meta["payment_field"]]
        if isinstance(hour,str) and re.fullmatch(r"[0-9]{1,2}",hour):hour=int(hour)
        need(type(hour)is int and 0<=hour<=23 and type(payment)is str and 0<len(payment)<=150
             and payment.strip()==payment and payment.isprintable())
        ident=(rk,date,hour,payment);need(ident not in seen);seen.add(ident)
        amount=sales._amount(row[sales.NET_FIELD])
        rows=out[rk][date];need(len(rows)<MAX_PER_DAY)
        # Keep raw validated row until normalization to distinguish an actual
        # zero-without-payment response from no returned rows.
        rows.append(dict(hour=hour,payment=payment,amount=amount,hour_checks=None,hour_discount=None,payment_checks=None))
    result={};coverage={}
    for rk,dates in out.items():
        coverage[rk]={};result[rk]={}
        for day,rows in dates.items():
            kept=[r for r in rows if r["amount"]!=0 or not sales._without_payment(r["payment"])]
            if not kept:
                coverage[rk][day]="UNKNOWN_NO_ROWS";continue
            coverage[rk][day]="PRESENT"
            canonical,content_sha=_normalize(kept)
            result[rk][day]={"rows":json.loads(canonical),"content_sha256":content_sha}
    return {k:v for k,v in result.items() if v},coverage

def unknown(entries,days):
    return ({},
            {e["key"]:{d.isoformat():"UNKNOWN_NO_ROWS" for d in days} for e in entries})
