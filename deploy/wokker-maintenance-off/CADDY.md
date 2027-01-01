# Direct Caddy temporary ingress candidate (OFF)

The verified real domain is **wokkeruser.ru**, singular. The existing
maintenance page files are unchanged. The two Caddyfiles are separate:
the loopback preview does not use ACME or bind publicly; the public
candidate automatically handles HTTPS for the exact hostname only.
The `file_server status` feature is supported in
[Caddy 2.6.2 source](https://github.com/caddyserver/caddy/blob/v2.6.2/modules/caddyhttp/fileserver/caddyfile.go).
[Automatic HTTPS documentation](https://caddyserver.com/docs/automatic-https).
No reverse proxy or other webserver needed for this temporary page.

## Preparation with Debian signed package (operator-controlled)

- Confirm exact host and version, available ports, architecture and package
  repository signatures. Parent inspection found Debian Caddy
  2.6.2-12+deb13u1. If this actually remains the apt candidate, use a
  **new dedicated** root-owned staging directory. From it, use
  `apt download caddy=2.6.2-12+deb13u1` (not apt install), and verify
  the exact resulting .deb digest against the SHA256 in the signed Debian
  apt index, package name/version/architecture via dpkg-deb. Refuse mismatches.
  Extract only with `dpkg-deb -x` into that area's clean subdirectory.
  Do not execute package postinst or install/start a default webserver.
  Check the extracted binary version and dynamic libraries, if any.
- Stage these exact reviewed static files into
  /srv/wokker-maintenance/current: index.html, maintenance.css, wokker-mark.svg.
  Root-owned immutable path, no symlinks, no extra files. Use 0755 directories,
  0644 files, no copied private data. Staged binary root-owned 0755. Caddy
  must not be writable by its service identity. Create a dedicated non-root
  service user only if separately approved; use a private writable Caddy
  XDG_DATA_HOME/XDG_CONFIG_HOME for certificates, restrict directory 0700,
  and keep the rest of filesystem read-only to the service where feasible.
- `caddy validate --config /absolute/Caddyfile.loopback --adapter caddyfile`
  then `caddy run --config /absolute/Caddyfile.loopback --adapter caddyfile`
  under that dedicated identity. No administrator API. Use distinct PID
  supervision; stop this exact process after preview. Verify 127.0.0.1:18088
  and no public socket; root 503, HTML exact, GET/HEAD CSS/SVG accepted,
  other paths 404, non-GET/HEAD 405, no cookies and restrictive headers.
- `caddy validate --config /absolute/Caddyfile.public --adapter caddyfile`
  is a configuration check, not a certificate proof. Do not start public
  config before verified DNS transition, inbound 80/443 availability and
  explicit owner approval. Change only the singular hostname's A record;
  preserve other DNS records. Automatic ACME needs public HTTP/HTTPS and
  outbound CA access. Use a supervised dedicated non-root service with
  only the capability needed to listen on 80/443 (e.g. systemd
  AmbientCapabilities=CAP_NET_BIND_SERVICE); do not grant root or the
  database mounts/env/secrets. Store TLS material only in private Caddy data.
- After DNS propagation and certificate issuance, verify from external
  HTTPS: trusted certificate, 503 exact page, 200 CSS and mark, login/API
  404, POST 405, CSP/no-store, no false auth. Verify HTTP redirects to
  HTTPS for singular domain. No anonymous domain other than this should
  expose application data. Do **not** disable certificate validation.
- On any failure stop only this candidate service, preserve TLS data and
  restore DNS only as explicitly authorized. Keep old systems off unless
  separately authorized; do not make a fake login or serve over public HTTP.

CI tests exact version upstream Caddy 2.6.2 in disposable container, with
network-none for public config validation and only a loopback listener for
the route rehearsal. Actual Debian binary, public DNS, ACME, service and TLS
remain host-verification tasks. No outbound provider, DB or app activity.
