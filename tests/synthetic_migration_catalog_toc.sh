#!/usr/bin/env bash
# Synthetic CI only. No real source/target endpoints, credentials or snapshots.
set -euo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${WOKKER_TOC_SYNTHETIC:-}" == 1 && $# == 0 ]] || exit 2
tmp="$(mktemp -d)"
id=
cleanup(){ if [[ -n "$id" ]];then [[ "$id" =~ ^[a-f0-9]{64}$ ]] && docker rm -fv "$id" >/dev/null;fi;rm -rf -- "$tmp"; }
trap cleanup EXIT
image='postgres@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57'
docker pull "$image" >/dev/null
id="$(POSTGRES_PASSWORD="$(openssl rand -hex 32)" docker run -d --network none -e POSTGRES_PASSWORD -e POSTGRES_INITDB_ARGS='--locale-provider=icu --icu-locale=en-US --encoding=UTF8' "$image")"
[[ "$id" =~ ^[a-f0-9]{64}$ && "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$id")" == none ]]
admin(){ docker exec -i -u postgres "$id" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d postgres "$@"; }
for _ in $(seq 1 30);do
 if docker exec "$id" cat /proc/1/comm 2>/dev/null|grep -qx postgres && admin -c 'SELECT 1' 2>/dev/null|grep -qx 1;then break;fi
 sleep 1
done
[[ "$(admin -c 'SHOW server_version_num')" == 170012 ]]
admin < tests/fixtures/migration_catalog_toc_fixture.sql
admin < scripts/migration_catalog_manifest.sql > "$tmp/manifest.json"
python3 - "$tmp/manifest.json" <<'PY'
import json,sys
m=json.load(open(sys.argv[1]))
assert m["format"]==1 and all(v==0 for v in m["unsupported"].values()),m["unsupported"]
print("PASS catalog-only manifest shape",len(m["tables"]),len(m["sequences"]),len(m["routines"]),len(m["acl"]))
PY
schemas=(public wokker_push_policy wokker_push_runtime wokker_stoplists_plan wokker_vendor_reviews wokker_yandex_acl wokker_yandex_collector wokker_yandex_health wokker_yandex_ratings)
args=()
for n in "${schemas[@]}";do args+=("--schema=$n");done
# Synthetic archive streamed in RAM only; pg_restore --list can finish early,
# drain all bytes to ensure pg_dump completes successfully.
docker exec -u postgres "$id" pg_dump -U postgres -d postgres -Fc --strict-names "${args[@]}" |
 { docker exec -i -u postgres "$id" pg_restore --list > "$tmp/toc.txt"; cat >/dev/null; }
# Diagnostic is deliberately only synthetic fixture metadata.
cat "$tmp/toc.txt"
echo 'PASS actual PG17.12 synthetic TOC captured'
