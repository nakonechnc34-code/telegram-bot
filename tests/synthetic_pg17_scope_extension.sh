#!/usr/bin/env bash
# Sourced only by the #880 disposable network-none migration rehearsal.
[[ "${GITHUB_ACTIONS:-}" == true && "${PG_MIGRATION_SYNTHETIC:-}" == 1 &&
   "${source_id:-}" =~ ^[a-f0-9]{64}$ && "${target_id:-}" =~ ^[a-f0-9]{64}$ &&
   "$source_id" != "$target_id" && -d "${tmp:-/nonexistent}" ]] || exit 2
for id in "$source_id" "$target_id"; do
 [[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$id")" == none ]]
 [[ "$(docker inspect --format '{{.Config.Image}}' "$id")" == postgres:17 ]]
 [[ "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$id")" == 0 ]]
done
fixture_dir=tests/fixtures
policy=tests/pg17_migration_fixture_policy.py
app_schemas=(public wokker_push_policy wokker_push_runtime wokker_stoplists_plan wokker_vendor_reviews
             wokker_yandex_acl wokker_yandex_collector wokker_yandex_health wokker_yandex_ratings)
scope_source=wokker_source_fixture
scope_target=wokker_target_fixture
for pair in "$source_id:$scope_source" "$target_id:$scope_target"; do
  id="${pair%:*}"; name="${pair#*:}"
  # No managed provider passwords or pg_authid reads, only known synthetic names.
  admin "$id" -d postgres >/dev/null <<SQL
CREATE ROLE wokker_app_owner NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_push_news_definer NOLOGIN INHERIT NOBYPASSRLS;
CREATE ROLE wokker_push_news_sender LOGIN INHERIT NOBYPASSRLS;
CREATE ROLE wokker_stoplist_plan_owner NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_stoplist_plan_writer NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_yandex_runtime LOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_yandex_storage NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_yandex_verifier NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE DATABASE $name WITH TEMPLATE template0 OWNER wokker_app_owner ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'en-US';
REVOKE ALL ON DATABASE $name FROM PUBLIC;
SQL
  admin "$id" -d "$name" >/dev/null <<'SQL'
CREATE SCHEMA extensions;
CREATE EXTENSION pgcrypto WITH SCHEMA extensions;
CREATE EXTENSION "uuid-ossp" WITH SCHEMA extensions;
CREATE EXTENSION pg_stat_statements WITH SCHEMA extensions;
REVOKE ALL ON SCHEMA extensions FROM PUBLIC;
SQL
  [[ "$(admin "$id" -d "$name" -Atc "SELECT encoding='6'::int AND datlocprovider='i' AND datlocale='en-US' AND datcollversion IS NOT DISTINCT FROM pg_database_collation_actual_version(oid) FROM pg_database WHERE datname=current_database()")" == t ]]
done
# Same image in CI; real target version must be independently compared.
source_locale="$(admin "$source_id" -d "$scope_source" -Atc "SELECT datcollversion FROM pg_database WHERE datname=current_database()")"
target_locale="$(admin "$target_id" -d "$scope_target" -Atc "SELECT datcollversion FROM pg_database WHERE datname=current_database()")"
[[ -n "$source_locale" && "$source_locale" == "$target_locale" ]]
admin "$source_id" -d "$scope_source" -Atc "SELECT extname, extversion FROM pg_extension ORDER BY 1" > "$tmp/source.ext"
admin "$target_id" -d "$scope_target" -Atc "SELECT extname, extversion FROM pg_extension ORDER BY 1" > "$tmp/target.ext"
cmp "$tmp/source.ext" "$tmp/target.ext"
echo 'PASS ICU en-US template0 and exact installed extension versions in both synthetic fixtures'

admin "$source_id" -d postgres >/dev/null <<SQL
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
GRANT CREATE ON DATABASE $scope_source TO wokker_stoplist_plan_owner,wokker_yandex_storage,wokker_yandex_verifier;
SQL
admin "$source_id" -d "$scope_source" < "$fixture_dir/pg17_migration_source.sql" >/dev/null
admin "$source_id" -d postgres -c "REVOKE CREATE ON DATABASE $scope_source FROM wokker_stoplist_plan_owner,wokker_yandex_storage,wokker_yandex_verifier" >/dev/null

dep_count() { admin "$source_id" -d "$scope_source" -At < "$fixture_dir/pg17_migration_dependency_check.sql"; }
[[ "$(dep_count)" == 0 ]]
admin "$source_id" -d "$scope_source" -c "CREATE TABLE public.fixture_dependency(id bigint REFERENCES auth.fixture_user(id))" >/dev/null
[[ "$(dep_count)" -gt 0 ]]
admin "$source_id" -d "$scope_source" -c "DROP TABLE public.fixture_dependency" >/dev/null
admin "$source_id" -d "$scope_source" -c "CREATE FUNCTION public.fixture_dependency() RETURNS bigint LANGUAGE sql AS 'SELECT count(*) FROM auth.fixture_user'" >/dev/null
[[ "$(dep_count)" -gt 0 ]]
admin "$source_id" -d "$scope_source" -c "DROP FUNCTION public.fixture_dependency()" >/dev/null
[[ "$(dep_count)" == 0 ]]
echo 'PASS catalog dependency and managed SQL reference rejection before dump'

# Explicit, reviewed source grant manifest (synthetic unknown/hostile grants are
# tested below). It excludes source cloud roles and PUBLIC, retains named app
# grants including column privileges/default privileges. No source role passwords.
acl_guard() { admin "$source_id" -d "$scope_source" -At < "$fixture_dir/pg17_migration_acl_guard.sql"; }
[[ "$(acl_guard)" == 0 ]]
admin "$source_id" -d "$scope_source" -c 'CREATE ROLE fixture_intruder NOLOGIN; GRANT SELECT ON public.fixture_accounts TO fixture_intruder' >/dev/null
[[ "$(acl_guard)" -gt 0 ]]
admin "$source_id" -d "$scope_source" -c 'REVOKE SELECT ON public.fixture_accounts FROM fixture_intruder; DROP ROLE fixture_intruder' >/dev/null
[[ "$(acl_guard)" == 0 ]]
admin "$source_id" -d "$scope_source" -At < "$fixture_dir/pg17_migration_acl_manifest.sql" > "$tmp/source.acl"
[[ -s "$tmp/source.acl" ]]
if grep -Eq '\b(anon|authenticated|service_role|PUBLIC)\b' "$tmp/source.acl" ||
   grep -Eiq 'WITH GRANT OPTION|PASSWORD' "$tmp/source.acl"; then
 echo 'STOP unreviewed privilege in ACL manifest'; exit 2
fi
admin "$source_id" -d "$scope_source" -At < "$fixture_dir/pg17_migration_catalog.sql" > "$tmp/source.catalog"
role_sql="SELECT rolname,rolcanlogin,rolinherit,rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls FROM pg_roles WHERE rolname IN ('wokker_push_news_definer','wokker_push_news_sender','wokker_stoplist_plan_owner','wokker_stoplist_plan_writer','wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier') ORDER BY 1"
admin "$source_id" -d postgres -Atc "$role_sql" > "$tmp/source.roles"
[[ "$(wc -l < "$tmp/source.roles")" == 7 ]]

# Archive exactly the nine synthetic app schemas. Verify genuine encrypted
# contents and TOC closure before allowing any restore.
scope_args=()
for n in "${app_schemas[@]}"; do scope_args+=("--schema=$n"); done
docker exec -u postgres "$source_id" pg_dump -U fixture_admin -d "$scope_source" -Fc --strict-names "${scope_args[@]}" |
 age -r "$recipient" -o "$tmp/scope.dump.age"
[[ "$(head -c 21 "$tmp/scope.dump.age")" == 'age-encryption.org/v1' ]]
must_fail age -d -i "$tmp/wrong.key" "$tmp/scope.dump.age"
age -d -i "$tmp/restore.key" "$tmp/scope.dump.age" | docker exec -i -u postgres "$target_id" pg_restore --list > "$tmp/scope.toc"
if ! python "$policy" toc "$tmp/scope.toc" "$tmp/scope.restore.toc"; then
 # Only synthetically generated TOC metadata, never real data/credentials.
 cat "$tmp/scope.toc"; exit 2
fi
# Separate authentic archive containing an unexpected managed schema.
docker exec -u postgres "$source_id" pg_dump -U fixture_admin -d "$scope_source" -Fc --strict-names "${scope_args[@]}" --schema=auth |
 age -r "$recipient" -o "$tmp/toobroad.dump.age"
age -d -i "$tmp/restore.key" "$tmp/toobroad.dump.age" | docker exec -i -u postgres "$target_id" pg_restore --list > "$tmp/toobroad.toc"
must_fail python "$policy" toc "$tmp/toobroad.toc" "$tmp/rejected.toc"
# Also reject a surprising object even in an otherwise allowed namespace.
cp "$tmp/scope.toc" "$tmp/unknown.toc"
printf '99999; 1259 99999 TABLE public unexpected_fixture wokker_app_owner\n' >> "$tmp/unknown.toc"
must_fail python "$policy" toc "$tmp/unknown.toc" "$tmp/rejected.toc"
echo 'PASS genuine broader managed archive and synthetic unexpected-object TOC rejected'

# Clean destination, never --clean on a nonempty target. Metadata/owner preserved;
# ACLs explicitly normalized with the reviewed manifest instead of blind blanket
# no-owner/no-acl. Only the known empty built-in public namespace is recreated.
[[ "$(admin "$target_id" -d "$scope_target" -Atc "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','S','v','m','f')")" == 0 ]]
admin "$target_id" -d "$scope_target" >/dev/null <<'SQL'
DROP SCHEMA public;
ALTER DEFAULT PRIVILEGES FOR ROLE fixture_admin REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
SQL
docker cp "$tmp/scope.restore.toc" "$target_id:/tmp/scope.restore.toc"
docker exec -u root "$target_id" chown postgres:postgres /tmp/scope.restore.toc
age -d -i "$tmp/restore.key" "$tmp/scope.dump.age" |
 docker exec -i -u postgres "$target_id" pg_restore -U fixture_admin -d "$scope_target" --use-list=/tmp/scope.restore.toc --exit-on-error --single-transaction
# Remove only implicit public grants in *new synthetic* target namespaces,
# including function defaults; explicit WOKKER grants are restored below.
for n in "${app_schemas[@]}"; do
  admin "$target_id" -d "$scope_target" >/dev/null <<SQL
REVOKE ALL ON SCHEMA $n FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA $n FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA $n FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA $n FROM PUBLIC;
SQL
done
admin "$target_id" -d "$scope_target" < "$tmp/source.acl" >/dev/null
admin "$target_id" -d "$scope_target" -At < "$fixture_dir/pg17_migration_acl_manifest.sql" > "$tmp/target.acl"
cmp "$tmp/source.acl" "$tmp/target.acl"
admin "$target_id" -d "$scope_target" -At < "$fixture_dir/pg17_migration_catalog.sql" > "$tmp/target.catalog"
cmp "$tmp/source.catalog" "$tmp/target.catalog"
admin "$target_id" -d postgres -Atc "$role_sql" > "$tmp/target.roles"
cmp "$tmp/source.roles" "$tmp/target.roles"
[[ "$(admin "$target_id" -d postgres -Atc "SELECT count(*) FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')")" == 0 ]]
[[ "$(admin "$target_id" -d "$scope_target" -Atc "SELECT count(*) FROM pg_namespace WHERE nspname IN ('auth','storage','vault')")" == 0 ]]
[[ "$(admin "$target_id" -d "$scope_target" -Atc "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE n.nspname IN ('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan','wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings') AND a.grantee=0 AND privilege_type='EXECUTE'")" == 0 ]]
[[ "$(admin "$target_id" -d "$scope_target" -Atc "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace CROSS JOIN LATERAL aclexplode(c.relacl) a WHERE (n.nspname='public' OR n.nspname LIKE 'wokker_%') AND a.grantee=0")" == 0 ]]
echo 'PASS exact source/target normalized named ACL (including column/default), catalog, owner, RLS/function/constraint/index and seven role attributes'

# Synthetic data aggregates, sequence set and collation-sensitive unique key.
for pair in "$source_id:$scope_source" "$target_id:$scope_target"; do
 id="${pair%:*}"; name="${pair#*:}"
 [[ "$(admin "$id" -d "$name" -Atc "SELECT count(*) FROM public.fixture_orders")" == 2 ]]
 [[ "$(admin "$id" -d "$name" -Atc "SELECT last_value FROM public.fixture_orders_id_seq")" == 2 ]]
 [[ "$(admin "$id" -d "$name" -Atc "SELECT last_value FROM wokker_yandex_collector.fixture_cursor_id_seq")" == 2 ]]
 [[ "$(admin "$id" -d "$name" -Atc "SELECT count(*) FROM wokker_vendor_reviews.fixture_review WHERE state='uncertain'")" == 1 ]]
 [[ "$(admin "$id" -d "$name" -Atc "SELECT count(*) FROM wokker_stoplists_plan.plan_drafts")" == 2 ]]
 [[ "$(admin "$id" -d "$name" -Atc "SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND (NOT i.indisvalid OR NOT i.indisready)")" == 0 ]]
done
src_order="$(admin "$source_id" -d "$scope_source" -Atc "SELECT string_agg(label,',' ORDER BY label) FROM public.fixture_orders")"
dst_order="$(admin "$target_id" -d "$scope_target" -Atc "SELECT string_agg(label,',' ORDER BY label) FROM public.fixture_orders")"
[[ "$src_order" == "$dst_order" ]]
must_fail admin "$target_id" -d "$scope_target" -c "INSERT INTO public.fixture_orders(id,label,restaurant_id) VALUES(3,'Москва-Сити',1)"

# New primary runtime and operator fixture identities; no broad owner role
# membership. The prior #883 real application login proof complements this.
runtime_pw="$(openssl rand -hex 32)"
news_pw="$(openssl rand -hex 32)"
yandex_pw="$(openssl rand -hex 32)"
admin "$target_id" -d postgres >/dev/null <<SQL
CREATE ROLE wokker_legacy_runtime LOGIN NOINHERIT NOBYPASSRLS PASSWORD '$runtime_pw';
CREATE ROLE wokker_fixture_restore_operator NOLOGIN NOINHERIT NOBYPASSRLS;
ALTER ROLE wokker_push_news_sender PASSWORD '$news_pw';
ALTER ROLE wokker_yandex_runtime PASSWORD '$yandex_pw';
GRANT CONNECT ON DATABASE $scope_target TO wokker_legacy_runtime,wokker_push_news_sender,wokker_yandex_runtime;
SQL
printf 'localhost:5432:%s:wokker_legacy_runtime:%s\nlocalhost:5432:%s:wokker_push_news_sender:%s\nlocalhost:5432:%s:wokker_yandex_runtime:%s\n' "$scope_target" "$runtime_pw" "$scope_target" "$news_pw" "$scope_target" "$yandex_pw" > "$tmp/scope.pgpass"
unset runtime_pw news_pw yandex_pw
# Preserve original restrictive fixture HBA; add exactly three synthetic login lanes.
sed "/^hostssl all all 127\.0\.0\.1\/32 reject$/i hostssl $scope_target wokker_legacy_runtime,wokker_push_news_sender,wokker_yandex_runtime 127.0.0.1/32 scram-sha-256" "$tmp/target.hba" > "$tmp/scope.hba"
docker cp "$tmp/scope.hba" "$target_id:/tmp/fixture-hba.conf"
docker cp "$tmp/scope.pgpass" "$target_id:/tmp/scope.pgpass"
docker exec -u root "$target_id" chown postgres:postgres /tmp/fixture-hba.conf /tmp/scope.pgpass
docker exec -u root "$target_id" chmod 0600 /tmp/scope.pgpass
admin "$target_id" -d postgres -c 'SELECT pg_reload_conf()' >/dev/null
sleep 1
[[ "$(admin "$target_id" -d postgres -Atc 'SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL')" == 0 ]]
admin "$target_id" -d "$scope_target" >/dev/null <<'SQL'
GRANT USAGE ON SCHEMA public TO wokker_legacy_runtime;
GRANT SELECT,INSERT(label,restaurant_id),UPDATE(label) ON public.fixture_orders TO wokker_legacy_runtime;
GRANT USAGE ON SEQUENCE public.fixture_orders_id_seq TO wokker_legacy_runtime;
GRANT EXECUTE ON FUNCTION public.fixture_label(text) TO wokker_legacy_runtime;
SQL
lane() {
  local role="$1"; shift
  docker exec -i -u postgres -e PGPASSFILE=/tmp/scope.pgpass "$target_id" psql -X -v ON_ERROR_STOP=1 -At \
    "host=localhost hostaddr=127.0.0.1 port=5432 dbname=$scope_target user=$role sslmode=verify-full sslrootcert=/tmp/fixture-ca.crt connect_timeout=3" "$@"
}
for role in wokker_legacy_runtime wokker_push_news_sender wokker_yandex_runtime; do
 [[ "$(lane "$role" -c "SELECT current_user::text=session_user::text AND (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid())")" == t ]]
done
[[ "$(lane wokker_legacy_runtime -c 'SELECT count(*) FROM public.fixture_orders')" == 2 ]]
[[ "$(lane wokker_legacy_runtime -c "SELECT public.fixture_label('ABC')")" == abc ]]
must_fail lane wokker_legacy_runtime -c 'SELECT private_note FROM public.fixture_accounts'
must_fail lane wokker_legacy_runtime -c 'SELECT * FROM wokker_vendor_reviews.fixture_review'
must_fail lane wokker_legacy_runtime -c 'SET ROLE wokker_app_owner'
must_fail admin "$target_id" -d "$scope_target" -c 'SET ROLE wokker_fixture_restore_operator; CREATE TABLE public.operator_forbidden(id integer)'
must_fail admin "$target_id" -d "$scope_target" -c 'SET ROLE wokker_fixture_restore_operator; SELECT * FROM wokker_vendor_reviews.fixture_review'
must_fail lane wokker_legacy_runtime -c 'CREATE TABLE public.fixture_forbidden(id integer)'
lane wokker_legacy_runtime -c "INSERT INTO public.fixture_orders(label,restaurant_id) VALUES('Synthetic new',3)" >/dev/null
[[ "$(admin "$target_id" -d "$scope_target" -Atc "SELECT count(*) FROM public.fixture_orders WHERE label='Synthetic new'")" == 1 ]]
[[ "$(admin "$target_id" -d "$scope_target" -Atc "SELECT id FROM public.fixture_orders WHERE label='Synthetic new'")" -ge 3 ]]
[[ "$(lane wokker_yandex_runtime -c 'SELECT wokker_yandex_acl.fixture_verify(1)')" == t ]]
[[ "$(lane wokker_yandex_runtime -c 'SELECT count(*) FROM wokker_vendor_reviews.fixture_review')" == 2 ]]
must_fail lane wokker_yandex_runtime -c 'SELECT private_note FROM public.fixture_accounts'
must_fail lane wokker_yandex_runtime -c "UPDATE wokker_vendor_reviews.fixture_review SET label='bad'"
# News function can execute, but fixture intentionally has RLS/no policy for
# its claim table, so it cannot fabricate delivery evidence.
[[ "$(lane wokker_push_news_sender -c 'SELECT wokker_push_runtime.fixture_news_state() IS NULL')" == t ]]
must_fail lane wokker_push_news_sender -c 'SELECT * FROM wokker_push_runtime.fixture_news_claim'
[[ "$(admin "$target_id" -d "$scope_target" -Atc "BEGIN; SET LOCAL ROLE wokker_stoplist_plan_writer; SELECT set_config('wokker.stoplists_actor','91',true); SELECT count(*) FROM wokker_stoplists_plan.plan_drafts; ROLLBACK;" | grep -x 1)" == 1 ]]
must_fail admin "$target_id" -d "$scope_target" -c "SET ROLE wokker_stoplist_plan_writer; UPDATE wokker_stoplists_plan.plan_drafts SET owner_user_id=93"
[[ "$(admin "$target_id" -d postgres -Atc "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member OR r.oid=m.roleid WHERE r.rolname='wokker_legacy_runtime'")" == 0 ]]
echo 'PASS actual restricted TLS logins, denied privileges, exact RLS isolation, preserved unknown queue and sequence'

# Independent encrypted /data rehearsal, not a filesystem-wide real backup.
mkdir -p "$tmp/source-data/uploads" "$tmp/source-data/state" "$tmp/restored-data" "$tmp/rejected-data"
printf 'synthetic upload only\n' > "$tmp/source-data/uploads/receipt.txt"
printf '{"synthetic":true,"uncertain":1}\n' > "$tmp/source-data/state/review_checkpoint.json"
printf 'stale synthetic lock\n' > "$tmp/source-data/state/stale.lock"
python "$policy" manifest "$tmp/source-data"
tar -C "$tmp/source-data" -cf - uploads/receipt.txt state/review_checkpoint.json manifest.json |
 age -r "$recipient" -o "$tmp/data.tar.age"
must_fail age -d -i "$tmp/wrong.key" "$tmp/data.tar.age"
age -d -i "$tmp/restore.key" "$tmp/data.tar.age" | python "$policy" extract "$tmp/restored-data"
cmp "$tmp/source-data/uploads/receipt.txt" "$tmp/restored-data/uploads/receipt.txt"
cmp "$tmp/source-data/state/review_checkpoint.json" "$tmp/restored-data/state/review_checkpoint.json"
[[ ! -e "$tmp/restored-data/state/stale.lock" ]]
tar -C "$tmp/source-data" -cf - uploads/receipt.txt state/review_checkpoint.json manifest.json state/stale.lock |
 age -r "$recipient" -o "$tmp/unsafe-data.tar.age"
if age -d -i "$tmp/restore.key" "$tmp/unsafe-data.tar.age" | python "$policy" extract "$tmp/rejected-data" >/dev/null 2>&1; then
 echo 'STOP unsafe extra /data file accepted'; exit 2
fi
[[ -z "$(find "$tmp/rejected-data" -mindepth 1 -print -quit)" ]]
mkdir -p "$tmp/unsafe-source/uploads" "$tmp/unsafe-source/state"
cp "$tmp/source-data/manifest.json" "$tmp/unsafe-source/manifest.json"
cp "$tmp/source-data/state/review_checkpoint.json" "$tmp/unsafe-source/state/review_checkpoint.json"
ln -s ../state/review_checkpoint.json "$tmp/unsafe-source/uploads/receipt.txt"
tar -C "$tmp/unsafe-source" -cf - uploads/receipt.txt state/review_checkpoint.json manifest.json |
 age -r "$recipient" -o "$tmp/symlink-data.tar.age"
if age -d -i "$tmp/restore.key" "$tmp/symlink-data.tar.age" | python "$policy" extract "$tmp/rejected-data" >/dev/null 2>&1; then
 echo 'STOP unsafe /data symlink accepted'; exit 2
fi
[[ -z "$(find "$tmp/rejected-data" -mindepth 1 -print -quit)" ]]
python "$policy" fence
echo 'PASS full synthetic WOKKER scope restore; no production data, provider or migration actions'
