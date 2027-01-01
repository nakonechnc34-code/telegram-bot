# WOKKER per-module GitHub → VPS release control plane (OFF)

Goal: same convenience as Amvera without rebuilding/restarting the whole
system. A merged code change can build/test a module; deployment is separately
approved and only changes that module. This draft is **not a live release
workflow**, runner installation, VPS change, or permission to merge main.

## Exact present source gates

* Central portal #1017 exact 38c948db987a217212dbea432061dd9a2f980855,
  original #1009 source 4aa7e94b119d3fe9bdafcd80822838a56b9d48f3:
  deploy/portal_staging_off/Dockerfile blob a8ac74353f07867348ac3f87c6a567ab20009ee2.
  Uses full offline wheels and inert guard, NOT native login runtime image.
* Sales #1016 exact f05801a890dabfc709cbf411eaa329b34d9bf803:
  deploy/sales_stage_off/README.md blob d73234c4ca2377cea4473582bb65e407324a59b2.
  Exact current reader + historical reader packs, offline recipe pins,
  verified psycopg2 wheel and pinned base. NOT a live Sales publisher.
* #1019 exact 574e5534acd6e9aa77f037f006f8c2afcbac66e7 aggregates the
  source packages, not deployed images. It must remain unchanged.
  Existing local image receipts reference config IDs; do not treat them
  as registry manifest digests. Source and wheel review, dependencies,
  live identity, exact role/DB/storage/health and compatibility gates
  must be separately green. A vulnerability audit that fails is not
  automatically waived; prior Bleach/Pillow advisories need review.

## Build and approved delivery (architecture, not yet enabled)

1. GitHub-hosted CI runs narrow tests and exact immutable per-module
   build on user-approved release candidates. Separate module build recipe,
   exact detached commit, full source/wheel digest, lockfile, architecture,
   official base digest, fixed dependencies. Non-module changes cannot
   choose a different deployment. Never send DB dumps, private wheelhouse,
   runtime keys, .env, employee photos or state to GitHub. Build only public
   approved inputs. Existing offline staging scripts remain the authority
   for current OFF recipes; missing verified wheels or base => HOLD.
2. On future separately approved protected workflow, push immutable OCI
   image to selected module package (portal or sales only initially), record
   manifest digest, config digest, exact source and recipe commit, CI run,
   approved input manifest, SBOM, artifact attestations and security result.
   Use least-privilege GitHub-hosted runner token only on approved release
   workflow. No arbitrary Docker tags, latest, shell commands from manifests,
   secrets in repository, or automatic credential provisioning. Use
   [GitHub artifact attestation](https://docs.github.com/en/actions/security-for-github-actions/using-artifact-attestations/)
   and verify exact repo/workflow/digest and provenance independently on host.
   Use [deployment environments](https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-deployments/managing-environments-for-deployment)
   with required approved protected ref/reviewer if account supports them;
   verify actual rules, not assume a feature is enabled. Never publish from
   pull_request or pull_request_target workflows. On manual approval retain
   exact immutable commit/digest/target and a durable release receipt.
3. No self-hosted GitHub runner on the public repo's production VPS. GitHub
   explicitly warns about [self-hosted runner risk in public repositories](https://docs.github.com/en/actions/reference/security/secure-use).
   No inbound SSH assumption. Instead root-reviewed **fixed** outbound
   VPS pull service reads only a dedicated authenticated release manifest
   channel (future separately approved deployment broker/private control
   channel), verifies attestation/signature, workflow and commit pins,
   freshness and unique release ID, module allowlist, current generation,
   exact image digest and expected current slot. Use read-only package
   credential if genuinely required, retained only on permitted host.
   Build runner never obtains Docker socket, shell, DB or host access.
   Polls/retries are bounded; unauthenticated, stale, revoked, replayed,
   mismatched or unavailable manifest stays HOLD. No auto-deploy from public
   GitHub PR or arbitrary URL. No executable config accepted from workflow.
4. Broker's root-owned local allowlist defines exact module, user, resource
   limits, private network/socket, storage/read-write grants, startup mode,
   health contract and module-specific ingress pointer. GitHub cannot
   request arbitrary command, mounts, ports, network, Docker privileges,
   secrets or SQL. Use a single lock/epoch per module and CAS expected
   previous generation with durable attempted/receipt semantics; duplicate
   or uncertain operations HOLD. Portal authenticates centrally; Sales reader
   must never introduce a separate login or bypass scope. DB migrations and
   schema compatibility need separate reviewed transactions, backup/rollback
   and explicit approval. No per-container startup while authentication,
   actual publisher/reader and feature authority remain HOLD.
5. Pre-pull by pinned digest (verify architecture and local config identity).
   Start only candidate module slot (e.g. sales-b when sales-a is live);
   keep old slot healthy through the rollback window. No blanket compose up,
   shutdown, reboot or prune. Health: bounded process/ready, private HTTP
   and functional auth/data-scope scenario on separately approved runtime.
   Test denied scope and dependency state; no business write/providercall/
   Telegram in health. Switch only that module's private ingress atomically
   under generation lock, then verify real route; if startup, check, route
   swap or post-swap fails, revert only that module to retained last-good,
   preserving evidence. Worker modules need explicit single-writer/data
   fencing and no overlap; only private reader/portal eligible at first.
   Do not assume metadata pointer swap alone implements real route switch.
6. Status outside the portal: root-controlled read-only status endpoint or
   private operator report showing target module, exact deployed commit,
   image digest, build/test CI link, pending approval, build/pull/starting/
   health/active/rollback/HOLD status and bounded error code. Do not expose
   secrets or data, full logs with tokens, mutable env values, other
   restaurants/employees or arbitrary terminal command. On later separate
   UI task surface that status under superadmin; if entire portal down,
   independent operator channel remains readable.

## What this branch actually executes

A narrow fixture-only GitHub-hosted CI (no deploy step or publishing scope)
builds synthetic portal and Sales images against an existing pinned public
Python base; builds and inspects a real OCI archive, validates manifest,
config and every compressed layer digest without extraction, records
immutable archive digest/labels. This is NOT a production artifact and
cannot be used to approve real modules. It then starts disposable
network-none/read-only fixtures only in GitHub CI, using private HTTP
health, verifies bad candidate before any switch, successful module-only
CAS pointer switch and rollback, confirms independent portal untouched,
and removes exact fixture containers. No actual portal/Sales code run,
external ports, DB, token, GitHub package push, VPS or DNS. The pure release
contract requires exact recipe/source/digest metadata and always returns
RUNTIME_AUTHORITY_HOLD; signed provenance and actual runtime authority
cannot be manufactured by this branch. Current main unchanged.

Future concrete gates: approved per-module runtime image recipe and exact
dependency/provenance/SBOM, protected release environment/channel, dedicated
root-pinned broker and non-root runtime identity, actual private ingress
health and atomic rollback, current authorized secret/role/storage/data
read and user approval. Until then all automatic publishing/deployment OFF.
