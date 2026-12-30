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
echo "CATALOG_SQL_SHA256 $(sha256sum scripts/migration_catalog_manifest.sql|cut -d' ' -f1)"
echo "TOC_GUARD_SHA256 $(sha256sum scripts/migration_toc_guard.py|cut -d' ' -f1)"
admin < tests/fixtures/migration_catalog_toc_fixture.sql
admin < scripts/migration_catalog_manifest.sql > "$tmp/manifest.json"
row_manifest(){ "$@" < tests/fixtures/migration_restore_row_hashes.sql | python3 tests/migration_restore_row_manifest.py "$tmp/manifest.json"; }
row_manifest admin > "$tmp/source.rows"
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
python3 tests/test_migration_toc_guard.py "$tmp/manifest.json" "$tmp/toc.txt"
counts='{"tables":9,"seqs":4,"funcs":5,"indexes":11,"constraints":12,"triggers":1,"policies":2}'
mh="$(sha256sum "$tmp/manifest.json"|cut -d' ' -f1)"; th="$(sha256sum "$tmp/toc.txt"|cut -d' ' -f1)"
python3 scripts/migration_toc_guard.py --manifest "$tmp/manifest.json" --manifest-sha256 "$mh" --toc "$tmp/toc.txt" --toc-sha256 "$th" --counts "$counts" --target-db wokker_restore_fixture --output "$tmp/plan"
[[ "$(stat -c %a "$tmp/plan")" == 700 ]]
for f in restore.toc owner.review.sql acl.review.sql summary.json;do [[ "$(stat -c %a "$tmp/plan/$f")" == 600 ]];done
if python3 scripts/migration_toc_guard.py --manifest "$tmp/manifest.json" --manifest-sha256 "$mh" --toc "$tmp/toc.txt" --toc-sha256 "$th" --counts "$counts" --target-db wokker_restore_fixture --output "$tmp/plan" >/dev/null 2>&1;then echo 'HOLD plan overwrite';exit 2;fi
# Validate generated owner/grant SQL on a disposable target database, using
# a direct synthetic stream. No encrypted-backup/transport duplication.
admin -c 'CREATE ROLE wokker_app_owner NOLOGIN NOINHERIT NOBYPASSRLS'
if admin < "$tmp/plan/owner.review.sql" >/dev/null 2>&1;then echo 'HOLD plan accepted source database';exit 2;fi
[[ "$(admin -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='public.control_checks'::regclass")" == postgres ]]
echo 'PASS target-bound plan refused synthetic source database'
admin -c "CREATE DATABASE wokker_restore_fixture TEMPLATE template0 OWNER wokker_app_owner ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'en-US'"
target(){ docker exec -i -u postgres "$id" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d wokker_restore_fixture "$@"; }
[[ "$(target -c "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN('r','S','v','m','f')")" == 0 ]]
target -c 'DROP SCHEMA public'
docker cp "$tmp/plan/restore.toc" "$id:/tmp/restore.toc"
docker exec -u root "$id" chown postgres:postgres /tmp/restore.toc
docker exec -u root "$id" chmod 0400 /tmp/restore.toc
docker exec -u postgres "$id" pg_dump -U postgres -d postgres -Fc --strict-names "${args[@]}" |
 docker exec -i -u postgres "$id" pg_restore -U postgres -d wokker_restore_fixture --use-list=/tmp/restore.toc --exit-on-error --single-transaction
# An additional synthetic app-like client must block the review plan before
# any ownership change. It performs no data writes and exits on its own.
docker exec -u postgres "$id" psql -X -qAt -U postgres -d wokker_restore_fixture -c 'SELECT pg_sleep(5)' >/dev/null &
other=$!
for _ in $(seq 1 20);do
 [[ "$(admin -c "SELECT count(*) FROM pg_stat_activity WHERE datname='wokker_restore_fixture' AND backend_type='client backend'")" -ge 1 ]] && break
 sleep .1
done
[[ "$(admin -c "SELECT count(*) FROM pg_stat_activity WHERE datname='wokker_restore_fixture' AND backend_type='client backend'")" -ge 1 ]]
if target < "$tmp/plan/owner.review.sql" >/dev/null 2>&1;then echo 'HOLD plan accepted connected target';exit 2;fi
wait "$other"
[[ "$(target -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='public.control_checks'::regclass")" == postgres ]]
echo 'PASS target-bound plan refused another synthetic client'
target < "$tmp/plan/owner.review.sql"
target < "$tmp/plan/acl.review.sql"
[[ "$(target -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='public.control_checks'::regclass")" == wokker_app_owner ]]
[[ "$(target -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='public.control_checks_id_seq'::regclass")" == wokker_app_owner ]]
[[ "$(target -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='public.fixture_orders_id_seq'::regclass")" == wokker_app_owner ]]
[[ "$(target -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='public.fixture_loose_seq'::regclass")" == wokker_app_owner ]]
[[ "$(target -c "SELECT pg_get_userbyid(proowner) FROM pg_proc WHERE oid='public.fixture_row(public.control_checks)'::regprocedure")" == wokker_app_owner ]]
[[ "$(target -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='wokker_stoplists_plan.fixture_plan'::regclass")" == wokker_stoplist_plan_owner ]]
[[ "$(target -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='wokker_vendor_reviews.fixture_review'::regclass")" == wokker_yandex_storage ]]
[[ "$(target -c "SELECT has_column_privilege('wokker_push_news_definer','public.control_checks','id','SELECT') AND NOT has_table_privilege('wokker_push_news_definer','public.control_checks','SELECT')")" == t ]]
[[ "$(target -c "SELECT has_function_privilege('wokker_yandex_verifier','public.fixture_row(public.control_checks)','EXECUTE')")" == t ]]
[[ "$(target -c "SELECT NOT has_table_privilege('anon','public.control_checks','SELECT') AND NOT has_schema_privilege('anon','public','USAGE') AND NOT has_function_privilege('anon','public.fixture_scalar(text[])','EXECUTE')")" == t ]]
[[ "$(target -c "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='wokker_stoplists_plan.fixture_plan'::regclass")" == t ]]
[[ "$(target -c "SELECT NOT convalidated FROM pg_constraint WHERE conname='fixture_orders_check'")" == t ]]
[[ "$(admin -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='public.control_checks'::regclass")" == postgres ]]
echo 'PASS actual disposable target explicit owner/ACL plan; source fixture owner unchanged'

# All ordinary fixture rows, including empty tables, under normalized owners.
row_manifest target > "$tmp/target.rows"
cmp "$tmp/source.rows" "$tmp/target.rows"
row_manifest admin > "$tmp/source-recheck.rows"
cmp "$tmp/source.rows" "$tmp/source-recheck.rows"
echo 'PASS complete table multiset count/digest after restore and owner/ACL mapping'
must_mismatch(){
  if row_manifest target > "$tmp/modified.rows" && cmp -s "$tmp/source.rows" "$tmp/modified.rows";then
    echo 'HOLD changed data/object accepted';exit 2
  fi
}
# Valid same-count tampering must be detected even when metadata is unchanged.
target -c 'UPDATE public.control_checks SET score=score+1'
must_mismatch
target -c 'UPDATE public.control_checks SET score=score-1'
target -c 'DELETE FROM public.fixture_orders'
must_mismatch
target -c "INSERT INTO public.fixture_orders(id,check_id,label) VALUES(1,1,'synthetic')"
target -c "INSERT INTO public.fixture_orders(id,check_id,label) VALUES(999,1,'extra')"
must_mismatch
target -c 'DELETE FROM public.fixture_orders WHERE id=999'
target -c 'CREATE TABLE public.extra_empty(id integer)'
must_mismatch
target -c 'DROP TABLE public.extra_empty'
row_manifest target > "$tmp/target-recheck.rows"
cmp "$tmp/source.rows" "$tmp/target-recheck.rows"
target -c 'DROP TABLE wokker_yandex_health.fixture_health'
must_mismatch
echo 'PASS same-count update, missing/extra row, extra/missing empty table detected'
# Target is disposable, never switched to serving traffic. Trap removes it.
