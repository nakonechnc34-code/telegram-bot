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
ALTER TABLE public.control_checks ADD COLUMN guest_evidence_revision bigint NOT NULL DEFAULT 0, ADD COLUMN guest_evidence_reviewed_revision bigint, ADD COLUMN guest_evidence_reviewed_at timestamptz;
CREATE TABLE public.control_email_settings(id smallint PRIMARY KEY,enabled boolean,resubmit boolean,rules jsonb);
INSERT INTO public.control_email_settings VALUES (1,true,true,'[{"email":"private-ci@example.invalid","category":"all","scope":"all"}]');
CREATE TABLE public.control_check_photos(check_id bigint,question_key text,content bytea);
CREATE TABLE public.users(private_payload text);
INSERT INTO public.restaurants VALUES ('a','A',1,'open'),('b','B',2,'closed'),('office','Office',1,'open'),('c','Офис',1,'open');
INSERT INTO public.control_template_versions VALUES (1,'{"category":"audit","title":"Test"}'),(2,'{"category":"mystery_guest"}'),(3,'{"category":"unknown"}');
INSERT INTO public.control_checks(id,restaurant_key,version_id,guest_id,self_started_by,rework_by,due_at,completed_at,report_state,score,answers) VALUES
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
# Execute ONLY four reviewed function definitions directly from real pinned migrations.
python - <<'PY' | q
from pathlib import Path
import re
for file,name in (
 ("030_control_email.sql","control_email_recipients"),
 ("025_control_immediate_evidence.sql","control_guest_evidence_public"),
 ("066_mobile_medbook_flagged_specialist.sql","wokker_medbook_flagged_policy_v1"),
 ("064_mobile_medbook_grants.sql","wokker_specialist_position"),
):
 text=(Path("database")/file).read_text()
 print(re.search(r"CREATE OR REPLACE FUNCTION "+name+r"\([\s\S]*?AS \$\$[\s\S]*?\$\$;",text).group(0))
