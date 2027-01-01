#!/usr/bin/env bash
set -euo pipefail
test "${CI:-}" = true
image='postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57'
docker pull "$image"
c=$(docker run -d --network none --tmpfs=/mnt/wokker-db-secure:rw,nosuid,nodev,size=512m --entrypoint sh "$image" -ec 'mkdir -p /mnt/wokker-db-secure/pgdata /mnt/wokker-db-secure/socket; chown -R postgres:postgres /mnt/wokker-db-secure; chmod 700 /mnt/wokker-db-secure/pgdata; gosu postgres initdb -D /mnt/wokker-db-secure/pgdata -U postgres --auth-local=trust --auth-host=reject >/dev/null; exec gosu postgres postgres -D /mnt/wokker-db-secure/pgdata -c port=55432 -c listen_addresses= -c unix_socket_directories=/mnt/wokker-db-secure/socket')
trap 'docker rm -f -v "$c" >/dev/null' EXIT
for i in $(seq 1 60); do
  if docker exec "$c" pg_isready -q -h /mnt/wokker-db-secure/socket -p 55432 -U postgres; then break; fi
  sleep 1
done
pg() { docker exec -i "$c" psql -X -qAt -v ON_ERROR_STOP=1 -h /mnt/wokker-db-secure/socket -p 55432 -U postgres -d postgres "$@"; }
pg <<'SQL'
CREATE TABLE public.academy_courses(id bigint PRIMARY KEY);
CREATE TABLE public.academy_test_results(id bigint PRIMARY KEY);
CREATE TABLE public.control_acknowledgements(id bigint PRIMARY KEY);
CREATE TABLE public.control_check_drafts(id bigint PRIMARY KEY);
CREATE TABLE public.control_check_photos(id bigint PRIMARY KEY);
CREATE TABLE public.control_check_receipts(id bigint PRIMARY KEY);
CREATE TABLE public.control_checks(id bigint PRIMARY KEY);
CREATE TABLE public.control_document_versions(id bigint PRIMARY KEY);
CREATE TABLE public.control_documents(id bigint PRIMARY KEY);
CREATE TABLE public.control_draft_receipts(id bigint PRIMARY KEY);
CREATE TABLE public.control_equipment(id bigint PRIMARY KEY);
CREATE TABLE public.control_guest_identity_history(id bigint PRIMARY KEY);
CREATE TABLE public.control_notifications(id bigint PRIMARY KEY);
CREATE TABLE public.control_readings(id bigint PRIMARY KEY);
CREATE TABLE public.control_receipt_deletions(id bigint PRIMARY KEY);
CREATE TABLE public.control_receipt_uploads(id bigint PRIMARY KEY);
CREATE TABLE public.control_report_version_photos(id bigint PRIMARY KEY);
CREATE TABLE public.control_report_versions(id bigint PRIMARY KEY);
CREATE TABLE public.control_schedules(id bigint PRIMARY KEY);
CREATE TABLE public.control_sessions(id bigint PRIMARY KEY);
CREATE TABLE public.control_task_history(id bigint PRIMARY KEY);
CREATE TABLE public.control_task_photos(id bigint PRIMARY KEY);
CREATE TABLE public.control_tasks(id bigint PRIMARY KEY);
CREATE TABLE public.control_template_versions(id bigint PRIMARY KEY);
CREATE TABLE public.control_templates(id bigint PRIMARY KEY);
CREATE TABLE public.restaurants(id bigint PRIMARY KEY);
CREATE TABLE public.users(id bigint PRIMARY KEY);
CREATE TABLE public.control_email_outbox(id bigint PRIMARY KEY);
CREATE TABLE public.control_email_settings(id bigint PRIMARY KEY);
ALTER TABLE public.users ADD COLUMN password_hash text;
INSERT INTO public.users VALUES (1,'DO_NOT_READ_FIXTURE_SECRET');
ALTER TABLE public.control_checks ENABLE ROW LEVEL SECURITY;
CREATE POLICY fixture_scope ON public.control_checks USING(false);
SQL
sys=$(pg -c 'SELECT system_identifier FROM pg_control_system()')
oid=$(pg -c "SELECT oid FROM pg_database WHERE datname=current_database()")
probe() { pg -v expected_database_oid="$oid" -v expected_system_identifier="$sys" -f - < deploy/control_full_off/full_schema_catalog_off.sql; }
probe >/tmp/control-schema-a.json
pg -c 'ALTER TABLE public.control_checks ADD COLUMN fixture_drift text'
probe >/tmp/control-schema-b.json
pg -c 'DROP TABLE public.control_email_settings'
probe >/tmp/control-schema-c.json
python - <<'PY'
import json
a,b,c=[json.load(open('/tmp/control-schema-'+x+'.json')) for x in 'abc']
assert a['identity_ok'] is True and a['expected_relations']==a['found_relations']==29 and a['policies']==1
assert all(x['activation_allowed'] is False and x['business_rows_read']==0 for x in (a,b,c))
assert a['catalog_digest']!=b['catalog_digest'] and b['total_columns']==a['total_columns']+1
assert c['found_relations']==28 and c['missing_relations']==['control_email_settings']
assert all('DO_NOT_READ_FIXTURE_SECRET' not in open('/tmp/control-schema-'+x+'.json').read() for x in 'abc')
assert c['catalog_digest']!=b['catalog_digest']
print('CONTROL_FULL_SCHEMA_METADATA_ONLY_PG17_DRIFT_MISSING_OK')
PY
