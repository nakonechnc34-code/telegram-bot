# Sales staging OFF: isolated target images, no project start

This operator **only stages** the already tested private Sales parts on
Debian 13, amd64, Docker 26.1.5+dfsg1 / Compose 2.26.1-4. It does not
run a project container, compose, create a DB/schema/role/volume/network,
mount a data directory, install a service, expose a port, change a live
route, read financial rows, collect iiko or send Telegram. The two
Docker builds use ephemeral build steps from an already present
verified local base, `--network=none --pull=false`, locked wheel only.
No registry, PyPI or production connection during stage/check/rollback.

- Current reader: exact #1003/#1007 source; minimal non-root read-side
  image with only read contract helpers and psycopg2. Native UI is
  separately qualified #1007. Default no-arg entry exits OFF.
- Historic reader: #1011's group reader, independent minimal image.
  Default no-arg entry exits OFF. Actual one historical point/day only
  after independently reviewed receipts, separate PG17.12 projection
  and writer revoke. No retroactive iiko certification.
- `sales-source.tar`: exact tracked original Sales mobile/desktop route,
  styles/assets, read projections and contracts, NOT a runnable
  standalone portal. No credentials, real data or active worker.
  `read-contract-source.tar`: exact read-side key/kernel contract
  helpers from #1002, NOT a collector image.
- #948's native full dashboard/split calculation remains synthetic
  proof only; the native full dashboard uses history, mappings, checks,
  plans/rating and its shared central authority. Do not mount the
  restored DB or publish that dashboard as live merely because files
  and reader images are present. No new public entry or login.

## One-time target staging

Run only after review/approval of the exact final commit and CI. The
root-owned destination parent must already be a new/private 0700
directory on the ordinary Docker/code disk (NOT the recovered DB
volume). Requires >=5 GiB free in Docker storage, >=2 GiB free at the
stage destination, >=2 GiB MemAvailable and at least 2 CPU affinities.
Both stages build sequentially at <=768 MiB build memory and 1.5 CPU;
each image is bounded <512 MiB. No changes to Docker or OS packages. Legacy build uses --force-rm only for its own intermediate build steps even on failure; no project container is removed.
Existing containers (including stopped ones), volumes and networks
are inventoried before/after; their status/start identity must remain
unchanged. No global pruning, restart, image force removal or compose.

Use the previously verified local #963 public base tag
`wokker-source-base/python:central-v1` (exact config ID
`sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666`)
and already cached #963 wheel from its private public-input directory:
`psycopg2_binary-2.9.13-cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64.whl`,
4281172 bytes, SHA256
`930e7e58b33a4f9c39e7532d7a40147925cf3372baed4229cbebe0cf3ba9ce6b`.
If either is absent or mismatched, HOLD; a separately approved public
input preparation using #963's pinned input lock can obtain the exact
official image/wheel, without any real data/credentials. Do not pull
a mutable latest tag or substitute a wheel.

In a new root-owned private **public-code** checkout, exact commit REV:

    set -e
    git init -q "$NEW_CHECKOUT"
    cd "$NEW_CHECKOUT"
    GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 \
      git -c credential.helper= fetch -q --no-tags --depth=1 \
      https://github.com/nakonechnc34-code/telegram-bot.git "$REV" \
      227291f8b61de73a0f1cd10f67f7c0d0718f45af 91bd5f0c21343215f4e3d12f1957531e08e708b0
    git checkout -q --detach "$REV"
    test "$(git rev-parse HEAD)" = "$REV"
    sudo unshare --net -- python3 -I deploy/sales_stage_off/stage.py \
      --stage "$VERIFIED_WHEEL" "$NEW_PRIVATE_STAGE" "$REV"

Expected `SALES_STAGE_BUILT_OFF <receipt SHA256>`. No actual Sales/core
container start. Record the emitted local receipt pin independently.
Receipt binds actual local image config IDs/sizes and both source tar
hashes, exact source revision and existing base/wheel. This is not a
registry artifact or the same binary as a prior CI tar.

Read-only readiness (image metadata, file hashes, no runtime start):

    sudo unshare --net -- python3 -I deploy/sales_stage_off/stage.py \
      --check "$RECEIPT_SHA" "$NEW_PRIVATE_STAGE" "$REV"

Expected `SALES_STAGE_READY_OFF_NO_RUNTIME`. Any failure returns fixed
`SALES_STAGE_HOLD`, exit 78. No real data query. Do not use the resulting
images or source files as proof of actual activation.

Only when explicitly undoing this stage:

    sudo unshare --net -- python3 -I deploy/sales_stage_off/stage.py \
      --rollback "$RECEIPT_SHA" "$NEW_PRIVATE_STAGE" "$REV"

Verifies exact receipt/pack/tag/identity; refuses if staged image is
used by any container and never removes anything else. Removes exact
stage tags only, keeps public source tar files and receipt for audit.
Idempotent. No global cleanup. If a failed/interrupted stage has no
valid receipt, leave its new root-private directory for review; do not
force-delete shared images. Each staged tag may only be removed after
exact identity and absence-of-container proof.

## Readiness boundary and next separately approved activation

- Actual central portal authority and shared iiko remain HOLD. No
  current report until separately qualified source/custody/publication
  and exact company/scope. No real legacy role changes.
- Historical #1011 catalog-only preflight requires the independently
  current protected #969 arm for the exact existing #958 historical
  workbook/day. Staging never reads/exports the source. Full historical
  date/restaurant range, comparison/plan/rating, native UI history
  integration, writes and workers still HOLD; no fabricated zero.
- For future same-origin gateway assembly review native
  `deploy/current_sales_private/MOBILE_UI_OFF.md` together with the
  exact central authority candidate; only its independently approved
  binding may mount the registered original `/sales/mobile` route.
  No separate Sales public host/login, no live ingress. Never use
  test fixture credentials or actual source mounts.
- Existing #1007 exact browser entry tests and #1011 actual synthetic
  PG17.12 group/ACL tests remain applicable to their unchanged source
  bytes (operator enforces exact source pack comparison). New CI
  exercises actual Debian26 staging in a disconnected disposable
  nested engine (with the same CI-only host cgroup namespace as #962; never run it on the target), metadata checks, negative wheel/pin, exact byte
  checks, both real reader CLI default OFF entrypoints and rollback.
  Those one-shot CLI executions are **CI only**, never VPS stage.
  Actual VPS deployment/runtime/user/data/authority not tested here.
