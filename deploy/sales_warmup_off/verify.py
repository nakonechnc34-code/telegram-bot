"""Detached Sales warm-up evidence gate. No DB, provider, sockets, writes or activation.

Inputs are separately captured, independently pinned private evidence, NOT
proof of authenticity by themselves. This checker never creates receipts.
"""
from datetime import datetime, date, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo
import json
import os
import re
import stat
import sys

MSK = ZoneInfo("Europe/Moscow")
CURRENT = "IIKO_CURRENT_QUALIFIED_V1"
HISTORICAL = "RESTORED_FILE_ARCHIVE_V1"
GROUPS = {"sales_records_protected", "sales_imports_protected",
          "sales_snapshots_protected", "sales_summary_protected",
          "sales_replaced_records_all", "sales_manual_turnover_all",
          "sales_rating_facts_outside_window"}
STAGE = "f05801a890dabfc709cbf411eaa329b34d9bf803"
GATEWAY = "7d2c1ffdb3898017651e05abb64c039253a07aa1"
ARCHIVE = "227291f8b61de73a0f1cd10f67f7c0d0718f45af"

def need(ok):
    if not ok:
        raise ValueError("sales_warmup_hold")

def pin(s):
    need(type(s) is str and re.fullmatch(r"[a-f0-9]{64}", s) and s != "0"*64)
    return s

def exact(o, keys):
    need(type(o) is dict and set(o) == set(keys.split()))

def uid(s):
    need(type(s) is str and str(UUID(s)) == s and UUID(s).int != 0)
    return s

def key(s):
    need(type(s) is str and re.fullmatch(r"[A-Za-z0-9А-Яа-яЁё_-]{1,100}", s) and s.casefold() != "office")
    return s

def utc(s):
    d = datetime.fromisoformat(s)
    need(d.utcoffset() == timedelta(0) and d.isoformat() == s)
    return d

def pairs(items):
    result = {}
    for k, v in items:
        need(k not in result)
        result[k] = v
    return result

def digest(o):
    return sha256(json.dumps(o, ensure_ascii=False, sort_keys=True,
                 separators=(",", ":"), allow_nan=False).encode()).hexdigest()

def private(path, expected):
    p = Path(path)
    need(p.is_absolute() and p.resolve() == p)
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        m = os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_uid in (0, os.getuid()) and m.st_nlink == 1
             and stat.S_IMODE(m.st_mode) in (0o400, 0o600) and 0 < m.st_size <= 1024*1024)
        raw = f.read(1024*1024+1)
    need(len(raw) <= 1024*1024 and sha256(raw).hexdigest() == pin(expected))
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: need(False))

def mapping(directory, provider, approved, active_count):
    # No join on label, row order, transliteration, or numeric restaurant names.
    need(type(directory) is list and type(provider) is list and type(approved) is list)
    need(type(active_count) is int and 1 <= active_count <= 50
         and len(directory) == len(provider) == len(approved) == active_count)
    keys, departments, seen_keys, seen_departments = set(), set(), set(), set()
    for row in directory:
        exact(row, "restaurant active office")
        k = key(row["restaurant"])
        need(row["active"] is True and row["office"] is False and k not in keys)
        keys.add(k)
    for row in provider:
        exact(row, "department")
        d = uid(row["department"])
        need(d not in departments)
        departments.add(d)
    result = {}
    for row in approved:
        exact(row, "restaurant department mapping")
        k, d = key(row["restaurant"]), uid(row["department"])
        need(k in keys and d in departments and k not in seen_keys and d not in seen_departments)
        # mapping is a shared-core-authority digest; no attempt to recompute or
        # substitute it from unofficial names/keys.
        result[k] = (d, pin(row["mapping"]))
        seen_keys.add(k); seen_departments.add(d)
    need(seen_keys == keys and seen_departments == departments)
    return result

def check_frozen(source, target):
    need(type(source) is dict and type(target) is dict and set(source) == set(target) == GROUPS)
    for k in GROUPS:
        exact(source[k], "count sha256")
        exact(target[k], "count sha256")
        need(type(source[k]["count"]) is int and source[k]["count"] >= 0
             and type(target[k]["count"]) is int and source[k] == target[k])
        pin(source[k]["sha256"])

