# WOKKER overnight shared source stage (OFF)

This is the single **source-artifact inventory and staging root**, not a
deployment, production-ready build, replacement DB, or activation. It links
the exact independent component work (#963/#980 existing OFF images,
#1005/#1009 owner gate, current portal/Sales/read-side operators, #940
notification source overlay, architecture/release fixtures). All project
workers, provider requests and senders remain OFF. Do not run any fixture or
compose profile, migrations, runtime container or public entry on this host.
No main/Amvera changes, no DNS, HBA, DB writes, credentials or business data.
The protected existing host PostgreSQL remains untouched.

## One new staging root

`/root/wokker-night-stage-20270101` must not exist, direct parent root0700 on root
filesystem. The operator writes only fixed public immutable source copies,
manifest/receipt and failure marker. No generic command executor; no automatic
Docker build/pull (independent reviewed component build-only operators below).
Current local Docker images/volumes/networks/containers and host TCP listener
endpoints are compared exactly before and after the copy. Existing image tags
are presence only, not proof of receipt identity. No duplicate existing image
rebuild, prune or source/app startup.

On Debian13 root, local Docker26.1.5+Compose2.26.1/cgroup2, PG17.12 binary;
metadata only checks exact LUKS2 ext4 mount and protected Unix socket, no
database connection. All Docker containers must be absent. Reject public
application/PG listeners and TCP protected PostgreSQL/Docker API. Require
4CPU, >=7GiB total, >=3GiB available, swap0, >=24GiB root free, >=5GiB
protected free. Stage max 180 files, 4MiB/file and 96MiB total. Resource
floors rechecked; no writing into encrypted DB data directory. Actual image
build budgets belong to each reviewed serial builder; not this source copy.

## Exact two phases

Create a *new* root-owned private local operator directory (not staging root).
Use independently supplied exact head and **external expected SHA256** of
both operator and manifest; never self-hash downloaded files and call that
approval. The manifest contains per-file immutable Git commit, path, exact
byte count and independently pinned SHA256 (including binary module bundle).
No redirect, tokens, cookies, proxies, arbitrary URL or script execution.

```sh
umask 077
mkdir /root/wokker-night-operator-20270101
cd /root/wokker-night-operator-20270101
rev=<exact-reviewed-head>
base=https://raw.githubusercontent.com/nakonechnc34-code/telegram-bot/$rev/deploy/vps13_off_stage
curl --proto '=https' --tlsv1.2 -fsS --max-time 60 "$base/entry.py" -o entry.py
curl --proto '=https' --tlsv1.2 -fsS --max-time 60 "$base/manifest.json" -o manifest.json
printf '%s  %s\n' "$EXPECTED_ENTRY_SHA256" entry.py "$EXPECTED_MANIFEST_SHA256" manifest.json | sha256sum -c -
out=$(python3 -I "$PWD/entry.py" --check)
printf '%s\n' "$out"
plan=$(awk '$1=="PLAN_SHA256"{print $2}' <<< "$out")
# Review fixed CHECK_OK, resources and PLAN; separately authorize source copy.
python3 -I "$PWD/entry.py" --stage-only --approved-plan "$plan"
```

Check phase only reads host/catalog metadata, no file creation in stage root.
Stage phase repeats the host guard, binds exact operator+manifest+stable
Docker/listener inventory to reviewed plan. It downloads selected paths only,
checks length/SHA before write, all files mode0600 with root0700 directories.
Success: WOKKER_SOURCE_STAGE_OK OFF, DOCKER_UNCHANGED NO_CONTAINERS NO_DB
NO_PROVIDER, HOLD_COMPONENT_BUILD_RECEIPTS_AND_SEPARATE_ACTIVATION. Receipt
inside staging root. Any failure leaves exact partial root with HOLD marker;
do not overwrite, broaden gates or prune. Only reviewed exact code-only
cleanup may remove interrupted staging (no data/builder outputs), then fresh
check.

## Separate component artifact actions (not automatically executed)

- Control/Tabell/Orders: exact #1018 deterministic 45-file source archive in
  immutable raw path with external CI SHA. Only validate/park as archive:
```sh
target=/root/wokker-night-stage-20270101
dir="$target/control-tabell-orders/832737249fc767c5c49dbce81ba7819948f49aab/deploy/module_read_stage_off"
python3 -IB "$dir/stage.py" park "$dir/release/module-read-source.bundle" \
  adaaecad40970c8f2f1c699af62020f49e4cdd853d16d2a3280f17607cd01670 \
  "$target/build-module-read"
```
  No images or grants; exact prior #971 registered read-side endpoints are
  synthetic, actual module runtime still HOLD.
- Sales current/archive: source-only operator/docs in Sales group, actual
  builder requires exact detached public Git checkout with local pinned
  #1011 and #1002 objects, existing independently verified #963 psycopg2
  wheel/base receipt (no new token/download). Use documented exact checkout
  and `sudo unshare --net -- python3 -I deploy/sales_stage_off/stage.py --stage
  "$VERIFIED_WHEEL" "$target/build-sales" "$REV"` only after review. Builder
  can build two separate OFF images, no runtime services; check receipt,
  no generic Docker run/load. Do not run bare staged script without exact
  Git objects or substitute wheel/base. Physical current/archived data,
  auth and private route activation remain HOLD.
- Central portal: source pack requires exact detached Git checkout and
  reviewed object pins per staged README. Exact stage head `38c948db987a217212dbea432061dd9a2f980855`; local pinned objects `a5186d909ee59d38fcdc69c71c7d17fafe541806`, `ae1be51920c955d09a459f71cc553fcb0d4d5bbb`, `f1e2e455dd1bc7848be99c2acb49c99548a455f7`, `99cfad01721b16a9e78fb1c0a1cf1e21b8373cf7`, `4aa7e94b119d3fe9bdafcd80822838a56b9d48f3`. Use only `--stage-source` to new
  `$target/portal-source`, then exact receipt `--check-source` with independently emitted CI SHA256 `d5e4d02a52c758f3c2cbed5c21d5b4d84c7d6be987c34b88a9d1d112c9449bae`, never self-pin. Full image
  build is HOLD absent independent complete 42-wheel lock; existing small
  #963 synthetic image is not full app. No owner role/DB change: #1005
  read-only authority and #1009 exact stage plan require separate approval.
- iiko: existing #980 collector/ledger images, #981 previously reviewed
  physical wrapper, #1002 key-domain proof. Inventory presence only; do not
  run installer/ledger/collector or credential gate/request. Live source
  remains HOLD.
- Reviews/ratings/stoplists: exact #940 final 22-file source overlay in
  three groups, includes #934/#935/#937. No report/worker execution, no
  schema or delivery, no old replay. Dedicated route scope and actual
  procedure/source approval still required. No scratch image necessary to
  store these code files.
- Architecture #930/#948 and release control #978 are synthetic reference
  source only; never execute on actual existing DB/VPS from this root.

Do not run all component builders concurrently. Future synthetic declared
caps sum to approx 6.2CPU/8.19GiB (baseline #930 plus read peers and notification
five processes), exceeding the 4CPU/7.8GiB actual host before OS headroom.
This is **not measured runtime capacity**. Later stage/activate individually
with measured PG/module CPU/RAM, private role boundaries, freshness/rollback
gates and explicit owner approval. Do not add paid storage or blindly enlarge
VPS. This source receipt does not prove a full application launch.
