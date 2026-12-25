#!/usr/bin/env bash
# Explicitly supervised one-shot capture. No persistent service.
set -euo pipefail
if [[ $EUID -ne 0 || $# -ne 9 || ! -t 0 || ! -t 1 ]]; then
  echo "Usage (root, interactive only): $0 PROFILE STATE MANIFEST :DISPLAY XAUTHORITY OUTPUT GENERATION BINDING MAPPING" >&2
  exit 2
fi
profile=$1; state=$2; manifest=$3; display=$4; xauthority=$5; output=$6
generation=$7; binding=$8; mapping=$9
for path in "$profile" "$state" "$manifest" "$xauthority" "$output"; do
  [[ "$path" =~ ^/[A-Za-z0-9._/-]+$ && -e "$path" && "$(realpath -- "$path")" == "$path" ]] || exit 2
done
for pin in "$generation" "$binding" "$mapping"; do
  [[ "$pin" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || exit 2
done
[[ "$display" =~ ^:[0-9]+(\.[0-9]+)?$ ]] || exit 2
uid=$(id -u wokker-browser); home=$(getent passwd wokker-browser | cut -d: -f6)
[[ "$uid" -ne 0 && "$(stat -c %u "$xauthority")" == "$uid" ]] || exit 2
[[ -d "$profile" && -d "$state" && -d "$output" && -f "$manifest" && -f "$xauthority" ]] || exit 2
app=/opt/wokker-vendor
[[ -x "$app/.venv/bin/python" && "$(stat -c %u "$app")" == 0 ]] || exit 2
# The reviewed #635 package supplied these two modules on the VPS.
[[ -f "$app/scripts/vendor_vps_supervised.py" && -f "$app/utils/vendor_vps_diagnostic.py" ]] || exit 2
if [[ -n "$(find "$app" -xdev \( -type f -o -type d \) \( ! -user root -o -perm /022 \) -print -quit)" ]]; then exit 2; fi
exec systemd-run --pty --wait --collect --unit=wokker-vendor-snapshot-capture \
 --uid=wokker-browser --gid=wokker-browser --working-directory="$app" \
 --property=Type=exec --property=Restart=no --property=RuntimeMaxSec=15min \
 --property=TimeoutStopSec=15s --property=UMask=0077 --property=NoNewPrivileges=yes \
 --property=ProtectSystem=strict --property=ProtectHome=read-only \
 --property="ReadWritePaths=$profile $state $output /tmp" \
 --setenv="DISPLAY=$display" --setenv="XAUTHORITY=$xauthority" \
 --setenv="HOME=$home" --setenv="XDG_CACHE_HOME=$profile/cache" --setenv="XDG_CONFIG_HOME=$profile/config" \
 "$app/.venv/bin/python" -B -E -s -m scripts.vendor_reverse_snapshot_capture \
 --profile-dir "$profile" --state-dir "$state" --manifest "$manifest" --output-dir "$output" \
 --generation "$generation" --binding "$binding" --mapping "$mapping" \
 --permit-rendered-read --permit-supervised-transfer
