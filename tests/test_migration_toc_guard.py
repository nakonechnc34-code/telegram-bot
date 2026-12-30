#!/usr/bin/env python3
"""Mutation tests against actual synthetic PG17.12 manifest and pg_restore TOC."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
# This fixture CLI runs only from the dedicated synthetic workflow; importing it
# during normal pytest collection must not execute CI guards or consume argv.
if __name__ == "__main__":
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("WOKKER_TOC_SYNTHETIC")=="1"
    spec=importlib.util.spec_from_file_location("guard","scripts/migration_toc_guard.py")
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    m=json.loads(Path(sys.argv[1]).read_text())
    toc=Path(sys.argv[2]).read_text()
    counts={"tables":9,"seqs":4,"funcs":5,"indexes":11,"constraints":12,"triggers":1,"policies":2}
    p=g.Plan(m,counts,'wokker_restore_fixture')
    filtered,n,entries=p.filter_toc(toc)
    assert n>0 and entries>n
    assert all(line.startswith(";") for line in filtered.splitlines() if re.search(r"\s(?:ACL|DEFAULT ACL)\s",line))
    owner=p.owner_plan();acl=p.acl_plan()
    assert 'ALTER TABLE "public"."control_checks" OWNER TO "wokker_app_owner";' in owner
    assert 'ALTER SEQUENCE "public"."fixture_loose_seq" OWNER TO "wokker_app_owner";' in owner
    assert 'ALTER SEQUENCE "public"."control_checks_id_seq"' not in owner
    assert 'ALTER SEQUENCE "public"."fixture_orders_id_seq"' not in owner
    assert 'ALTER FUNCTION "public"."fixture_row"("public"."control_checks") OWNER TO "wokker_app_owner";' in owner
    assert 'REASSIGN OWNED' not in owner
    assert 'GRANT EXECUTE ON FUNCTION "public"."fixture_row"("public"."control_checks") TO "wokker_yandex_verifier";' in acl
    assert 'GRANT SELECT ("id") ON TABLE "public"."control_checks" TO "wokker_push_news_definer";' in acl
    assert 'TO "anon"' not in acl and 'TO "authenticated"' not in acl and 'TO "service_role"' not in acl
    assert 'WITH GRANT OPTION' not in acl
    assert 'REVOKE ALL ON ALL FUNCTIONS IN SCHEMA "public" FROM PUBLIC;' in acl

    def deny(fn,label):
        try:fn()
        except g.Hold: return
        raise AssertionError("accepted mutation "+label)

    def edit_manifest(label,fn):
        z=copy.deepcopy(m);fn(z);deny(lambda:g.Plan(z,counts,'wokker_restore_fixture'),label)

    raw_lines=toc.splitlines()
    line=next(x for x in raw_lines if re.search(r";\s+1259\s+\d+\s+TABLE public control_checks ",x))
    data=next(x for x in raw_lines if " TABLE DATA public control_checks " in x)
    seq=next(x for x in raw_lines if " SEQUENCE SET public control_checks_id_seq " in x)
    acl_line=next(x for x in raw_lines if " ACL public COLUMN control_checks.id " in x)
    default=next(x for x in raw_lines if " DEFAULT ACL public DEFAULT PRIVILEGES FOR TABLES supabase_admin" in x)
    deny(lambda:p.filter_toc(toc+"99999; 2615 99999 SCHEMA - auth postgres\n"),"managed")
    deny(lambda:p.filter_toc(toc+"99999; 0 0 EVENT TRIGGER - unexpected postgres\n"),"unknown descriptor")
    deny(lambda:p.filter_toc(toc.replace(line,line.rsplit(" ",1)[0]+" wokker_yandex_storage",1)),"changed owner")
    deny(lambda:p.filter_toc(toc.replace(line,re.sub(r"(;\s+1259\s+)\d+",r"\g<1>99999",line),1)),"changed OID")
    deny(lambda:p.filter_toc(toc+line+"\n"),"duplicate dump ID")
    deny(lambda:p.filter_toc(toc+re.sub(r"^\d+;","99999;",line)+"\n"),"duplicate object")
    deny(lambda:p.filter_toc(toc.replace(data+"\n","",1)),"missing data")
    deny(lambda:p.filter_toc(toc.replace(seq+"\n","",1)),"missing sequence set")
    deny(lambda:p.filter_toc(toc+"99999; 0 0 SEQUENCE OWNED BY public control_checks_id_seq postgres\n"),"identity unexpected owned-by")
    deny(lambda:p.filter_toc(toc.replace(acl_line,acl_line.replace("control_checks.id","control_checks.missing"),1)),"unknown ACL column")
    deny(lambda:p.filter_toc(toc.replace(default,default.replace("supabase_admin","anon"),1)),"unknown default ACL owner")
    deny(lambda:p.filter_toc(toc+"99999; 0 0 COMMENT - SCHEMA auth postgres\n"),"unknown comment")
    deny(lambda:p.filter_toc(toc+"99999; 0 0 TABLE public control_checks;DROP TABLE x postgres\n"),"SQL-like TOC")

    edit_manifest("unexpected schema",lambda z:z["namespaces"].append({"oid":99999,"name":"unexpected","category":"unexpected","owner":"postgres","acl_explicit":False}))
    edit_manifest("changed owner",lambda z:z["tables"][0].update(owner="wokker_yandex_storage"))
    edit_manifest("unknown grantee",lambda z:z["acl"][0].update(grantee="unknown"))
    edit_manifest("unknown grantor",lambda z:z["acl"][0].update(grantor="unknown"))
    edit_manifest("grant option",lambda z:z["acl"][0].update(grantable=True))
    edit_manifest("unlocked security definer",lambda z:next(x for x in z["routines"] if x["security_definer"]).update(locked_search_path=False))
    edit_manifest("invalid index",lambda z:z["indexes"][0].update(valid=False))
    edit_manifest("PUBLIC policy",lambda z:z["policies"][0].update(roles=["PUBLIC"]))
    edit_manifest("identity mismatch",lambda z:next(x for x in z["sequences"] if x["owned_by"] and x["owned_by"][0]["type"]=="i")["owned_by"][0].update(type="a"))
    edit_manifest("malicious identifier",lambda z:z["tables"][0].update(name="x;DROP TABLE x"))
    edit_manifest("invalid definition hash",lambda z:z["routines"][0].update(definition_hash="raw source"))
    edit_manifest("extra manifest key",lambda z:z.update(raw_function_body="not allowed"))
    edit_manifest("unknown object type",lambda z:z["unsupported"].update(standalone_types=1))
    edit_manifest("elevated role",lambda z:next(x for x in z["roles"] if x["name"]=="wokker_yandex_runtime").update(bypassrls=True))
    edit_manifest("owner membership",lambda z:z["memberships"].append({"role":"wokker_yandex_storage","member":"wokker_yandex_runtime","grantor":"postgres","admin_option":False,"inherit_option":True,"set_option":True}))
    edit_manifest("unknown direct membership role",lambda z:z["memberships"].append({"role":"unknown_role","member":"wokker_yandex_runtime","grantor":"postgres","admin_option":False,"inherit_option":True,"set_option":True}))
    edit_manifest("feature-to-feature membership",lambda z:z["memberships"].append({"role":"wokker_yandex_storage","member":"wokker_push_news_definer","grantor":"postgres","admin_option":False,"inherit_option":True,"set_option":True}))
    edit_manifest("unexpected nested manifest field",lambda z:z["routines"][0].update(raw_body="not allowed"))
    creator=copy.deepcopy(m)
    creator["memberships"].append({"role":"wokker_yandex_storage","member":"postgres","grantor":"postgres","admin_option":True,"inherit_option":False,"set_option":False})
    creator_plan=g.Plan(creator,counts,'wokker_restore_fixture')
    assert creator_plan.owner_plan()==owner and creator_plan.acl_plan()==acl
    deny(lambda:g.Plan(m,{**counts,"tables":10},'wokker_restore_fixture'),"approved counts mismatch")
    deny(lambda:g.Plan(m,counts,"postgres"),"source target name")
    deny(lambda:json.loads('{"x":1,"x":2}',object_pairs_hook=g.no_dupes),"duplicate JSON key")
    print("PASS actual TOC exact match, owner/ACL mapping and 33 fail-closed synthetic mutations")
