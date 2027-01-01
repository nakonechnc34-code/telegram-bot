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
INSERT INTO public.control_template_versions VALUES (1,'{"category":"audit","title":"Test"}'),(2,'{"category":"mystery_guest"}'),(3,'{"category":"unknown"}');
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
# Only disposable CI. Actual observed target already has TEMP denied.
q -c 'REVOKE TEMPORARY,CREATE ON DATABASE control_projection_ci FROM PUBLIC;'
q <<'SQL'
CREATE FUNCTION public.reviewed_probe() RETURNS int LANGUAGE sql STABLE AS 'SELECT 1';
CREATE FUNCTION public.probe_trigger() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END';
SQL
receipt() { q -c 'SET search_path=pg_catalog' -f "$p/employee_control_public_usage_receipt.sql"; }
line=$(receipt)
test "$(cut -d'|' -f1 <<< "$line")" = t
test "$(cut -d'|' -f4 <<< "$line")" = 1
digest=$(cut -d'|' -f6 <<< "$line")
test "${#digest}" = 64
db_oid=$(q -c "SELECT oid FROM pg_database WHERE datname=current_database()")
sysid=$(q -c 'SELECT system_identifier FROM pg_control_system()')
apply() {
 q -v control_apply=CONTROL_PUBLIC_USAGE_EXCEPTION_APPROVED -v expected_db_oid="$db_oid" -v expected_sysid="$sysid" -v expected_public_digest="$1" -f "$p/employee_control_public_usage_provision_off.sql"
}
if apply "$(printf '0%.0s' {1..64})"; then echo Unexpected digest bypass; exit 1; fi
q -c "CREATE FUNCTION public.unsafe_probe() RETURNS int LANGUAGE sql SECURITY DEFINER STABLE AS 'SELECT 1'"
test "$(receipt | cut -d'|' -f1)" = f
if apply "$digest"; then echo Unexpected security definer bypass; exit 1; fi
q -c 'DROP FUNCTION public.unsafe_probe()'
test "$(receipt | cut -d'|' -f6)" = "$digest"
test "$(q -c "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'wokker_control_read%'")" = 0
apply "$digest"
test "$(q -c "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'wokker_control_read%' AND NOT rolcanlogin AND NOT rolsuper")" = 2
q -c "ALTER ROLE wokker_control_read LOGIN PASSWORD 'ci-reader-only'"
r() { PGUSER=wokker_control_read PGPASSWORD=ci-reader-only q "$@"; }
test "$(r -c "SELECT has_schema_privilege(current_user,'public','USAGE') AND NOT has_schema_privilege(current_user,'public','CREATE')")" = t
test "$(r -c 'SELECT id FROM control_checks')" = 1
test "$(r -c 'SELECT check_id FROM control_check_photos')" = 1
test "$(r -c 'SELECT key FROM restaurants')" = a
test "$(r -c 'SELECT id FROM control_template_versions')" = 1
test "$(r -c 'SELECT public.reviewed_probe()')" = 1
for sql in 'SELECT * FROM public.control_checks' 'SELECT * FROM public.users' 'SELECT content FROM control_check_photos' 'UPDATE control_checks SET score=0' 'CREATE TEMP TABLE forbidden(i int)' 'SET ROLE wokker_control_read_owner' 'CREATE TABLE public.forbidden (i int)' 'CREATE TABLE wokker_control_read_views.forbidden (i int)'; do
 if r -c "SET default_transaction_read_only=off" -c "$sql"; then echo Unexpected allowed read/write; exit 1; fi
done
export CONTROL_CI_DIGEST="$digest" CONTROL_CI_DB_OID="$db_oid"
python "$p/employee_control_public_usage_ci.py"
echo CONTROL_PUBLIC_USAGE_EXACT_REVIEWED_EXCEPTION_OK
