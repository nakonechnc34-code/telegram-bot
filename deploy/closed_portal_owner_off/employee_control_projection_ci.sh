#!/usr/bin/env bash
set -euo pipefail
test "${CI:-}" = true
test "$PGDATABASE" = control_projection_ci
p=deploy/closed_portal_owner_off
q() { psql -XqAt -v ON_ERROR_STOP=1 "$@"; }
q <<'SQL'
CREATE TABLE public.restaurants(key text PRIMARY KEY,name text NOT NULL,territory_manager_id bigint,force_status text);
CREATE TABLE public.control_template_versions(id bigint PRIMARY KEY,definition jsonb NOT NULL);
CREATE TABLE public.control_checks(id bigint PRIMARY KEY,restaurant_key text NOT NULL,version_id bigint NOT NULL,guest_id bigint,self_started_by bigint,rework_by bigint,due_at timestamptz NOT NULL,completed_at timestamptz,report_state text NOT NULL,score numeric(5,2),answers jsonb);
CREATE TABLE public.control_check_photos(check_id bigint,question_key text,content bytea);
CREATE TABLE public.users(private_payload text);
INSERT INTO public.restaurants VALUES ('a','A',1,'open'),('b','B',2,'closed'),('office','Office',1,'open'),('c','Офис',1,'open');
INSERT INTO public.control_template_versions VALUES (1,'{"category":"audit"}'),(2,'{"category":"mystery_guest"}'),(3,'{"category":"unknown"}');
INSERT INTO public.control_checks VALUES
 (1,'a',1,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (2,'a',2,1,NULL,NULL,now(),now(),'active',100,'{}'),
 (3,'b',1,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (4,'office',1,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (5,'c',1,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (6,'a',3,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (7,'a',1,5,NULL,NULL,now(),now(),'active',100,'{}');
INSERT INTO public.control_check_photos SELECT id,'0:0','abcd'::bytea FROM public.control_checks;
SQL
test "$(q -f "$p/employee_control_projection_catalog.sql" | cut -d'|' -f1)" = HOLD_PUBLIC_INHERITANCE
db_oid=$(q -c "SELECT oid FROM pg_database WHERE datname=current_database()")
sysid=$(q -c 'SELECT system_identifier FROM pg_control_system()')
apply() {
 q -v control_apply=CONTROL_ROLE_PROVISION_APPROVED -v expected_db_oid="$db_oid" -v expected_sysid="$sysid" -f "$p/employee_control_projection_provision.sql"
}
if apply; then echo Unexpected PUBLIC grant bypass; exit 1; fi
test "$(q -c "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'wokker_control_read%'")" = 0
# Lab-only ACL hardening, NEVER in provision source.
q -c 'REVOKE USAGE,CREATE ON SCHEMA public FROM PUBLIC; REVOKE TEMPORARY,CREATE ON DATABASE control_projection_ci FROM PUBLIC;'
q -c 'ALTER TABLE public.control_checks ENABLE ROW LEVEL SECURITY'
test "$(q -f "$p/employee_control_projection_catalog.sql" | cut -d'|' -f1)" = HOLD_SOURCE_SHAPE
if apply; then echo Unexpected RLS bypass; exit 1; fi
q -c 'ALTER TABLE public.control_checks DISABLE ROW LEVEL SECURITY'
test "$(q -f "$p/employee_control_projection_catalog.sql" | cut -d'|' -f1)" = CONTROL_PROVISION_SHAPE_OK
apply
test "$(q -c "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'wokker_control_read%' AND NOT rolcanlogin AND NOT rolsuper")" = 2
if apply; then echo Unexpected duplicate; exit 1; fi
test "$(q -c "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'wokker_control_read%'")" = 2
# Disposable CI only, distinct real login. Production operator must independently verify peer HBA.
q -c "ALTER ROLE wokker_control_read LOGIN PASSWORD 'ci-reader-only'"
test "$(q -f "$p/employee_control_role_preflight.sql" | cut -d'|' -f1)" = CONTROL_CATALOG_SHAPE_ONLY_HOLD_LIVE_ROLE_AND_VIEW_PREDICATES
r() { PGUSER=wokker_control_read PGPASSWORD=ci-reader-only q "$@"; }
test "$(r -c 'SELECT id FROM control_checks')" = 1
test "$(r -c 'SELECT check_id FROM control_check_photos')" = 1
test "$(r -c 'SELECT key FROM restaurants')" = a
test "$(r -c 'SELECT id FROM control_template_versions')" = 1
test "$(r -c 'SHOW default_transaction_read_only')" = on
for sql in 'SELECT * FROM public.control_checks' 'SELECT * FROM public.users' 'SELECT content FROM control_check_photos' 'UPDATE control_checks SET score=0' 'CREATE TEMP TABLE forbidden(i int)' 'SET ROLE wokker_control_read_owner' 'CREATE TABLE wokker_control_read_views.forbidden (i int)'; do
 if r -c "SET default_transaction_read_only=off" -c "$sql"; then echo Unexpected allowed read/write; exit 1; fi
done
echo CONTROL_EXACT_PROJECTION_CATALOG_ROLES_AND_PREDICATES_OK
