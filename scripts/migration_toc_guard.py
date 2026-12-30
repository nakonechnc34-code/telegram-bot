#!/usr/bin/env python3
"""Offline catalog/TOC guard. Reads private catalog metadata and pg_restore
--list only. Does not connect to a DB, decrypt, run SQL, restore or transfer.

Output SQL is a REVIEW PLAN for a fresh isolated target, never auto-executed.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

APP_OWNER = "wokker_app_owner"
FEATURES = {
    "wokker_push_news_definer", "wokker_push_news_sender",
    "wokker_stoplist_plan_owner", "wokker_stoplist_plan_writer",
    "wokker_yandex_runtime", "wokker_yandex_storage", "wokker_yandex_verifier",
}
SCHEMA_OWNERS = {
    "public": "pg_database_owner",
    "wokker_push_policy": "postgres",
    "wokker_push_runtime": "postgres",
    "wokker_stoplists_plan": "wokker_stoplist_plan_owner",
    "wokker_vendor_reviews": "wokker_yandex_storage",
    "wokker_yandex_acl": "wokker_yandex_verifier",
    "wokker_yandex_collector": "wokker_yandex_storage",
    "wokker_yandex_health": "wokker_yandex_storage",
    "wokker_yandex_ratings": "wokker_yandex_storage",
}
MANAGED = {"auth","extensions","graphql","graphql_public","pgbouncer","realtime","storage","supabase_migrations","vault"}
CLOUD = {"anon","authenticated","service_role","supabase_admin"}
OWNERS = set(SCHEMA_OWNERS.values()) | {"postgres","wokker_push_news_definer"}
ROLE_NAMES = FEATURES | CLOUD | {"postgres","pg_database_owner"}
PRIVILEGES = {
    "schema":{"USAGE","CREATE"},
    "table":{"SELECT","INSERT","UPDATE","DELETE","TRUNCATE","REFERENCES","TRIGGER","MAINTAIN"},
    "sequence":{"SELECT","USAGE","UPDATE"},
    "column":{"SELECT","INSERT","UPDATE","REFERENCES"},
    "function":{"EXECUTE"},
}
DEFAULT_KINDS = {"r":("TABLES","table"),"S":("SEQUENCES","sequence"),"f":("FUNCTIONS","function")}
PG_TYPES = {"bool","int2","int4","int8","text","varchar","bpchar","name","numeric","float4","float8",
            "oid","bytea","date","timestamp","timestamptz","time","timetz","interval","uuid","json","jsonb"}
IDENT = re.compile(r"[a-z_][a-z0-9_]{0,62}\Z")
HEX = re.compile(r"[a-f0-9]{64}\Z")
TOC_LINE = re.compile(r"([1-9][0-9]*);\s+([0-9]+)\s+([0-9]+)\s+(.+)\Z")
LIMIT = 16*1024*1024

class Hold(ValueError):
    pass
def require(ok, label):
    if not ok:
        raise Hold(label)
def ident(x):
    require(isinstance(x,str) and IDENT.fullmatch(x) is not None, "unsupported identifier")
    return x
def qi(x):
    return '"' + ident(x) + '"'
def qualified(schema,name):
    return qi(schema)+"."+qi(name)
def oid(x, allow_zero=False):
    require(type(x) is int and (0 if allow_zero else 1)<=x<=4294967295, "invalid catalog OID")
    return x
def digest(x):
    require(isinstance(x,str) and HEX.fullmatch(x) is not None,"invalid definition hash")
    return x
def boolval(x):
    require(type(x) is bool,"invalid flag")
    return x
def safe_tag(x):
    # Used only as literal TOC comparison key, never inserted into SQL.
    require(isinstance(x,str) and len(x)<=4096 and not any(ord(c)<32 or ord(c)>126 for c in x),"unsupported routine tag")
    return x
def map_owner(x):
    require(x in OWNERS, "unknown structural owner")
    return APP_OWNER if x in {"postgres","pg_database_owner"} else x
def read_regular(path):
    p=Path(path)
    require(not p.is_symlink(),"symlink input")
    fd=os.open(p,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0))
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and 0<st.st_size<=LIMIT,"input size/type")
        b=f.read(LIMIT+1)
    require(len(b)==st.st_size and len(b)<=LIMIT,"input changed")
    return b
def no_dupes(pairs):
    out={}
    for k,v in pairs:
        require(k not in out,"duplicate JSON key")
        out[k]=v
    return out
def keyed(rows,key,label):
    require(isinstance(rows,list),label+" list")
    result={}
    for row in rows:
        require(isinstance(row,dict),label+" row")
        k=key(row)
        require(k not in result,label+" duplicate")
        result[k]=row
    return result
def role_ident(x):
    require(x in ROLE_NAMES or x==APP_OWNER,"unknown role")
    return qi(x)
def expected_schema_owner(schema):
    x=SCHEMA_OWNERS[schema]
    return "postgres" if x=="pg_database_owner" else x

class Plan:
    def __init__(self,m, expected_counts,target_db):
        require(isinstance(target_db,str) and re.fullmatch(r"wokker_restore_[a-z0-9_]{1,48}",target_db) is not None,"new disposable target database name required")
        self.target_db=target_db
        require(isinstance(m,dict) and m.get("format")==1,"manifest format")
        require(set(m)=={"format","database","namespaces","tables","columns","sequences","routines","indexes","constraints","triggers","policies","comments","default_acls","acl","roles","memberships","unsupported","extensions"},"manifest fields")
        self.m=m
        row_fields={
            "namespaces":"oid name owner category acl_explicit",
            "tables":"oid schema name owner rls force_rls persistence acl_explicit",
            "columns":"table_oid num name type_oid type_display notnull identity generated collation_oid default_oid default_hash acl_explicit",
            "sequences":"oid name schema owner acl_explicit type_oid start increment maximum minimum cache cycle owned_by",
            "routines":"oid name schema owner kind security_definer acl_explicit nontrivial_modes identity_args type_args input_types definition_hash config_hash locked_search_path",
            "indexes":"oid schema name owner table_oid unique valid ready constraint_oid definition_hash",
            "constraints":"oid schema name table_oid kind validated referenced_table_oid definition_hash",
            "triggers":"oid name table_oid function_oid enabled definition_hash",
            "policies":"oid name table_oid command permissive roles using_hash check_hash",
            "comments":"classoid objoid objsubid description_hash",
            "default_acls":"oid owner schema object_type",
            "acl":"kind object_oid subid owner grantor grantee privilege grantable",
            "roles":"name login inherit superuser createrole createdb replication bypassrls",
            "memberships":"role member grantor admin_option inherit_option set_option",
            "extensions":"name version schema",
        }
        for kind,fields in row_fields.items():
            require(isinstance(m[kind],list),"manifest row list")
            for row in m[kind]:
                require(isinstance(row,dict) and set(row)==set(fields.split()),"unexpected manifest row fields")
        db=m["database"]
        require(isinstance(db,dict) and set(db)==set("name server_version_num encoding locale_provider locale collation_version actual_collation_version size_bytes".split()),"database metadata fields")
        require(db["name"]=="postgres" and type(db["server_version_num"]) is int and 170000<=db["server_version_num"]<180000,"source PostgreSQL identity")
        require(db["encoding"]=="UTF8" and db["locale_provider"]=="i" and db["locale"]=="en-US","source locale")
        require(isinstance(db["collation_version"],str) and db["collation_version"] and db["collation_version"]==db["actual_collation_version"],"source collation mismatch")
        unsupported={"relation_kinds","partitioned","routine_kinds","standalone_types","constraint_kinds","generated_columns","trigger_modes","rules","extended_stats","collations","operators","operator_classes","operator_families","casts","publication_relations","publication_namespaces","app_extensions","large_objects","foreign_servers","user_mappings","cron","security_labels","cross_app_managed","owner_acl_missing"}
        require(set(m["unsupported"])==unsupported and all(type(v) is int and v==0 for v in m["unsupported"].values()),"unsupported catalog objects or dependencies")
        self.ns=keyed(m["namespaces"],lambda x:ident(x["name"]),"namespace")
        require(set(self.ns)==set(SCHEMA_OWNERS)|MANAGED,"namespace closure")
        require(len({oid(x["oid"]) for x in self.ns.values()})==len(self.ns),"duplicate namespace OID")
        for n,row in self.ns.items():
            require(row["category"]==("app" if n in SCHEMA_OWNERS else "managed"),"namespace class")
            if n in SCHEMA_OWNERS:
                require(row["owner"]==SCHEMA_OWNERS[n],"schema owner")
                boolval(row["acl_explicit"])
        self.tables=keyed(m["tables"],lambda x:oid(x["oid"]),"table")
        self.seqs=keyed(m["sequences"],lambda x:oid(x["oid"]),"sequence")
        self.funcs=keyed(m["routines"],lambda x:oid(x["oid"]),"function")
        self.indexes=keyed(m["indexes"],lambda x:oid(x["oid"]),"index")
        self.constraints=keyed(m["constraints"],lambda x:oid(x["oid"]),"constraint")
        self.triggers=keyed(m["triggers"],lambda x:oid(x["oid"]),"trigger")
        self.policies=keyed(m["policies"],lambda x:oid(x["oid"]),"policy")
        self.columns=keyed(m["columns"],lambda x:(oid(x["table_oid"]),oid(x["num"])),"column")
        self.defaults=keyed(m["default_acls"],lambda x:oid(x["oid"]),"default ACL")
        self.comments=keyed(m["comments"],lambda x:(oid(x["classoid"]),oid(x["objoid"]),oid(x["objsubid"],True)),"comment")
        self.counts={k:len(getattr(self,k)) for k in ("tables","seqs","funcs","indexes","constraints","triggers","policies")}
        require(self.counts==expected_counts,"approved catalog counts differ")
        require(len(set(self.tables)|set(self.seqs)|set(self.indexes))==len(self.tables)+len(self.seqs)+len(self.indexes),"duplicate pg_class identity")
        self.table_names=set()
        for row in self.tables.values():
            self.relation(row)
            require(row["owner"]==expected_schema_owner(row["schema"]),"table owner boundary")
            require(row["persistence"] in ("p","u"),"table persistence")
            require(not boolval(row["force_rls"]) or boolval(row["rls"]),"invalid forced RLS")
            boolval(row["rls"]);boolval(row["acl_explicit"])
            require((row["schema"],row["name"]) not in self.table_names,"duplicate table name")
            self.table_names.add((row["schema"],row["name"]))
        col_names=set()
        for (table,num),row in self.columns.items():
            require(table in self.tables and num<32768,"column table/number")
            n=ident(row["name"])
            require((table,n) not in col_names,"duplicate column name")
            col_names.add((table,n))
            require(row["identity"] in ("","a","d") and row["generated"]=="","unsupported column mode")
            boolval(row["notnull"]);boolval(row["acl_explicit"])
            oid(row["type_oid"]);oid(row["collation_oid"],True)
            safe_tag(row["type_display"])
            if row["default_oid"] is not None:
                oid(row["default_oid"]);digest(row["default_hash"])
            else:
                require(row["default_hash"] is None,"default hash mismatch")
        default_ids=[x["default_oid"] for x in self.columns.values() if x["default_oid"] is not None]
        require(len(default_ids)==len(set(default_ids)),"duplicate column default")
        relation_names=set(self.table_names)
        for row in self.seqs.values():
            self.relation(row)
            require(row["owner"]==expected_schema_owner(row["schema"]),"sequence owner")
            require((row["schema"],row["name"]) not in relation_names,"duplicate relation name")
            relation_names.add((row["schema"],row["name"]))
            deps=row["owned_by"] or []
            require(isinstance(deps,list) and len(deps)<=1,"sequence ownership")
            if deps:
                d=deps[0]; require(isinstance(d,dict) and set(d)=={"type","table_oid","column_num"},"sequence dependency fields"); require(d["type"] in ("a","i"),"sequence dependency kind")
                c=self.columns.get((d["table_oid"],d["column_num"]))
                require(c is not None,"sequence ownership column")
                require(self.tables[d["table_oid"]]["owner"]==row["owner"],"owned sequence owner mismatch")
                require((c["identity"]!="")==(d["type"]=="i"),"identity/serial mismatch")
            boolval(row["cycle"]);boolval(row["acl_explicit"]);oid(row["type_oid"])
            for key in ("start","increment","maximum","minimum","cache"):
                require(type(row[key]) is int,"sequence setting")
        signatures=set()
        for row in self.funcs.values():
            self.relation(row)
            require(row["kind"]=="f","routine kind")
            allowed={expected_schema_owner(row["schema"])}
            if row["schema"]=="wokker_push_runtime": allowed.add("wokker_push_news_definer")
            require(row["owner"] in allowed,"routine owner boundary")
            if boolval(row["security_definer"]):
                require(row["owner"] in {"wokker_push_news_definer","wokker_yandex_verifier"} and boolval(row["locked_search_path"]),"unsafe security definer")
            boolval(row["locked_search_path"]);boolval(row["acl_explicit"]);boolval(row["nontrivial_modes"])
            digest(row["definition_hash"]);digest(row["config_hash"])
            safe_tag(row["identity_args"]);safe_tag(row["type_args"])
            self.function_sql(row) # validates all input types without using raw argument string
            key=(row["schema"],row["name"],row["type_args"])
            require(key not in signatures,"duplicate routine signature")
            signatures.add(key)
        for row in self.indexes.values():
            self.relation(row); t=self.tables.get(row["table_oid"])
            require(t is not None and row["schema"]==t["schema"] and row["owner"]==t["owner"],"index owner/table")
            require(boolval(row["valid"]) and boolval(row["ready"]),"invalid source index")
            boolval(row["unique"]);digest(row["definition_hash"])
            if row["constraint_oid"] is not None:
                c=self.constraints.get(oid(row["constraint_oid"]))
                require(c is not None and c["kind"] in ("p","u") and c["table_oid"]==t["oid"],"constraint index identity")
            require((row["schema"],row["name"]) not in relation_names,"duplicate index name")
            relation_names.add((row["schema"],row["name"]))
        seen=set()
        for row in self.constraints.values():
            t=self.tables.get(row["table_oid"])
            require(t is not None and row["schema"]==t["schema"],"constraint table")
            require(row["kind"] in ("c","f","p","u"),"constraint kind")
            require((row["table_oid"],ident(row["name"])) not in seen,"duplicate constraint")
            seen.add((row["table_oid"],row["name"]))
            if row["kind"]=="f": require(row["referenced_table_oid"] in self.tables,"foreign key outside scope")
            else: require(row["referenced_table_oid"]==0,"unexpected referenced table")
            boolval(row["validated"]);digest(row["definition_hash"])
        for row in self.triggers.values():
            require(row["table_oid"] in self.tables and row["function_oid"] in self.funcs and row["enabled"]=="O","trigger scope")
            ident(row["name"]);digest(row["definition_hash"])
        for row in self.policies.values():
            require(row["table_oid"] in self.tables and row["command"] in ("r","a","w","d","*"),"policy scope")
            ident(row["name"]);require(isinstance(row["roles"],list) and row["roles"] and set(row["roles"])<=FEATURES,"policy role scope")
            boolval(row["permissive"]);digest(row["using_hash"]);digest(row["check_hash"])
        for row in self.comments.values():
            # Actual source has one schema comment; unknown comment object kinds HOLD.
            require(row["classoid"]==2615 and row["objsubid"]==0 and row["objoid"] in {self.ns[n]["oid"] for n in SCHEMA_OWNERS},"unsupported comment object")
            digest(row["description_hash"])
        for row in self.defaults.values():
            require(row["schema"] in SCHEMA_OWNERS and row["object_type"] in DEFAULT_KINDS and row["owner"] in OWNERS|{"supabase_admin"},"default ACL scope")
        self.roles=keyed(m["roles"],lambda x:ident(x["name"]),"role")
        require(FEATURES|{"postgres","pg_database_owner"}<=set(self.roles)<=ROLE_NAMES,"role closure")
        for name in FEATURES:
            r=self.roles[name]
            require(not any(boolval(r[k]) for k in ("superuser","createrole","createdb","replication","bypassrls")),"feature role elevated")
            boolval(r["login"]);boolval(r["inherit"])
        # Memberships are catalog evidence only, not copied. No owner membership
        # for feature login principals is acceptable in the source.
        for r in m["memberships"]:
            require(r["role"] in ROLE_NAMES and r["member"] in ROLE_NAMES and r["grantor"] in ROLE_NAMES,"unknown membership")
            for key in ("admin_option","inherit_option","set_option"): boolval(r[key])
            # Current source has only creator postgres memberships into
            # named feature roles. Never copy those grants; any other edge is
            # an independent role redesign, including indirect escalation.
            require(r["role"] in FEATURES and r["member"]=="postgres","unexpected feature membership edge")
        self.acl=[]
        self.omitted=Counter()
        self.normalized=[]
        seen=set()
        for row in m["acl"]:
            key=tuple(row[k] for k in ("kind","object_oid","subid","grantor","grantee","privilege","grantable"))
            require(key not in seen,"duplicate ACL row");seen.add(key)
            self.validate_acl(row)
            self.acl.append(row)
        self.rules={}
        self.expected_required=set()
        self.build_toc()
    def relation(self,row):
        require(row["schema"] in SCHEMA_OWNERS,"relation schema")
        ident(row["name"])
        require(row["owner"] in OWNERS,"relation owner")
    def function_sql(self,row):
        args=[]
        require(isinstance(row["input_types"],list),"routine input types")
        for t in row["input_types"]:
            require(isinstance(t,dict) and set(t)==set("schema name type_display row_relation element_schema element_name element_row_relation".split()),"routine type metadata fields")
            schema,name=t["schema"],t["name"]
            ident(schema);ident(name)
            elem=t["element_name"]
            if elem is not None:
                es=t["element_schema"]
                require(es=="pg_catalog" and elem in PG_TYPES,"unsupported routine array element")
                require(schema=="pg_catalog" and name=="_"+elem,"array type identity")
                args.append(qualified(es,elem)+"[]")
            elif schema=="pg_catalog":
                require(name in PG_TYPES,"unsupported routine type")
                args.append(qualified(schema,name))
            else:
                rel=self.tables.get(t["row_relation"])
                require(rel is not None and rel["schema"]==schema and rel["name"]==name,"unsupported composite argument")
                args.append(qualified(schema,name))
        return qualified(row["schema"],row["name"])+"("+",".join(args)+")"
    def acl_object(self,row):
        kind=row["kind"]; obj=oid(row["object_oid"]); sub=oid(row["subid"],True)
        if kind=="schema":
            found=[x for n,x in self.ns.items() if n in SCHEMA_OWNERS and x["oid"]==obj]
            require(len(found)==1 and sub==0,"schema ACL object");return found[0]
        if kind=="table":
            require(obj in self.tables and sub==0,"table ACL object");return self.tables[obj]
        if kind=="sequence":
            require(obj in self.seqs and sub==0,"sequence ACL object");return self.seqs[obj]
        if kind=="column":
            require((obj,sub) in self.columns,"column ACL object");return self.tables[obj]
        if kind=="function":
            require(obj in self.funcs and sub==0,"function ACL object");return self.funcs[obj]
        if kind=="default":
            require(obj in self.defaults and sub==0,"default ACL object");return self.defaults[obj]
        raise Hold("unknown ACL kind")
    def validate_acl(self,row):
        kind=row["kind"]; obj=self.acl_object(row)
        require(row["owner"]==obj["owner"] and row["grantor"]==row["owner"],"non-owner ACL grant chain")
        require(row["owner"] in OWNERS or (kind=="default" and row["owner"]=="supabase_admin"),"unknown ACL owner")
        g=row["grantee"]
        require(g in ROLE_NAMES|{"PUBLIC"},"unknown ACL grantee")
        allowed=PRIVILEGES[DEFAULT_KINDS[obj["object_type"]][1]] if kind=="default" else PRIVILEGES[kind]
        require(row["privilege"] in allowed,"unknown ACL privilege")
        require(not boolval(row["grantable"]),"grant option requires separate review")
        if g==row["owner"]:
            self.omitted["implicit_owner"]+=1;return
        if g in CLOUD or (kind=="default" and row["owner"]=="supabase_admin" and g=="postgres"):
            self.omitted["provider"]+=1;return
        if g=="PUBLIC":
            self.omitted["public"]+=1;return
        if g in {"postgres","pg_database_owner"}:
            require(map_owner(g)==map_owner(row["owner"]),"unexpected legacy owner recipient")
            self.omitted["mapped_owner"]+=1;return
        require(g in FEATURES and row["owner"]!="supabase_admin","unknown normalized grantee/grantor")
        self.normalized.append(row)
    def rule(self,label,cl,obj,required=False,strip=False):
        safe_tag(label);oid(cl,True);oid(obj,True)
        key=(cl,obj,label)
        require(key not in self.rules,"ambiguous TOC expectation")
        self.rules[key]=strip
        if required:self.expected_required.add(key)
    def build_toc(self):
        for n in SCHEMA_OWNERS:
            r=self.ns[n];o=r["owner"]
            self.rule(f"SCHEMA - {n} {o}",2615,r["oid"],True)
            if r["acl_explicit"]:self.rule(f"ACL - SCHEMA {n} {o}",0,0,strip=True)
        for r in self.tables.values():
            base=f"{r['schema']} {r['name']} {r['owner']}"
            self.rule("TABLE "+base,1259,r["oid"],True)
            self.rule("TABLE DATA "+base,0,r["oid"],True)
            if r["rls"]:self.rule("ROW SECURITY "+base,0,r["oid"],True)
            if r["acl_explicit"]:self.rule(f"ACL {r['schema']} TABLE {r['name']} {r['owner']}",0,0,strip=True)
        for r in self.seqs.values():
            base=f"{r['schema']} {r['name']} {r['owner']}"
            self.rule("SEQUENCE "+base,1259,r["oid"],True)
            self.rule("SEQUENCE SET "+base,0,0,True)
            if r["owned_by"] and r["owned_by"][0]["type"]=="a":
                self.rule("SEQUENCE OWNED BY "+base,0,0,True)
            if r["acl_explicit"]:self.rule(f"ACL {r['schema']} SEQUENCE {r['name']} {r['owner']}",0,0,strip=True)
        for r in self.funcs.values():
            self.rule(f"FUNCTION {r['schema']} {r['name']}({r['type_args']}) {r['owner']}",1255,r["oid"],True)
            if r["acl_explicit"]:self.rule(f"ACL {r['schema']} FUNCTION {r['name']}({r['identity_args']}) {r['owner']}",0,0,strip=True)
        for r in self.columns.values():
            t=self.tables[r["table_oid"]]
            if r["default_oid"] is not None:
                self.rule(f"DEFAULT {t['schema']} {t['name']} {r['name']} {t['owner']}",2604,r["default_oid"])
            if r["acl_explicit"]:
                self.rule(f"ACL {t['schema']} COLUMN {t['name']}.{r['name']} {t['owner']}",0,0,strip=True)
        for r in self.constraints.values():
            t=self.tables[r["table_oid"]]
            kind={"c":"CHECK CONSTRAINT","f":"FK CONSTRAINT","p":"CONSTRAINT","u":"CONSTRAINT"}[r["kind"]]
            self.rule(f"{kind} {t['schema']} {t['name']} {r['name']} {t['owner']}",2606,r["oid"],r["kind"]!="c" or not r["validated"])
        for r in self.indexes.values():
            if r["constraint_oid"] is None:self.rule(f"INDEX {r['schema']} {r['name']} {r['owner']}",1259,r["oid"],True)
        for rows,kind,cl in ((self.triggers,"TRIGGER",2620),(self.policies,"POLICY",3256)):
            for r in rows.values():
                t=self.tables[r["table_oid"]]
                self.rule(f"{kind} {t['schema']} {t['name']} {r['name']} {t['owner']}",cl,r["oid"],True)
        for r in self.comments.values():
            n=next(n for n in SCHEMA_OWNERS if self.ns[n]["oid"]==r["objoid"])
            self.rule(f"COMMENT - SCHEMA {n} {self.ns[n]['owner']}",0,0)
        for r in self.defaults.values():
            self.rule(f"DEFAULT ACL {r['schema']} DEFAULT PRIVILEGES FOR {DEFAULT_KINDS[r['object_type']][0]} {r['owner']}",826,r["oid"],strip=True)
    def filter_toc(self,toc):
        seen_ids=set();seen=set();out=[];removed=0
        for line in toc.splitlines():
            if not line.strip() or line.startswith(";"):
                out.append(line);continue
            match=TOC_LINE.fullmatch(line)
            require(match is not None,"unknown TOC line")
            dumpid,cl,obj,label=match.groups()
            require(dumpid not in seen_ids,"duplicate TOC dump ID")
            seen_ids.add(dumpid)
            key=(int(cl),int(obj),label)
            require(key in self.rules,"unexpected TOC descriptor/OID/name/owner")
            require(key not in seen,"duplicate TOC semantic object")
            seen.add(key)
            if self.rules[key]:
                out.append(";"+line);removed+=1
            else:out.append(line)
        require(self.expected_required<=seen,"missing required TOC structure/data")
        require(removed>0,"expected explicit ACL entries absent")
        return "\n".join(out)+"\n",removed,len(seen)
    def target_guard(self):
        # The checked target name is a simple dedicated identifier, never the
        # source postgres database. Still review and run only on approved host.
        return f"""DO $wokker_target_guard$
