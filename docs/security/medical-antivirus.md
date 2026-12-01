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
