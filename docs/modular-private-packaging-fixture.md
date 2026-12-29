# Modular packaging: one original portal, separate updates (CI fixture only)

Base is main 65f2deff806eac5ce31913ce66597437baf08af8 (#895). No runtime
source or existing deploy/Amvera configuration is changed. This CI-only
Compose fixture validates operational wiring, not a production cutover.
It uses generated test TLS and fake projection rows only. Its deliberately
synthetic cookie is **not** authentication code and must never be shipped.
The actual portal authorization/revocation proof stays in #892 (Sales
central cookie boundary) and #897 exact 169237a55a0cec3c29d60e90ea6d8e494aded8fe
(Control actual reader, separate unmerged draft); #894 is Control's
independent policy/projection fixture. #897 has unrelated existing global
dependency-audit findings; do not waive them. Actual Sales reader on main
still accepts only legacy Sales Bearer and is loopback-only: do not expose
it or pretend the browser bridge has been released. No code from those
candidates is copied or rebased into this test-only branch.

## One paid server, one public origin

Gateway is the only future public HTTPS ingress. Browser, employee, TU, HR
and all other roles always enter the original WOKKER site (no independent
public module login/address/token issuance, no direct reader ports). The
gateway forwards to Core only. Core retains the existing exact Host/Origin,
cookie/session touch, revocation and route policy, and selectively calls
an exact internal read operation only after authorization. Module-level
authorization checks remain mandatory: never allow arbitrary paths, client
assertions or raw sessions to a reader. Existing public URLs stay with
Core until an explicit, compatibility-tested switch. Never proxy a module
prefix to a reader or silently fallback on authorization/DB failure.

Fixture: Gateway -> Core network is private; gateway alone publishes
loopback host 18443 with generated verified HTTPS. Core, Sales and Control
each have separate internal DB networks to the same PG17 service; no
external DB/HTTP ports or reader-to-reader/gateway-to-DB network.
Core and each reader share only one minimal Unix socket directory.
Core UID10001; Sales UID10002/GID11002; Control UID10003/GID11003; Core
supplementary groups both, read-only socket directory mounts. Each reader
owns its own parent mode2750 and socket0660, validates actual UID via
SO_PEERCRED, and cannot see the other socket. Actual Control #897 additionally
requires raw Ed25519 key pin, signed request/short TTL/nonces/epoch,
strict response projection, TLS and ACL/view-definition attestation.
Sales requires a production-grade same-origin Core adapter and private
Unix equivalent before it can join this architecture. The fixture proves
only private packaging and process independence, not those existing auth
checks. Production readiness for #897 must be checked from exact Core UID;
this fixture permits self-health checks only at /readyz.

All fixture services require explicit Compose fixture profile and runtime
fixture marker; no app.py, migrations, background loops, Telegram/iiko
or provider credentials are started. Dedicated fake roles can read only
their own fixture projection, no writes or secret identity table; each
connection uses verify-full generated CA and exact host/role/db/major/TLS
and read-only transaction. Real DB roles/projections must be provisioned
by separate reviewed operator migration, not app startup or copied fixture
SQL. One shared production DB, independent least-privilege users and
bounded pools (not repeated legacy pool defaults). Core still has a broad
legacy role; actual modular reader never receives private guest identity,
user password or raw sessions. Only HR/RP/superadmin may see guest author
on original Core Control detail. TU company-wide audit list scope stays.

## Resource envelope and lifecycle

Synthetic caps: DB 3GiB/1.5 CPU, Core 1.5GiB/1.5 CPU, Sales and Control
each 512MiB/0.375 CPU, edge 128MiB/0.25 CPU. Sum 5.625GiB and 4 CPUs,
leaving at least 2GiB RAM for host, cache, logs, peak maintenance. These are
initial caps, not measured production capacity. Query budget max30 in
fixture; real Core and separate app lanes must be measured and capped
with total PG connections including administrative reserve. The 80GB
server needs disk/WAL/uploads/log/image growth and off-host backup
qualification. Real production requires immutable approved digest images,
separate role secrets and key volumes, private DNS/CA and actual ingress
TLS, no published DB port, resource p95 and CPU/IO checks under peak load.
No fixture password/key/DNS value can be used in production.

CI verifies effective Compose config, TLS ingress, no public direct module
ports, fake authorization absence/forged internal header/wrong method/Host
denial, cross-lane socket/role isolation, and independently stopping each
reader yields 503 only for its selected route. Core and other reader retain
same process instance. Restarts restore the reader with another instance,
no restart of Core. This is a smoke test with disposable fixture, not a
full replica of production. Real production must additionally prove
same-origin employee login, revocation, actual PG ACL/RLS/view definitions,
full browser/native client compatibility, actual load, and stop/restart
reconciliation of one owner per provider job. Existing app.py starts
workers: do not clone it into every container! A production minimal Core
entry and dedicated worker topology must be reviewed first. No worker sends
or claims here; no old/new database overlap. Rollout requires actual
maintenance/verified backups/rollback and separate owner approval.
