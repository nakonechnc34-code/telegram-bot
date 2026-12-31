#!/usr/bin/env bash
# Disposable GitHub-hosted VM only. Called in a private mount + network namespace.
set -euo pipefail
test "$1" = --github-hosted-offline
test "$(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev)" = lo
test "$(readlink /proc/self/ns/mnt)" != "$(readlink /proc/1/ns/mnt)"
revision=$2
cd "$3"
file="wokker-off-$revision.tar.gz"
sha256sum --check "$file.sha256"
root=$(mktemp -d /tmp/wokoff.XXXXXXXX)
mkdir "$root/bundle"
tar -xzf "$file" -C "$root/bundle" --no-same-owner
cd "$root/bundle"

# Isolate even the Engine doing the import. No image cache, registry,
# bridge, host containers, inherited Docker configuration or resolvers.
touch "$root/empty"
mount --bind "$root/empty" /etc/resolv.conf
# The host containerd cannot see overlay mounts private to this namespace.
# Run the shim supervisor here too, with a separate gRPC socket and store.
cat > "$root/runtime.toml" <<EOF
version = 2
root = "$root/content"
state = "$root/runtime"
disabled_plugins = ["io.containerd.grpc.v1.cri"]
[grpc]
address = "$root/runtime.sock"
EOF
containerd --config "$root/runtime.toml" > "$root/runtime.log" 2>&1 &
runtime=$!
trap 'kill "$runtime" 2>/dev/null || true' EXIT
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
cleanup() {
    if test -f "$root/state/state.json"; then
        python3 -I offline.py "$root/state" destroy || true
    fi
    kill "$daemon" 2>/dev/null || true
    wait "$daemon" || true
    kill "$runtime" 2>/dev/null || true
    wait "$runtime" || true
}
trap cleanup EXIT
for i in {1..60}; do
    if docker -H "unix://$root/engine.sock" info >/dev/null 2>&1; then break; fi
    if ! kill -0 "$daemon"; then tail -30 "$root/daemon.log"; exit 1; fi
    sleep 1
done
mount --bind "$root/engine.sock" /var/run/docker.sock
test "$(docker info --format '{{.DockerRootDir}}')" = "$root/data"
test -z "$(docker image ls -aq)"
test ! -s /etc/resolv.conf
echo EMPTY_ENGINE_NETWORK_NONE
python3 -I offline.py "$root/state" install "$revision"
python3 -I offline.py "$root/state" restart-sales
# Force a replacement through the update and rollback paths using the same
# verified bytes. A future release must separately pass the same contract.
python3 -I offline.py "$root/state" switch-sales "$PWD" "$revision"
python3 -I offline.py "$root/state" rollback-sales
python3 -I offline.py "$root/state" destroy
test -z "$(docker ps -aq)"
test -z "$(docker volume ls -q)"
echo OFFLINE_REHEARSAL_OK
