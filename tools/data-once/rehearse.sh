#!/usr/bin/env bash
set -euo pipefail
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git show 50ccbb6023c235a96eade9751705c26177958da8:labs/https-transfer-edge/receiver-pinned.py > "$work/receiver.py"
(cd "$work"; echo 'f362b655cdf51aa3d116f1929d8f8ae93723a97bb36d590f7dd5ad40bd80a975  receiver.py' | sha256sum -c -)
python3 -I -B rehearsal.py --seed "$work"
tar -cf - rehearsal.py -C "$work" receiver.py |
  docker run --rm -i --network none --read-only --cap-drop ALL --security-opt=no-new-privileges \
    --pids-limit 64 --memory 384m --ulimit core=0 \
    --mount "type=bind,src=$work/source,dst=/data,readonly" \
    --tmpfs /tmp:noexec,nosuid,nodev,size=64m,mode=1777 \
    --tmpfs /config:noexec,nosuid,nodev,size=4m,mode=0700,uid=10004,gid=10004 \
    --tmpfs /state:noexec,nosuid,nodev,size=32m,mode=0700,uid=10004,gid=10004 \
    --tmpfs /target:noexec,nosuid,nodev,size=32m,mode=0700,uid=10004,gid=10004 \
    --entrypoint sh wokker-data-once -ec 'cd /tmp; tar xf -; exec python3 -I -B rehearsal.py'
