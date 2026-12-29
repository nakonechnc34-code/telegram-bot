#!/usr/bin/env bash
# Synthetic CI only. No project endpoint, real credential, source dump or VPS.
set -euo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${PG_MIGRATION_SYNTHETIC:-}" == 1 && $# == 0 ]] ||
    { echo "STOP synthetic CI intent required"; exit 2; }
for b in docker openssl age age-keygen; do command -v "$b" >/dev/null || { echo "STOP tool unavailable"; exit 2; }; done
tmp="$(mktemp -d)"
source_id=
target_id=
cleanup() {
  local failed=0
  for id in "$source_id" "$target_id"; do
    if [[ -n "$id" ]]; then
      [[ "$id" =~ ^[a-f0-9]{64}$ ]] || { failed=1; continue; }
      docker rm -fv "$id" >/dev/null 2>&1 || failed=1
    fi
  done
  if (( failed )); then echo 'STOP disposable container cleanup failed'; fi
  rm -rf -- "$tmp"
  return "$failed"
}
trap cleanup EXIT
docker pull postgres:17 >/dev/null

boot() {
  local db="$1" id
  # Generated synthetic bootstrap credential is never echoed or passed in argv.
  POSTGRES_PASSWORD="$(openssl rand -hex 32)" docker run -d --network none \
     -e POSTGRES_PASSWORD -e POSTGRES_USER=fixture_admin -e "POSTGRES_DB=$db" postgres:17
}
source_id="$(boot fixture_main)"
target_id="$(boot fixture_restore)"
for id in "$source_id" "$target_id"; do
  [[ "$id" =~ ^[a-f0-9]{64}$ ]]
  [[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$id")" == none ]]
  [[ "$(docker inspect --format '{{.Config.Image}}' "$id")" == postgres:17 ]]
  [[ "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$id")" == 0 ]]
done
admin() { local id="$1"; shift; docker exec -i -u postgres "$id" psql -X -v ON_ERROR_STOP=1 -U fixture_admin "$@"; }
wait_pg() {
  local id="$1" db="$2"
  for _ in $(seq 1 30); do
    if docker exec "$id" cat /proc/1/comm 2>/dev/null | grep -qx postgres &&
       admin "$id" -d "$db" -Atc 'SELECT 1' 2>/dev/null | grep -qx 1; then return; fi
    sleep 1
  done
  echo 'STOP isolated fixture not ready'; exit 2
}
wait_pg "$source_id" fixture_main
wait_pg "$target_id" fixture_restore
for id in "$source_id" "$target_id"; do
  version="$(admin "$id" -d postgres -Atc "SHOW server_version_num")"
  [[ "$version" =~ ^17[0-9]{4}$ ]]
  [[ "$(admin "$id" -d postgres -Atc "SELECT count(*) FROM pg_roles WHERE rolname IN ('fixture_owner','fixture_reader')")" == 0 ]]
done
echo 'PASS two newly initialized isolated PostgreSQL 17 clusters'

openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=synthetic-fixture-ca \
   -keyout "$tmp/ca.key" -out "$tmp/ca.crt" >/dev/null 2>&1
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=wrong-fixture-ca \
   -keyout "$tmp/wrong-ca.key" -out "$tmp/wrong-ca.crt" >/dev/null 2>&1
printf 'subjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\n' > "$tmp/extensions"
configure() {
  local id="$1" db="$2" tag="$3" pw file
  openssl req -new -newkey rsa:2048 -nodes -subj /CN=localhost \
    -keyout "$tmp/$tag.key" -out "$tmp/$tag.csr" >/dev/null 2>&1
  openssl x509 -req -in "$tmp/$tag.csr" -CA "$tmp/ca.crt" -CAkey "$tmp/ca.key" -CAcreateserial \
    -days 1 -extfile "$tmp/extensions" -out "$tmp/$tag.crt" >/dev/null 2>&1
  pw="$(openssl rand -hex 32)"
  admin "$id" -d postgres >/dev/null <<SQL
CREATE ROLE fixture_owner NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE fixture_reader LOGIN NOINHERIT NOBYPASSRLS PASSWORD '$pw';
ALTER DATABASE $db OWNER TO fixture_owner;
REVOKE ALL ON DATABASE $db FROM PUBLIC;
GRANT CONNECT ON DATABASE $db TO fixture_reader;
SQL
  printf 'localhost:5432:%s:fixture_reader:%s\nwrong.invalid:5432:%s:fixture_reader:%s\n' "$db" "$pw" "$db" "$pw" > "$tmp/$tag.pgpass"
  unset pw
  cat > "$tmp/$tag.hba" <<HBA
local all fixture_admin peer map=fixture_admin_map
local all all reject
hostnossl all all 127.0.0.1/32 reject
hostssl $db fixture_reader 127.0.0.1/32 scram-sha-256
hostssl all all 127.0.0.1/32 reject
host all all 0.0.0.0/0 reject
host all all ::0/0 reject
HBA
  printf 'fixture_admin_map postgres fixture_admin\n' > "$tmp/$tag.ident"
  docker cp "$tmp/$tag.key" "$id:/tmp/fixture-server.key"
  docker cp "$tmp/$tag.crt" "$id:/tmp/fixture-server.crt"
  docker cp "$tmp/ca.crt" "$id:/tmp/fixture-ca.crt"
  docker cp "$tmp/wrong-ca.crt" "$id:/tmp/fixture-wrong-ca.crt"
  docker cp "$tmp/$tag.pgpass" "$id:/tmp/fixture-reader.pgpass"
  docker cp "$tmp/$tag.hba" "$id:/tmp/fixture-hba.conf"
  docker cp "$tmp/$tag.ident" "$id:/tmp/fixture-ident.conf"
  docker exec -u root "$id" chown postgres:postgres /tmp/fixture-server.key /tmp/fixture-server.crt /tmp/fixture-ca.crt /tmp/fixture-wrong-ca.crt /tmp/fixture-reader.pgpass /tmp/fixture-hba.conf /tmp/fixture-ident.conf
  docker exec -u root "$id" chmod 0600 /tmp/fixture-server.key /tmp/fixture-reader.pgpass
  for file in fixture-server.crt fixture-ca.crt fixture-wrong-ca.crt fixture-hba.conf fixture-ident.conf; do
    docker exec -u root "$id" chmod 0644 "/tmp/$file"
  done
  for setting in "ssl=on" "ssl_cert_file='/tmp/fixture-server.crt'" "ssl_key_file='/tmp/fixture-server.key'" \
      "ssl_min_protocol_version='TLSv1.2'" "listen_addresses='127.0.0.1'" "password_encryption='scram-sha-256'" \
      "hba_file='/tmp/fixture-hba.conf'" "ident_file='/tmp/fixture-ident.conf'" "log_statement='none'"; do
    admin "$id" -d postgres -c "ALTER SYSTEM SET $setting" >/dev/null
  done
  docker restart "$id" >/dev/null
  wait_pg "$id" "$db"
  [[ "$(admin "$id" -d postgres -Atc 'SHOW listen_addresses')" == 127.0.0.1 ]]
  [[ "$(admin "$id" -d postgres -Atc 'SHOW ssl')" == on ]]
  [[ "$(admin "$id" -d postgres -Atc 'SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL')" == 0 ]]
}
configure "$source_id" fixture_main source
configure "$target_id" fixture_restore target

reader() {
  local id="$1" db="$2" host="$3" mode="$4" ca="$5"; shift 5
  docker exec -i -u postgres -e PGPASSFILE=/tmp/fixture-reader.pgpass "$id" psql -X -v ON_ERROR_STOP=1 -At \
    "host=$host hostaddr=127.0.0.1 port=5432 dbname=$db user=fixture_reader sslmode=$mode sslrootcert=$ca connect_timeout=3" "$@"
}
must_fail() {
  if "$@" >/dev/null 2>&1; then echo 'STOP forbidden fixture operation succeeded'; exit 2; fi
}
tls_checks() {
  local id="$1" db="$2"
  [[ "$(reader "$id" "$db" localhost verify-full /tmp/fixture-ca.crt -c 'SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()')" == t ]]
  must_fail reader "$id" "$db" localhost disable /tmp/fixture-ca.crt -c 'SELECT 1'
  must_fail reader "$id" "$db" wrong.invalid verify-full /tmp/fixture-ca.crt -c 'SELECT 1'
  must_fail reader "$id" "$db" localhost verify-full /tmp/fixture-wrong-ca.crt -c 'SELECT 1'
  [[ "$(admin "$id" -d postgres -Atc "SELECT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolbypassrls AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolreplication AND NOT EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid) FROM pg_roles r WHERE rolname='fixture_reader'")" == t ]]
}
tls_checks "$source_id" fixture_main
tls_checks "$target_id" fixture_restore
echo 'PASS strict TLS, backend TLS, wrong hostname/CA and plaintext rejection on both clusters'

