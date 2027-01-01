#!/usr/bin/env bash
# Synthetic hosted CI only. No host socket, no real data, no network.
set -euo pipefail
test "${1:-}" = --github-hosted-stage-only
rev=$2
test -z "$(ls -A /work)"
test ! -S /var/run/docker.sock
test "$(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev)" = lo
root=$(mktemp -d /work/sales-stage.XXXXXXXX)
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
runtime= daemon=
cleanup(){
  set +e
  if test -n "$daemon"; then kill "$daemon" 2>/dev/null; wait "$daemon" 2>/dev/null; fi
  if test -n "$runtime"; then kill "$runtime" 2>/dev/null; wait "$runtime" 2>/dev/null; fi
}
trap cleanup EXIT
containerd --config "$root/runtime.toml" > "$root/runtime.log" 2>&1 &
runtime=$!
for i in {1..30}; do
  if test -S "$root/runtime.sock"; then break; fi
  if ! kill -0 "$runtime"; then tail -30 "$root/runtime.log"; exit 1; fi
  sleep 1
done
dockerd --containerd="$root/runtime.sock" --config-file="$root/config.json" --host=unix:///var/run/docker.sock \
 --data-root="$root/data" --exec-root="$root/exec" --pidfile="$root/pid" \
 --bridge=none --ip-forward=false --ip-masq=false --iptables=false --ip6tables=false \
 > "$root/daemon.log" 2>&1 &
daemon=$!
for i in {1..60}; do
  if docker info >/dev/null 2>&1; then break; fi
  if ! kill -0 "$daemon"; then tail -30 "$root/daemon.log"; exit 1; fi
  sleep 1
done
test "$(docker info --format '{{.DockerRootDir}}')" = "$root/data"
docker load -i /inputs/base.tar >/dev/null
test -z "$(docker ps -aq)"
test -z "$(docker volume ls -q)"
net_before=$(docker network ls -q --no-trunc | sort)
base_before=$(docker image inspect -f '{{.Id}}' wokker-source-base/python:central-v1)
wheel=$(echo /inputs/psycopg2_binary-*.whl)
test -f "$wheel"
mkdir -m 700 "$root/out"
state="$root/out/staged"
operator=deploy/sales_stage_off/stage.py
test "$(python3 -I "$operator")" = SALES_STAGE_OFF_NO_ACTION
run(){ unshare --net -- python3 -I "$operator" "$@"; }
# Tracebacks/command stderr in the synthetic positive test only, never on
# the actual VPS operator. The caller, isolation and actual main are unchanged.
positive(){
  unshare --net -- python3 -I -c 'import runpy,sys,subprocess
original=subprocess.check_output
def diagnostic(*a,**kw):
    if kw.get("stderr")==subprocess.DEVNULL:kw.pop("stderr")
    return original(*a,**kw)
subprocess.check_output=diagnostic
sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0])["main"]()' "$operator" "$@"
}
# A bad input or incorrect receipt must stop without publishing images or data.
if run --stage /inputs/base.tar "$root/out/bad" "$rev"; then exit 1; fi
test ! -e "$root/out/bad"
positive --stage "$wheel" "$state" "$rev"
pin=$(sha256sum "$state/receipt.json" | cut -d' ' -f1)
test -z "$(docker ps -aq)"
test -z "$(docker volume ls -q)"
test "$(docker network ls -q --no-trunc | sort)" = "$net_before"
test "$(run --check "$pin" "$state" "$rev")" = SALES_STAGE_READY_OFF_NO_RUNTIME
if run --check "$(printf '%064d' 0)" "$state" "$rev"; then exit 1; fi
# Verify exact original mobile route/asset bytes, not a synthetic replacement.
for path in routes/portal_sales.py frontend/sales-mobile.html frontend/sales-mobile-current.js deploy/current_sales_private/mobile.py; do
    tar -xOf "$state/sales-source.tar" "$path" | cmp - <(git show "HEAD:$path")
done
tar -xOf "$state/read-contract-source.tar" utils/modular_sales_kernel.py | cmp - <(git show "91bd5f0c21343215f4e3d12f1957531e08e708b0:utils/modular_sales_kernel.py")
# Only CI executes the staged reader entrypoints with zero arguments and no
# credentials, mounts, DB, ports or network. VPS staging performs no run.
runtime_run(){ docker run --rm --pull=never --network none --read-only --cap-drop=ALL --security-opt no-new-privileges \
  --pids-limit=32 --memory=256m --memory-swap=256m "$@"; }
test "$(runtime_run "wokker-sales-stage-off/current:$rev")" = PRIVATE_CURRENT_READER_OFF_NO_DATABASE_NO_PROVIDER
test "$(runtime_run "wokker-sales-stage-off/archive:$rev")" = ARCHIVE_GROUP_READER_OFF
if runtime_run "wokker-sales-stage-off/current:$rev" --armed-read-only; then exit 1; fi
if runtime_run "wokker-sales-stage-off/archive:$rev" --verify-read-only; then exit 1; fi
test "$(run --rollback "$pin" "$state" "$rev")" = SALES_STAGE_ROLLBACK_OK_NO_RUNTIME_CHANGE
test "$(run --rollback "$pin" "$state" "$rev")" = SALES_STAGE_ROLLBACK_OK_NO_RUNTIME_CHANGE
test "$(docker image inspect -f '{{.Id}}' wokker-source-base/python:central-v1)" = "$base_before"
test -z "$(docker ps -aq)"
test -z "$(docker volume ls -q)"
test "$(docker network ls -q --no-trunc | sort)" = "$net_before"
test -z "$(docker image ls -q --filter label=wokker.sales.stage=OFF)"
echo SALES_STAGE26_OFF_BUILD_CHECK_EXACT_ENTRY_AND_ROLLBACK_OK
