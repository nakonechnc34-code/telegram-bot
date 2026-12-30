#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root="$(mktemp -d)"
trap 'sudo rm -rf "$root"' EXIT
mkdir "$root/bundle" "$root/test"
cp Dockerfile bootstrap.c probe_adapter.py ../once.py "$root/bundle/"
cp fake_once.py rehearse.py debug_adapter.py "$root/test/"
cp probe_adapter.py "$root/test/real_adapter.py"
chmod 0755 "$root/test"
chmod 0444 "$root/test/"*.py
docker build --tag wokker-amvera-probe-ci "$root/bundle"
for mode in ok bad-password real-fail; do
    mkdir "$root/$mode-state" "$root/$mode-config"
    printf '%s\n' aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa > "$root/$mode-state/armed"
    python3 - "$root/$mode-config/source.json" <<'PY'
import json,sys,time
with open(sys.argv[1],"w") as f:
    json.dump(dict(run_id="a"*32,host="aws-0-eu-central-1.pooler.supabase.com",
                   user="postgres."+"a"*20,expires=int(time.time())+600),f)
PY
    printf 'synthetic CA never accepted by the real probe\n' > "$root/$mode-config/source.crt"
    sudo chown -R 10004:10004 "$root/$mode-state" "$root/$mode-config"
    sudo chmod 0700 "$root/$mode-state" "$root/$mode-config"
    sudo chmod 0600 "$root/$mode-state/armed" "$root/$mode-config/source.json" "$root/$mode-config/source.crt"
    fake=()
    if [ "$mode" != real-fail ]; then
        fake=(--mount "type=bind,src=$root/test/fake_once.py,dst=/opt/probe/once.py,readonly"
              --mount "type=bind,src=$root/test/debug_adapter.py,dst=/opt/probe/probe_adapter.py,readonly")
    fi
    docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
      --ulimit core=0 --tmpfs /run/wokker-probe:rw,nodev,nosuid,noexec,mode=0700,uid=10004,gid=10004 \
      --mount "type=bind,src=$root/$mode-state,dst=/state" \
      --mount "type=bind,src=$root/$mode-config,dst=/config,readonly" \
      --mount "type=bind,src=$root/test,dst=/test,readonly" "${fake[@]}" \
      --entrypoint /usr/bin/python3 wokker-amvera-probe-ci -I -B /test/rehearse.py "$mode"
done
