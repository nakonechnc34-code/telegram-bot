"""Select exactly known core table/data definitions; unknown dependencies HOLD."""
import re

TABLES = frozenset({"restaurants", "sales_records", "sales_imports", "sales_iiko_snapshots"})
SEQS = {"sales_records_id_seq":"sales_records", "sales_imports_id_seq":"sales_imports"}
ROW = re.compile(r"^(\d+); (\d+) (\d+) (.+)$")
OBJECT = re.compile(r"^(TABLE DATA|TABLE|SEQUENCE OWNED BY|SEQUENCE SET|SEQUENCE|DEFAULT) public (.+)$")


def select_toc(text):
    """TOC retains table/data, standard SERIAL sequences/owned-by/default/set.

    Other TOC entries (ACL, FK, triggers, other relations/routines etc.) are
    never added to the allowlist. Unknown entries needed by a selected table
    must fail closed at restore. The archive must already be independently
    verified by digest; this parser is not an untrusted SQL sandbox.
    """
    seen_ids, seen, chosen = set(), set(), []
    for line in text.splitlines():
        if not line.strip() or line.startswith(";"):
            continue
        row = ROW.fullmatch(line)
        if not row or row[1] in seen_ids:
            raise ValueError("invalid TOC")
        seen_ids.add(row[1])
        obj=OBJECT.fullmatch(row[4])
        if not obj:
            continue
        kind, rest=obj.groups()
        # Names are known identifiers, owner is a nonempty trailing field,
        # not returned in reports. Quoted/unexpected name forms fail elsewhere.
        fields=rest.split()
        if kind=="DEFAULT" and len(fields)>=3 and fields[0] in SEQS.values() and fields[1]=="id":
            key=(kind,fields[0])
        elif kind in {"TABLE","TABLE DATA"} and len(fields)>=2 and fields[0] in TABLES:
            key=(kind,fields[0])
        elif kind in {"SEQUENCE","SEQUENCE OWNED BY","SEQUENCE SET"} and len(fields)>=2 and fields[0] in SEQS:
            key=(kind,fields[0])
        else:
            continue
        if key in seen:
            raise ValueError("duplicate selected object")
        seen.add(key);chosen.append(line)
    required={(kind,n) for kind in ("TABLE","TABLE DATA") for n in TABLES}
    required|={(kind,n) for kind in ("SEQUENCE","SEQUENCE OWNED BY","SEQUENCE SET") for n in SEQS}
    required|={("DEFAULT",n) for n in SEQS.values()}
    if seen!=required:
        raise ValueError("incomplete dependencies")
    return "\n".join(chosen)+"\n"
