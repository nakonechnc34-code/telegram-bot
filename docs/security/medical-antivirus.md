# Medical antivirus deployment gate

Use a trusted local ClamAV daemon via a permission-restricted Unix socket,
configured with MEDICAL_CLAMD_SOCKET. Do not expose clamd TCP or send medical
payloads to public scanning services. The client uses NUL-framed INSTREAM,
a 15-second deadline, and at most two concurrent scans per application process.

Every authorized upload and download requires a clean verdict; this includes
old documents and previous versions. Blocked uploads are discarded rather than
retained as malware samples. A blocked download leaves the existing encrypted
record intact but does not release its bytes. No user-accessible quarantine
payload store is implemented. Rejections are recorded in medical_scan_audit
without payload, original filename, signature or scanner diagnostic details.

Before release, provision clamd in an isolated staging environment with updated
signatures, restricted socket permissions, memory and CPU limits, and stream,
file and scan limits sufficient for permitted 10 MiB documents. Configure the
daemon to alert on encrypted/unscannable archives and documents and exceeded
scan limits; verify actual daemon behavior with its installed version.
A clean verdict is not a guarantee of harmless content.

Run a real scanner integration test with harmless standard antivirus test
fixtures, clean PDF/JPEG/PNG samples, oversized and password-protected documents,
scanner downtime and slow responses. Confirm no rejected payload is written or
returned, audit events commit, and unrelated application functions remain usable.
The unit protocol tests use a simulated daemon and do not substitute for this
rehearsal. Review scanner logs and crash dumps for medical-data exposure.
No Production service, secret or daemon has been configured.

Reference: https://docs.clamav.net/manual/Usage/ClamdProtocol.html


## Staging-only infrastructure

The standalone manifest is `deploy/medical-antivirus/compose.staging.yml`.
Choose a supported official ClamAV image, verify its digest and supply the
digest-qualified image reference in CLAMAV_IMAGE. Set
MEDICAL_STAGING_SOCKET_VOLUME to a dedicated staging-only named volume.
Use a separate Compose project and do not attach Production volumes.

Run the standalone scanner only after reviewing the image's entrypoint and
effective configuration:

```sh
docker compose -p wokker-medical-av-staging -f deploy/medical-antivirus/compose.staging.yml config
docker compose -p wokker-medical-av-staging -f deploy/medical-antivirus/compose.staging.yml up -d
docker compose -p wokker-medical-av-staging -f deploy/medical-antivirus/compose.staging.yml ps
```

The scanner has no published TCP ports, a persistent signatures volume,
a separate Unix socket volume, configured freshclam checks 12 times per day, and a daemon PING healthcheck. Mount only the socket volume
into the isolated staging application at /run/clamav, with the appropriate
group/permissions, and set MEDICAL_CLAMD_SOCKET=/run/clamav/clamd.sock.
Do not mount the application's database, secrets or uploads into the scanner.
Verify the image-specific socket-directory ownership, entrypoint and freshclam
reload configuration before connecting the app. A healthy PING is not proof
that the signatures are current; check freshclam update results and loaded
database timestamps as separate operational checks. Alert if updates fail
or the database exceeds the approved age threshold; investigate rather than
overriding the application's fail-closed behavior.

The dedicated GitHub Actions workflow Medical antivirus integration installs
a local clamd engine and exercises the exact application INSTREAM client with
a harmless generated hash signature, a clean fixture and stopped daemon.
This tests actual engine/protocol interoperability, not the quality of the
official signature database. Complete the real-signature and encrypted
document rehearsal above before release. No scanner service has been
started on Amvera by these changes.


## Security overview

The HR/super administrator page Security uses read-only PING and VERSION
commands on the local scanner. A responsive daemon and a recent database
timestamp are independent indicators, not proof of effective scanning.
If MEDICAL_CLAMD_TIMEZONE is UTC and the daemon has been verified to report UTC,
the page estimates the age of the reported database build timestamp. A build
older than 48 hours is flagged for review; missing, unrecognized or future
timestamps are unknown. This threshold is an operational default, not a
guarantee that signatures match the latest official release. Freshness
warnings do not currently change scan admission.

The page shows aggregate rejection counts over 24 hours and at most 100 recent
events, without employee or document identifiers. No external notifications are enabled. Refresh the page to run another probe.
Staging validation must verify actual timestamp semantics and scanner readiness.


## Incident processing

Migration 037 registers a separate incident for each new blocked-file audit event.
Earlier events are not automatically backfilled. The optional scanner monitor
runs every 60 seconds when SECURITY_INCIDENT_MONITOR_ENABLED=1. Enable it on
one designated instance per shared database after verifying the scanner and UTC
configuration. A transaction advisory lock avoids overlapping reconciliation
runs; it does not identify which scanner instance is authoritative.
Repeated scanner failures or stale signature observations are grouped into one
unresolved incident per condition. A positive recovery observation is recorded;
busy or unknown observations do not constitute recovery. HR and super admins
must explicitly acknowledge and resolve incidents. Scanner-related incidents
cannot be resolved before a recorded recovery. A later negative observation
clears recovery for an unresolved incident or opens a new incident if the old
one was resolved. The UI displays active incidents and recorded actions,
without employee identifiers or payloads. In-app warnings are visible only
when the Security page is loaded/refreshed; no external notification delivery,
retention policy, automatic incident assignment or multi-scanner topology
support is implemented. Verify the monitoring worker, load, incident volumes
and recovery behavior on staging before any deployment.


## In-app incident notifications and response targets

Migration 038 derives response targets from incident creation time:
scanner unavailable = critical / 15 minutes; blocked file = high / 30 minutes;
stale signatures = high / 60 minutes. These are provisional operational targets,
not contractual or approved service-level commitments. The initial acknowledgment,
not resolution, determines whether the response was timely. Recovered but
unacknowledged incidents still count as open. A recurrence on an unresolved
incident does not reset its initial response deadline.

HR and super admins receive aggregate counts and in-app notices at sign-in
and approximately every 60 seconds while their admin page is visible.
The notification endpoint checks current permissions in the database.
Counts exclude acknowledged and resolved incidents; no medical payloads,
employee identifiers or external messaging are included. Network errors
are displayed as unknown, rather than zero. Browser polling stops on
logout or permission denial. Notifications are best-effort while the page
is open, not guaranteed delivery or a durable per-recipient inbox.
The incident list displays priority, response deadline and actual
acknowledgment timing. The configured targets require business approval.