PY
q -c "CREATE FUNCTION public.probe_trigger() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END'"
canonical=$(q -c 'SET search_path=pg_catalog' -c "SELECT proname,encode(sha256(convert_to(pg_get_functiondef(oid),'UTF8')),'hex') FROM pg_proc WHERE proname IN ('control_email_recipients','control_guest_evidence_public','wokker_medbook_flagged_policy_v1','wokker_specialist_position') ORDER BY proname")
printf '%s\n' "$canonical"
test "$canonical" = 'control_email_recipients|4737b97131dd64d7eabbdf471420b1ab4587fc1c9836fd58477e7987877b71e4
control_guest_evidence_public|163a6b9ac06039adc00daa89ccffaed43ad22c6eaeb4c4355f812f4f6b458db2
wokker_medbook_flagged_policy_v1|fe82dacaff841ffcca17c24377f5647022b629dd17d1a778812c43135d0b65f2
wokker_specialist_position|e3b57c7c852377d9764648f45bc9f5f136055f213f41937d8f66ffa93bfe2dc7'
receipt() { q -c 'SET search_path=pg_catalog' -f "$p/employee_control_public_usage_exact_callable_receipt.sql"; }
line=$(receipt)
test "$(cut -d'|' -f1 <<< "$line")" = t
test "$(cut -d'|' -f4 <<< "$line")" = 4
digest=$(cut -d'|' -f6 <<< "$line")
test "${#digest}" = 64
db_oid=$(q -c "SELECT oid FROM pg_database WHERE datname=current_database()")
sysid=$(q -c 'SELECT system_identifier FROM pg_control_system()')
apply() {
 q -v control_apply=CONTROL_EXACT_FOUR_CALLABLES_EXCEPTION_APPROVED -v expected_db_oid="$db_oid" -v expected_sysid="$sysid" -v expected_public_digest="$1" -f "$p/employee_control_public_usage_exact_callable_provision_off.sql"
}
if apply "$(printf '0%.0s' {1..64})"; then echo Unexpected digest bypass; exit 1; fi
q -c "CREATE FUNCTION public.unsafe_probe() RETURNS int LANGUAGE sql SECURITY DEFINER STABLE AS 'SELECT 1'"
test "$(receipt | cut -d'|' -f1)" = f
if apply "$digest"; then echo Unexpected security definer bypass; exit 1; fi
q -c 'DROP FUNCTION public.unsafe_probe()'
q -c "CREATE FUNCTION public.unreviewed_stable() RETURNS int LANGUAGE sql STABLE AS 'SELECT 1'"
test "$(receipt | cut -d'|' -f1)" = f
if apply "$(receipt | cut -d'|' -f6)"; then echo Unexpected unreviewed callable bypass; exit 1; fi
q -c 'DROP FUNCTION public.unreviewed_stable()'
test "$(receipt | cut -d'|' -f6)" = "$digest"
test "$(q -c "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'wokker_control_read%'")" = 0
apply "$digest"
test "$(q -c "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'wokker_control_read%' AND NOT rolcanlogin AND NOT rolsuper")" = 2
postverify=$(q -f "$p/employee_control_public_usage_exact_callable_postverify.sql")
printf '%s\n' "$postverify"
test "$(cut -d'|' -f1-7 <<< "$postverify")" = 'CONTROL_NOLOGIN_CATALOG_OK_HOLD_RUNTIME|t|t|t|t|t|t'
test "$(cut -d'|' -f8 <<< "$postverify" | wc -c)" = 65
q -c "ALTER ROLE wokker_control_read LOGIN PASSWORD 'ci-reader-only'"
test "$(q -f "$p/employee_control_public_usage_exact_callable_postverify.sql" | cut -d'|' -f1)" = HOLD_CONTROL_POSTPROVISION_ACL
r() { PGUSER=wokker_control_read PGPASSWORD=ci-reader-only q "$@"; }
test "$(r -c "SELECT has_schema_privilege(current_user,'public','USAGE') AND NOT has_schema_privilege(current_user,'public','CREATE')")" = t
test "$(r -c 'SELECT id FROM control_checks')" = 1
test "$(r -c 'SELECT check_id FROM control_check_photos')" = 1
test "$(r -c 'SELECT key FROM restaurants')" = a
test "$(r -c 'SELECT id FROM control_template_versions')" = 1
test "$(r -c 'SELECT public.wokker_medbook_flagged_policy_v1()')" = t
test "$(r -c "SELECT public.wokker_specialist_position('  Специалист  по стандартам ')")" = t
# Both sensitive SQL INVOKER helpers cannot read raw tables under public search path.
email_fn="public.control_email_recipients(jsonb_populate_record(NULL::public.control_checks,'{\"restaurant_key\":\"a\",\"version_id\":1}'),false)"
guest_fn="public.control_guest_evidence_public(jsonb_populate_record(NULL::public.control_checks,'{\"version_id\":2}'))"
# Positive privileged fixture proves a real secret-like row would be returned.
test "$(q -c "SELECT $email_fn")" = private-ci@example.invalid
test "$(q -c "SELECT $guest_fn")" = f
for fn in "$email_fn" "$guest_fn"; do
 if r -c 'SET default_transaction_read_only=off' -c 'SET search_path=public,pg_catalog' -c "SELECT $fn"; then echo Unexpected raw helper access; exit 1; fi
done
# Default private search path does not contain email settings. Guest helper sees
# only ordinary template view; neither ordinary nor hidden fixture IDs leak data
# from the supplied composite, both return identical deterministic results.
if r -c "SELECT $email_fn"; then echo Unexpected email helper access; exit 1; fi
test "$(r -c "SELECT public.control_guest_evidence_public(jsonb_populate_record(NULL::public.control_checks,'{\"version_id\":1}')), public.control_guest_evidence_public(jsonb_populate_record(NULL::public.control_checks,'{\"version_id\":2}'))")" = 't|t'
for sql in 'SELECT * FROM public.control_checks' 'SELECT * FROM public.users' 'SELECT content FROM control_check_photos' 'UPDATE control_checks SET score=0' 'CREATE TEMP TABLE forbidden(i int)' 'SET ROLE wokker_control_read_owner' 'CREATE TABLE public.forbidden (i int)' 'CREATE TABLE wokker_control_read_views.forbidden (i int)'; do
 if r -c "SET default_transaction_read_only=off" -c "$sql"; then echo Unexpected allowed read/write; exit 1; fi
done
export CONTROL_CI_DIGEST="$digest" CONTROL_CI_DB_OID="$db_oid"
python "$p/employee_control_public_usage_exact_callable_ci.py"
echo CONTROL_EXACT_FOUR_CALLABLE_SOURCE_AND_ACL_OK
