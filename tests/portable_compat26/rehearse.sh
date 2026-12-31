#!/usr/bin/env bash
# GitHub-hosted disposable nested test engine only. Never run on VPS.
set -euo pipefail
test "${1:-}" = --github-hosted-compat26
test "$(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev)" = lo
test -n "$2" && test -n "$3"
test "$(readlink /proc/self/ns/mnt)" != "$2"
test "$(readlink /proc/self/ns/net)" != "$3"
echo COMPAT26_PRIVATE_NAMESPACES_OK
test -z "$(ls -A /work)"
sha=362a7bbef172778c4fbb62618fc9967838f45ade
expected=25df91f966e59a96037ae0e8187f869aa9a2868532c8553216b13b42778d3a12
file="wokker-off-$sha.tar.gz"
printf '%s  %s\n' "$expected" "/bundle/$file" | sha256sum -c -
dpkg-query -W docker.io docker-cli docker-compose
dockerd --version | grep -Eq '^Docker version 26\.1\.5\+dfsg1,'
docker compose version --short | grep -Eq '^v?2\.26\.1-4$'
test ! -S /var/run/docker.sock
mkdir -p /var/run
touch /var/run/docker.sock
root=$(mktemp -d /work/wokoff.XXXXXXXX)
mkdir "$root/bundle"
tar -xzf "/bundle/$file" -C "$root/bundle" --no-same-owner
cd "$root/bundle"
# Companion is separately reviewed source; original artifact remains unchanged.
cp /offline26.py ./offline26.py
touch "$root/empty"
mount --bind "$root/empty" /etc/resolv.conf
cat > "$root/runtime.toml" <<EOF
version = 2
root = "$root/content"
state = "$root/runtime"
disabled_plugins = ["io.containerd.grpc.v1.cri"]
[grpc]
address = "$root/runtime.sock"
EOF
runtime=
daemon=
cleanup() {
  set +e
  if test -f "$root/state/state.json" && test -S /var/run/docker.sock; then
    python3 -I offline26.py "$root/state" destroy || true
  fi
  if test -n "$daemon"; then kill "$daemon" 2>/dev/null || true; wait "$daemon" || true; fi
  if test -n "$runtime"; then kill "$runtime" 2>/dev/null || true; wait "$runtime" || true; fi
}
trap cleanup EXIT
containerd --config "$root/runtime.toml" > "$root/runtime.log" 2>&1 &
runtime=$!
for i in {1..30}; do
  if test -S "$root/runtime.sock"; then break; fi
  if ! kill -0 "$runtime"; then tail -20 "$root/runtime.log"; exit 1; fi
  sleep 1
done
test -S "$root/runtime.sock"
echo '{}' > "$root/config.json"
dockerd --containerd="$root/runtime.sock" --config-file="$root/config.json" --host="unix://$root/engine.sock" \
 --data-root="$root/data" --exec-root="$root/exec" --pidfile="$root/pid" \
 --bridge=none --ip-forward=false --ip-masq=false --iptables=false --ip6tables=false \
 > "$root/daemon.log" 2>&1 &
daemon=$!
for i in {1..60}; do
  if docker -H "unix://$root/engine.sock" info >/dev/null 2>&1; then break; fi
  if ! kill -0 "$daemon"; then tail -30 "$root/daemon.log"; exit 1; fi
  sleep 1
done
mount --bind "$root/engine.sock" /var/run/docker.sock
test "$(docker info --format '{{.DockerRootDir}}')" = "$root/data"
docker version --format '{{.Server.Version}}' | grep -Eq '^26\.1\.5\+dfsg1$'
docker compose version --short | grep -Eq '^v?2\.26\.1-4$'
test -z "$(docker image ls -aq)"
test ! -s /etc/resolv.conf
echo COMPAT26_EMPTY_ENGINE_NETWORK_NONE
# Execute unchanged original artifact through the narrow Compose syntax companion; no rebuild/benchmark.
python3 -I offline26.py "$root/state" install "$sha"
python3 -I offline26.py "$root/state" restart-sales
python3 -I offline26.py "$root/state" switch-sales "$PWD" "$sha"
python3 -I offline26.py "$root/state" rollback-sales
python3 -I offline26.py "$root/state" destroy
test -z "$(docker ps -aq)"
test -z "$(docker volume ls -q)"
echo COMPAT26_OFFLINE_REHEARSAL_OK
