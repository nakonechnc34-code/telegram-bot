"""One grouped OLAP receipt-metric phase, OFF/pure functions.

Use exact old Sales 65f2def _receipt_fields, _attach_hour_metrics and
_attach_channel_checks. Independent hourly totals are mandatory; adding
payment-group receipt counts can overcount mixed-payment receipts.
No provider, DB, publication, retries or credential handling here.
"""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
import re
from contract import need
from utils import iiko_sales as sales
import core_network_grouped as group
import core_network_revenue_release as receipt

HOURLY="HOURLY_CHECKS_DISCOUNT"
CHANNEL="PAYMENT_CHECKS_AFTER_INDEPENDENT_HOURLY"
FORMAT="CORE_GROUPED_RECEIPT_METRICS_PRIVATE_V1_NOT_PUBLISHABLE"

def plan(tree,cards,cols,days,phase):
    need(phase in (HOURLY,CHANNEL))
    counts,entries,meta,payload=group.network_scope(tree,cards,cols,days)
    fields=sales._receipt_fields(cols,{*payload["groupByRowFields"],sales.NET_FIELD})
    need(set(fields)=={"checks","discount"})
    # Same exact old metric field semantics; no guessed field or receipt id.
    if phase==HOURLY:
        payload["groupByRowFields"]=[f for f in payload["groupByRowFields"] if f!=meta["payment_field"]]
        payload["aggregateFields"]=[sales.NET_FIELD,fields["checks"],fields["discount"]]
    else:payload["aggregateFields"]=[sales.NET_FIELD,fields["checks"]]
    return counts,entries,meta,fields,payload

def _partition(report,entries,meta,fields,days,phase):
    """Validate all echoes and values before any per-card metric attachment."""
    need(type(report)is dict and type(report.get("data"))is list)
    data=report["data"];dates={d.isoformat() for d in days}
    limit=24 if phase==HOURLY else 500
    need(len(data)<=len(entries)*len(dates)*limit)
    mode=meta["scope_mode"];nf=meta["exact_name_field"];cf=meta["exact_code_field"]
    def key(e):
        if mode=="DEPARTMENT_ID_EXACT":return e["department"]
        if mode=="EXACT_NAME_AND_CODE_ECHO":return e["name"],e["code"]
        need(mode=="EXACT_UNIQUE_NAME_ECHO");return e["name"]
    mapping={key(e):e for e in entries};need(len(mapping)==len(entries))
    partition={e["key"]:[] for e in entries};seen=set();echoes={};counts=defaultdict(int)
    for row in data:
        need(type(row)is dict)
        if mode=="DEPARTMENT_ID_EXACT":k=group.nonzero(row[sales.DEPARTMENT_ID])
        elif mode=="EXACT_NAME_AND_CODE_ECHO":k=(row[nf],row[cf])
        else:k=row[nf]
        need(k in mapping);e=mapping[k];rk=e["key"]
        date=row[sales.DAY_FIELD];need(type(date)is str and date in dates)
        if meta["department_id_can_group"]:
            need(sales.DEPARTMENT_ID in row);echo=group.nonzero(row[sales.DEPARTMENT_ID])
            if e["department"] is not None:need(echo==e["department"])
            if rk in echoes:need(echoes[rk]==echo)
            else:echoes[rk]=echo
        hour=row[meta["hour_field"]]
        if isinstance(hour,str) and re.fullmatch(r"[0-9]{1,2}",hour):hour=int(hour)
        need(type(hour)is int and 0<=hour<=23)
        payment=None
        if phase==CHANNEL:
            payment=row[meta["payment_field"]]
            need(type(payment)is str and 0<len(payment)<=150 and payment.strip()==payment and payment.isprintable())
        ident=(rk,date,hour,payment);need(ident not in seen);seen.add(ident)
        counts[rk,date]+=1;need(counts[rk,date]<=limit)
        checks=row[fields["checks"]];need(type(checks)is int and 0<=checks<=2147483647)
        sales._amount(row[sales.NET_FIELD])
        if phase==HOURLY:sales._amount(row[fields["discount"]])
        partition[rk].append(row)
    return partition,echoes

def _scope(entry,meta):
    mode=meta["scope_mode"]
    if mode=="DEPARTMENT_ID_EXACT":return {sales.DEPARTMENT_ID:entry["department"]}
    scope={meta["exact_name_field"]:entry["name"]}
    if mode=="EXACT_NAME_AND_CODE_ECHO":scope[meta["exact_code_field"]]=entry["code"]
    return scope