def check(mapping_evidence, freeze_evidence, current_evidence, archive_evidence, stage_evidence, *, now):
    exact(mapping_evidence, "format company account revision checked_at expires_at active_count directory provider approved directory_receipt provider_receipt mapping_receipt")
    exact(freeze_evidence, "format company source_identity target_identity source target")
    exact(current_evidence, "format company account revision checked_at rows")
    exact(archive_evidence, "format company source_identity restaurant day source_group_sha256 reader_group_sha256 source_count reader_count source_class historical_only iiko_certified checks discounts route_status")
    exact(stage_evidence, "format stage_revision gateway_revision archive_revision stage_receipt gateway_receipt current_image archive_image cpu_millis memory_bytes no_public_ports no_provider_in_reader")
    need(mapping_evidence["format"] == "SALES_APPROVED_MAPPING_V1"
         and freeze_evidence["format"] == "SALES_FROZEN_PROTECTED_V1"
         and current_evidence["format"] == "SALES_CURRENT_READER_COMPARISON_V1"
         and archive_evidence["format"] == "SALES_ARCHIVE_READER_COMPARISON_V1"
         and stage_evidence["format"] == "SALES_OFF_STAGE_EVIDENCE_V1")
    company = pin(mapping_evidence["company"])
    need(all(e["company"] == company for e in (freeze_evidence, current_evidence, archive_evidence)))
    account, revision = uid(mapping_evidence["account"]), uid(mapping_evidence["revision"])
    need((current_evidence["account"], current_evidence["revision"]) == (account, revision))
    issued, expiry = utc(mapping_evidence["checked_at"]), utc(mapping_evidence["expires_at"])
    checked = utc(current_evidence["checked_at"])
    need(issued <= checked <= now < expiry <= issued + timedelta(minutes=30)
         and now-checked <= timedelta(minutes=10))
    for k in ("directory_receipt", "provider_receipt", "mapping_receipt"):
        pin(mapping_evidence[k])
    m = mapping(mapping_evidence["directory"], mapping_evidence["provider"], mapping_evidence["approved"],mapping_evidence["active_count"])
    pin(freeze_evidence["source_identity"]); pin(freeze_evidence["target_identity"])
    need(freeze_evidence["source_identity"] != freeze_evidence["target_identity"])
    check_frozen(freeze_evidence["source"], freeze_evidence["target"])
    today = now.astimezone(MSK).date()
    days = {(today-timedelta(days=1)).isoformat(), today.isoformat()}
    rows = current_evidence["rows"]
    need(type(rows) is list and len(rows) == 2*len(m))
    seen = set()
    for r in rows:
        exact(r, "restaurant department mapping day generation source_digest reader_digest source_receipt reader_receipt source_class publisher_revision reader_revision observation_at")
        k = key(r["restaurant"])
        need(k in m and (r["department"], r["mapping"]) == m[k] and r["day"] in days
             and (k, r["day"]) not in seen and r["source_class"] == CURRENT
             and type(r["generation"]) is int and 1 <= r["generation"] <= 2048)
        seen.add((k, r["day"]))
        need(pin(r["source_digest"]) == pin(r["reader_digest"]))
        pin(r["source_receipt"]); pin(r["reader_receipt"])
        need(type(r["publisher_revision"]) is str and re.fullmatch(r"[a-f0-9]{40}", r["publisher_revision"])
             and r["reader_revision"] == STAGE)
        observed = utc(r["observation_at"])
        need(issued <= observed <= checked and now-observed <= timedelta(minutes=10))
    need(seen == {(k,d) for k in m for d in days})
    a = archive_evidence
    need(a["source_identity"] == freeze_evidence["target_identity"] and key(a["restaurant"]) in m
         and date.fromisoformat(a["day"]) < today-timedelta(days=1)
         and pin(a["source_group_sha256"]) == pin(a["reader_group_sha256"])
         and type(a["source_count"]) is int and type(a["reader_count"]) is int
         and 0 < a["source_count"] == a["reader_count"] <= 4096
         and a["source_class"] == HISTORICAL and a["historical_only"] is True
         and a["iiko_certified"] is False and a["checks"] is None and a["discounts"] is None
         and type(a["route_status"]) is int and a["route_status"] == 404)
    s = stage_evidence
    need((s["stage_revision"], s["gateway_revision"], s["archive_revision"]) == (STAGE,GATEWAY,ARCHIVE)
         and type(s["cpu_millis"]) is int and 0 < s["cpu_millis"] <= 1500
         and type(s["memory_bytes"]) is int and 0 < s["memory_bytes"] <= 768*1024*1024
         and s["no_public_ports"] is True and s["no_provider_in_reader"] is True)
    for k in ("stage_receipt","gateway_receipt","current_image","archive_image"):
        pin(s[k])
    need(s["current_image"] != s["archive_image"])
    # These are evidence-consistency checks, not authorization or runtime proof.
    # Single historical slice, historical route deliberately HOLD; current
    # gateway still SYNTHETIC-only. Never output identifiers/amounts.
    return "SALES_EVIDENCE_CONSISTENT_OFF_GATEWAY_AND_HISTORY_HOLD"

def main():
    if len(sys.argv) == 1:
        print("SALES_WARMUP_OFF"); return 0
    try:
        need(len(sys.argv) == 12 and sys.argv[1] == "--check-private-evidence")
        values = [private(p,h) for p,h in zip(sys.argv[2::2],sys.argv[3::2],strict=True)]
        print(check(*values,now=datetime.now(timezone.utc))); return 0
    except Exception:
        print("SALES_WARMUP_HOLD"); return 78

if __name__ == "__main__":
    raise SystemExit(main())
