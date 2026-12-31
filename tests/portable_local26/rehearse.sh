#!/usr/bin/env bash
# GitHub-hosted nested CI engine only. Do not execute on a real VPS.
set -euo pipefail
test "${1:-}" = --github-hosted-local26
revision=$2
test -z "$(ls -A /work)"
test ! -S /var/run/docker.sock
root=$(mktemp -d /work/local26.XXXXXXXX)
cp -a --no-preserve=ownership /source "$root/source"
cd "$root/source"
cat > "$root/runtime.toml" <<EOF
version = 2
root = "$root/content"
state = "$root/runtime"
disabled_plugins = ["io.containerd.grpc.v1.cri"]
[grpc]
address = "$root/runtime.sock"
EOF
echo '{}' > "$root/config.json"
runtime=
daemon=
stop_engine() {
  set +e
  if test -n "$daemon"; then kill "$daemon" 2>/dev/null || true; wait "$daemon" || true; fi
  if test -n "$runtime"; then kill "$runtime" 2>/dev/null || true; wait "$runtime" || true; fi
  daemon= runtime=
  set -e
}
trap stop_engine EXIT
containerd --config "$root/runtime.toml" > "$root/runtime.connected.log" 2>&1 &
runtime=$!
for i in {1..30}; do
  if test -S "$root/runtime.sock"; then break; fi
  if ! kill -0 "$runtime"; then tail -30 "$root/runtime.connected.log"; exit 1; fi
  sleep 1
done
# This nested Engine can reach only public dependency/image sources during
# build, has no host Docker socket, and no existing containers or data.
dockerd --containerd="$root/runtime.sock" --config-file="$root/config.json" --host=unix:///var/run/docker.sock \
 --data-root="$root/data" --exec-root="$root/exec" --pidfile="$root/pid" --bip=172.30.0.1/24 \
 > "$root/daemon.connected.log" 2>&1 &
daemon=$!
for i in {1..60}; do
  if docker info >/dev/null 2>&1; then break; fi
  if ! kill -0 "$daemon"; then tail -30 "$root/daemon.connected.log"; exit 1; fi
  sleep 1
done
test "$(docker info --format '{{.DockerRootDir}}')" = "$root/data"
test -z "$(docker ps -aq)"
/opt/build-env/bin/python "$root/source/tests/portable_local26/build_local.py" --build-local "$revision" "$root/release"
receipt=$(sha256sum "$root/release/local-receipt.json" | cut -d' ' -f1)
test -z "$(docker ps -aq)"
stop_engine
# Reopen the very same local image store under a disconnected Engine. No data
# from a user machine; only the images built above. Distinct test namespace.
mnt=$(readlink /proc/self/ns/mnt)
net=$(readlink /proc/self/ns/net)
unshare --net --mount --propagation private -- bash /source/tests/portable_local26/disconnected.sh \
 --github-hosted-local26 "$root" "$revision" "$receipt" "$mnt" "$net"
