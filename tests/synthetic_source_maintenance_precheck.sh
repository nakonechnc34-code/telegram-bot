#!/usr/bin/env bash
# Synthetic-only CI harness. No real network endpoint/source credential.
set -euo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${WOKKER_SOURCE_PREFLIGHT_SYNTHETIC:-}" == 1 && $# == 0 ]]
tmp="$(mktemp -d)"
id=""
hold_id=""
cleanup(){ for cid in "$id" "$hold_id"; do [[ -z "$cid" ]] || docker rm -fv "$cid" >/dev/null 2>&1 || true; done; rm -rf "$tmp"; }
trap cleanup EXIT
docker pull postgres:17-bookworm >/dev/null
base="$(docker image inspect postgres:17-bookworm --format '{{index .RepoDigests 0}}')"
[[ "$base" =~ @sha256:[a-f0-9]{64}$ ]]
docker build --build-arg "BASE_IMAGE=$base" -f migration_preflight/Dockerfile -t synthetic-source-precheck . >/dev/null
mkdir -p "$tmp/data/uploads"
printf 'fixture' > "$tmp/data/uploads/synthetic-x"
chmod 0755 "$tmp/data" "$tmp/data/uploads"
chmod 0644 "$tmp/data/uploads/synthetic-x"
# Gate must never connect or scan; unsupported export mode is disabled.
for arg in "" --export; do
  out="$(docker run --rm --network none --read-only -e WOKKER_MIGRATION_SOURCE_PRECHECK=1 synthetic-source-precheck $arg)"
  [[ "$out" == '{"phase":"DISABLED","export_supported":false}' ]]
done
out="$(docker run --rm --network none --read-only --mount "type=bind,src=$tmp/data,dst=/data,readonly" \
    -e WOKKER_MIGRATION_SOURCE_PRECHECK=1 synthetic-source-precheck --internal-precheck)"
printf '%s' "$out" | /usr/bin/python3 -c 'import json,sys;x=json.load(sys.stdin);assert x["phase"]=="HOLD" and not x["export_supported"];assert x["tools"]=={"pg_dump17":True,"age":True};assert x["inventory"]["mount_verified"] and x["inventory"]["complete"];assert x["inventory"]["counts"]["regular_files"]==1 and x["inventory"]["counts"]["logical_bytes"]==7;assert x["storage_https"]=="unverified" and x["database"]=="unverified";assert "synthetic-x" not in str(x)'
echo 'PASS isolated image no-op and metadata-only precheck, zero external access'
hold_id="$(docker run -d --network none --read-only --mount "type=bind,src=$tmp/data,dst=/data,readonly" \
    -e WOKKER_MIGRATION_SOURCE_PRECHECK=1 synthetic-source-precheck --precheck-only)"
for _ in $(seq 1 32); do
  [[ "$(docker logs "$hold_id" 2>/dev/null | wc -l)" == 1 ]] && break
  sleep 1
done
[[ "$(docker inspect --format '{{.State.Running}}' "$hold_id")" == true ]]
[[ "$(docker logs "$hold_id" 2>/dev/null | wc -l)" == 1 ]]
docker rm -f "$hold_id" >/dev/null
hold_id=""
echo 'PASS terminal HOLD remains inert; no second precheck'

openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-ca -keyout "$tmp/ca.key" -out "$tmp/ca.crt" >/dev/null 2>&1
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=wrong-ca -keyout "$tmp/wrong.key" -out "$tmp/wrong.crt" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj /CN=localhost -keyout "$tmp/server.key" -out "$tmp/server.csr" >/dev/null 2>&1
printf 'subjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\n' > "$tmp/ext"
openssl x509 -req -in "$tmp/server.csr" -CA "$tmp/ca.crt" -CAkey "$tmp/ca.key" -CAcreateserial -days 1 -extfile "$tmp/ext" -out "$tmp/server.crt" >/dev/null 2>&1
pw="$(openssl rand -hex 32)"
id="$(POSTGRES_PASSWORD="$pw" docker run -d -e POSTGRES_PASSWORD -p 127.0.0.1::5432 "$base")"
admin(){ docker exec -i -u postgres "$id" psql -X -v ON_ERROR_STOP=1 -U postgres "$@"; }
wait_pg(){
 for _ in $(seq 1 40); do
  if docker exec "$id" cat /proc/1/comm 2>/dev/null | grep -qx postgres && admin -Atc 'SELECT 1' 2>/dev/null | grep -qx 1; then return; fi
  sleep 1
 done
 return 1
}
wait_pg
for f in server.key server.crt ca.crt; do docker cp "$tmp/$f" "$id:/tmp/$f"; done
docker exec -u root "$id" chown postgres:postgres /tmp/server.key /tmp/server.crt /tmp/ca.crt
docker exec -u root "$id" chmod 0600 /tmp/server.key
printf 'local all all trust\nhostnossl all all 0.0.0.0/0 reject\nhostssl all all 0.0.0.0/0 scram-sha-256\nhost all all ::0/0 reject\n' > "$tmp/hba"
docker cp "$tmp/hba" "$id:/tmp/fixture-hba"
docker exec -u root "$id" chown postgres:postgres /tmp/fixture-hba
for setting in "ssl=on" "ssl_cert_file='/tmp/server.crt'" "ssl_key_file='/tmp/server.key'" "hba_file='/tmp/fixture-hba'"; do admin -c "ALTER SYSTEM SET $setting" >/dev/null; done
admin >/dev/null <<'SQL'
CREATE ROLE wokker_fixture NOLOGIN;
CREATE ROLE supabase_fixture NOLOGIN;
CREATE SCHEMA auth AUTHORIZATION supabase_fixture;
CREATE SCHEMA extensions;
CREATE SCHEMA graphql AUTHORIZATION supabase_fixture;
CREATE SCHEMA graphql_public AUTHORIZATION supabase_fixture;
CREATE SCHEMA pgbouncer AUTHORIZATION supabase_fixture;
CREATE SCHEMA realtime AUTHORIZATION supabase_fixture;
CREATE SCHEMA storage AUTHORIZATION supabase_fixture;
CREATE SCHEMA supabase_migrations;
CREATE SCHEMA vault AUTHORIZATION supabase_fixture;
CREATE SCHEMA wokker_push_policy;
CREATE SCHEMA wokker_push_runtime;
CREATE SCHEMA wokker_stoplists_plan AUTHORIZATION wokker_fixture;
CREATE SCHEMA wokker_vendor_reviews AUTHORIZATION wokker_fixture;
CREATE SCHEMA wokker_yandex_acl AUTHORIZATION wokker_fixture;
CREATE SCHEMA wokker_yandex_collector AUTHORIZATION wokker_fixture;
CREATE SCHEMA wokker_yandex_health AUTHORIZATION wokker_fixture;
CREATE SCHEMA wokker_yandex_ratings AUTHORIZATION wokker_fixture;
CREATE TABLE public.synthetic(id int primary key);
INSERT INTO public.synthetic VALUES (1);
SQL
docker restart "$id" >/dev/null
wait_pg
port="$(docker port "$id" 5432/tcp | sed 's/^127.0.0.1://')"
[[ "$port" =~ ^[0-9]+$ ]]
FIXTURE_PW="$pw" FIXTURE_PORT="$port" FIXTURE_CA="$tmp/ca.crt" FIXTURE_WRONG_CA="$tmp/wrong.crt" /usr/bin/python3 tests/test_source_maintenance_precheck.py
[[ "$(admin -Atc 'SELECT count(*) FROM public.synthetic')" == 1 ]]
echo 'PASS actual PG17 TLS catalog scope, no data change'
