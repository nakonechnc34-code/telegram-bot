#!/usr/bin/env bash
# From tools/data-once. Never include a checkout, /data or a key in the context.
set -euo pipefail
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git show 5cae7215b0da1ae260d05d7c89f87689dc4c417f:tools/pg17-once/once.py > "$work/once.py"
(cd "$work"; echo '6a12588f6ca0edca4627122b1de41e53c2e0eff814801f6646ab82ba311ff541  once.py' | sha256sum -c -)
cp Dockerfile files.py "$work/"
args=()
if [[ -n ${BUILD_CA:-} ]]; then args+=(--secret "id=proxy_ca,src=$BUILD_CA"); fi
docker build "${args[@]}" -t wokker-data-once "$work"
