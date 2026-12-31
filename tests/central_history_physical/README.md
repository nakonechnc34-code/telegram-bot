# OFF · common closed physical-source fixture, Docker26/Compose2.26

Synthetic only, no real-data interface. Reuses the existing exact #963
SOURCE_BUILD_ONLY private receipt and local image; do not fetch dependencies
again if the receipt and verified base IDs still exist.
The #964 native scoped session + archive API and #965 materialization are
run sequentially with new random isolated container/volume names. No network
pulls, no current source/portal/PG access, no real credential/hash/session or
archive file, no public listeners, live iiko or Telegram. Nothing starts
without a separate explicit `--synthetic` command.

Use a new private checkout and only exact public Git commit objects, no token:

```sh
REV=<reviewed-exact-this-PR-commit>
git init -q private-archive-source
cd private-archive-source
GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 \
git -c credential.helper= fetch -q --no-tags --depth=1 https://github.com/nakonechnc34-code/telegram-bot.git "$REV" \
  b1fff8240fe9a9fed96bae13be64dde287be0ff6 408b20749588421b05079c34875a5da818aff93f \
  c38418a3a908f80a6838cb773ed09adb0ed46704 362a7bbef172778c4fbb62618fc9967838f45ade
git checkout -q --detach "$REV"
sudo unshare --net -- python3 -I tests/central_history_physical/entry.py --synthetic <private-existing-963-state> "$REV"
```

Pass the already verified **local #963 state directory**, not a database or
an archive. If its root-only receipt, local image IDs, exact Docker26.1.5
Debian/Compose2.26.1-4, cgroup2, free memory/disk or namespace checks fail,
stop. No replacement images or new packages are installed by this runner.
Do not change swap, firewall, DNS, production or the original restore.
No host Docker socket is given to the fixture application or workbook parser.

Compatibility adapter: the classic offline overlay starts from the previous
pinned local portal image (no fake OCI equivalence); selected tracked files
from #964/#965 are copied exclusively. The #964 lifecycle reuses the already
tested script with immutable local image IDs. #965's lab-only source copy
uses a new explicit disconnected fixture guard and two bounded transport
adapters: workbook creation and the **unchanged** #958 parser_child run
inside an unprivileged no-network Python3.11 container. Its classifier and
actual operator code remain unchanged, no host venv or real credentials.
PG17 source/target are the existing disposable Secondary fixtures with local
PG base config ID. One-time synthetic writer/reader roles, exact negative
checks and cleanup remain those of #965.

Expected output: ARCHIVE_LOCAL_OVERLAY_OK, ARCHIVE_CLOSED_SYNTHETIC_OK,
SINGLE_USE_WRITER_ARCHIVE_ONLY_READER_OK, ARCHIVE_PROOF_TO_PROJECTION_FIXTURE_OK,
ARCHIVE_PHYSICAL_SYNTHETIC_OK. CI uses the previously pinned isolated exact
Debian engine (only CI privileged harness, never operator command).
A successful run does not authorize or prove a real pilot or new production
permissions; owner binding, actual auth compartment, one approved archive
projection and private real login/revoke need separate approval.
