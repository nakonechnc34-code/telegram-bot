#!/usr/bin/env bash
# GitHub CI only. No deployment DSN, hosting account or real credentials accepted.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && $# == 1 && "$1" =~ ^[0-9a-f]{12,64}$ ]]
service="$1"
source_db=wokker_rehearsal_synthetic
restored_db=wokker_rehearsal_restored
stage=$(mktemp -d)
cleanup() {
  docker exec "$service" dropdb -U ci --if-exists "$restored_db" >/dev/null 2>&1 || true
  docker exec "$service" dropdb -U ci --if-exists "$source_db" >/dev/null 2>&1 || true
  rm -rf "$stage"
}
docker exec "$service" createdb -U ci "$source_db"
trap cleanup EXIT
sql() { local db="$1"; shift; docker exec -i "$service" psql -X -U ci -d "$db" -v ON_ERROR_STOP=1 "$@"; }
sql "$source_db" >/dev/null <<'SQL'
CREATE TABLE users(user_id bigint PRIMARY KEY, login text, restaurant_key text, is_fired boolean);
CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint NOT NULL);
CREATE TABLE rehearsal_migrations(name text PRIMARY KEY,digest text NOT NULL);
CREATE INDEX rehearsal_users_restaurant_account ON users(restaurant_key,user_id)
    WHERE login IS NOT NULL AND COALESCE(is_fired,FALSE)=FALSE;
CREATE INDEX rehearsal_web_sessions_account ON web_sessions(user_id,token);
SQL

apply() {
  local db="$1" file name sum
  for file in docs/sql/wokker-native-push-pilot.sql docs/sql/wokker-notification-outbox-draft.sql \
              docs/sql/wokker-notification-delivery-draft.sql docs/sql/wokker-notification-supervisor-draft.sql; do
    name="${file##*/}"
    sum=$(sha256sum "$file" | cut -d' ' -f1)
    [[ "$name" =~ ^[a-z.-]+$ && "$sum" =~ ^[a-f0-9]{64}$ ]]
    {
      cat <<'SQL'
SELECT EXISTS(SELECT 1 FROM rehearsal_migrations WHERE name=:'name') AS already,
       EXISTS(SELECT 1 FROM rehearsal_migrations WHERE name=:'name' AND digest=:'sum') AS exact
       \gset
\if :already
  \if :exact
    \echo verified-skip
  \else
    SELECT 1/0; -- mismatch is a failed migration, not an idempotent no-op
  \endif
\else
SQL
      # Preserve every DDL statement; the runner supplies the outer transaction.
      sed -E '/^(BEGIN|COMMIT);[[:space:]]*$/d' "$file"
      cat <<'SQL'
INSERT INTO rehearsal_migrations VALUES (:'name',:'sum');
\echo applied
\endif
SQL
    } | sql "$db" -1 -f - -q -v "name=$name" -v "sum=$sum"
  done
}
apply "$source_db" > "$stage/first"
apply "$source_db" > "$stage/second"
[[ $(grep -c '^applied$' "$stage/first") == 4 && $(grep -c '^verified-skip$' "$stage/second") == 4 ]]
echo 'Migration rehearsal: 4 applied, 4 exact-digest idempotent skips.'

sql "$source_db" >/dev/null <<'SQL'
INSERT INTO users SELECT g,'synthetic-'||g,CASE WHEN g%100=0 THEN 'small' ELSE 'large' END,false
  FROM generate_series(1,50000) g;
INSERT INTO web_sessions SELECT 'synthetic-session-'||user_id,user_id FROM users;
INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,installed,expires_at,work_consent)
  SELECT token,lpad(to_hex(user_id),64,'0'), 'synthetic-token-never-transmitted-'||user_id,12,now()+interval '2 hours',true FROM web_sessions;
INSERT INTO wokker_notification_outbox(kind,occurrence) VALUES ('news.published','news:1');
INSERT INTO wokker_notification_recipient_claims(outbox_id,user_id) VALUES (1,100);
INSERT INTO wokker_notification_deliveries(outbox_id,user_id,expires_at,state,attempts)
   VALUES (1,100,now()+interval '1 hour','uncertain',1);
ANALYZE;
SQL
docker exec "$service" pg_dump -U ci -Fc "$source_db" > "$stage/backup.dump"
test -s "$stage/backup.dump"
docker exec "$service" createdb -U ci "$restored_db"
docker exec -i "$service" pg_restore -U ci -d "$restored_db" --no-owner --exit-on-error < "$stage/backup.dump"
probe() {
  sql "$1" -Atq <<'SQL'
SELECT concat_ws('|',(SELECT count(*) FROM users),(SELECT count(*) FROM web_sessions),
 (SELECT count(*) FROM wokker_native_push_devices WHERE work_consent),
 (SELECT count(*) FROM wokker_notification_outbox),(SELECT count(*) FROM wokker_notification_recipient_claims),
 (SELECT count(*) FROM rehearsal_migrations),(SELECT state||':'||attempts FROM wokker_notification_deliveries));
SELECT count(*) FROM pg_constraint WHERE conrelid='wokker_notification_deliveries'::regclass;
SQL
}
probe "$source_db" > "$stage/source"
probe "$restored_db" > "$stage/restored"
cmp "$stage/source" "$stage/restored"
grep -Fxq '50000|50000|50000|1|1|4|uncertain:1' "$stage/restored"
apply "$restored_db" > "$stage/restored-apply"
[[ $(grep -c '^verified-skip$' "$stage/restored-apply") == 4 ]]
echo 'Backup/restore preserved 50,000 synthetic accounts, consent, schema checks and terminal uncertainty.'
sql "$restored_db" -Atq <<'SQL' > "$stage/plans"
ANALYZE;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT user_id FROM users WHERE restaurant_key='small' AND user_id>500
 AND login IS NOT NULL AND COALESCE(is_fired,FALSE)=FALSE ORDER BY user_id LIMIT 41;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT user_id FROM users WHERE user_id>500 AND login IS NOT NULL
 AND COALESCE(is_fired,FALSE)=FALSE ORDER BY user_id LIMIT 41;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT d.session_key,d.token_digest FROM web_sessions s
 JOIN wokker_native_push_devices d ON d.session_key=s.token
 WHERE s.user_id=100 AND d.work_consent AND d.expires_at>now() ORDER BY d.token_digest LIMIT 2 FOR SHARE OF d,s;
SQL
for expected in rehearsal_users_restaurant_account users_pkey rehearsal_web_sessions_account wokker_native_push_devices_pkey; do
  grep -Fq "$expected" "$stage/plans"
done
! grep -Eq 'Seq Scan|Cartesian' "$stage/plans"
grep -E 'Index (Only )?Scan|Limit' "$stage/plans"
echo 'Verified indexes and bounded plans for restaurant, global keyset and exact session/device lookups.'
