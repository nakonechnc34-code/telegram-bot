#!/usr/bin/env bash
# Called only from the disposable rehearsal. No network, host credentials or public listener.
set -euo pipefail
f=deploy/attendance_schedule_read_off
work=$1
[[ $work == /tmp/wk-original.???????? && -s $work/database && -O $work ]]
for module in time schedule; do
  dir=$work/build-$module
  folder=$work/$module
  mkdir -p "$dir/$f" "$dir/utils"
  cp "$f"/{channel,contract,worker,"$module"_read}.py "$f/sources.json" "$dir/$f"
  if [[ $module == time ]]; then
    uid=10006
    cp utils/attendance_rounding.py "$dir/utils"
  else
    uid=10007
    cp utils/{schedule_calculations,schedule_directory_hours,schedule_workspace}.py "$dir/utils"
  fi
  chmod -R a+rX "$dir"
  image=$(docker build -q --build-arg "READER_UID=$uid" -f "$f/Dockerfile" "$dir")
  [[ $(docker inspect -f '{{.Config.User}}' "$image") == "$uid" ]]
  options=(--network none --read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 50 --memory=256m)
  rc=0
  docker run --rm "${options[@]}" "$image" || rc=$?
  [[ $rc == 78 ]]
  # The host CI uid is non-root. Production uid mapping and secrets stay HOLD.
  cid=$(docker run -d "${options[@]}" --user "$(id -u):$(id -g)" \
    -v "$work/pgsocket:/pg:ro" -v "$folder:/channel" \
    -v "$PWD/$f/ci_peer.py:/off/$f/ci_peer.py:ro" --entrypoint python \
    "$image" -B "/off/$f/ci_peer.py" "$module")
  echo "$cid" >> "$work/ids"
  for _ in {1..30}; do if [[ -S $folder/peer.sock ]]; then break; fi; sleep 1; done
  if [[ ! -S $folder/peer.sock ]]; then docker logs "$cid"; exit 1; fi
  echo "Isolated $module reader up, default entrypoint OFF/78"
done
