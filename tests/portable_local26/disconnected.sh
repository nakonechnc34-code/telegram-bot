#!/usr/bin/env bash
set -euo pipefail
test "$1" = --github-hosted-local26
root=$2;revision=$3;receipt=$4
test "$(readlink /proc/self/ns/mnt)" != "$5"
test "$(readlink /proc/self/ns/net)" != "$6"
test "$(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev)" = lo
touch "$root/empty"
mount --bind "$root/empty" /etc/resolv.conf
runtime=
daemon=
cleanup() {
  set +e
  if test -f "$root/state/state.json" && test -S /var/run/docker.sock; then
    python3 -I "$root/release/local_run.py" "$root/state" destroy || true
  fi
  if test -n "$daemon"; then kill "$daemon" 2>/dev/null || true;wait "$daemon" || true;fi
  if test -n "$runtime"; then kill "$runtime" 2>/dev/null || true;wait "$runtime" || true;fi
}
trap cleanup EXIT
containerd --config "$root/runtime.toml" > "$root/runtime.offline.log" 2>&1 &
runtime=$!
for i in {1..30}; do
 if test -S "$root/runtime.sock"; then break;fi
 if ! kill -0 "$runtime";then tail -30 "$root/runtime.offline.log";exit 1;fi
 sleep 1
done
dockerd --containerd="$root/runtime.sock" --config-file="$root/config.json" --host=unix:///var/run/docker.sock \
 --data-root="$root/data" --exec-root="$root/exec" --pidfile="$root/pid" \
 --bridge=none --ip-forward=false --ip-masq=false --iptables=false --ip6tables=false \
 > "$root/daemon.offline.log" 2>&1 &
daemon=$!
for i in {1..60}; do
 if docker info >/dev/null 2>&1; then break;fi
 if ! kill -0 "$daemon";then tail -30 "$root/daemon.offline.log";exit 1;fi
 sleep 1
done
test "$(docker info --format '{{.DockerRootDir}}')" = "$root/data"
test -z "$(docker ps -aq)"
test ! -s /etc/resolv.conf
cd "$root/release"
python3 -I local_run.py --receipt-sha "$receipt" "$root/state" install "$revision"
python3 -I local_run.py "$root/state" restart-sales
python3 -I local_run.py --receipt-sha "$receipt" "$root/state" switch-sales "$PWD" "$revision"
python3 -I local_run.py "$root/state" rollback-sales
python3 -I local_run.py "$root/state" destroy
test -z "$(docker ps -aq)"
test -z "$(docker volume ls -q)"
echo LOCAL26_CLOSED_LIFECYCLE_OK
