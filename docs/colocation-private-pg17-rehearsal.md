# Co-location with private PostgreSQL 17 — synthetic proof only
 
## Recommendation and boundaries
 
The paid 4 vCPU / 8 GB / 80 GB Moscow VPS can plausibly host one lean WOKKER
application and local PostgreSQL for a pilot. Co-location legitimately avoids
requesting a public database port: **do not expose TCP 5432**, forward a
blocked port, alter the provider boundary, or move production merely to test
this architecture. Keep Amvera and the existing database unchanged for now.
 
Two implementation options after an explicitly approved maintenance plan:
 
1. Existing native Debian PostgreSQL17.12 can remain on the host loopback
   listener. Run WOKKER as a distinct unprivileged systemd service (no
   development browser or root app), with root-controlled deployment secrets
   and writable application data directory only. Use a private hostname
   resolving locally to loopback, e.g. `pg.wokker.internal` in the host's
   controlled hosts file; issue a PostgreSQL server certificate for that
   exact DNS SAN from an owner-controlled private CA. The app uses that
   hostname, exact CA hash and verify-full for each separately scoped role;
   PostgreSQL hostssl/HBA is limited to loopback and approved identities.
   Do not change listen_addresses to public. The current app binds
   0.0.0.0:8080, so a native deployment must ensure 8080 is not publicly
   reachable (local host firewall or separately reviewed listener change)
   and terminate web TLS at a controlled HTTPS reverse proxy. The actual
   systemd unit, host firewall and certificate provisioning are not tested.
2. Container alternative below uses one private internal bridge for app
   and PG containers, no database or app host port, a separate reverse proxy
   edge published only on loopback in the test. The proxy also has an ingress
   bridge; the app and DB never join it. If reusing native PG with an app container,
   do not publish PostgreSQL: use native processes or a dedicated private
   bridge after separate listener/HBA/security review. Do not silently
   replace or duplicate the installed PostgreSQL cluster.
 
Public DNS and TLS are for web ingress only (app domain → reverse proxy
HTTPS 443; 80 if needed for certificate enrollment/redirect). Verify the
provider permits inbound web ports and the domain is under owner's control;
no public TLS or DNS changes have been tested. Configure exact reverse-proxy
trusted IP ranges/forwarded headers; cap requests/uploads and set timeouts
to the existing application contract. Restrict SSH/admin access separately.
 
## Resource budget — no production sizing claim
 
The lean image profile was previously measured by repository's isolated
Docker CI at 218,625,672 bytes (full diagnostics profile ~494,641,610 bytes).
This is an image metric, not disk usage or production memory. Use the lean
profile, do not bring browser automation to this VPS. The current general
pools reserve up to 20 synchronous + 10 asynchronous connections;
optional employee auth can add 4+4; notification pools can add 2+1+1;
Yandex and iiko review each have bounded 2 slots; shared admission and
other dedicated sessions are additional. Reconcile all actual pools before
a max_connections or memory choice. Do not copy a provider's limits blindly.
 
Initial *test* constraints: app 2 GiB and 1.75 CPUs, PostgreSQL 3 GiB and 2 CPUs,
HTTP edge proxy 128 MiB and 0.25 CPU,
shared_buffers 512 MB, work_mem 4 MB, maintenance_work_mem 128 MB,
max_connections 80. The nominal 3 GiB remaining on the 8 GB host is a
margin for OS/proxy, filesystem/cache, maintenance and other overhead
(not actual peak usage). Avoid concurrent bulk imports/restores, PDF/photo
processing and DB maintenance during busy service. Size connection and
memory budgets from actual p95/peak load, latency/IOPS, query memory and
worker concurrency; test representative reports, images, uploads and all
real integrations before allowing sustained traffic.
 
80 GB is not proof of capacity. Obtain only authorized aggregate sizes of
source DB including indexes, WAL growth/retention, application uploads
(`/data`), logs, backups and temporary restore/index construction. Budget
OS/images/build cache + restored DB/indexes + uploads + concurrent WAL/temp
space + consistent backup/restore artefacts and rollback margin. Keep at
least 20% storage free as an initial conservative floor; monitor growth.
A database copy is not enough: preserve application filesystem data,
credential references, signing/certificates and independently audited
dedicated roles, ACL/RLS/guard/claim/receipt/sequence state. Consistent
encrypted backup outside this same failure domain, within the approved
Russian storage boundary, and a restoration test are required before
authorizing a migration. No live sizes, peak load or backup inspected.
 
## Synthetic CI
 
`compose.colocation-test.yml` is a disposable-only fixture, not a production
Compose file. Actual current Dockerfile.lean app starts against PostgreSQL17
on a private internal Docker network with an exact DNS SAN, independently
generated CA and strict #884 direct legacy runtime mode. Operator bootstrap
runs existing migrations twice with a distinct fixture login; runtime
nonowner has only selected admin/session and empty-fixture worker ACL,
RUN_MIGRATIONS=false, no operator credential. Runtime is nonroot, read-only
root filesystem with only synthetic /data volume writable, 2/3 GiB caps
and total 4 CPU quotas including separate 128 MiB ingress edge. No database
or app host port; only edge proxy binds 127.0.0.1, and its own ingress bridge
never attaches to DB/app. No external app/DB runtime network or provider
credentials. Actual public HTTPS ingress remains a separate setup. The app's actual
main startup and HTTP readiness via fixed local proxy and selected admin write/read/logout are
tested, plaintext DB connection rejected, backend TLS and role confirmed,
then containers are recreated while both database and uploads volumes
persist. The fixture prints aggregate database bytes and resource sample;
not a load benchmark, native systemd proof, real restore or live ACL.
 
## Cutover is separately HOLD
 
Current Amvera app main always starts Control schedule, email and Sales
Telegram loops; additional opt-in workers include Vendor/Yandex, iiko and
notifications. A copied database's advisory locks/unique claims do not
coordinate with the original database. Never run two writable/sending
copies. Keep a staging copy unable to send externally, use known isolated
synthetic data before live qualification, account all writers including
external source workers, and obtain an approved fenced downtime window
for consistent DB+filesystem capture, restore and app/role readiness.
Only then route public DNS/proxy to the new single writer and enable
approved workers individually with verified receipts/queues. No replay of
uncertain claims or old history. Rollback before new writes is different
from rollback after new writes; the latter needs explicit data reconciliation
or a tested reverse migration, never just DNS flip.
 
Existing #884 default-OFF direct paths cover main and several dedicated
roles. Employee-auth dedicated connection currently also requires
custom private-CA compatibility and the exact existing trigger/role audit;
it must not be bypassed or silently switched to simpler credentials.
Verify all remaining dedicated connections, source browser VPS mTLS route/
pins, provider egress/new source IP restrictions, mail/Telegram/iiko events,
FCM, app sessions and backups. These are configuration/production approvals
separate from any synthetic code release.
