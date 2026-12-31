"""Offline review of a verified archived daily-report workbook.

No database/file/network connection. The caller must pass bytes from a locally
authorized archive, independent expected file SHA and exact database-path
binding from the verified manifest; query evidence is an in-process captured
result from classify.sql in a read-only review. Results never authorize live
Sales, claim full trading-day completeness, or fabricate an iiko snapshot.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import hashlib
from io import BytesIO
import re


def _norm(name):
    # Match the existing upload_sales_file resolution, but require one exact
    # already approved source label; no guessed alias or server-wide mapping.
    value=str(name or "").casefold().replace("ё","е")
    value=re.sub(r"^\s*(?:wokker|воккер)\s*[-–—:]\s*","",value)
    value=re.sub(r"[^\w\s]"," ",value)
    return re.sub(r"^мега\s+",""," ".join(value.split()))


def group_digest(rows, *, approved_name, source_label, day):
    if (type(day) is not date or type(source_label) is not str or not source_label.strip()
            or _norm(source_label)!=_norm(approved_name)):
        raise ValueError()
    matches=defaultdict(list)
    for row in rows:
        label=row.get("source_restaurant")
        if _norm(label)!=_norm(source_label):
            continue
        if row.get("sale_date")!=day:
            continue
        # A second alias that normalizes to the same point must not silently
        # establish source scope. Operator can resolve it separately.
        if label!=source_label:
            raise ValueError()
        hour=row.get("opening_hour")
        payment=row.get("payment_method")
        if type(hour) is not int or not 0<=hour<=23 or type(payment) is not str:
            raise ValueError()
        amount=Decimal(str(row.get("total_amount")))
        if not amount.is_finite():
            raise ValueError()
        # DB stores individual amounts in numeric(12,2); round each row before
        # grouping exactly as PostgreSQL numeric does, not the final total.
        amount=amount.quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        if abs(amount)>=Decimal("10000000000"):
            raise ValueError()
        matches[hour,payment.encode("utf-8").hex()].append(amount)
    if not matches:
        raise ValueError()
    lines=[]
    for (hour,payment), amounts in sorted(matches.items()):
        total=sum(amounts,Decimal("0.00"))
        lines.append(f"{hour}|{payment}|{len(amounts)}|{total:.2f}")
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def review_archive(workbook_bytes, *, expected_sha, query_result, approved_name, source_label, day):
    """Compare actual archived bytes using existing iiko daily workbook parser.

    Hash must come from an independently preserved file manifest, not from
    the current file alone. SQL query_result is private and includes digest
    only if exact import path matched. This is not a standalone proof token.
    """
    if (type(workbook_bytes) is not bytes or not 0<len(workbook_bytes)<=10*1024*1024
            or type(expected_sha) is not str or not re.fullmatch("[0-9a-f]{64}",expected_sha)
            or hashlib.sha256(workbook_bytes).hexdigest()!=expected_sha
            or type(query_result) is not str
            or not re.fullmatch("HISTORICAL_MATCH_FILE_METADATA_ONLY\\|[0-9a-f]{64}",query_result)):
        return "HOLD_ARCHIVE"
    try:
        # Exact production daily-report parser. Flat/CSV layouts are not
        # upgraded by this narrowly scoped proof. The parser can skip malformed
        # rows: exact group parity authenticates retained rows only.
        from routes.sales import _parse_iiko_daily, load_tabular_workbook
        wb=load_tabular_workbook(BytesIO(workbook_bytes),read_only=True)
        try:
            rows=_parse_iiko_daily(wb.active)
        finally:
            wb.close()
        observed=group_digest(rows,approved_name=approved_name,source_label=source_label,day=day)
        return ("HISTORICAL_FILE_GROUP_MATCH_ONLY" if observed==query_result.split("|")[1]
                else "HOLD_ARCHIVE")
    except Exception:
        return "HOLD_ARCHIVE"
