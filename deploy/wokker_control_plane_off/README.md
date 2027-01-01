# WOKKER management local CLI — source candidate, OFF

This is an isolated root management queue. It is not a web service, Docker
socket proxy, SSH broker, CI runner credential, or arbitrary shell API.
The existing user portal is not modified. No service is installed by import or
by CI; no update to main / Amvera / production is authorized here.

## Scope of first exact recipe

The named `sales-static-assets-v1` recipe is the already-reviewed #1170
source-only dedicated Sales web sidecar hotfix. Exact commit, two required CI
runs/jobs and three source SHA256 values are compiled into the CLI, not accepted
from a browser/request. It uses the existing independently reviewed operator
rather than inventing a Docker run, HBA mutation, or Caddy restart. It has no
build step: current exact image is reused. Further modules/images require a
new reviewed allowlist recipe including exact build and rollback operator, and
must not use this one as a generic root execution template.

Install only after reviewing/pinning this package's exact commit and SHA.
The operator is run locally from Admin VPS root console, never public portal.
Create the protected directory once:

```
install -d -m 700 /mnt/wokker-db-secure/wokker-management-off-v1
```

With the separately pinned CLI saved as `/root/wokkerctl`, use:

```
python3 -I -B /root/wokkerctl status
python3 -I -B /root/wokkerctl prepare sales-static-assets-v1
python3 -I -B /root/wokkerctl review sales-static-assets-v1
```

Prepare verifies public GitHub PR current head and the exact successful Actions
run/job pair for that head, downloads only exact immutable raw source paths
with SHA-256, bounds bytes and forbids redirects. No API credentials, no token
or database password. It stages root-only, does not execute fetched sources or
build/start any container. Review invokes solely the exact local known
review-only operator. The signed plan pin is calculated from the exact receipt
and is printed; no raw output, private paths or data are exposed to browser.

## Transfer any future exact public source bundle without execution

A root-owned mode0600 JSON file may describe an exact PR+commit, required
successful run IDs and job names, paths and SHA256 values. The format is
`WOKKER_STAGE_ONLY_PUBLIC_BUNDLE_V1` with fields format, repo, pr, commit,
ci (run-id string → job name) and files (relative repo path → SHA256).
Only the fixed WOKKER public repository, explicit immutable commit,
64 files maximum and 16 MB maximum are permitted. Paths must be confined
to known source prefixes; traversal, symlinks, branch heads and redirects
are denied. Then one local command stages everything:

```
python3 -I -B /root/wokkerctl stage-bundle --manifest /root/exact-release-manifest.json
```

V2 also permits the exact public root db.py and three NotoSans report font paths, and an array of required job names per Actions run. Fetch a manifest directly by a separately pinned public commit/path/SHA with `stage-bundle-pinned --manifest-commit <sha40> --manifest-path deploy/wokker_control_plane_off/manifests/<name>.json --manifest-sha <sha256>`; no manual JSON paste or arbitrary URL.

This does not grant execution: the root-protected immutable bundle contains
only source/CI/manifest receipts, with execution_allowed=false and
activation_allowed=false. No generic shell or manifest-supplied operator
ever runs. Adding a live recipe still requires a separately reviewed
exact named operator.

This first candidate intentionally **cannot apply while persistent core is
active, failed, activating, unknown, or otherwise not independently inactive
and clean**. It cannot stop or drain the core. Wait for separately owner-approved
update boundary and explicit approval for exact module plan; then local root
operator can type only `1` at each native prompt:

```
python3 -I -B /root/wokkerctl authorize sales-static-assets-v1 --approval-ref ACTUAL_OWNER_APPROVAL_REFERENCE
python3 -I -B /root/wokkerctl apply sales-static-assets-v1 --approval-ref ACTUAL_OWNER_APPROVAL_REFERENCE
```

The authorize step needs clean core inactivity, exact plan, root-native prompt
and reference; it creates a one-time 10 minute permit. Apply independently
checks them again immediately before existing operator, no guessed approvals.
One queue lock, one immutable stage, no retry after uncertain/rollback result.
The exact existing operator is responsible for rolling back its isolated
sidecar; an unverified outcome is UNCERTAIN, never claimed rolled back.
This candidate is not yet a safe live-core sibling-update coordinator.
A later exact independent coexist transition can enable that, without
allowing general root calls and without restarting the core just for status.

## Optional read-only owner status projection (kept OFF)

No Docker socket or root queue mounted to public web. A separately approved
root job may create /run/wokker-management-status-v1 root:19002 0750
and run the local CLI `export-status` periodically; it atomically replaces
root:19002 0440 status.json. Only allowlisted systemd states and limited
counts of fixed journal markers, never raw logs, credentials, commands,
restaurant/employee data or service environment. It is an observation,
not proof of provider/current business readiness.

`owner_management_status_off.py` has optional exact GET-only route using
existing native HMAC session authority, fixed independently approved owner
user_id, live superadmin and staff checks, second check after reading,
180-second freshness and strict schema. No browser mutations/execution;
no auth override/login and no public Docker/control endpoint. Mount only the
projection directory read-only into the portal, not CLI, queue or source.
Do not enable until explicit owner identity, native auth, Caddy/launcher
allowlist, profile, source/permission and live-core coexist reviews succeed.

Tests use exact source pins, synthetic GitHub metadata, synthetic root-owned
stage and native session fixtures. They do not execute actual review/deploy,
access actual VPS, database, Docker/provider or CI credentials.
