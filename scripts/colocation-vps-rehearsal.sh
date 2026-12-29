#!/usr/bin/env bash
# Test-only host rehearsal, based on immutable #885; never a deployment command.
set -Eeuo pipefail
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
readonly SOURCE_SHA='523831e222bcdc7f97afb4c20f709c1b99aed1ef'
readonly SOURCE_TREE='b5be03dcab919617dfa1b4fc9dd4e586445876e1'
readonly PY_LOCK_SHA256='5dfca3495f7e01435b07aea2bfb634f9c83e9e06d8c705bf7f9728fd5ac8ca51'
readonly PROJECT='wokker-colocation-vps-fixture'
readonly APP_IMAGE='wokker-colocation-vps-fixture:ci'
readonly PG_IMAGE='postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57'
readonly NGINX_IMAGE='nginx@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce'
die() { printf 'HOLD: %s\n' "$*" >&2; exit 1; }
if [[ $# == 2 && $1 == --test-only && $2 == --fetch-source ]]; then
    fetch_source=1
elif [[ $# == 3 && $1 == --test-only && $2 == --source-repo ]]; then
    fetch_source=0
else
    die 'usage: sudo bash scripts/colocation-vps-rehearsal.sh --test-only --fetch-source (or --source-repo /trusted/git/repo)'
fi
[[ $(id -u) == 0 ]] || die 'local rootful Docker operator required'
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] || die 'locked linux amd64 fixture only'
for c in docker git tar openssl sha256sum python3 ss flock realpath awk sort; do
    command -v "$c" >/dev/null || die "missing prerequisite: $c"
done
[[ -S /var/run/docker.sock ]] || die 'local Docker socket missing'
[[ -z ${DOCKER_HOST:-} && -z ${DOCKER_CONTEXT:-} ]] || die 'ambient Docker endpoint refused'
if (( ! fetch_source )); then
    repo=$(realpath -e -- "$3")
    [[ -d $repo ]] || die 'trusted source repository required'
fi
# Same project may never run twice. No global pruning, host package installs,
# native PostgreSQL actions, source credentials or remote Docker endpoint.
exec 9>/run/lock/wokker-colocation-vps-fixture.lock
flock -n 9 || die 'another fixture invocation is active'
work=$(mktemp -d /var/tmp/wokker-colocation-vps-fixture.XXXXXXXX)
readonly work
mkdir -m 700 "$work/docker-config"
touch "$work/empty.env"
export FIXTURE_DOCKER_CONFIG="$work/docker-config"
dock() {
    env -i PATH="$PATH" HOME="$work" docker --config "$FIXTURE_DOCKER_CONFIG" --host unix:///var/run/docker.sock "$@"
}
compose() {
    env -i PATH="$PATH" HOME="$work" COLOCATION_TLS_DIR="$COLOCATION_TLS_DIR" COLOCATION_CA_SHA256="$COLOCATION_CA_SHA256" \
        docker --config "$FIXTURE_DOCKER_CONFIG" --host unix:///var/run/docker.sock compose \
        --project-name "$PROJECT" --env-file "$work/empty.env" -f "$work/src/compose.colocation-test.yml" "$@"
}
# On failure leave exact diagnostics and volumes; stop only containers owned
# by this invocation (Compose project and working-directory labels must match).
armed=0
finish() {
    rc=$?
    if (( rc != 0 )); then
        if (( armed )); then
            ids=$(dock ps -aq --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.project.working_dir=$work/src" || true)
            if [[ -n "$ids" ]]; then
                while read -r id; do
                    [[ $id =~ ^[0-9a-f]{12,64}$ ]] && dock stop "$id" >/dev/null 2>&1 || true
                done <<< "$ids"
            fi
        fi
        printf 'FIXTURE_HOLD exit=%s; exact workspace retained: %s\n' "$rc" "$work" >&2
    fi
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
ver=$(dock version --format '{{.Server.Version}}')
cv=$(dock compose version --short)
at_least() { [[ $(printf '%s\n' "$2" "$1" | sort -V | head -n1) == "$2" ]]; }
at_least "$ver" 26.0.0 || die 'Docker server 26+ required'
at_least "${cv#v}" 2.26.0 || die 'Compose 2.26+ required'
[[ $(dock info --format '{{.OSType}} {{.Architecture}}') == 'linux x86_64' ]] || die 'local linux amd64 Docker required'
# Conservative margin for fixed 5.125 GiB fixture caps and 4 CPU quotas.
awk '/^MemAvailable:/{ok=($2 >= 6*1024*1024)} END{exit !ok}' /proc/meminfo || die 'less than 6 GiB available memory'
[[ $(nproc) -ge 4 ]] || die 'fewer than four available CPU cores'
# Verify free space in both temporary and Docker data filesystems before build.
docker_root=$(dock info --format '{{.DockerRootDir}}')
for p in "$work" "$docker_root"; do
    df -Pk "$p" | awk 'NR==2{exit !(($4>=8*1024*1024)&&($4/$2>=0.2))}' || die 'storage margin below 8 GiB or 20 percent'
done
# Label and exact-name conflicts both fail; inventory errors cannot be mistaken for absence.
dock ps -a --format '{{.Names}}' > "$work/container-names"
dock ps -aq --filter "label=com.docker.compose.project=$PROJECT" > "$work/project-containers"
dock volume ls --format '{{.Name}}' > "$work/volume-names"
dock volume ls -q --filter "label=com.docker.compose.project=$PROJECT" > "$work/project-volumes"
dock network ls --format '{{.Name}}' > "$work/network-names"
dock network ls -q --filter "label=com.docker.compose.project=$PROJECT" > "$work/project-networks"
dock image ls --format '{{.Repository}}:{{.Tag}}' > "$work/image-names"
[[ ! -s "$work/project-containers" && ! -s "$work/project-volumes" && ! -s "$work/project-networks" ]] || die 'existing fixture project resources'
! grep -Eq "^$PROJECT(-|_)" "$work/container-names" || die 'existing fixture container name'
! grep -Eq "^$PROJECT(_|-)" "$work/volume-names" || die 'existing fixture volume name'
! grep -Eq "^$PROJECT(_|-)" "$work/network-names" || die 'existing fixture network name'
! grep -Fxq "$APP_IMAGE" "$work/image-names" || die 'existing fixture app image tag'
# No port is published on Docker 26 (including loopback: older Docker versions
# may expose localhost-published ports to adjacent L2 hosts). Refuse 18084
# collisions anyway, to keep the separate #885 loopback fixture untouched.
port_list=$(ss -H -ltn 'sport = :18084')
[[ -z $port_list ]] || die 'port 18084 is occupied'
dock ps --format '{{.Ports}}' > "$work/published-ports"
! grep -Eq '(^|[ :])18084->' "$work/published-ports" || die 'Docker port 18084 is occupied'
# Public fetch mode creates only a fresh private bare Git repository. The
# literal HTTPS source is fixed; no inherited Git credentials/proxy/helpers,
# redirect, interactive prompt, SSH, file remote, or other protocol fallback.
git_clean() {
    env -i PATH="$PATH" HOME="$work" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 \
        git -c protocol.allow=never -c protocol.https.allow=always \
        -c http.followRedirects=false -c http.sslVerify=true -c http.proxy= \
        -c credential.helper= -c core.hooksPath=/dev/null "$@"
}
if (( fetch_source )); then
    repo="$work/source.git"
    git_clean init --bare -q "$repo"
    git_clean -C "$repo" fetch --no-tags --depth=1 https://github.com/nakonechnc34-code/telegram-bot.git "$SOURCE_SHA"
fi
# Read only the pinned Git object, never build from a worktree or remote branch.
git_read() { git_clean -c safe.directory="$repo" -C "$repo" "$@"; }
[[ $(git_read rev-parse --verify "$SOURCE_SHA^{commit}") == "$SOURCE_SHA" ]] || die 'pinned #885 commit missing'
[[ $(git_read rev-parse "$SOURCE_SHA^{tree}") == "$SOURCE_TREE" ]] || die 'pinned source tree mismatch'
git_read archive --format=tar "$SOURCE_SHA" > "$work/source.tar"
printf 'FIXTURE_SOURCE_COMMIT=%s\n' "$SOURCE_SHA"
printf 'FIXTURE_SOURCE_TREE=%s\n' "$(git_read rev-parse "$SOURCE_SHA^{tree}")"
printf 'FIXTURE_SOURCE_TAR_SHA256=%s\n' "$(sha256sum "$work/source.tar" | cut -d' ' -f1)"
mkdir -m 700 "$work/src"
tar -xf "$work/source.tar" -C "$work/src" --no-same-owner --same-permissions
cd "$work/src"
# Pin the exact Python package resolution and Debian amd64 package versions
# reported by successful #885 run 52620498571. Any unavailable pin fails closed.
cat > requirements.txt <<'LOCK'
Pillow==13.0.0
aiohappyeyeballs==2.7.1
aiohttp==3.14.5
aiosignal==1.4.0
asyncpg==0.32.0
attrs==26.1.0
bleach==6.4.0
certifi==2026.11.20
cffi==2.1.1
charset-normalizer==3.5.3
cryptography==51.0.1
et-xmlfile==2.0.0
frozenlist==1.8.0
google-auth==2.48.0
http-ece==1.2.3
idna==3.22
iniconfig==2.3.1
lxml==6.2.1
multidict==7.3.0
openpyxl==3.1.5
pluggy==1.7.0
propcache==0.5.4
psycopg2-binary==2.9.13
py-vapid==1.9.6
pyasn1==0.6.5
pyasn1-modules==0.4.2
pycparser==3.12
pygments==2.21.1
pytest==9.2.0
python-docx==1.2.0
python-dotenv==1.2.5
pywebpush==2.5.0
reportlab==5.2.0
requests==2.34.2
rsa==4.9.1
sentry-sdk==3.1.0
tinycss2==1.5.1
typing_extensions==4.16.0
urllib3==2.8.1
webencodings==0.6.1
yarl==1.25.1
LOCK
actual_lock=$(sha256sum requirements.txt | cut -d' ' -f1)
[[ $actual_lock == "$PY_LOCK_SHA256" ]] || die 'Python dependency lock mismatch'
printf 'FIXTURE_PYTHON_LOCK_SHA256=%s\n' "$actual_lock"
# #885 did not record nginx digest; this is the immutable digest from the
# successful zero-port wrapper CI run 52623285871. No mutable tag fallback.
dock pull "$NGINX_IMAGE" >/dev/null
export NGINX_IMAGE PG_IMAGE PROJECT APP_IMAGE
printf 'FIXTURE_NGINX_IMAGE=%s\n' "$NGINX_IMAGE"
printf 'FIXTURE_PG_IMAGE=%s\n' "$PG_IMAGE"
# Modify only disposable archive copies; keep original #885 Git objects intact.
python3 - <<'PY'
from pathlib import Path
import os
def replace_once(text, old, new):
    if text.count(old)!=1:
        raise RuntimeError("pinned fixture structure drift")
    return text.replace(old,new,1)
p=Path("Dockerfile.lean")
t=p.read_text()
t=replace_once(t,"FROM python:3.11-slim AS runtime_dependencies",
    "FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d AS runtime_dependencies")
t=replace_once(t,"curl fonts-noto-core libatomic1 libstdc++6","libbrotli1=1.1.0-2+deb13u1 libkrb5support0=1.21.3-5+deb13u2 libcom-err2=1.47.2-3+b12 libk5crypto3=1.21.3-5+deb13u2 libkeyutils1=1.6.3-6 libkrb5-3=1.21.3-5+deb13u2 libgssapi-krb5-2=1.21.3-5+deb13u2 libunistring5=1.3-2 libidn2-0=2.3.8-2 libsasl2-modules-db=2.1.28+dfsg1-9 libsasl2-2=2.1.28+dfsg1-9 libldap2=2.6.10+dfsg-1 libnghttp2-14=1.64.0-1.1+deb13u2 libnghttp3-9=1.8.0-1 libpsl5t64=0.21.2-1.1+b1 libp11-kit0=0.25.5-3 libtasn1-6=4.20.0-2+deb13u1 libgnutls30t64=3.8.9-3+deb13u4 librtmp1=2.4+20151223.gitfa8646d.1-2+b5 libssh2-1t64=1.11.1-1+deb13u2 libcurl4t64=8.14.1-2+deb13u7 curl=8.14.1-2+deb13u7 fonts-noto-mono=20201225-2 fonts-noto-core=20201225-2 libatomic1=14.2.0-19 libstdc++6=14.2.0-19")
t=replace_once(t,"pip install --no-cache-dir -r requirements.txt","pip install --no-cache-dir --no-deps -r requirements.txt && pip check")
p.write_text(t)
p=Path("compose.colocation-test.yml")
t=p.read_text()
t=replace_once(t,"name: wokker-colocation-fixture","name: "+os.environ["PROJECT"])
t=replace_once(t,"image: postgres:17","image: "+os.environ["PG_IMAGE"])
if t.count("image: wokker-colocation-fixture:ci")!=2:
    raise RuntimeError("fixture app image drift")
t=t.replace("image: wokker-colocation-fixture:ci","image: "+os.environ["APP_IMAGE"])
t=replace_once(t,"image: nginx:stable-alpine","image: "+os.environ["NGINX_IMAGE"])
t=replace_once(t,'    ports:\n      - "127.0.0.1:18084:8081"\n',"")
t=replace_once(t,"  ingress:\n    driver: bridge","  ingress:\n    driver: bridge\n    internal: true")
p.write_text(t)
PY
# Original #885 TLS generation, restricted to this invocation.
set -eu
d="$work/tls"
mkdir -m 755 "$d"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-ca -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' -keyout "$d/ca.key" -out "$d/ca.crt" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj /CN=pg-fixture.wokker.test -keyout "$d/server.key" -out "$d/server.csr" >/dev/null 2>&1
printf 'subjectAltName=DNS:pg-fixture.wokker.test\nextendedKeyUsage=serverAuth\n' > "$d/extensions"
openssl x509 -req -in "$d/server.csr" -CA "$d/ca.crt" -CAkey "$d/ca.key" -CAcreateserial -days 1 -extfile "$d/extensions" -out "$d/server.crt" >/dev/null 2>&1
dock pull "$PG_IMAGE"
pguid=$(dock run --rm --network none --entrypoint id "$PG_IMAGE" -u postgres)
pggid=$(dock run --rm --network none --entrypoint id "$PG_IMAGE" -g postgres)
chown "$pguid:$pggid" "$d/server.key"
chmod 0600 "$d/server.key"
chmod 0644 "$d/ca.crt" "$d/server.crt"
printf '%s\n' 'local all all trust' 'hostnossl all all 0.0.0.0/0 reject' 'hostnossl all all ::/0 reject' 'hostssl all all 0.0.0.0/0 scram-sha-256' 'hostssl all all ::/0 scram-sha-256' > "$d/pg_hba.conf"
chmod 0644 "$d/pg_hba.conf"
export COLOCATION_TLS_DIR="$d"
export COLOCATION_CA_SHA256="$(sha256sum "$d/ca.crt" | cut -d' ' -f1)"
# Verify rendered Compose before any fixture container creation.
compose --profile bootstrap config --format json > "$work/rendered.json"
python3 - "$work/rendered.json" <<'PY'
import json,sys,os
with open(sys.argv[1]) as f: c=json.load(f)
assert c["name"]==os.environ["PROJECT"]
assert set(c["services"])=={"db","bootstrap","app","proxy"}
assert all(n.get("internal") is True and not n.get("external") for n in c["networks"].values())
assert set(c["volumes"])=={"fixture_db","fixture_uploads"}
assert all(not v.get("external") for v in c["volumes"].values())
for service in c["services"].values():
    assert not service.get("ports") and not service.get("privileged")
    assert not service.get("network_mode") and not service.get("env_file")
    assert not service.get("devices")
PY
compose config --quiet
compose build app
dock image inspect "$APP_IMAGE" --format='synthetic_lean_image_bytes={{.Size}}'
armed=1
# Original #885 migration/ACL/bootstrap steps on disposable PG17 only.
set -eu
compose up -d --wait --wait-timeout 120 db
compose exec -T db psql -v ON_ERROR_STOP=1 -U wokker_fixture_admin -d wokker_colocation_fixture <<'SQL'
CREATE ROLE wokker_fixture_migrator LOGIN PASSWORD 'fixture_operator_only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
CREATE ROLE wokker_legacy_runtime LOGIN PASSWORD 'fixture_runtime_only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE wokker_colocation_fixture TO wokker_fixture_migrator,wokker_legacy_runtime;
GRANT USAGE,CREATE ON SCHEMA public TO wokker_fixture_migrator;
GRANT USAGE ON SCHEMA public TO wokker_legacy_runtime;
SQL
compose --profile bootstrap run --rm --no-deps bootstrap
compose exec -T db psql -v ON_ERROR_STOP=1 -U wokker_fixture_admin -d wokker_colocation_fixture <<'SQL'
SET ROLE wokker_fixture_migrator;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
GRANT SELECT ON users,restaurants,control_guest_identity_history,web_sessions TO wokker_legacy_runtime;
GRANT SELECT(restaurant_key,window_text) ON procurement_receiving TO wokker_legacy_runtime;
GRANT UPDATE(last_seen_at) ON users TO wokker_legacy_runtime;
GRANT UPDATE(last_used_at) ON web_sessions TO wokker_legacy_runtime;
GRANT INSERT ON restaurants,admin_audit,web_sessions TO wokker_legacy_runtime;
GRANT DELETE ON web_sessions TO wokker_legacy_runtime;
GRANT USAGE ON SEQUENCE admin_audit_id_seq TO wokker_legacy_runtime;
-- Only empty-fixture background loop queries; not production ACL.
GRANT SELECT ON control_schedules,sales_telegram_schedules TO wokker_legacy_runtime;
GRANT UPDATE(next_due) ON control_schedules TO wokker_legacy_runtime;
GRANT SELECT(check_id,user_id,updated_at),UPDATE(updated_at) ON control_receipt_uploads TO wokker_legacy_runtime;
GRANT DELETE ON control_receipt_uploads TO wokker_legacy_runtime;
RESET ROLE;
SQL
http_smoke() {
    # Execute exact smoke source in the isolated nonroot app, switching only
    # its test endpoint to private proxy DNS. No host forwarding or public port.
    compose exec -T -e COLOCATION_TEST_ONLY=1 app python -c \
        'import sys; ns={"__name__":"fixture"}; exec(compile(sys.stdin.read(),"synthetic-http-fixture","exec"),ns); ns["BASE"]="http://proxy:8081"; ns["main"]()' "$1" < tests/colocation_http_fixture.py
}
set -eu
compose up -d --wait --no-build --wait-timeout 120 proxy
dbid=$(compose ps -q db)
appid=$(compose ps -q app)
proxyid=$(compose ps -q proxy)
export dbid appid proxyid
python3 - <<'PY'
import json,os,subprocess
docker=['docker','--config',os.environ['FIXTURE_DOCKER_CONFIG'],'--host','unix:///var/run/docker.sock']
db,app,proxy=json.loads(subprocess.check_output(docker+['inspect',os.environ['dbid'],os.environ['appid'],os.environ['proxyid']],env={'PATH':os.environ['PATH']}))
assert not db['HostConfig']['PortBindings'] and not app['HostConfig']['PortBindings']
assert not proxy['HostConfig']['PortBindings']
for container, ram, cpu in ((db,3*1024**3,2),(app,2*1024**3,1.75),(proxy,128*1024**2,0.25)):
    assert container['HostConfig']['Memory']==ram and container['HostConfig']['NanoCpus']==int(cpu*10**9)
private=set(app['NetworkSettings']['Networks'])
assert len(private)==1 and set(db['NetworkSettings']['Networks'])==private
ingress=set(proxy['NetworkSettings']['Networks'])-private
assert len(ingress)==1 and private.issubset(proxy['NetworkSettings']['Networks'])
name=next(iter(private))
network=json.loads(subprocess.check_output(docker+['network','inspect',name],env={'PATH':os.environ['PATH']}))[0]
assert network['Internal'] is True
edge=json.loads(subprocess.check_output(docker+['network','inspect',next(iter(ingress))],env={'PATH':os.environ['PATH']}))[0]
assert edge['Internal'] is True
assert app['Config']['User']=='10001:10001' and app['HostConfig']['ReadonlyRootfs'] is True
assert not any(c['HostConfig']['Privileged'] for c in (db,app,proxy))
assert app['HostConfig']['CapDrop']==['ALL'] and 'no-new-privileges:true' in app['HostConfig']['SecurityOpt']
print('INTERNAL_NETWORK_NO_DB_PORT_RESOURCE_CAPS_OK')
PY
result=$(compose exec -T db psql -At -U wokker_fixture_admin -d wokker_colocation_fixture -v ON_ERROR_STOP=1 -c "SELECT (count(*)>=4 AND bool_and(s.ssl))::text FROM pg_stat_activity a JOIN pg_stat_ssl s USING(pid) WHERE a.usename='wokker_legacy_runtime' AND a.datname=current_database()")
test "$result" = 'true'
result=$(compose exec -T db psql -At -U wokker_fixture_admin -d wokker_colocation_fixture -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM pg_stat_activity WHERE usename='wokker_fixture_migrator'")
test "$result" = '0'
compose exec -T app python - <<'PY'
import os,psycopg2
from pathlib import Path
assert os.geteuid()==10001
p=Path('/data/uploads/colocation-fixture.txt'); p.write_text('synthetic only')
assert p.read_text()=='synthetic only'
try:
    psycopg2.connect(host='pg-fixture.wokker.test',port=5432,dbname='wokker_colocation_fixture',user='wokker_legacy_runtime',password='fixture_runtime_only',sslmode='disable',connect_timeout=3)
except psycopg2.OperationalError as e:
    assert 'pg_hba.conf rejects connection' in str(e)
else:
    raise AssertionError('plaintext accepted')
print('NONROOT_UPLOAD_AND_PLAINTEXT_REJECTED_OK')
PY
http_smoke initial
dock stats --no-stream --format 'synthetic_resource {{.Name}} {{.MemUsage}} {{.CPUPerc}}' "$dbid" "$appid" "$proxyid"
compose exec -T db psql -At -U wokker_fixture_admin -d wokker_colocation_fixture -c "SELECT 'synthetic_database_bytes='||pg_database_size(current_database())"
sleep 16
compose logs app > "$work/app.logs"
if grep -Eq 'CONTROL schedule generation failed|CONTROL expired receipt upload cleanup failed|Sales Telegram schedule failed|CONTROL email worker failed' "$work/app.logs"; then exit 1; fi
set -eu
compose down
compose up -d --wait --no-build --wait-timeout 120 db app proxy
for svc in db app proxy; do
    cid=$(compose ps -q "$svc")
    [[ $(dock inspect "$cid" --format '{{json .HostConfig.PortBindings}}') =~ ^(null|\{\})$ ]] || die 'host binding detected after restart'
done
http_smoke restart
compose exec -T app python -c "from pathlib import Path; assert Path('/data/uploads/colocation-fixture.txt').read_text()=='synthetic only'"
sleep 16
compose logs app > "$work/app.logs"
if grep -Eq 'CONTROL schedule generation failed|CONTROL expired receipt upload cleanup failed|Sales Telegram schedule failed|CONTROL email worker failed' "$work/app.logs"; then exit 1; fi
# Ensure all exact fixture resources belong to this invocation before deletion.
dock ps -aq --filter "label=com.docker.compose.project=$PROJECT" > "$work/owned-all"
dock ps -aq --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.project.working_dir=$work/src" > "$work/owned-exact"
sort -o "$work/owned-all" "$work/owned-all"
sort -o "$work/owned-exact" "$work/owned-exact"
cmp -s "$work/owned-all" "$work/owned-exact" || die 'fixture ownership drift'
for v in "$PROJECT"_fixture_db "$PROJECT"_fixture_uploads; do
    [[ $(dock volume inspect "$v" --format '{{index .Labels "com.docker.compose.project"}}') == "$PROJECT" ]] || die 'volume ownership drift'
done
for n in "$PROJECT"_private "$PROJECT"_ingress; do
    [[ $(dock network inspect "$n" --format '{{index .Labels "com.docker.compose.project"}}') == "$PROJECT" ]] || die 'network ownership drift'
done
compose --profile bootstrap down -v
after_containers=$(dock ps -aq --filter "label=com.docker.compose.project=$PROJECT")
after_volumes=$(dock volume ls -q --filter "label=com.docker.compose.project=$PROJECT")
after_networks=$(dock network ls -q --filter "label=com.docker.compose.project=$PROJECT")
[[ -z $after_containers && -z $after_volumes && -z $after_networks ]] || die "fixture cleanup incomplete"
dock image rm "$APP_IMAGE" >/dev/null
armed=0
cd /
rm -rf -- "$work"
trap - EXIT
printf 'FIXTURE_SUCCESS: zero host ports, internal HTTP, TLS/nonroot/ACL/persistence verified; exact fixture removed\n'
