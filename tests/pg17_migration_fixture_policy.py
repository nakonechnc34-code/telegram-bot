"""Synthetic fixture-only TOC and /data manifest gate. Not a generic migration utility."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile

SCHEMAS = {
    "public": {"fixture_orders", "fixture_accounts", "fixture_orders_id_seq", "fixture_label(text)"},
    "wokker_push_policy": {"fixture_policy"},
    "wokker_push_runtime": {"fixture_news_claim", "fixture_news_state()"},
    "wokker_stoplists_plan": {"plan_drafts"},
    "wokker_vendor_reviews": {"fixture_review"},
    "wokker_yandex_acl": {"fixture_verify(bigint)"},
    "wokker_yandex_collector": {"fixture_cursor", "fixture_cursor_id_seq"},
    "wokker_yandex_health": {"fixture_health"},
    "wokker_yandex_ratings": {"fixture_rating"},
}
OWNERS = {"wokker_app_owner", "pg_database_owner", "wokker_push_news_definer",
          "wokker_push_news_sender", "wokker_stoplist_plan_owner", "wokker_stoplist_plan_writer",
          "wokker_yandex_storage", "wokker_yandex_runtime", "wokker_yandex_verifier"}
DESCRIPTORS = ("SEQUENCE OWNED BY", "DEFAULT ACL", "SEQUENCE SET", "TABLE DATA",
               "FK CONSTRAINT", "ROW SECURITY", "CONSTRAINT", "FUNCTION",
               "SEQUENCE", "SCHEMA", "DEFAULT", "POLICY", "INDEX", "TABLE", "ACL", "COMMENT")
EXTRA = {"fixture_orders_pkey", "fixture_orders_label_key", "fixture_accounts_pkey",
         "fixture_policy_pkey", "fixture_news_claim_pkey", "plan_drafts_pkey",
         "fixture_review_pkey", "fixture_review_label_key", "fixture_cursor_pkey",
         "fixture_health_pkey", "fixture_rating_pkey",
         "plan_insert_actor", "plan_select_actor", "plan_update_actor", "fixture_runtime", "id"}
DATA_FILES = {"uploads/receipt.txt", "state/review_checkpoint.json"}
# Named FUNCTION ACL descriptors and COLUMN ACL descriptors differ from the
# FUNCTION/TABLE object keys in pg_restore's actual PG17 list. Enumerate exact
# fixture forms rather than accepting arbitrary names.
NAMED_FUNCTION_ACL = {
    ("public","fixture_label(v text)"): "fixture_label(text)",
    ("wokker_yandex_acl","fixture_verify(v bigint)"): "fixture_verify(bigint)",
}
COLUMN_ACL = {
    "public": {"fixture_accounts.id", "fixture_accounts.visible"},
    "wokker_push_runtime": {"fixture_news_claim.id","fixture_news_claim.state"},
    "wokker_stoplists_plan": {"plan_drafts.id","plan_drafts.owner_user_id","plan_drafts.revision","plan_drafts.plan"},
    "wokker_vendor_reviews": {"fixture_review.state"},
}


def require(ok, msg="unexpected fixture migration content"):
    if not ok:
        raise ValueError(msg)


def filter_toc(src, dst):
    seen = set()
    objects = set()
    accepted = []
    removed = 0
    entry_ids = set()
    for line in Path(src).read_text().splitlines():
        if line.startswith(";") or not line.strip():
            accepted.append(line)
            continue
        m = re.fullmatch(r"(\d+);\s+\d+\s+\d+\s+(.+)", line)
        require(m is not None and m.group(1) not in entry_ids, "unknown or duplicate TOC entry")
        entry_ids.add(m.group(1))
        tail = m.group(2)
        kind = next((x for x in DESCRIPTORS if tail.startswith(x+" ")), None)
        require(kind is not None, "unexpected TOC kind")
        fields = tail[len(kind)+1:].split()
        require(len(fields) >= 2, "short TOC entry")
        ns, rest = fields[0], fields[1:]
        if kind == "SCHEMA":
            require(ns == "-" and len(rest)==2 and rest[0] in SCHEMAS and rest[1] in OWNERS)
            seen.add(rest[0])
        elif ns == "-":
            require(kind in ("ACL","COMMENT") and len(rest)==3 and rest[0]=="SCHEMA" and rest[1] in SCHEMAS and rest[2] in OWNERS)
        else:
            require(ns in SCHEMAS, "managed or unknown TOC namespace")
            require(rest[-1] in OWNERS, "unexpected TOC owner")
            content = rest[:-1]
            if kind in ("ACL","COMMENT"):
                require(content and content[0] in {"TABLE","SEQUENCE","FUNCTION","COLUMN"})
                name = " ".join(content[1:])
                if content[0]=="COLUMN":
                    require(kind=="ACL" and name in COLUMN_ACL.get(ns,set()), "unexpected synthetic column ACL")
                elif content[0]=="FUNCTION":
                    name=NAMED_FUNCTION_ACL.get((ns,name),name)
                    require("(" in name and name in SCHEMAS[ns], "unexpected synthetic function ACL")
                elif content[0]=="SEQUENCE":
                    require(name.endswith("_seq") and name in SCHEMAS[ns], "unexpected synthetic sequence ACL")
                else:
                    require("(" not in name and not name.endswith("_seq") and name in SCHEMAS[ns],
                            "unexpected synthetic table ACL")
            elif kind == "DEFAULT ACL":
                require(content in (["DEFAULT","PRIVILEGES","FOR","TABLES"],
                                   ["DEFAULT","PRIVILEGES","FOR","SEQUENCES"],
                                   ["DEFAULT","PRIVILEGES","FOR","FUNCTIONS"]))
            elif kind in ("TABLE","TABLE DATA","SEQUENCE","SEQUENCE SET","SEQUENCE OWNED BY","FUNCTION","ROW SECURITY"):
                name = " ".join(content)
                require(name in SCHEMAS[ns], "unexpected TOC object")
                if kind in ("TABLE","SEQUENCE","FUNCTION"):
                    require((ns,name) not in objects, "duplicate synthetic archive object")
                    objects.add((ns,name))
            elif kind in ("DEFAULT","CONSTRAINT","FK CONSTRAINT","POLICY"):
                require(len(content)==2 and content[0] in SCHEMAS[ns] and content[1] in EXTRA)
            elif kind == "INDEX":
                require(len(content)==1 and content[0] in EXTRA)
            else:
                raise ValueError("unexpected TOC record")
        # No blanket --no-acl restore. Only after separately generated and
        # reviewed allowlist manifest, suppress these exact synthetic ACL records.
        if kind in ("ACL","DEFAULT ACL"):
            removed += 1
            accepted.append("; normalized ACL: "+line)
        else:
            accepted.append(line)
    require(removed > 0, "missing source ACL records")
    require(seen == set(SCHEMAS), "missing schema in archive")
    require(objects == {(ns,name) for ns,names in SCHEMAS.items() for name in names}, "missing expected object")
    Path(dst).write_text("\n".join(accepted)+"\n")
    print(f"PASS exact synthetic TOC closure: {len(seen)} schemas, {len(objects)} declared objects, {removed} ACL records replaced")


def manifest(root):
    root=Path(root)
    result={}
    for name in sorted(DATA_FILES):
        p=root/name
        require(p.is_file() and not p.is_symlink() and p.resolve()==root.resolve()/name)
        b=p.read_bytes()
        result[name]={"size":len(b),"sha256":hashlib.sha256(b).hexdigest()}
    (root/"manifest.json").write_text(json.dumps(result,sort_keys=True))
    print("PASS bounded synthetic /data manifest (stale locks excluded)")


def extract(root):
    root=Path(root)
    require(root.is_dir() and not any(root.iterdir()), "target /data must be empty")
    data={}
    with tarfile.open(fileobj=sys.stdin.buffer,mode="r|*") as archive:
        for member in archive:
            require(member.name in DATA_FILES|{"manifest.json"} and member.isfile()
                    and member.name not in data and 0<=member.size<=65536,
                    "unknown, duplicate or unsafe /data archive entry")
            require(PurePosixPath(member.name).as_posix()==member.name)
            data[member.name]=archive.extractfile(member).read()
    require(set(data)==DATA_FILES|{"manifest.json"})
    expected={n:{"size":len(data[n]),"sha256":hashlib.sha256(data[n]).hexdigest()} for n in sorted(DATA_FILES)}
    require(json.loads(data["manifest.json"])==expected,"/data hash mismatch")
    for name,value in data.items():
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(value)
    print("PASS independent decrypted /data restore with exact manifest and no stale lock files")


def fence():
    # A test of the runbook safety state machine, not a production worker.
    class Cutover:
        phase="source_active"
        target_writes=False
        workers=(True,False)
        def quiesce(self):
            require(self.phase=="source_active")
            self.phase="quiesced";self.workers=(False,False)
        def ready(self):
            require(self.phase=="quiesced" and self.workers==(False,False))
            self.phase="target_ready"
        def write_target(self):
            require(self.phase=="target_ready" and not any(self.workers))
            self.target_writes=True
        def rollback(self):
            require(self.phase in ("quiesced","target_ready") and not self.target_writes,
                    "target writes require reconciliation, never blind rollback")
            self.phase="source_active";self.workers=(True,False)
    a=Cutover()
    try:
        a.ready()
        raise AssertionError("dual-worker readiness allowed")
    except ValueError:
        pass
    a.quiesce();a.ready();a.rollback()
    require(a.workers==(True,False))
    b=Cutover();b.quiesce();b.ready();b.write_target()
    try:
        b.rollback()
        raise AssertionError("post-write rollback allowed")
    except ValueError:
        pass
    require(b.workers==(False,False))
    print("PASS synthetic no-dual-worker and no blind rollback after destination writes")


if __name__=="__main__":
    require(os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("PG_MIGRATION_SYNTHETIC")=="1",
            "synthetic CI intent required")
    mode=sys.argv[1]
    if mode=="toc": filter_toc(*sys.argv[2:])
    elif mode=="manifest": manifest(*sys.argv[2:])
    elif mode=="extract": extract(*sys.argv[2:])
    elif mode=="fence" and len(sys.argv)==2: fence()
    else: raise ValueError("unsupported synthetic fixture mode")
