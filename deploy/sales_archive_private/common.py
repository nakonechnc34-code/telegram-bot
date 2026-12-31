"""Pure archive-group validation. No database or provider access."""
from decimal import Decimal
from hashlib import sha256
import json
import re

PROOF="HISTORICAL_FILE_GROUP_MATCH_ONLY"
ACTUAL="RESTORED_FILE_ARCHIVE_V1"
SYNTHETIC="SYNTHETIC_ARCHIVE_REHEARSAL_V1"
HEX=re.compile(r"[a-f0-9]{64}")


def need(ok):
    if not ok:raise ValueError("archive_group_hold")


def digest(raw):return sha256(raw).hexdigest()


def canonical(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def pairs(items):
    result={}
    for k,v in items:
        need(k not in result);result[k]=v
    return result


def decode(raw):return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))


def valid_key(key):
    # Same exact conservative #1002 character profile, no normalization or alias.
    return type(key) is str and re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}",key) is not None


def groups_valid(rows,expected_digest,expected_total,expected_count=None):
    need(type(rows) is list and 0<len(rows)<=4096 and (expected_count is None or len(rows)==expected_count))
    keys=[];lines=[];total=Decimal("0.00")
    for r in rows:
        need(type(r) is dict and set(r)=={"hour","payment","retained_rows","amount"}
             and type(r["hour"]) is int and 0<=r["hour"]<=23
             and type(r["payment"]) is str and 0<len(r["payment"])<=150 and r["payment"].isprintable()
             and r["payment"]==r["payment"].strip()
             and type(r["retained_rows"]) is int and 1<=r["retained_rows"]<=1000000
             and type(r["amount"]) is str and re.fullmatch(r"-?[0-9]{1,22}\.[0-9]{2}",r["amount"]))
        key=(r["hour"],r["payment"].encode("utf-8").hex());keys.append(key)
        amount=Decimal(r["amount"]);total+=amount
        lines.append(f"{key[0]}|{key[1]}|{r['retained_rows']}|{amount:.2f}")
    need(keys==sorted(keys) and len(keys)==len(set(keys))
         and digest("\n".join(lines).encode())==expected_digest and HEX.fullmatch(expected_digest)
         and total>0 and total==Decimal(expected_total))
    return rows