BEGIN
 IF current_database() <> '{self.target_db}' THEN RAISE EXCEPTION 'HOLD wrong target database'; END IF;
 IF current_setting('server_version_num')::int/10000 <> 17 THEN RAISE EXCEPTION 'HOLD wrong target PostgreSQL'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_database WHERE datname=current_database()
   AND pg_get_userbyid(datdba)='wokker_app_owner' AND encoding=6
   AND datlocprovider='i' AND datlocale='en-US'
   AND datcollversion IS NOT DISTINCT FROM pg_database_collation_actual_version(oid))
 THEN RAISE EXCEPTION 'HOLD target owner/ICU precondition'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='wokker_app_owner'
   AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreaterole
   AND NOT rolcreatedb AND NOT rolreplication AND NOT rolbypassrls)
 THEN RAISE EXCEPTION 'HOLD target owner role attributes'; END IF;
 IF EXISTS (SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
   AND backend_type='client backend' AND pid<>pg_backend_pid())
 THEN RAISE EXCEPTION 'HOLD other target client connections'; END IF;
END
$wokker_target_guard$;"""
    def owner_plan(self):
        out=["-- REVIEW PLAN: fresh isolated target only; never run on source.","BEGIN;","SET LOCAL search_path=pg_catalog;",self.target_guard()]
        for n in sorted(SCHEMA_OWNERS):
            if SCHEMA_OWNERS[n]=="postgres":
                out.append(f"ALTER SCHEMA {qi(n)} OWNER TO {qi(APP_OWNER)};")
        for r in sorted(self.tables.values(),key=lambda x:(x["schema"],x["name"])):
            if r["owner"]=="postgres":
                out.append(f"ALTER TABLE {qualified(r['schema'],r['name'])} OWNER TO {qi(APP_OWNER)};")
        for r in sorted(self.seqs.values(),key=lambda x:(x["schema"],x["name"])):
            if r["owner"]=="postgres" and not r["owned_by"]:
                out.append(f"ALTER SEQUENCE {qualified(r['schema'],r['name'])} OWNER TO {qi(APP_OWNER)};")
        for r in sorted(self.funcs.values(),key=lambda x:(x["schema"],x["name"],x["type_args"])):
            if r["owner"]=="postgres":out.append(f"ALTER FUNCTION {self.function_sql(r)} OWNER TO {qi(APP_OWNER)};")
        out+=["-- Owned sequences/indexes follow ALTER TABLE; verify their owners afterwards.","COMMIT;"]
        return "\n".join(out)+"\n"
    def grant_sql(self,row):
        kind=row["kind"]; obj=self.acl_object(row)
        privilege=row["privilege"]; target=role_ident(row["grantee"])
        if kind=="default":
            k=DEFAULT_KINDS[obj["object_type"]][0]
            return f"ALTER DEFAULT PRIVILEGES FOR ROLE {role_ident(map_owner(row['grantor']))} IN SCHEMA {qi(obj['schema'])} GRANT {privilege} ON {k} TO {target};"
        if kind=="schema": dest=f"SCHEMA {qi(obj['name'])}"
        elif kind=="function":dest=f"FUNCTION {self.function_sql(obj)}"
        elif kind=="sequence":dest=f"SEQUENCE {qualified(obj['schema'],obj['name'])}"
        else:
            dest=f"TABLE {qualified(obj['schema'],obj['name'])}"
            if kind=="column":
                privilege+=f" ({qi(self.columns[(row['object_oid'],row['subid'])]['name'])})"
        return f"GRANT {privilege} ON {dest} TO {target};"
    def acl_plan(self):
        out=["-- REVIEW PLAN: new isolated target only, after owner mapping; never source.","BEGIN;","SET LOCAL search_path=pg_catalog;",self.target_guard()]
        for n in sorted(SCHEMA_OWNERS):
            out.append(f"REVOKE ALL ON SCHEMA {qi(n)} FROM PUBLIC;")
            for kind in ("TABLES","SEQUENCES","FUNCTIONS"):
                out.append(f"REVOKE ALL ON ALL {kind} IN SCHEMA {qi(n)} FROM PUBLIC;")
        for role in sorted({map_owner(x) for x in OWNERS}):
            out.append(f"ALTER DEFAULT PRIVILEGES FOR ROLE {role_ident(role)} REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;")
        # No grant-option chains. Execute each grant as its mapped owner only.
        for row in sorted(self.normalized,key=lambda x:(x["grantor"],x["kind"],x["object_oid"],x["subid"],x["grantee"],x["privilege"])):
            out.append(f"SET LOCAL ROLE {role_ident(map_owner(row['grantor']))};")
            out.append(self.grant_sql(row))
            out.append("RESET ROLE;")
        out+=["-- New legacy runtime grants require separately reviewed application dependencies.","COMMIT;"]
        return "\n".join(out)+"\n"

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--manifest",required=True)
    parser.add_argument("--manifest-sha256",required=True)
    parser.add_argument("--toc",required=True)
    parser.add_argument("--toc-sha256",required=True)
    parser.add_argument("--counts",required=True,help="approved JSON counts, keys tables,seqs,funcs,indexes,constraints,triggers,policies")
    parser.add_argument("--target-db",required=True,help="new disposable wokker_restore_* database only")
    parser.add_argument("--output",required=True,help="new private directory for REVIEW PLAN only")
    args=parser.parse_args()
    mb=read_regular(args.manifest);tb=read_regular(args.toc)
    mh=hashlib.sha256(mb).hexdigest();th=hashlib.sha256(tb).hexdigest()
    require(digest(args.manifest_sha256)==mh and digest(args.toc_sha256)==th,"input digest mismatch")
    m=json.loads(mb.decode("utf-8"),object_pairs_hook=no_dupes)
    expected=json.loads(args.counts,object_pairs_hook=no_dupes)
    require(isinstance(expected,dict) and all(type(x) is int and x>=0 for x in expected.values()),"approved count format")
    p=Plan(m,expected,args.target_db)
    filtered,removed,entries=p.filter_toc(tb.decode("utf-8"))
    owner=p.owner_plan();acl=p.acl_plan()
    out=Path(args.output)
    require(not out.exists() and not out.is_symlink(),"output exists")
    # Reject symlinked destination components. No files are created before all
    # input validation and review plans have completed.
    require(out.parent.resolve()==out.parent.absolute(),"output parent symlink")
    os.mkdir(out,0o700)
    products={"restore.toc":filtered,"owner.review.sql":owner,"acl.review.sql":acl}
    summary={"manifest_sha256":mh,"toc_sha256":th,"counts":p.counts,"toc_entries":entries,
             "filtered_acl_records":removed,"named_grants":len(p.normalized),"omitted":dict(p.omitted),
             "target_db":p.target_db,"review_only":True,"runtime_grant_review_required":True}
    products["summary.json"]=json.dumps(summary,indent=2,sort_keys=True)+"\n"
    for name,value in products.items():
        fd=os.open(out/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600)
        with os.fdopen(fd,"w",encoding="utf-8",newline="\n") as f:f.write(value)
    print("PASS offline catalog/TOC review plan",json.dumps(summary,sort_keys=True))
if __name__=="__main__":
    try:main()
    except (Hold,ValueError,TypeError,KeyError,OSError) as exc:
        # Fixed guard labels only. Never print raw manifest/TOC/SQL or rows.
        print("HOLD",str(exc) if isinstance(exc,Hold) else "invalid input or output",file=sys.stderr)
        raise SystemExit(2)
