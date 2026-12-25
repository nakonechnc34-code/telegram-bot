#!/usr/bin/env bash
# Temporary listener only; no firewall changes, no persistent unit/timer.
set -euo pipefail
wait_flags=(); verify_flags=()
if [[ ${1:-} == --verify-credentials-only ]]; then
  shift; wait_flags=(--wait --pipe); verify_flags=(--verify-credentials-only)
fi
if [[ $EUID -ne 0 || $# -ne 14 || $1 != --permit-supervised-transfer ]]; then
  echo "Usage (root, explicitly approved): $0 [--verify-credentials-only] --permit-supervised-transfer LOCAL_IPV4 PUBLIC_IPV4 GENERATION BINDING MAPPING UNTIL SNAPSHOT MANIFEST CA CERT KEY FINGERPRINT RECEIPT_UUID" >&2
  exit 2
fi
local_ip=$2; public_ip=$3; generation=$4; binding=$5; mapping=$6; until=$7
snapshot=$8; manifest=$9; ca=${10}; cert=${11}; key=${12}; fingerprint=${13}; receipt=${14}
for path in "$snapshot" "$manifest" "$ca" "$cert" "$key" "$fingerprint"; do
  [[ "$path" =~ ^/[A-Za-z0-9._/-]+$ && -f "$path" && ! -L "$path" && "$(realpath -- "$path")" == "$path" ]] || exit 2
done
for pin in "$generation" "$binding" "$mapping" "$receipt"; do
  [[ "$pin" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || exit 2
done
[[ "$local_ip" =~ ^[0-9.]+$ && "$public_ip" =~ ^[0-9.]+$ ]] || exit 2
[[ "$until" =~ ^[0-9T:+.Z-]+$ ]] || exit 2
# The operator must explicitly provision this isolated, no-login user first.
uid=$(id -u wokker-transport) || exit 2
[[ "$uid" -ne 0 && "$uid" != "$(id -u wokker-browser)" ]] || exit 2
[[ "$(stat -c %u "$key")" == 0 && "$(stat -c %a "$key")" == 600 ]] || exit 2
[[ -z "$(ss -H -ltn 'sport = :8443')" ]] || { echo "Port occupied"; exit 2; }
app=/opt/wokker-vendor
[[ -x "$app/.venv/bin/python" && "$(stat -c %u "$app")" == 0 ]] || exit 2
if [[ -n "$(find "$app" -xdev \( -type f -o -type d \) \( ! -user root -o -perm /022 \) -print -quit)" ]]; then exit 2; fi
# Use the same receipt UUID only to resolve an uncertain ACK for the exact
# still-fresh immutable snapshot. The receipt is digest-only and durable.
state="wokker-vendor-reverse-snapshot-$receipt"
exec systemd-run "${wait_flags[@]}" --unit=wokker-reverse-snapshot --collect --uid=wokker-transport --gid=wokker-transport \
 --working-directory="$app" --property=Restart=no --property=RuntimeMaxSec=330 \
 --property=NoNewPrivileges=yes --property=ProtectSystem=strict --property=ProtectHome=yes \
 --property=PrivateTmp=yes --property=PrivateDevices=yes --property=UMask=0077 \
 --property=CapabilityBoundingSet= --property=RestrictAddressFamilies=AF_INET \
 --property=TasksMax=8 --property=MemoryMax=128M \
 --property="StateDirectory=$state" --property=StateDirectoryMode=0700 \
 --property="LoadCredential=snapshot:$snapshot" --property="LoadCredential=manifest:$manifest" \
 --property="LoadCredential=ca:$ca" --property="LoadCredential=cert:$cert" \
 --property="LoadCredential=key:$key" --property="LoadCredential=fingerprint:$fingerprint" \
 "$app/.venv/bin/python" -B -E -s -m scripts.vendor_reverse_snapshot_listener \
 --permit-supervised-transfer "${verify_flags[@]}" --bind-ip "$local_ip" --public-ip "$public_ip" \
 --generation "$generation" --binding "$binding" --mapping "$mapping" --until "$until" \
 --snapshot /run/credentials/wokker-reverse-snapshot.service/snapshot \
 --manifest /run/credentials/wokker-reverse-snapshot.service/manifest --state-dir "/var/lib/$state" \
 --client-ca /run/credentials/wokker-reverse-snapshot.service/ca \
 --server-cert /run/credentials/wokker-reverse-snapshot.service/cert \
 --server-key /run/credentials/wokker-reverse-snapshot.service/key \
 --client-fingerprint /run/credentials/wokker-reverse-snapshot.service/fingerprint
