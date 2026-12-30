#!/usr/bin/env bash
# Synthetic cross-platform target restore only. No actual VPS, database or credentials.
set -euo pipefail
umask 077
ulimit -c 0
[[ "${GITHUB_ACTIONS:-}" == true && "${WOKKER_TARGET_RESTORE_CROSS_PLATFORM:-}" == 1 && $# == 0 ]] || exit 2
export PG_MIGRATION_SYNTHETIC=1 # exact #880 fixture-only policy guard, after CI intent check
artifact="$RUNNER_TEMP/wokker-target-restore-artifact"
scope="$PWD/scope-fixture"
[[ "$(git -C "$scope" rev-parse HEAD)" == e3e69181f2d83150debf58b59e640e60f2a39fb9 ]]
fixtures="$scope/tests/fixtures"
policy="$scope/tests/pg17_migration_fixture_policy.py"
data_sql="$PWD/tests/fixtures/target_passphrase_cross_platform_data.sql"
tmp="$(mktemp -d)"
ref_id= target_id=
cleanup(){
 local failed=0
 for id in "$ref_id" "$target_id"; do
  if [[ -n "$id" ]]; then
   [[ "$id" =~ ^[a-f0-9]{64}$ ]] || { failed=1;continue; }
   docker rm -fv "$id" >/dev/null 2>&1 || failed=1
  fi
 done
 rm -rf -- "$tmp"
 (( failed==0 ))
}
trap cleanup EXIT
# Artifact is synthetic-only; strict known names and digest manifest before reading.
python3 - "$artifact" <<'PY'
import hashlib,re,sys
from pathlib import Path
p=Path(sys.argv[1])
names={"scope.dump.age","source.acl","source.catalog","source.data","source.roles","source.ext","source.locale"}
assert p.is_dir() and not p.is_symlink()
assert {x.name for x in p.iterdir()}==names|{"SHA256SUMS"}
assert all(x.is_file() and not x.is_symlink() and x.stat().st_size>0 and x.stat().st_size<10_000_000 for x in p.iterdir())
seen=set()
for line in (p/"SHA256SUMS").read_text().splitlines():
    m=re.fullmatch(r"([a-f0-9]{64})  ([a-z.]+)",line);assert m
    digest,name=m.groups();assert name in names and name not in seen;seen.add(name)
    h=hashlib.sha256()
    with (p/name).open("rb") as f:
        for chunk in iter(lambda:f.read(65536),b""):h.update(chunk)
    assert h.hexdigest()==digest
assert seen==names
assert (p/"scope.dump.age").open("rb").read(22)==b"age-encryption.org/v1\n"
print("PASS exact Windows synthetic ciphertext/manifest digest and names")
PY
# Verify official Linux age1.4 archive and publisher Sigsum before extraction.
curl -fsSL -o "$tmp/age.tar.gz" https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-linux-amd64.tar.gz
curl -fsSL -o "$tmp/age.tar.gz.proof" https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-linux-amd64.tar.gz.proof
printf '%s\n' '63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd  age.tar.gz' 'ceca6514c1e74e3e17de97e17736b0b1cfc59deab9a11bb9ac12ef4b2477f865  age.tar.gz.proof' | (cd "$tmp" && sha256sum --check --strict -)
printf '%s\n' 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIM1WpnEswJLPzvXJDiswowy48U+G+G1kmgwUE2eaRHZG' 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAz2WM5CyPLqiNjk7CLl4roDXwKhQ0QExXLebukZEZFS' > "$tmp/age.pub"
GOBIN="$tmp" GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org GONOSUMDB='' GOPRIVATE='' GOFLAGS='' go install sigsum.org/sigsum-go/cmd/sigsum-verify@v0.13.1
"$tmp/sigsum-verify" -k "$tmp/age.pub" -P sigsum-generic-2025-1 "$tmp/age.tar.gz.proof" < "$tmp/age.tar.gz"
python3 - "$tmp" <<'PY'
import os,sys,tarfile
from pathlib import Path
p=Path(sys.argv[1])
with tarfile.open(p/"age.tar.gz","r:gz") as t:
    matches=[m for m in t.getmembers() if m.name=="age/age"]
    assert len(matches)==1 and matches[0].isfile() and 0<matches[0].size<100_000_000
    with t.extractfile(matches[0]) as src,(p/"age").open("xb") as dst:
        while chunk:=src.read(65536):dst.write(chunk)
os.chmod(p/"age",0o500)
PY
[[ "$("$tmp/age" --version)" == v1.4.0 ]]
echo 'PASS official Linux age archive SHA256 and publisher Sigsum'
image_digest='postgres@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57'
docker pull "$image_digest" >/dev/null
[[ "$(docker image inspect --format '{{index .RepoDigests 0}}' "$image_digest")" == "$image_digest" ]]
echo "PG17_TRIXIE_IMAGE_DIGEST $image_digest"
boot(){
 POSTGRES_PASSWORD="$(openssl rand -hex 32)" docker run -d --network none --memory 2g --memory-swap 2g --ulimit core=0:0 \
   -e POSTGRES_PASSWORD -e POSTGRES_USER=fixture_admin -e POSTGRES_DB=postgres "$image_digest"
}
ref_id="$(boot)"; target_id="$(boot)"
admin(){ local id="$1";shift; docker exec -i -u postgres "$id" psql -X -q -At -v ON_ERROR_STOP=1 -U fixture_admin "$@"; }
for id in "$ref_id" "$target_id"; do
 [[ "$id" =~ ^[a-f0-9]{64}$ ]]
 [[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$id")" == none ]]
 [[ "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$id")" == 0 ]]
 [[ "$(docker inspect --format '{{.HostConfig.MemorySwap}}' "$id")" == "$(docker inspect --format '{{.HostConfig.Memory}}' "$id")" ]]
 for _ in $(seq 1 30);do
  if docker exec "$id" cat /proc/1/comm 2>/dev/null | grep -qx postgres && admin "$id" -d postgres -c 'SELECT 1' 2>/dev/null|grep -qx 1;then break;fi
  sleep 1
 done
 [[ "$(admin "$id" -d postgres -c 'SHOW server_version_num')" == 170012 ]]
 docker exec "$id" grep -qx 'VERSION_ID="13"' /etc/os-release
done
echo 'PASS two network-none Debian13 PG17.12 clusters, synthetic memory/swap and core limits'
roles(){
 admin "$1" -d postgres <<'SQL'
CREATE ROLE wokker_app_owner NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_push_news_definer NOLOGIN INHERIT NOBYPASSRLS;
CREATE ROLE wokker_push_news_sender LOGIN INHERIT NOBYPASSRLS;
CREATE ROLE wokker_stoplist_plan_owner NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_stoplist_plan_writer NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_yandex_runtime LOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_yandex_storage NOLOGIN NOINHERIT NOBYPASSRLS;
CREATE ROLE wokker_yandex_verifier NOLOGIN NOINHERIT NOBYPASSRLS;
SQL
}
make_db(){
 local id="$1" db="$2"
 [[ "$db" =~ ^wokker_(reference|target|truncated|abort)_fixture$ ]]
 admin "$id" -d postgres -c "CREATE DATABASE $db TEMPLATE template0 OWNER wokker_app_owner ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'en-US'"
 admin "$id" -d postgres -c "REVOKE ALL ON DATABASE $db FROM PUBLIC"
 admin "$id" -d "$db" <<'SQL'
CREATE SCHEMA extensions;
CREATE EXTENSION pgcrypto WITH SCHEMA extensions;
CREATE EXTENSION "uuid-ossp" WITH SCHEMA extensions;
CREATE EXTENSION pg_stat_statements WITH SCHEMA extensions;
REVOKE ALL ON SCHEMA extensions FROM PUBLIC;
SQL
 [[ "$(admin "$id" -d "$db" -c "SELECT encoding=6 AND datlocprovider='i' AND datlocale='en-US' AND datcollversion IS NOT DISTINCT FROM pg_database_collation_actual_version(oid) FROM pg_database WHERE datname=current_database()")" == t ]]
}
roles "$ref_id"; roles "$target_id"
make_db "$ref_id" wokker_reference_fixture
make_db "$target_id" wokker_target_fixture
make_db "$target_id" wokker_truncated_fixture
make_db "$target_id" wokker_abort_fixture
admin "$ref_id" -d postgres <<'SQL'
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN;
GRANT CREATE ON DATABASE wokker_reference_fixture TO wokker_stoplist_plan_owner,wokker_yandex_storage,wokker_yandex_verifier;
SQL
admin "$ref_id" -d wokker_reference_fixture < "$fixtures/pg17_migration_source.sql"
admin "$ref_id" -d postgres -c 'REVOKE CREATE ON DATABASE wokker_reference_fixture FROM wokker_stoplist_plan_owner,wokker_yandex_storage,wokker_yandex_verifier'
[[ "$(admin "$ref_id" -d wokker_reference_fixture < "$fixtures/pg17_migration_acl_guard.sql")" == 0 ]]
[[ "$(admin "$ref_id" -d wokker_reference_fixture < "$fixtures/pg17_migration_dependency_check.sql")" == 0 ]]
role_sql="SELECT rolname,rolcanlogin,rolinherit,rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls FROM pg_roles WHERE rolname IN ('wokker_push_news_definer','wokker_push_news_sender','wokker_stoplist_plan_owner','wokker_stoplist_plan_writer','wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier') ORDER BY 1"
manifest(){
 local id="$1" db="$2" prefix="$3"
 admin "$id" -d "$db" < "$fixtures/pg17_migration_acl_manifest.sql" > "$prefix.acl"
 admin "$id" -d "$db" < "$fixtures/pg17_migration_catalog.sql" > "$prefix.catalog"
 admin "$id" -d "$db" < "$data_sql" > "$prefix.data"
 admin "$id" -d postgres -c "$role_sql" > "$prefix.roles"
 admin "$id" -d "$db" -c 'SELECT extname,extversion FROM pg_extension ORDER BY 1' > "$prefix.ext"
 admin "$id" -d "$db" -c "SELECT current_setting('server_version_num'),datlocprovider,datlocale,datcollversion,pg_database_collation_actual_version(oid) FROM pg_database WHERE datname=current_database()" > "$prefix.locale"
}
manifest "$ref_id" wokker_reference_fixture "$tmp/reference"
for ext in acl catalog data roles ext;do
 if ! cmp -s "$artifact/source.$ext" "$tmp/reference.$ext";then
  echo "HOLD Windows/Linux synthetic manifest mismatch $ext"
  sha256sum "$artifact/source.$ext" "$tmp/reference.$ext"
  exit 2
 fi
done
# ICU version can differ by OS. Semantic fixture ordering/index checks must pass;
# real source-vs-target collation is a separate cutover requirement.
IFS='|' read -r sv sp sl scv sav < "$artifact/source.locale"
IFS='|' read -r tv tp tl tcv tav < "$tmp/reference.locale"
[[ "$sv" == 170012 && "$tv" == 170012 && "$sp" == i && "$tp" == i && "$sl" == en-US && "$tl" == en-US && -n "$scv" && "$scv" == "$sav" && -n "$tcv" && "$tcv" == "$tav" ]]
echo "PASS Windows/reference fixture catalog, data including ICU order, ACL and roles; ICU source=$scv target=$tcv"
# Never execute imported artifact SQL. Reconstruct only from reviewed local reference.
if grep -Eq '\b(anon|authenticated|service_role|PUBLIC)\b' "$tmp/reference.acl" || grep -Eiq 'WITH GRANT OPTION|PASSWORD' "$tmp/reference.acl";then
 echo 'HOLD unreviewed privilege in independent ACL manifest';exit 2
fi
docker cp "$tmp/age" "$target_id:/tmp/wokker-fixture-age"
docker cp "$artifact/scope.dump.age" "$target_id:/tmp/scope.dump.age"
python3 - "$artifact/scope.dump.age" "$tmp/truncated.age" <<'PY'
import sys
from pathlib import Path
raw=Path(sys.argv[1]).read_bytes()
assert len(raw)>100
Path(sys.argv[2]).write_bytes(raw[:-32])
PY
docker cp "$tmp/truncated.age" "$target_id:/tmp/truncated.age"
docker exec -u root "$target_id" chown postgres:postgres /tmp/wokker-fixture-age /tmp/scope.dump.age /tmp/truncated.age
docker exec -u root "$target_id" chmod 0500 /tmp/wokker-fixture-age
docker exec -u root "$target_id" chmod 0400 /tmp/scope.dump.age /tmp/truncated.age
[[ "$(docker exec -u postgres "$target_id" /tmp/wokker-fixture-age --version)" == v1.4.0 ]]
[[ "$(docker exec -u postgres "$target_id" sha256sum /tmp/wokker-fixture-age|cut -d' ' -f1)" == "$(sha256sum "$tmp/age"|cut -d' ' -f1)" ]]
pty_test(){ python3 tests/synthetic_linux_target_pty.py "$target_id" "$1"; }
pty_test wrong
pty_test list
docker cp "$target_id:/tmp/scope.toc" "$tmp/scope.toc"
# Exact previously reviewed #880 synthetic TOC closure. All stream bytes were
# drained and authenticated in the native Linux age process before this list.
python3 "$policy" toc "$tmp/scope.toc" "$tmp/scope.restore.toc"
docker cp "$tmp/scope.restore.toc" "$target_id:/tmp/scope.restore.toc"
docker exec -u root "$target_id" chown postgres:postgres /tmp/scope.restore.toc
docker exec -u root "$target_id" chmod 0400 /tmp/scope.restore.toc
app_schemas=(public wokker_push_policy wokker_push_runtime wokker_stoplists_plan wokker_vendor_reviews wokker_yandex_acl wokker_yandex_collector wokker_yandex_health wokker_yandex_ratings)
empty_public(){
 [[ "$(admin "$target_id" -d "$1" -c "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','S','v','m','f')")" == 0 ]]
 admin "$target_id" -d "$1" -c 'DROP SCHEMA public; ALTER DEFAULT PRIVILEGES FOR ROLE fixture_admin REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC'
}
empty_public wokker_truncated_fixture
pty_test truncated
# Even if pg_restore managed to commit before the final age authentication
# failure, this disposable DB is never promoted. Drop it and prove absence.
admin "$target_id" -d postgres -c 'DROP DATABASE wokker_truncated_fixture'
[[ "$(admin "$target_id" -d postgres -c "SELECT count(*) FROM pg_database WHERE datname='wokker_truncated_fixture'")" == 0 ]]
admin "$target_id" -d wokker_abort_fixture -c 'CREATE TABLE public.fixture_orders(id integer PRIMARY KEY); INSERT INTO public.fixture_orders VALUES (999)'
pty_test abort
[[ "$(admin "$target_id" -d wokker_abort_fixture -c 'SELECT count(*) FROM public.fixture_orders WHERE id=999')" == 1 ]]
[[ "$(admin "$target_id" -d wokker_abort_fixture -c "SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'wokker\\_%'")" == 0 ]]
admin "$target_id" -d postgres -c 'DROP DATABASE wokker_abort_fixture'
[[ "$(admin "$target_id" -d postgres -c "SELECT count(*) FROM pg_database WHERE datname='wokker_abort_fixture'")" == 0 ]]
echo 'PASS wrong phrase, truncated ciphertext, restore abort and disposable rollback'
empty_public wokker_target_fixture
pty_test restore
for n in "${app_schemas[@]}";do
 admin "$target_id" -d wokker_target_fixture <<SQL
REVOKE ALL ON SCHEMA $n FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA $n FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA $n FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA $n FROM PUBLIC;
SQL
done
admin "$target_id" -d wokker_target_fixture < "$tmp/reference.acl"
manifest "$target_id" wokker_target_fixture "$tmp/target"
for ext in acl catalog data roles ext locale;do
 if ! cmp -s "$tmp/reference.$ext" "$tmp/target.$ext";then
  echo "HOLD normalized target manifest mismatch $ext";sha256sum "$tmp/reference.$ext" "$tmp/target.$ext";exit 2
 fi
done
[[ "$(admin "$target_id" -d postgres -c "SELECT count(*) FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')")" == 0 ]]
[[ "$(admin "$target_id" -d wokker_target_fixture -c "SELECT count(*) FROM pg_namespace WHERE nspname IN ('auth','storage','vault')")" == 0 ]]
[[ "$(admin "$target_id" -d wokker_target_fixture -c "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE (n.nspname='public' OR n.nspname LIKE 'wokker\\_%') AND a.grantee=0 AND privilege_type='EXECUTE'")" == 0 ]]
[[ "$(admin "$target_id" -d wokker_target_fixture -c "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace CROSS JOIN LATERAL aclexplode(c.relacl) a WHERE (n.nspname='public' OR n.nspname LIKE 'wokker\\_%') AND a.grantee=0")" == 0 ]]
echo 'PASS exact normalized catalog/ACL/owner/data/roles and absent cloud PUBLIC grants'
# Match the reviewed #880 RLS semantics. The news definer has no policy on
# the claim table; its function must return NULL, not fabricate evidence.
[[ "$(admin "$target_id" -d wokker_target_fixture -c "BEGIN; SET LOCAL ROLE wokker_stoplist_plan_writer; SELECT set_config('wokker.stoplists_actor','91',true); SELECT count(*) FROM wokker_stoplists_plan.plan_drafts; ROLLBACK;" | grep -x 1)" == 1 ]] || { echo 'HOLD stoplist actor RLS'; exit 2; }
[[ "$(admin "$target_id" -d wokker_target_fixture -c "SET ROLE wokker_yandex_runtime; SELECT wokker_yandex_acl.fixture_verify(1); RESET ROLE")" == t ]] || { echo 'HOLD Yandex verifier'; exit 2; }
[[ "$(admin "$target_id" -d wokker_target_fixture -c "SELECT state FROM wokker_push_runtime.fixture_news_claim WHERE id=1")" == uncertain ]] || { echo 'HOLD preserved uncertain source state'; exit 2; }
[[ "$(admin "$target_id" -d wokker_target_fixture -c "SET ROLE wokker_push_news_sender; SELECT wokker_push_runtime.fixture_news_state() IS NULL; RESET ROLE")" == t ]] || { echo 'HOLD misleading news evidence'; exit 2; }
if admin "$target_id" -d wokker_target_fixture -c 'SET ROLE wokker_push_news_sender; SELECT * FROM wokker_push_runtime.fixture_news_claim' >/dev/null 2>&1;then echo 'HOLD unauthorized direct claim read';exit 2;fi
echo 'PASS actor RLS, verifier and unknown news evidence semantics'
if admin "$target_id" -d wokker_target_fixture -c "INSERT INTO public.fixture_orders(id,label,restaurant_id) VALUES(3,'Москва-Сити',1)" >/dev/null 2>&1;then echo 'HOLD ICU duplicate unique index accepted';exit 2;fi
echo 'PASS Windows age1.4 ciphertext -> native Linux age1.4 -> PG17.12 ICU target, exact normalized owner/ACL/RLS/sequence/data manifests; cloud roles absent'
trap - EXIT
cleanup
echo 'PASS disposable target cleanup; no production data, VPS or cutover'