def _encode(rows):
    # Same normalized schema/digest as previous private revenue version.
    canonical=[]
    for row in rows:
        def amount(v):
            return str(sales._amount(v).quantize(Decimal("0.01")))
        canonical.append(dict(hour=row["opening_hour"],payment=row["payment_method"],
            amount=amount(row["total_amount"]),hour_checks=row.get("iiko_hour_checks_contribution"),
            hour_discount=amount(Decimal(row["iiko_hour_discount_contribution"])) if "iiko_hour_discount_contribution" in row else None,
            payment_checks=row.get("iiko_verified_payment_checks")))
    canonical.sort(key=lambda r:(r["hour"],r["payment"]))
    return {"rows":canonical,"content_sha256":receipt.sha(receipt.enc(canonical))}

def _baseline(value,phase):
    if phase==HOURLY:
        receipt.normalized_day(value)
    else:
        need(type(value)is dict and set(value)=={"rows","content_sha256"} and type(value["rows"])is list
             and 0<len(value["rows"])<=500 and receipt.sha(receipt.enc(value["rows"]))==receipt.pin(value["content_sha256"]))
        # Revalidate canonical NET-only shape via exact prior checker.
        stripped=[dict(r,hour_checks=None,hour_discount=None,payment_checks=None) for r in value["rows"]]
        receipt.normalized_day(dict(rows=stripped,content_sha256=receipt.sha(receipt.enc(stripped))))
        seen_hours=set()
        for row in value["rows"]:
            checks=row["hour_checks"];discount=row["hour_discount"]
            need(type(checks)is int and 0<=checks<=2147483647 and type(discount)is str
                 and re.fullmatch(r"-?[0-9]{1,15}\.[0-9]{2}",discount) and row["payment_checks"] is None)
            sales._amount(Decimal(discount))
            if row["hour"] in seen_hours:need(checks==0 and Decimal(discount)==0)
            seen_hours.add(row["hour"])
    return value["rows"]

def apply(report,entries,meta,fields,days,prior,phase):
    """Preserve prior revenue on missing/changed data, never synthesize zero.

    HOURLY accepts an entire day only if all hour revenue equals independently
    held payment revenue, exactly as old Sales. CHANNEL thereafter accepts
    whole hours only if revenue buckets and independent checks reconcile.
    Only matched metric evidence emitted. UNKNOWN remains sparse and cannot
    override old data. The caller must bind prior evidence digest/authority.
    """
    need(phase in (HOURLY,CHANNEL) and type(prior)is dict)
    keys={e["key"] for e in entries};dates={d.isoformat():d for d in days}
    need(set(prior)<=keys)
    for values in prior.values():
        need(type(values)is dict and set(values)<=set(dates))
        for value in values.values():_baseline(value,phase)
    partitions,echoes=_partition(report,entries,meta,fields,days,phase)
    output={};coverage={}
    for e in entries:
        rk=e["key"];coverage[rk]={d:"UNKNOWN_NO_BASELINE" for d in dates}
        for day,value in prior.get(rk,{}).items():
            old=_baseline(value,phase);records=[]
            for row in old:
                record=dict(sale_date=dates[day],opening_hour=row["hour"],payment_method=row["payment"],total_amount=Decimal(row["amount"]))
                if phase==CHANNEL:record.update(iiko_hour_checks_contribution=row["hour_checks"],iiko_hour_discount_contribution=row["hour_discount"])
                records.append(record)
            found=[x for x in partitions[rk] if x[sales.DAY_FIELD]==day]
            snaps={dates[day]:records};scope=_scope(e,meta)
            check=meta["department_id_can_group"];department=e["department"] if e["department"] is not None else echoes.get(rk)
            if phase==HOURLY:
                sales._attach_hour_metrics(snaps,{"data":found},scope,department,check,meta["hour_field"],fields)
                matched=bool(records) and all("iiko_hour_checks_contribution" in row for row in records)
                if matched:coverage[rk][day]="MATCHED_INDEPENDENT_HOURS";output.setdefault(rk,{})[day]=_encode(records)
                else:coverage[rk][day]="UNKNOWN_HOUR_REVENUE_MISMATCH_OR_MISSING"
            else:
                sales._attach_channel_checks(snaps,{"data":found},scope,department,check,meta["hour_field"],meta["payment_field"],fields["checks"])
                verified=sum("iiko_verified_payment_checks" in row for row in records)
                if verified:
                    coverage[rk][day]="MATCHED_ALL_PAYMENT_ROWS" if verified==len(records) else "PARTIAL_VERIFIED_HOURS"
                    output.setdefault(rk,{})[day]=_encode(records)
                else:coverage[rk][day]="UNKNOWN_PAYMENT_OR_CHECK_MISMATCH"
    return output,coverage

if __name__=="__main__":print("CORE_GROUPED_RECEIPT_METRICS_OFF_NO_PROVIDER_NO_DATABASE")
