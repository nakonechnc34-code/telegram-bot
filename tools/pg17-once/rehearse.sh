#!/usr/bin/env bash
# Run from tools/pg17-once. Only the two SHA-checked upstream fixtures enter /tmp.
set -euo pipefail
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git show 50ccbb6023c235a96eade9751705c26177958da8:labs/https-transfer-edge/receiver-pinned.py > "$work/receiver.py"
git show 664feeb7289edfba2752183e21babfa7f2bdf8cb:tests/fixtures/migration_catalog_toc_fixture.sql > "$work/fixture.sql"
(cd "$work"; sha256sum -c <<'HASH'
f362b655cdf51aa3d116f1929d8f8ae93723a97bb36d590f7dd5ad40bd80a975  receiver.py
bfda9a7e04018af2dfd5a07440a21b13c53465deda53c954208cc6c46f675e1b  fixture.sql
HASH
)
build=(docker build)
if [[ -n ${BUILD_CA:-} ]]; then build+=(--secret "id=proxy_ca,src=$BUILD_CA"); fi
"${build[@]}" -t pgonce-sender .
"${build[@]}" --target lab -t pgonce-lab .
run=(docker run --rm --network none --read-only --cap-drop ALL --security-opt=no-new-privileges
     --pids-limit 96 --ulimit core=0 --tmpfs /tmp:rw,noexec,nosuid,nodev,size=512m,mode=1777)
[[ "$("${run[@]}" pgonce-sender)" == OFF ]]
[[ "$("${run[@]}" pgonce-lab)" == OFF ]]
tar -cf - rehearsal.py -C "$work" receiver.py fixture.sql |
  "${run[@]}" -i --entrypoint sh pgonce-lab -ec 'cd /tmp; tar xf -; exec python3 -I -B rehearsal.py'