admin "$source_id" -d fixture_main >/dev/null <<'SQL'
SET ROLE fixture_owner;
CREATE SCHEMA fixture_app AUTHORIZATION fixture_owner;
CREATE SCHEMA fixture_private AUTHORIZATION fixture_owner;
CREATE TABLE fixture_app.audit_fixture(id bigserial PRIMARY KEY,restaurant_id integer NOT NULL,note text NOT NULL);
CREATE TABLE fixture_private.hidden_fixture(note text NOT NULL);
INSERT INTO fixture_app.audit_fixture(restaurant_id,note) VALUES(1,'synthetic visible'),(2,'synthetic hidden');
INSERT INTO fixture_private.hidden_fixture VALUES('synthetic private');
ALTER TABLE fixture_app.audit_fixture ENABLE ROW LEVEL SECURITY;
ALTER TABLE fixture_app.audit_fixture FORCE ROW LEVEL SECURITY;
CREATE POLICY reader_scope ON fixture_app.audit_fixture TO fixture_reader USING (restaurant_id=1);
REVOKE ALL ON SCHEMA fixture_app,fixture_private FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA fixture_app,fixture_private FROM PUBLIC;
GRANT USAGE ON SCHEMA fixture_app TO fixture_reader;
GRANT SELECT ON fixture_app.audit_fixture TO fixture_reader;
RESET ROLE;
SQL
acl_checks() {
  local id="$1" db="$2"
  [[ "$(reader "$id" "$db" localhost verify-full /tmp/fixture-ca.crt -c 'SELECT count(*) FROM fixture_app.audit_fixture')" == 1 ]]
  [[ "$(reader "$id" "$db" localhost verify-full /tmp/fixture-ca.crt -c 'SELECT restaurant_id FROM fixture_app.audit_fixture')" == 1 ]]
  must_fail reader "$id" "$db" localhost verify-full /tmp/fixture-ca.crt -c 'SELECT count(*) FROM fixture_private.hidden_fixture'
  must_fail reader "$id" "$db" localhost verify-full /tmp/fixture-ca.crt -c "UPDATE fixture_app.audit_fixture SET note='bad'"
  [[ "$(admin "$id" -d "$db" -Atc "SELECT relrowsecurity AND relforcerowsecurity AND pg_get_userbyid(relowner)='fixture_owner' FROM pg_class WHERE oid='fixture_app.audit_fixture'::regclass")" == t ]]
  [[ "$(admin "$id" -d "$db" -Atc 'SELECT count(*) FROM fixture_app.audit_fixture')" == 2 ]]
  [[ "$(admin "$id" -d "$db" -Atc 'SELECT last_value FROM fixture_app.audit_fixture_id_seq')" == 2 ]]
  [[ "$(admin "$id" -d "$db" -Atc "SELECT count(*) FROM pg_policies WHERE schemaname='fixture_app' AND tablename='audit_fixture' AND policyname='reader_scope'")" == 1 ]]
}
acl_checks "$source_id" fixture_main

