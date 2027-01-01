#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
p=deploy/closed_portal_owner_off
PY=$(command -v python)
sudo mkdir -p /mnt/wokker-db-secure/socket
sudo chmod 755 /mnt/wokker-db-secure
image='postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57'
docker pull "$image"
c=$(docker run -d --network none --tmpfs=/tmp/pg:rw,nosuid,nodev,size=512m --mount type=bind,src=/mnt/wokker-db-secure/socket,dst=/mnt/wokker-db-secure/socket --entrypoint sh "$image" -ec 'chown postgres:postgres /tmp/pg /mnt/wokker-db-secure/socket; chmod 700 /tmp/pg /mnt/wokker-db-secure/socket; gosu postgres initdb -D /tmp/pg -U postgres --auth-local=trust --auth-host=reject >/dev/null; exec gosu postgres postgres -D /tmp/pg -c port=55432 -c listen_addresses= -c unix_socket_directories=/mnt/wokker-db-secure/socket')
trap 'docker rm -f -v "$c" >/dev/null' EXIT
for i in $(seq 1 60); do
 if docker exec "$c" pg_isready -q -h /mnt/wokker-db-secure/socket -p 55432 -U postgres; then break; fi
 sleep 1
done
q() { docker exec -i "$c" psql -X -qAt -v ON_ERROR_STOP=1 -h /mnt/wokker-db-secure/socket -p 55432 -U postgres -d postgres "$@"; }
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
INSERT INTO public.control_template_versions VALUES (1,'{"category":"audit","title":"Test","sections":[{"title":"Section","questions":[{"text":"Question","type":"yes_no_na","weight":5,"required":true,"photo_required":true}]}]}'),(2,'{"category":"mystery_guest"}'),(3,'{"category":"unknown"}');
INSERT INTO public.control_checks(id,restaurant_key,version_id,guest_id,self_started_by,rework_by,due_at,completed_at,report_state,score,answers) VALUES
 (1,'a',1,NULL,NULL,NULL,now(),now(),'active',100,'{"0:0":{"value":"yes"}}'),
 (2,'a',2,1,NULL,NULL,now(),now(),'active',100,'{}'),
 (3,'b',1,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (4,'office',1,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (5,'c',1,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (6,'a',3,NULL,NULL,NULL,now(),now(),'active',100,'{}'),
 (7,'a',1,5,NULL,NULL,now(),now(),'active',100,'{}');
INSERT INTO public.control_check_photos SELECT id,'0:0','abcd'::bytea FROM public.control_checks;
SQL

q -c 'REVOKE TEMPORARY,CREATE ON DATABASE postgres FROM PUBLIC;'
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
for i in $(seq 1 12); do
 q -c "CREATE FUNCTION public.probe_trigger_$i() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END'"
done
receipt() { q -c 'SET search_path=pg_catalog' -f - < "$p/employee_control_public_usage_exact_callable_receipt.sql"; }
line=$(receipt)
test "$(cut -d'|' -f1 <<< "$line")" = t
digest=$(cut -d'|' -f6 <<< "$line")
oid=$(q -c "SELECT oid FROM pg_database WHERE datname=current_database()")
sysid=$(q -c 'SELECT system_identifier FROM pg_control_system()')
q -v control_apply=CONTROL_EXACT_FOUR_CALLABLES_EXCEPTION_APPROVED -v expected_db_oid="$oid" -v expected_sysid="$sysid" -v expected_public_digest="$digest" -f - < "$p/employee_control_public_usage_exact_callable_provision_off.sql"
post=$(q -f - < "$p/employee_control_public_usage_exact_callable_postverify.sql")
test "$(cut -d'|' -f1-7 <<< "$post")" = 'CONTROL_NOLOGIN_CATALOG_OK_HOLD_RUNTIME|t|t|t|t|t|t'
view=$(cut -d'|' -f8 <<< "$post")
test "$view" = a96fb47c17b655c6f9d0b6012f1e5e26c916a8625565f456037faa26fb7f1e8e
sudo env GITHUB_ACTIONS=true RUNNER_ENVIRONMENT=github-hosted "$PY" "$p/test_control_peer_shadow_runtime.py" "$c" "$oid" "$sysid" "$digest" "$view" "$PY"
