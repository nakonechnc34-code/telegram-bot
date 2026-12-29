# Proposed VPS pull-based release plan — OFF, rehearsal only
 
The existing Amvera deployment stays live and unchanged. The Moscow VPS
may eventually host one local WOKKER instance and a private PostgreSQL
listener, but the app/data migration and any future release activation
require separate operator approval. This plan neither installs a runner nor
opens an inbound port, publishes a project image, creates a token/webhook,
runs remote commands or enables automatic deployment.
 
## 1. Hosted build, exact source and immutable image
 
Use GitHub-hosted CI, never a self-hosted runner executing this public
repository's PR code on the VPS. GitHub explicitly warns about persistent
compromise of self-hosted runners handling public repositories:
[security guidance](https://docs.github.com/en/actions/reference/security/secure-use).
 
The existing per-release approval is for an exact tested PR head and main
merge/Amvera deploy. A future VPS release must additionally qualify **the
actual approved merged main commit used to build the image**. A PR head is
not generally the merge commit. Require all path-relevant release checks
on that exact source SHA (rerun them on the merged commit if necessary),
record successful run IDs/attempts and refuse missing/obsolete/failed
checks. Existing PR-only workflows cannot be silently assumed to have run
on main. Fail closed if main moved during approval/build. The reviewed
release workflow must run only from protected `refs/heads/main` with
`github.sha` equal to the authorized source, not a caller-supplied arbitrary
checkout or PR input. Pin reviewed action and builder dependencies. The
existing Dockerfile.lean has floating dependency/base versions; immutable
result digest is not a reproducible-build claim. Audit the actual built
dependencies and retain an SBOM/provenance where approved.
 
Hosted workflow, *future and not installed here*:
 
- Read-only checkout of exact main commit, build actual lean image and
  release checks without production credentials/data.
- On separately authorized publication, push to a reviewed GHCR package
  (name/visibility still to be approved), record exact OCI digest and
  source revision labels. No `latest`-based deployment.
- Generate hosted artifact provenance for the resulting digest, using
  reviewed attestation action and minimal job-only permissions. GitHub
  describes the required build provenance flow here:
  [artifact attestations](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations).
  Repository/public package eligibility and the actual hosted workflow
  must be separately verified. No `id-token`, package or attestation
  write permissions are granted to the rehearsal workflow.
 
Use exact image digest everywhere:
[GitHub Container registry digest guidance](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
 
## 2. Separate owner release authorization
 
A hosted build/attestation is not permission to deploy. After exact CI
and image provenance review, local trusted operator creates an approval
for one exact main SHA plus image digest, repository/ref/workflow identity,
mandatory successful CI names/run IDs/attempts, bounded expiry and next
monotonic sequence, and exact currently deployed digest. No shell command,
credential, DB change, service setting or arbitrary image destination is
accepted in a downloaded manifest. Code-only releases explicitly forbid
automatic migrations.
 
The proposed release manifest is canonical JSON with a detached Ed25519
operator approval signature over its exact bytes and a domain separator.
Keep the private signing key offline/outside the public repository, CI and
VPS. Pin its public fingerprint through a separate trusted local install.
The VPS keeps a root-owned local approval record (expected commit, digest,
manifest hash, key fingerprint, exact successful CI evidence) and
monotonic deployment state. Do not derive policy from the remote manifest
or trust a string claiming CI succeeded. Actual CI state must be verified
against the authorized GitHub repository and exact built commit before
signing. Revoke/rotate a compromised signer via separate owner approval.
This approval mechanism is a proposed design, not an already existing
permission or key.
 
## 3. Outbound pull, no inbound management exposure
 
The later VPS service can poll an approved public release/registry over
normal outbound HTTPS. It should fetch only bounded manifest/signature
data and the explicitly authorized content-addressed image, not run Git
checkout hooks, arbitrary remote scripts or an inbound webhook. Never
register a public-repository Actions runner on the server. No SSH
exposure, no router/port bypass. If registry requires login, provide only
approved read-only package access through local secret handling, never
a repository write token; do not print or put credentials in the
manifest. Actual GHCR outbound access, authentication and image package
visibility still need verification.
 
Before touching a running service, under an exclusive local deployment
lock, verify signature, local approval, expiry, previous digest and next
sequence, current state (not busy/uncertain) and expected OCI digest.
Then perform actual GitHub provenance verification; a signed local
manifest by itself is insufficient. The intended command shape (future,
replace placeholders only with exact reviewed values, no shell interpolation
from an untrusted manifest) is:
 
    gh attestation verify oci://ghcr.io/nakonechnc34-code/telegram-bot@sha256:<exact-image-digest> \
      --repo nakonechnc34-code/telegram-bot \
      --signer-workflow nakonechnc34-code/telegram-bot/.github/workflows/release-image.yml \
      --source-ref refs/heads/main --source-digest <approved-merged-main-sha> \
      --signer-digest <approved-signer-workflow-sha> \
      --predicate-type https://slsa.dev/provenance/v1 \
      --cert-oidc-issuer https://token.actions.githubusercontent.com \
      --deny-self-hosted-runners
 
These options are from the
[official CLI manual](https://cli.github.com/manual/gh_attestation_verify).
The simple same-repo non-reusable workflow planned here pins both source
and signer to the approved commit; a reusable trusted builder needs its
own independently pinned signer digest and policy. Require the actual
verified success of the CLI, not a downloaded status file or unverified
JSON predicate. Failure, unavailable attestation, mismatched source/workflow,
or ambiguous artifact is HOLD. No fallback.
 
Perform actual `docker pull` only for the exact authorized digest;
verify local RepoDigests, OS/architecture (actual VPS architecture must
first be checked), source revision label and image identity. A registry
tag, label or GitHub commit match alone is insufficient. Never start the
image just to check the digest. The reviewed local service should run
as a least-privileged app process, DB host port not published, only
controlled web ingress exposed. Production secrets remain on that host.
 
## 4. Read-only preflight, no overlap, recovery boundaries
 
The pull phase may prepare the verified image without switching anything.
Before a separately approved deployment window, check old production
health, target disk/CPU/RAM margins, TLS/role readiness via safe reads,
schema compatibility, exact queue/receipt state and validated backup/
restore recovery. An isolated synthetic smoke must not call providers
or write production data. Do not start a copy of the real database with
outbound provider access while Amvera is still live.
 
For a normal code-only release *after migration is independently
completed*, use atomic local state transitions under a singleton
deployment lock. Persist prepared/in-progress state before quiescing,
record previous image digest, stop the old writer/senders and observe
their termination and uncertain receipts, start the verified new image
with RUN_MIGRATIONS=false and correct scoped roles, run bounded
readiness and authorized representative checks, then restore workers
only within approved gates. Never run two writers/senders or attempt to
replay an uncertain claim. If verification or readiness fails, stop and
report; no repeated autonomous restart or deployment. Store success/
failure and monotonic sequence atomically; an interrupted attempt is
not automatically reusable. After the user's explicit approval of the
deployment process, a local pull timer may process only specifically
accepted code-only manifests in the approved maintenance policy; default
OFF and no unconditional latest-tag or every-commit deployment.
 
Rollback before any new writes can retain the known old image digest if
its schema is compatible. Rollback after new writes or notification
attempts requires exact reconciliation and compatibility evidence; after
a schema/data migration, DNS reversal or blind old image startup may
lose/diverge data. Separate operator-led schema migration, backup/restore
or reverse migration approval is mandatory. Do not move production or
change current Amvera auto-deploy semantics in this code/test review.
 
## 5. What the synthetic fixture actually proves
 
The read-only fixture generates an ephemeral Ed25519 key in memory and a
small valid single-platform OCI manifest/config/gzipped tar layer,
verifies signature, raw SHA-256 manifest and config/layer/diff digests,
canonical JSON, exact pinned source/image/approval/CI claims, platform,
expiry, anti-replay sequence and previous digest, and requires a fixed
future GitHub CLI attestation command shape. It rejects tampering,
unapproved source/image/CI, replay, busy state, migration flags, wrong
platform and layer corruption. It performs no network, file write, GitHub
attestation, Docker command or state mutation; even success returns
deployment_allowed=false and live_attestation_required=true.
 
This is a test of local policy and signature/digest integrity, not a real
registry image or signed GitHub provenance. No real key, hosted release
workflow, GHCR package, protected approval mechanism, VPS service, runner,
token, webhook, actual image or migration is installed/published. Actual
GitHub attestation verification, pinning of build workflow, complete
release gate, local atomic state/lock and deployment/rollback rehearsals
remain mandatory separate implementation and approval steps.