age-keygen -o "$tmp/restore.key" >/dev/null 2>&1
age-keygen -o "$tmp/wrong.key" >/dev/null 2>&1
recipient="$(age-keygen -y "$tmp/restore.key")"
docker exec -u postgres "$source_id" pg_dump -U fixture_admin -d fixture_main -Fc | age -r "$recipient" -o "$tmp/fixture.dump.age"
[[ "$(head -c 21 "$tmp/fixture.dump.age")" == 'age-encryption.org/v1' ]]
must_fail age -d -i "$tmp/wrong.key" "$tmp/fixture.dump.age"
# Only ciphertext on runner. Restore to a second independent cluster with
# separately generated synthetic roles/passwords, preserving app owners/ACL/RLS.
age -d -i "$tmp/restore.key" "$tmp/fixture.dump.age" | docker exec -i -u postgres "$target_id" pg_restore -U fixture_admin -d fixture_restore --exit-on-error --single-transaction
acl_checks "$target_id" fixture_restore
echo 'PASS authenticated encrypted backup, wrong key rejection, separate restore with role/owner/RLS/ACL/sequence verification'
# Extend the same two authenticated, network-none fixture clusters with the
# exact WOKKER namespace/role migration rehearsal; still synthetic only.
source tests/synthetic_pg17_scope_extension.sh
trap - EXIT
cleanup
echo 'PASS synthetic local network-none clusters only; no production endpoint accessed'
