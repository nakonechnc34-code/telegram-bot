# Fixed outbound pull controller, version 2 — OFF

This extends #1078's tested fixture contract. It does not merge main, publish
an image, configure GitHub, install a timer, or change any VPS. There are no
real production adapter executables or release recipes/declarations in this
branch. Missing input => HOLD. Do not copy its fixture recipe to production.

First deployment unit is **employee-entry-sales**, the currently combined
native durable employee portal + scoped Sales reader. **core** is independent,
but its adapter must enforce existing iiko single-writer/fence and no provider
startup without matching standing authority. Neither unit may restart the
other. Control/attendance/orders and true independent Sales are later work.

## Delivery after explicit authorized merge

A reviewed PR changes a fixed declaration `release-control/<module>.json`:
```json
{"schema":"WOKKER_MODULE_DECLARATION_V1","expected_generation":0,"expected_previous":"sha256:<exact-active-registry-manifest-digest>","recipe_sha256":"<exact-reviewed-Dockerfile-and-verify-script-hash>"}
```
Commit SHA is obtained from the push, not supplied by a PR. Existing local
Docker config IDs are NOT registry manifest digests; first enroll the exact
actual image into a verified immutable baseline (including local config ID,
role/socket/receipt/source proof, and its registry manifest digest). No dummy
generation or zero digest.

Main-only publisher job remains disabled unless GitHub variable
WOKKER_MODULE_RELEASE_ENABLED is explicitly true. Separate protected GitHub
environment wokker-release-protected and branch protection are mandatory
operational prerequisites: verify they actually restrict main pushes,
review and exact required checks. Only fixed changed declarations trigger
the corresponding unit. Release recipe context is fixed
release-images/<module>; only Git-tracked public code enters the build.
Dockerfile and verify.sh are pinned by SHA256(name + NUL + SHA256(bytes)
concatenated for Dockerfile then verify.sh). The verified runtime recipe
must implement actual native runtime tests, source/base/wheels provenance,
dependency vulnerability review, SBOM, and exact image configuration. No
such recipes exist yet. GitHub-hosted CI produces signed image digest and
signed release.json, with exact source SHA and completed run; no PR publish,
runner installation, host access, deployment secret, or Docker socket sharing.
This repo's previous dependency audit was red: do not activate until reviewed
and corrected. The workflow token may publish only public code artifacts.
Do not place any runtime key, employee photo, database, config secret, or
private wheel in the repository/build context.

## Host protocol (installation requires separate exact review)

Fixed CLI binary /usr/bin/gh must be installed and fingerprinted. The host
makes only outbound GitHub API/release/registry calls. Public package access
or a separately authorized least-privilege read-only credential must be
verified; gh attestation may need authentication. Never use a GitHub PAT with
write/admin scope or store it in source. The controller does not provision
credentials. Verified GitHub attestation requires source ref main, exact
source SHA, signer workflow path, no self-hosted runner; it additionally
checks exact signer workflow Git blob and successful completed main push
workflow run in its API metadata. It validates both the release manifest
bytes and the OCI image digest with official GitHub verification.
[GitHub CLI attestation verification](https://cli.github.com/manual/gh_attestation_verify).

Root-owned immutable policy /etc/wokker-release/policy.json: sample is OFF,
module entries must be explicitly installed with enabled boolean, recipes
(list of reviewed recipe SHA256), adapter_sha256, gh_sha256 and workflow_blob
(exact Git blob of the publisher workflow). A reviewed workflow/recipe change
requires updating the independently root-pinned allowlist. It is not
downloaded from GitHub by the controller. No arbitrary URL, command, port,
mount, environment value or SQL in release manifest. Discovery reads at most
20 releases and tests newest matching release; failure never skips to older
release. Records expire in 24h; same source is no-op; CAS generation + old
digest prevents stale/reordered releases.

For each module, protected /var/lib/wokker-release/<module>/state.json:
```json
{"schema":"WOKKER_RELEASE_STATE_V1","generation":0,"digest":"sha256:<verified baseline manifest>","source_commit":"<actual reviewed source commit>"}
```
The fixed adapter path /etc/wokker-release/adapter-<module> is separately
reviewed/pinned and root-owned executable. Its argument contract is exactly
verb old_immutable_image_ref new_immutable_image_ref. It must independently
check old active identity/CAS and the downloaded candidate image digest/config,
run only local fixed unit configuration with its established non-root user,
socket/role/ACL/secret handling, no unreviewed migrations, and implement:
* prepare: pre-pull digest, inspect config, stage candidate; old stays active.
* candidate-health: verify isolated native authenticated/denied scope
  and read-only route, no business writes/provider calls.
* switch: under unit-specific lock, change only that unit's ingress/slot.
* active-health: verify live exact route/identity.
* rollback: restore only retained old unit, idempotent including pre-switch.
* old-health: verify actual old route and identity; no session revocation.

Core adapter additionally must prove no concurrent provider worker and
preserve durable ledger and owner/epoch/fence, with no automatic provider
activation. Current combined employee entry+Sales adapter must preserve
existing session secret/table, native peer role/ACL, validated Caddy
configuration and private Sales preview; no role or database grant change
simply to update code. Actual image/health/rollback validation and adapter
source remain HOLD; no runtime installation is implied by passing this CI.

Controller writes durable fsynced pending receipt before any adapter call,
locks each unit independently, retains last state and pending receipt on
any failure even if rollback verified; an uncertain rollback/commit also
stays HOLD (no blind retry or removal). Operator requalification required
before recovery. On success it atomically commits state and removes pending;
a crash between these two leaves safe HOLD. Journals contain only bounded
status markers and module labels; no secret output. Timer/service files
are source-only; do not enable without exact host review. Default no marker,
policy absent, recipes absent, controller is OFF.

Before activation, test actual known-good and failed image in an isolated
staging runtime with verified live role/ACL/health/rollback, check registry
and attestation API access from VPS, confirm protected workflow and dependency
audit, and explicitly authorize installation/enabling. Once approved, ordinary
authorized release merges can run unattended; no extra VNC password input.
