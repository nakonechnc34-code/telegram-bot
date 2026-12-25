#!/usr/bin/env bash
# Manual operator invocation only. A transient systemd unit is never enabled.
set -euo pipefail
if [[ $EUID -ne 0 || ( $# -ne 5 && $# -ne 6 ) || ! -t 0 || ! -t 1 ]]; then
  echo "Usage (root, interactive only): $0 /absolute/profile /absolute/state /absolute/manifest :DISPLAY /absolute/Xauthority [--rolling-url]" >&2
  exit 2
fi
profile=$1; state=$2; manifest=$3; display=$4; xauthority=$5
extra=()
if [[ $# -eq 6 ]]; then
  [[ "$6" == "--rolling-url" ]] || { echo "STOP: unknown mode" >&2; exit 2; }
  extra=(--rolling-url)
fi
for path in "$profile" "$state" "$manifest" "$xauthority"; do
  [[ "$path" =~ ^/[A-Za-z0-9._/-]+$ && -e "$path" && "$(realpath -- "$path")" == "$path" ]] || {
    echo "STOP: canonical local paths required" >&2; exit 2;
  }
done
[[ "$display" =~ ^:[0-9]+(\.[0-9]+)?$ ]] || { echo "STOP: local X display required" >&2; exit 2; }
uid=$(id -u wokker-browser)
home=$(getent passwd wokker-browser | cut -d: -f6)
[[ "$uid" -ne 0 && "$(stat -c %u "$xauthority")" == "$uid" ]] || exit 2
[[ -d "$profile" && -d "$state" && -f "$manifest" && -f "$xauthority" ]] || exit 2
app=/opt/wokker-vendor
[[ -x "$app/.venv/bin/python" && "$(stat -c %u "$app")" == 0 ]] || {
  echo "STOP: root-managed reviewed code installation required" >&2; exit 2;
}
if [[ -n "$(find "$app" -xdev \( -type f -o -type d \) \( ! -user root -o -perm /022 \) -print -quit)" ]]; then
  echo "STOP: code or dependency tree is writable by other users" >&2; exit 2;
fi
exec systemd-run --pty --wait --collect --unit=wokker-vendor-supervised \
  --uid=wokker-browser --gid=wokker-browser --working-directory="$app" \
  --property=Type=exec --property=Restart=no --property=RuntimeMaxSec=15min \
  --property=TimeoutStopSec=15s --property=UMask=0077 --property=NoNewPrivileges=yes \
  --property=ProtectSystem=strict --property=ProtectHome=read-only \
  --property="ReadWritePaths=$profile $state /tmp" \
  --setenv="DISPLAY=$display" --setenv="XAUTHORITY=$xauthority" \
  --setenv="HOME=$home" --setenv="XDG_CACHE_HOME=$profile/cache" --setenv="XDG_CONFIG_HOME=$profile/config" \
  --setenv=PYTHONDONTWRITEBYTECODE=1 \
  "$app/.venv/bin/python" -m scripts.vendor_vps_supervised --profile-dir "$profile" --state-dir "$state" --manifest "$manifest" --permit-rendered-read "${extra[@]}"
