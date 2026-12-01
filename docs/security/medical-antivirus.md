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
a separate Unix socket volume, configured freshclam checks twice per half-day
(12 per day), and a daemon PING healthcheck. Mount only the socket volume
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
