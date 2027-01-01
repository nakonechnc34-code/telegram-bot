"""Exact additive native employee Sales directory peer; root operator only.
No auth/session/ACL changes. Separate approval and reversible own-role DDL.
"""
from pathlib import Path
import re
import json
ROLE="wokker_native_employee_sales_directory"
MAP="wokker_employee_sales_directory"
ACCOUNT="wokker-portal-staff"
UID=19002
COLS="key,name,force_status,territory_manager_id"
PREFIX=("# WOKKER private employee Sales directory peer only\nlocal postgres "+ROLE+" peer map="+MAP+"\nlocal all "+ROLE+" reject\nhost all "+ROLE+" 0.0.0.0/0 reject\nhost all "+ROLE+" ::/0 reject\n").encode()
SUFFIX=("\n# WOKKER private employee Sales directory peer only\n"+MAP+" "+ACCOUNT+" "+ROLE+"\n").encode()
def need(x):
    if not x:raise RuntimeError("HOLD")
def pin(x):need(type(x)is str and re.fullmatch(r"[a-f0-9]{64}",x) and x!="0"*64);return x
def candidate(p,hba,ident):
    need(hba.startswith(p.HBA_PREFIX) and ROLE.encode() not in hba+ident and MAP.encode() not in hba+ident)
    return p.HBA_PREFIX+PREFIX+hba[len(p.HBA_PREFIX):],ident+SUFFIX
def exists(p):return p.pg("SELECT count(*) FROM pg_roles WHERE rolname='"+ROLE+"';")=="1"
def create_sql(plan_pin):
    return ("BEGIN; CREATE ROLE "+ROLE+" NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0; "
      "COMMENT ON ROLE "+ROLE+" IS 'WOKKER_SALES_ROLE_PLAN:"+pin(plan_pin)+"'; GRANT CONNECT ON DATABASE postgres TO "+ROLE+"; "
      "GRANT USAGE ON SCHEMA public TO "+ROLE+"; GRANT SELECT("+COLS+") ON public.restaurants TO "+ROLE+"; "
      "ALTER ROLE "+ROLE+" SET default_transaction_read_only=on; COMMIT;")
def verify_role(p,plan_pin,active):
    check="rolcanlogin AND rolconnlimit=2" if active else "NOT rolcanlogin AND rolconnlimit=0"
    need(p.pg("SELECT (NOT(rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) AND rolpassword IS NULL AND "+check+
      " AND shobj_description(oid,'pg_authid')='WOKKER_SALES_ROLE_PLAN:"+pin(plan_pin)+"') FROM pg_authid WHERE rolname='"+ROLE+"';")=="t")
    need(p.pg("SELECT rolconfig=ARRAY[\'default_transaction_read_only=on\'] FROM pg_roles WHERE rolname=\'"+ROLE+"\';")=="t")
    need(p.pg("SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member OR r.oid=m.roleid WHERE r.rolname='"+ROLE+"';")=="0")
    role="'"+ROLE+"'"
    need(p.pg("SELECT NOT has_database_privilege("+role+",current_database(),'CREATE,TEMP') AND NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND has_schema_privilege("+role+",n.oid,'CREATE')) AND NOT EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND f.prosecdef AND has_schema_privilege("+role+",n.oid,'USAGE') AND has_function_privilege("+role+",f.oid,'EXECUTE')) AND NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND CASE WHEN c.relkind='S' THEN has_sequence_privilege("+role+",c.oid,'USAGE,SELECT,UPDATE') ELSE false END);")=="t")
    q="SELECT n.nspname||'.'||c.relname||'.'||a.attname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN has_column_privilege("+role+",c.oid,a.attnum,'SELECT') ELSE false END ORDER BY 1;"
    need(p.pg(q).splitlines()==["public.restaurants."+x for x in sorted(COLS.split(","))])
    q="SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN (has_table_privilege("+role+",c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege("+role+",c.oid,'INSERT,UPDATE,REFERENCES')) ELSE false END;"
    need(p.pg(q)=="0")
def verify_map(p):
    p.verify_map()
    q="SELECT type||'|'||array_to_string(database,',')||'|'||array_to_string(user_name,',')||'|'||auth_method||'|'||coalesce(array_to_string(options,','),'') FROM pg_hba_file_rules ORDER BY rule_number OFFSET 4 LIMIT 4;"
    need(p.pg(q).splitlines()==["local|postgres|"+ROLE+"|peer|map="+MAP,"local|all|"+ROLE+"|reject|","host|all|"+ROLE+"|reject|","host|all|"+ROLE+"|reject|"])
    need(p.pg("SELECT sys_name||'|'||pg_username FROM pg_ident_file_mappings WHERE map_name='"+MAP+"' ORDER BY map_number;")==ACCOUNT+"|"+ROLE)
def apply(p,plan_pin,hba,ident):
    need(not exists(p) and p.account()=="EXISTING_LOCKED_ACCOUNT")
    hb,hs=p.config(p.HBA);ib,its=p.config(p.IDENT);need((hb,ib)==(hba,ident))
    newh,newi=candidate(p,hba,ident)
    p.pg(create_sql(plan_pin));verify_role(p,plan_pin,False)
    p.atomic(p.IDENT,ib,newi,its);p.atomic(p.HBA,hb,newh,hs);p.reload();verify_map(p)
    p.pg("ALTER ROLE "+ROLE+" LOGIN CONNECTION LIMIT 2;");verify_role(p,plan_pin,True)
def rollback(p,plan_pin,hba,ident):
    # Only role created by this exact transaction/plan can be removed.
    if exists(p):
        need(p.pg("SELECT shobj_description(oid,'pg_authid') FROM pg_authid WHERE rolname='"+ROLE+"';")=="WOKKER_SALES_ROLE_PLAN:"+pin(plan_pin))
        need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename='"+ROLE+"';")=="0")
        p.pg("ALTER ROLE "+ROLE+" NOLOGIN CONNECTION LIMIT 0;")
    newh,newi=candidate(p,hba,ident)
    hb,hs=p.config(p.HBA);ib,its=p.config(p.IDENT)
    need(hb in (hba,newh) and ib in (ident,newi))
    if hb!=hba:p.atomic(p.HBA,newh,hba,hs)
    if ib!=ident:p.atomic(p.IDENT,newi,ident,its)
    p.reload();p.verify_map()
    if exists(p):
        verify_role(p,plan_pin,False)
        p.pg("BEGIN; REVOKE SELECT("+COLS+") ON public.restaurants FROM "+ROLE+"; REVOKE USAGE ON SCHEMA public FROM "+ROLE+"; REVOKE CONNECT ON DATABASE postgres FROM "+ROLE+"; DROP ROLE "+ROLE+"; COMMIT;")
    need(not exists(p) and p.config(p.HBA)[0]==hba and p.config(p.IDENT)[0]==ident)
